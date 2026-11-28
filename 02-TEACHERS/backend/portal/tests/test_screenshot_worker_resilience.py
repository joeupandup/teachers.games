"""Worker resilience: reuse, draft refresh, failure labels, lock and deadline.

Disposable SQLite/storage fixtures only. No browser, provider or network call.
"""
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

from PIL import Image, ImageDraw

from tests import test_security_remediation as fixtures

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def capture(colour="#37bb9a"):
    image = Image.new("RGB", (1280, 720), "#133c61")
    ImageDraw.Draw(image).rectangle((200, 150, 1100, 600), fill=colour)
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def load_script(name):
    spec = importlib.util.spec_from_file_location("cbg_test_" + name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class WorkerResilienceTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        from app.services import automatic_screenshots
        self.s = automatic_screenshots
        self.f.config.AUTO_SCREENSHOTS_ENABLED = True
        self.s.heartbeat(ready=True)

    def state(self, game):
        return self.s._read(self.s._state_path(self.f.game(game["id"])))

    def test_rollback_reuses_the_retained_image_without_a_browser(self):
        game = self.f.create_game()
        self.s.run_batch(lambda *_: capture())
        first = self.f.game(game["id"])["thumbnail_path"]
        self.assertEqual(self.f.edit(game, "replace_code", ingest_path="paste",
                                     html=fixtures.HTML + "<!-- v2 -->").status_code, 302)
        self.s.run_batch(lambda *_: capture("#e63946"))
        second = self.f.game(game["id"])["thumbnail_path"]
        self.assertEqual(self.s.auto_version(second), 2)
        self.assertEqual(self.f.edit(game, "rollback", version_number="1").status_code, 302)
        render = mock.Mock(side_effect=AssertionError("rollback must not open a browser"))
        result = self.s.run_batch(render, check=render)
        render.assert_not_called()
        self.assertEqual(result["reused"], 1)
        current = self.f.game(game["id"])
        self.assertEqual(current["thumbnail_path"], first)
        self.assertEqual(self.s.status(current), {"state": "ready", "automatic": True})
        self.assertEqual(self.state(game)["history"][-1]["outcome"], "reused")
        with self.f.db() as db:
            row = db.execute("""SELECT meta_json FROM audit_events WHERE action='game.screenshot.automatic'
                                ORDER BY id DESC LIMIT 1""").fetchone()
        self.assertEqual(json.loads(row["meta_json"]), {"version": 1, "reused": True})

    def test_retained_blank_image_is_not_reused(self):
        game = self.f.create_game()
        directory = self.f.config.STORAGE / "games" / game["public_id"]
        blank = io.BytesIO()
        Image.new("RGB", (1280, 720), "#1a2340").save(blank, "WEBP")
        (directory / "thumb-auto-v1-000000000000.webp").write_bytes(blank.getvalue())
        render = mock.Mock(return_value=capture())
        self.assertEqual(self.s.run_batch(render)["saved"], 1)
        render.assert_called_once()
        self.assertNotIn("000000000000", self.f.game(game["id"])["thumbnail_path"])

    def test_draft_capture_without_public_dependencies_is_redone_once_after_publish(self):
        game = self.f.create_game(action="draft")
        self.s.run_batch(lambda *_: capture())
        draft_image = self.f.game(game["id"])["thumbnail_path"]
        self.assertTrue(self.state(game)["offline"])
        self.assertEqual(self.f.edit(game, "publish").status_code, 302)
        published = self.f.game(game["id"])
        self.assertEqual(published["status"], "published")
        jobs = []

        def render(current, version):
            jobs.append(self.s.capture_is_offline(current, version))
            return capture("#ffd23f")
        self.assertEqual(self.s.run_batch(render)["saved"], 1)
        self.assertEqual(jobs, [False])
        refreshed = self.f.game(game["id"])["thumbnail_path"]
        self.assertNotEqual(refreshed, draft_image)
        self.assertNotIn("offline", self.state(game))
        self.assertTrue((self.f.config.STORAGE / draft_image).is_file())  # retained
        again = mock.Mock()
        self.s.run_batch(again)
        again.assert_not_called()

    def test_failed_refresh_keeps_the_draft_image_and_is_retried_only_with_back_off(self):
        game = self.f.create_game(action="draft")
        self.s.run_batch(lambda *_: capture())
        draft_image = self.f.game(game["id"])["thumbnail_path"]
        self.f.edit(game, "publish")
        failing = mock.Mock(side_effect=RuntimeError("private detail"))
        self.assertEqual(self.s.run_batch(failing)["failed"], 1)
        self.s.run_batch(failing)
        self.assertEqual(failing.call_count, 1)  # backed off, not repeated at once
        for _ in range(3):
            state = self.state(game)
            state["next_at"] = 0
            self.s._write(self.s._state_path(self.f.game(game["id"])), state)
            self.s.run_batch(failing)
        self.assertEqual(failing.call_count, self.s.MAX_ATTEMPTS)  # then it gives up
        current = self.f.game(game["id"])
        self.assertEqual(current["thumbnail_path"], draft_image)
        self.assertEqual(self.s.status(current), {"state": "ready", "automatic": True})
        self.assertNotIn("offline", self.state(game))
        self.assertNotIn("private detail", json.dumps(self.state(game)))

    def test_exhausted_draft_failures_get_a_fresh_budget_once_published(self):
        game = self.f.create_game(action="draft")
        failing = mock.Mock(side_effect=RuntimeError("cdn blocked in draft"))
        for _ in range(3):
            self.s.run_batch(failing)
            state = self.state(game)
            state["next_at"] = 0
            self.s._write(self.s._state_path(self.f.game(game["id"])), state)
        self.assertEqual(self.s.status(self.f.game(game["id"]))["state"], "failed")
        self.f.edit(game, "publish")
        current = self.f.game(game["id"])
        self.assertEqual(self.s.status(current)["state"], "queued")
        render = mock.Mock(return_value=capture())
        self.assertEqual(self.s.run_batch(render)["saved"], 1)
        render.assert_called_once()

    def test_failures_keep_a_short_label_history_without_private_text(self):
        from app.services.screenshot_renderer import ScreenshotRenderFailed
        game = self.f.create_game()
        render = mock.Mock(side_effect=ScreenshotRenderFailed("browser-timeout"))
        for _ in range(8):
            self.s.run_batch(render)
            state = self.state(game)
            state.update(next_at=0, attempts=0)
            self.s._write(self.s._state_path(self.f.game(game["id"])), state)
        state = self.state(game)
        self.assertEqual(state["error_type"], "browser-timeout")
        self.assertEqual(len(state["history"]), self.s.HISTORY_LENGTH)
        self.assertEqual({item["outcome"] for item in state["history"]}, {"started", "failed"})
        self.s.run_batch(lambda *_: capture())
        state = self.state(game)
        self.assertEqual((state["state"], state["attempts"]), ("ready", 0))
        self.assertIn("failed", [item["outcome"] for item in state["history"]])
        odd = mock.Mock(side_effect=type("Odd", (Exception,), {"kind": "https://private.example/token"})())
        other = self.f.create_game(title="Second fixture")
        self.s.run_batch(odd)
        self.assertEqual(self.state(other)["error_type"], "Odd")

    def test_lock_records_its_holder_and_clears_it(self):
        self.assertEqual(self.s.lock_holder()["held"], False)
        with self.s.worker_lock():
            holder = self.s.lock_holder()
            self.assertEqual((holder["held"], holder["pid"]), (True, os.getpid()))
            self.assertTrue(holder["pid_running"])
            with self.assertRaises(BlockingIOError):
                with self.s.worker_lock():
                    pass
            self.assertEqual(self.s.lock_holder()["pid"], os.getpid())
        self.assertEqual(self.s.lock_holder(), {"held": False, "pid": None, "pid_running": None,
                                                "held_seconds": None, "stale_record": False})

    def test_status_summary_is_read_only_and_names_no_content(self):
        good = self.f.create_game(title="Private classroom title")
        bad = self.f.create_game(title="Another private title")
        def render(current, _version):
            if current["id"] != good["id"]:
                raise ValueError("private game text")
            return capture()
        self.s.run_batch(render)
        storage = {p: p.read_bytes() for p in self.f.config.STORAGE.rglob("*") if p.is_file()}
        with mock.patch("app.services.screenshot_renderer.run_browser", side_effect=AssertionError("no browser")):
            summary = self.s.worker_summary()
        self.assertEqual(storage, {p: p.read_bytes() for p in self.f.config.STORAGE.rglob("*") if p.is_file()})
        self.assertEqual(summary["queue"], {"waiting": 1, "processing": 0, "failed": 0})
        self.assertEqual(summary["failing"][0]["game"], bad["public_id"] + "-v1")
        self.assertEqual(summary["failing"][0]["error_type"], "ValueError")
        self.assertTrue(summary["worker_ready"])
        self.assertEqual(summary["last_tick"]["saved"], 1)
        text = json.dumps(summary)
        for private in ("Private classroom title", "Another private title", "private game text",
                        "thumb-auto", str(self.f.config.STORAGE)):
            self.assertNotIn(private, text)


class ChildFailureLabelTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        from app.services import screenshot_renderer
        self.renderer = screenshot_renderer

    def run_child(self, stderr, *, remote):
        process = mock.Mock(pid=987654, returncode=1)
        process.communicate.return_value = (b"", stderr)
        job = {"cdp": {"endpoint": "private", "headers": {}}} if remote else {}
        with mock.patch.object(self.renderer.subprocess, "Popen", return_value=process), \
                mock.patch.object(self.renderer.os, "killpg"):
            self.renderer._run_browser(job, timeout=30)

    def test_driver_warnings_before_the_marker_do_not_hide_a_provider_failure(self):
        from app.services.cloudflare_screenshots import ScreenshotServiceUnavailable
        noisy = b"(node:4242) ExperimentalWarning: something private\nScreenshotConnectionUnavailable\n"
        with self.assertRaises(ScreenshotServiceUnavailable) as raised:
            self.run_child(noisy, remote=True)
        self.assertEqual(raised.exception.reason, "network")
        with self.assertRaises(self.renderer.ScreenshotRenderFailed) as raised:
            self.run_child(noisy, remote=False)
        self.assertEqual(raised.exception.kind, "unknown")

    def test_game_failures_carry_fixed_labels_only(self):
        for stderr, kind in ((b"ValueError\n", "game-not-rendered"), (b"warning\nTimeoutError\n", "browser-timeout"),
                             (b"Error\n", "browser-error"), (b"secret https://x.invalid\n", "unknown"), (b"", "unknown")):
            with self.subTest(stderr=stderr), self.assertRaises(self.renderer.ScreenshotRenderFailed) as raised:
                self.run_child(stderr, remote=True)
            self.assertEqual(raised.exception.kind, kind)
            self.assertEqual(str(raised.exception), "Screenshot browser did not finish.")
            self.assertIsInstance(raised.exception, RuntimeError)
        self.assertEqual(self.renderer.ScreenshotRenderFailed("anything else").kind, "unknown")


class SchedulerTickTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        from app.services import automatic_screenshots
        self.s = automatic_screenshots
        self.f.config.AUTO_SCREENSHOTS_ENABLED = True
        sys.path.insert(0, str(SCRIPTS.parent))
        self.addCleanup(sys.path.remove, str(SCRIPTS.parent))
        self.script = load_script("run_screenshots")
        self.addCleanup(self.script.signal.signal, self.script.signal.SIGALRM,
                        self.script.signal.getsignal(self.script.signal.SIGALRM))
        self.addCleanup(self.script.signal.alarm, 0)

    def main(self, *argv):
        output = io.StringIO()
        with mock.patch.object(sys, "argv", ["run_screenshots.py", *argv]), redirect_stdout(output):
            code = self.script.main()
        return code, json.loads(output.getvalue())

    def test_status_flag_is_read_only_and_needs_no_browser(self):
        self.f.create_game()
        self.s.heartbeat(ready=True)
        with mock.patch("app.services.screenshot_renderer.run_browser", side_effect=AssertionError("no browser")), \
                mock.patch.object(self.s, "run_batch", side_effect=AssertionError("no tick")):
            code, summary = self.main("--status")
        self.assertEqual(code, 0)
        self.assertEqual(summary["queue"]["waiting"], 1)
        self.assertEqual(summary["database"], "ok")
        self.assertIs(summary["lock"]["held"], False)

    def test_stuck_tick_is_ended_and_releases_the_worker_lock(self):
        original = self.script._arm_deadline

        def stuck(*_, **__):
            with self.s.worker_lock():
                time.sleep(5)
        with mock.patch.object(self.script, "_arm_deadline", lambda seconds, **options: original(1, **options)), \
                mock.patch.object(self.s, "run_batch", side_effect=stuck):
            started = time.monotonic()
            code, output = self.main()
        self.assertLess(time.monotonic() - started, 4)
        self.assertEqual((code, output), (1, {"timed_out": True}))
        self.assertIs(self.s.lock_holder()["held"], False)
        with self.s.worker_lock():
            pass

    def test_busy_tick_reports_the_lock_holder(self):
        with self.s.worker_lock():
            code, output = self.main()
        self.assertEqual(code, 0)
        self.assertTrue(output["already_running"])
        self.assertEqual(output["lock"]["pid"], os.getpid())

    def test_deadline_bounds_are_clamped(self):
        armed = []
        with mock.patch.object(self.script, "_arm_deadline", lambda seconds, **_: armed.append(seconds)), \
                mock.patch.object(self.s, "run_batch", return_value={"saved": 0}):
            for value in ("5", "100000"):
                self.main("--max-seconds", value)
        self.assertEqual(armed, [60, 900])


if __name__ == "__main__":
    unittest.main()
