"""Regression tests for the 12 findings of the 5 November 2026 screenshot review.

Each test names its finding (f01-f12) and fails on the reviewed patch before
these fixes. Disposable SQLite/storage fixtures and synthetic images only: no
browser, provider, network or real game is used.
"""
from contextlib import redirect_stdout
import errno
import faulthandler
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import resource
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import unittest
from unittest import mock

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

from tests import test_security_remediation as fixtures

PORTAL = Path(__file__).resolve().parents[1]
SCRIPTS = PORTAL / "scripts"
FRAME = (1280, 720)

HOLD_LOCK = """import time
from app.services.automatic_screenshots import worker_lock
with worker_lock():
    print("locked", flush=True)
    time.sleep(120)
"""

# The scheduler's own hard-exit path: the tick limit fires, then cleanup hangs
# past the grace period, so os._exit(124) ends the process inside worker_lock().
HARD_EXIT_TICK = """import importlib.util, sys, time
sys.argv = ["run_screenshots.py"]
spec = importlib.util.spec_from_file_location("tick", "scripts/run_screenshots.py")
tick = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tick)
from app.services import automatic_screenshots
tick.CLEANUP_GRACE_SECONDS = 1
original = tick._arm_deadline
tick._arm_deadline = lambda seconds, **options: original(1, **options)
def stuck(*_args, **_kwargs):
    with automatic_screenshots.worker_lock():
        try:
            time.sleep(60)
        finally:
            time.sleep(60)
automatic_screenshots.run_batch = stuck
sys.exit(tick.main())
"""


def png(image):
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def capture(colour="#37bb9a"):
    image = Image.new("RGB", FRAME, "#133c61")
    ImageDraw.Draw(image).rectangle((200, 150, 1100, 600), fill=colour)
    return png(image)


def font(size):
    return ImageFont.load_default(size=size)


def load_script(name):
    spec = importlib.util.spec_from_file_location("cbg_review_" + name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Fixture(unittest.TestCase):
    """Isolated portal with the worker enabled and, by default, a fresh heartbeat."""
    heartbeat = True

    def setUp(self):
        self.f = fixtures.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        from app.services import automatic_screenshots
        self.s = automatic_screenshots
        self.f.config.AUTO_SCREENSHOTS_ENABLED = True
        if self.heartbeat:
            self.s.heartbeat(ready=True)

    def state(self, game):
        return self.s._read(self.s._state_path(self.f.game(game["id"])))

    def replace_code(self, game):
        response = self.f.edit(self.f.game(game["id"]), "replace_code", ingest_path="paste",
                               html=fixtures.HTML + "<!-- v2 -->")
        self.assertEqual(response.status_code, 302)

    def edit(self, game, action, **extra):
        self.assertEqual(self.f.edit(self.f.game(game["id"]), action, **extra).status_code, 302)


class ScriptFixture(Fixture):
    """Runs scripts/run_screenshots.py main() in process."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(PORTAL))
        self.addCleanup(sys.path.remove, str(PORTAL))
        self.script = load_script("run_screenshots")
        self.addCleanup(signal.signal, signal.SIGALRM, signal.getsignal(signal.SIGALRM))
        self.addCleanup(signal.alarm, 0)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)
        # A tick in these tests must never reach a real browser.
        for name in ("render", "preflight"):
            patcher = mock.patch(f"app.services.screenshot_renderer.{name}",
                                 return_value=capture("#ffd23f") if name == "render" else None)
            patcher.start()
            self.addCleanup(patcher.stop)

    def main(self, *argv):
        output = io.StringIO()
        with mock.patch.object(sys, "argv", ["run_screenshots.py", *argv]), redirect_stdout(output):
            code = self.script.main()
        return code, json.loads(output.getvalue())

    def one_second_deadline(self):
        original = self.script._arm_deadline
        return mock.patch.object(self.script, "_arm_deadline",
                                 lambda seconds, **options: original(1, **options))

    def lock_path(self):
        return self.s._state_dir() / "worker.lock"


class F01RollbackKeepsTheDraftMarkerTests(Fixture):
    """f01: a draft-era image reused after a rollback must still be refreshed once published."""

    def renderer(self):
        jobs = []

        def render(current, version):
            offline = self.s.capture_is_offline(current, version)
            jobs.append((int(version["version_number"]), offline))
            return capture("#e63946" if offline else "#ffd23f")
        return jobs, render

    def two_draft_versions(self, render):
        game = self.f.create_game(action="draft")
        self.s.run_batch(render)
        draft_v1 = self.f.game(game["id"])["thumbnail_path"]
        self.replace_code(game)
        self.s.run_batch(render)
        self.assertEqual(self.s.auto_version(self.f.game(game["id"])["thumbnail_path"]), 2)
        return game, draft_v1

    def assert_v1_captured_online(self, game, jobs, draft_v1):
        current = self.f.game(game["id"])
        self.assertEqual(current["status"], "published")
        self.assertIn((1, False), jobs, "version 1 was never rendered with its public dependencies")
        self.assertEqual(self.s.auto_version(current["thumbnail_path"]), 1)
        self.assertNotEqual(current["thumbnail_path"], draft_v1)
        self.assertNotIn("offline", self.state(current))

    def test_f01a_published_game_rolled_back_to_a_draft_era_version_is_recaptured_online(self):
        jobs, render = self.renderer()
        game, draft_v1 = self.two_draft_versions(render)
        self.edit(game, "publish")
        self.s.run_batch(render)
        self.edit(game, "rollback", version_number="1")
        before = len(jobs)
        self.assertEqual(self.s.run_batch(render).get("reused"), 1)
        self.assertEqual(len(jobs), before)  # the right version's image at once, without a browser
        self.assertEqual(self.f.game(game["id"])["thumbnail_path"], draft_v1)
        for _ in range(2):
            self.s.run_batch(render)
        self.assert_v1_captured_online(game, jobs, draft_v1)

    def test_f01b_draft_rolled_back_then_published_is_recaptured_online(self):
        jobs, render = self.renderer()
        game, draft_v1 = self.two_draft_versions(render)
        self.edit(game, "rollback", version_number="1")
        before = len(jobs)
        self.assertEqual(self.s.run_batch(render).get("reused"), 1)
        self.assertEqual(len(jobs), before)
        self.edit(game, "publish")
        for _ in range(2):
            self.s.run_batch(render)
        self.assert_v1_captured_online(game, jobs, draft_v1)

    def test_f01c_owner_retry_before_the_tick_keeps_what_is_known_about_the_image(self):
        jobs, render = self.renderer()
        game, draft_v1 = self.two_draft_versions(render)
        self.edit(game, "publish")
        self.s.run_batch(render)
        self.edit(game, "rollback", version_number="1")
        self.assertTrue(self.s.retry(self.f.game(game["id"])))
        for _ in range(3):
            self.s.run_batch(render)
        self.assert_v1_captured_online(game, jobs, draft_v1)

    def test_f01e_failed_online_refresh_after_a_rollback_is_retried_with_back_off(self):
        jobs, render = self.renderer()
        game, draft_v1 = self.two_draft_versions(render)
        self.edit(game, "publish")
        self.s.run_batch(render)
        self.edit(game, "rollback", version_number="1")
        self.assertEqual(self.s.run_batch(render).get("reused"), 1)
        failed = []

        def flaky(current, version):
            if not failed:
                failed.append(True)
                raise TimeoutError("the first online render timed out")
            return render(current, version)
        self.assertEqual(self.s.run_batch(flaky)["failed"], 1)
        state = self.state(game)
        self.assertEqual((state["state"], state["attempts"], state.get("offline")), ("failed", 1, True))
        self.assertGreater(state["next_at"], time.time())
        state["next_at"] = 0  # the back-off has passed
        self.s._write(self.s._state_path(self.f.game(game["id"])), state)
        self.s.run_batch(flaky)
        self.assert_v1_captured_online(game, jobs, draft_v1)

    def test_f01d_image_whose_origin_was_never_recorded_is_rendered_again(self):
        # For example an image the worker saved before this change, which
        # recorded nothing about whether it was rendered as a draft.
        game = self.f.create_game()
        self.s.run_batch(lambda *_: capture())
        first = self.f.game(game["id"])["thumbnail_path"]
        self.s._write(self.s._state_path(self.f.game(game["id"])), {"state": "ready", "attempts": 0})
        self.replace_code(game)
        self.s.run_batch(lambda *_: capture("#e63946"))
        self.edit(game, "rollback", version_number="1")
        render = mock.Mock(return_value=capture("#ffd23f"))
        self.assertEqual(self.s.run_batch(render)["saved"], 1)
        render.assert_called_once()
        current = self.f.game(game["id"])
        self.assertEqual(self.s.auto_version(current["thumbnail_path"]), 1)
        self.assertNotEqual(current["thumbnail_path"], first)


def tic_tac_toe(page, line, title, *, size=450, top=140, title_y=60, title_size=44):
    """An empty board drawn with 2 px grid lines under a bright title."""
    image = Image.new("RGB", FRAME, page)
    draw = ImageDraw.Draw(image)
    draw.text((FRAME[0] // 2, title_y), "Tic Tac Toe", fill=title, font=font(title_size), anchor="mm")
    left = (FRAME[0] - size) // 2
    for step in (1, 2):
        x, y = left + step * size // 3, top + step * size // 3
        draw.line((x, top, x, top + size), fill=line, width=2)
        draw.line((left, y, left + size, y), fill=line, width=2)
    return image


def dim_canvas(page=(11, 18, 32)):
    """A dim game canvas with dim walls and one bright score line."""
    image = Image.new("RGB", FRAME, page)
    draw = ImageDraw.Draw(image)
    left, top, right, bottom = 240, 90, 1040, 630
    draw.rectangle((left, top, right - 1, bottom - 1), fill=(20, 28, 42))
    draw.text((left + 20, top + 16), "Score: 0", fill=(250, 204, 21), font=font(26))
    for row in range(6):
        y = top + 90 + row * 75
        draw.line((left + 60, y, right - 60, y), fill=(51, 65, 85), width=2)
    return image


class F02FramingKeepsThinStrokesTests(Fixture):
    """f02: framing must never cut thin or dim parts of the game."""
    heartbeat = False

    def edge_distance(self, image, page):
        """Largest per-channel distance from the page colour on the outer 3 px ring."""
        red, green, blue = ImageChops.difference(image, Image.new("RGB", image.size, page)).split()
        distance = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        ring = Image.new("L", image.size, 255)
        ring.paste(0, (3, 3, image.size[0] - 3, image.size[1] - 3))
        return ImageStat.Stat(distance, ring).extrema[0][1]

    def assert_nothing_cut(self, image, page):
        framed = self.s.frame_game(image)
        self.assertEqual(framed.size, FRAME)
        if framed is not image:
            # A crop through the game leaves game pixels on the card's edge.
            self.assertLessEqual(self.edge_distance(framed, page), 4, "framing cut part of the game")
        return framed

    def test_f02a_reviewed_layouts_lose_no_game_pixels(self):
        cases = {
            "dark board, white title": (tic_tac_toe((15, 23, 42), (51, 65, 85), "white"), (15, 23, 42)),
            "light board on white": (tic_tac_toe("white", (203, 213, 225), (15, 23, 42)), (255, 255, 255)),
            "dim canvas": (dim_canvas(), (11, 18, 32)),
        }
        for name, (image, page) in cases.items():
            with self.subTest(name):
                self.s.check_usable(image)
                self.assert_nothing_cut(image, page)

    def test_f02b_a_compact_thin_line_board_is_still_framed_and_kept_whole(self):
        page = (15, 23, 42)
        image = tic_tac_toe(page, (51, 65, 85), "white", size=240, top=250, title_y=215, title_size=32)
        framed = self.assert_nothing_cut(image, page)
        self.assertIsNot(framed, image)


class F03F10F12LockStateTests(ScriptFixture):
    """f03, f12: report the real flock state; f10: the holder record is best effort."""

    def test_f03a_lock_held_by_a_worker_that_records_nothing_is_reported_as_held(self):
        descriptor = os.open(self.lock_path(), os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, descriptor)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)  # what the older worker_lock() does
        self.assertEqual(self.lock_path().stat().st_size, 0)
        holder = self.s.lock_holder()
        self.assertIsNotNone(holder, "the lock is held, but --status would say there is no holder")
        self.assertIs(holder.get("held"), True)
        code, output = self.main()
        self.assertEqual((code, output["already_running"], output["lock"]["held"]), (0, True, True))

    def test_f03b_record_left_by_a_killed_holder_is_stale_not_a_holder(self):
        child = subprocess.Popen([sys.executable, "-c", HOLD_LOCK], cwd=PORTAL, env=dict(os.environ),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: (child.poll() is None and child.kill(), child.wait(),
                                 child.stdout.close(), child.stderr.close()))
        self.assertEqual(child.stdout.readline().strip(), b"locked")
        child.kill()
        child.wait(timeout=30)
        self.assertIn(str(child.pid), self.lock_path().read_text())  # the record was left behind
        holder = self.s.lock_holder() or {}
        self.assertNotEqual(holder.get("pid"), child.pid, "a dead process was reported as the holder")
        self.assertIs(holder.get("held"), False)
        self.assertIs(holder.get("stale_record"), True)
        with self.s.worker_lock():
            pass

    def test_f03c_record_naming_another_process_is_never_a_live_holder(self):
        self.lock_path().write_text(json.dumps({"pid": 1, "since": int(time.time()) - 4000}))
        holder = self.s.lock_holder() or {}
        self.assertNotEqual(holder.get("pid"), 1, "a free lock was reported as held by PID 1")
        self.assertIs(holder.get("held"), False)
        descriptor = os.open(self.lock_path(), os.O_RDWR)
        self.addCleanup(os.close, descriptor)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        holder = self.s.lock_holder()
        self.assertIs(holder["held"], True)
        self.assertIsNot(holder["pid_running"], True)  # another account's process is not proof

    def test_f03d_linux_start_time_tells_a_reused_pid_from_the_recorded_holder(self):
        # /proc/<pid>/stat as on the Linux host; field 22 is the start time.
        # The command name may itself contain spaces and parentheses.
        line = b"4242 (python3 (cbg) x) S 1 4242 4242 0 -1 4194560 120 0 0 0 7 3 0 0 20 0 1 0 987654 1 2\n"
        with mock.patch.object(self.s, "open", mock.mock_open(read_data=line), create=True):
            self.assertEqual(self.s._process_started(4242), 987654)
        record = {"pid": 4242, "since": int(time.time()), "started": 987654}
        with mock.patch.object(self.s.os.path, "exists", return_value=True):
            for started, running in ((987654, True), (123, False), (None, False)):
                with self.subTest(started=started), \
                        mock.patch.object(self.s, "_process_started", return_value=started):
                    self.assertIs(self.s._pid_running(record), running)

    def test_f12_hard_exit_inside_the_lock_leaves_no_reported_holder(self):
        child = subprocess.run([sys.executable, "-c", HARD_EXIT_TICK], cwd=PORTAL, capture_output=True,
                               env=dict(os.environ, AUTO_SCREENSHOTS_ENABLED="1"), timeout=120)
        self.assertEqual(child.returncode, 124, child.stderr[-2000:])
        self.assertIn('"pid"', self.lock_path().read_text())
        code, summary = self.main("--status")
        self.assertIsNone(summary["lock"].get("pid"), "--status names a holder although the lock is free")
        self.assertIs(summary["lock"].get("held"), False)
        self.assertIs(summary["lock"].get("stale_record"), True)
        with self.s.worker_lock():
            pass

    def test_f10a_lock_is_taken_even_when_its_record_cannot_be_written(self):
        self.lock_path()
        limit = resource.getrlimit(resource.RLIMIT_FSIZE)
        previous = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        entered, failure = False, None
        try:
            # No file may grow: every write fails with EFBIG, as on a full quota.
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, limit[1]))
            try:
                with self.s.worker_lock():
                    entered = True
            except OSError as error:
                failure = error
            finally:
                resource.setrlimit(resource.RLIMIT_FSIZE, limit)
        finally:
            signal.signal(signal.SIGXFSZ, previous)
        self.assertTrue(entered, f"worker_lock() failed because its record could not be written: {failure!r}")

    def test_f10b_game_delete_succeeds_when_the_lock_record_cannot_be_written(self):
        game = self.f.create_game(title="Delete me when the quota is full")
        with self.s.worker_lock():
            pass
        lock = os.stat(self.lock_path())
        real_fdopen = os.fdopen

        class QuotaFull:
            """The lock file handle as seen on a full quota: nothing can be written."""
            def __init__(self, handle):
                self._handle = handle

            def __getattr__(self, name):
                return getattr(self._handle, name)

            def __enter__(self):
                self._handle.__enter__()
                return self

            def __exit__(self, *details):
                return self._handle.__exit__(*details)

            def write(self, _text):
                raise OSError(errno.EDQUOT, "Disk quota exceeded")

        def fdopen(descriptor, *args, **kwargs):
            handle = real_fdopen(descriptor, *args, **kwargs)
            return QuotaFull(handle) if os.path.samestat(os.fstat(descriptor), lock) else handle

        quota = OSError(errno.EDQUOT, "Disk quota exceeded")
        with mock.patch.object(os, "fdopen", side_effect=fdopen), \
                mock.patch.object(os, "pwrite", side_effect=quota):
            response = self.f.post(self.f.owner, f"/dashboard/games/{game['id']}/delete",
                                   {"confirm_title": game["title"]})
        self.assertEqual(response.status_code, 302)
        with self.f.db() as db:
            self.assertIsNone(self.f.fetchone(db, "SELECT id FROM games WHERE id=?", (game["id"],)))


class F04UnfinishedTickTests(ScriptFixture):
    """f04: a tick that times out (or crashes) must leave a trace and turn readiness off."""

    def hanging_tick(self):
        real_fetchall = self.s.fetchall

        def fetchall(db, sql, args=()):
            if sql == self.s.QUEUE_SQL:
                time.sleep(5)  # after the start-of-tick heartbeat, like a silent database
            return real_fetchall(db, sql, args)
        with self.one_second_deadline(), mock.patch.object(self.s, "fetchall", side_effect=fetchall):
            return self.main()

    def test_f04a_timed_out_ticks_leave_a_trace_and_the_worker_stops_claiming_ready(self):
        game = self.f.create_game()
        self.assertEqual(self.s.status(game)["state"], "queued")
        self.assertEqual(self.hanging_tick(), (1, {"timed_out": True}))
        self.assertFalse(self.s.worker_ready(), "a hung tick left the worker 'ready'")
        self.assertEqual(self.s.status(game)["state"], "unavailable")
        summary = self.s.worker_summary(database=False)
        self.assertEqual(summary["last_unfinished_tick"]["reason"], "timeout")
        self.assertEqual(summary["unfinished_ticks_since_last_finished"], 1)
        self.hanging_tick()
        self.assertEqual(self.s.worker_summary(database=False)["unfinished_ticks_since_last_finished"], 2)
        code, output = self.main()  # one tick that finishes clears it
        self.assertEqual((code, output["saved"]), (0, 1))
        self.assertTrue(self.s.worker_ready())
        summary = self.s.worker_summary(database=False)
        self.assertEqual(summary["unfinished_ticks_since_last_finished"], 0)
        self.assertEqual(summary["last_unfinished_tick"]["reason"], "timeout")
        self.assertLessEqual(summary["last_tick_age_seconds"], 5)
        self.assertIsNone(summary["oldest_unfinished_tick_age_seconds"])

    def test_f04b_ticks_that_start_but_never_finish_make_the_worker_unready(self):
        # A tick killed by a hosting limit writes no trace at all; the next
        # tick's start-of-tick heartbeat is fresh, but nothing has finished.
        now = time.time()
        with mock.patch.object(self.s.time, "time", return_value=now - 700):
            self.s.heartbeat(tick_started=True)
        self.s.heartbeat(tick_started=True)
        self.assertFalse(self.s.worker_ready())
        self.assertGreaterEqual(self.s.worker_summary(database=False)["oldest_unfinished_tick_age_seconds"], 699)

    def test_f04d_an_older_worker_after_a_partial_rollback_is_judged_by_its_heartbeat(self):
        # A revised tick never finished. Then the cron runs an older worker,
        # which refreshes worker.json in place and records no tick starts.
        now = time.time()
        with mock.patch.object(self.s.time, "time", return_value=now - 700):
            self.s.heartbeat(tick_started=True)
        with mock.patch.object(self.s.time, "time", return_value=now - 650):
            self.s.note_unfinished_tick("timeout")
        path = self.s._state_dir() / "worker.json"
        older = self.s._read(path)
        older.update(time=time.time(), scheduler_ready=True)  # what the older heartbeat() writes
        self.s._write(path, older)
        self.assertTrue(self.s.worker_ready(), "stale markers hid an older worker that is saving covers")
        self.assertEqual(self.s.worker_summary(database=False)["unfinished_ticks_since_last_finished"], 0)
        # Rolled forward again: the first new tick starts from fresh markers.
        self.s.heartbeat(tick_started=True)
        self.assertTrue(self.s.worker_ready())
        self.assertEqual(self.s.worker_summary(database=False)["unfinished_ticks_since_last_finished"], 0)

    def test_f04c_a_crashing_tick_is_traced_like_a_timeout(self):
        with mock.patch.object(self.s, "fetchall", side_effect=sqlite3.OperationalError("disk I/O error")):
            code, output = self.main()
        self.assertEqual((code, output), (1, {"failed": True, "error_type": "OperationalError"}))
        self.assertFalse(self.s.worker_ready())
        trace = self.s.worker_summary(database=False)["last_unfinished_tick"]
        self.assertEqual((trace["reason"], trace["error_type"]), ("error", "OperationalError"))


class F05F09StatusCommandTests(ScriptFixture):
    """f05: --status is time-limited and survives a database failure; f09: it creates nothing."""

    def test_f05a_status_reports_the_worker_files_when_the_database_refuses(self):
        private = "/home/account/storage/games/a1b2c3d4e5f60718/thumb-auto-v1-0123456789ab.webp"
        with mock.patch.object(self.s, "fetchall",
                               side_effect=sqlite3.OperationalError("unable to open " + private)):
            code, summary = self.main("--status")
        self.assertEqual((code, summary["database"]), (1, "unavailable"))
        self.assertIsInstance(summary["heartbeat_age_seconds"], int)
        self.assertIs(summary["lock"]["held"], False)
        self.assertNotIn("a1b2c3d4e5f60718", json.dumps(summary))

    def test_f05b_status_has_a_time_limit_when_the_database_stalls(self):
        real_fetchall = self.s.fetchall

        def stall(db, sql, args=()):
            if sql == self.s.QUEUE_SQL:
                time.sleep(4)
            return real_fetchall(db, sql, args)
        started = time.monotonic()
        with mock.patch.object(self.script, "STATUS_LIMIT_SECONDS", 1, create=True), \
                mock.patch.object(self.s, "fetchall", side_effect=stall):
            code, summary = self.main("--status")
        self.assertLess(time.monotonic() - started, 3, "--status waited for the stalled database")
        self.assertEqual((code, summary["database"], summary["status_timed_out"]), (1, "timeout", True))
        self.assertIsInstance(summary["heartbeat_age_seconds"], int)

    def test_f09a_status_does_not_create_the_state_folder(self):
        state_dir = self.f.config.STORAGE / "logs" / "automatic-screenshots"
        shutil.rmtree(state_dir)
        before = sorted(self.f.config.STORAGE.rglob("*"))
        code, summary = self.main("--status")
        self.assertFalse(state_dir.exists(), "--status created the worker's state folder")
        self.assertEqual(sorted(self.f.config.STORAGE.rglob("*")), before)
        self.assertEqual((summary["state_dir_exists"], summary["heartbeat_age_seconds"]), (False, None))
        self.assertNotEqual(code, 0)  # no worker files: not a ready worker

    def test_f09b_status_with_a_missing_storage_root_creates_nothing(self):
        missing = Path(self.f.tmp.name) / "old-release-storage"
        with mock.patch.object(self.f.config, "STORAGE", missing):
            code, summary = self.main("--status")
        self.assertFalse(missing.exists(), "--status created a missing STORAGE_ROOT")
        self.assertIs(summary["state_dir_exists"], False)

    def test_f09c_status_on_the_sqlite_fallback_never_creates_a_database(self):
        missing = Path(self.f.tmp.name) / "not-yet" / "portal.sqlite3"
        with mock.patch.object(self.f.config, "DB_PATH", missing):
            code, summary = self.main("--status")
        self.assertFalse(missing.parent.exists(), "--status created a new SQLite database")
        self.assertEqual((code, summary["database"]), (1, "unavailable"))


class F06ReuseCommitFailureTests(ScriptFixture):
    """f06: a database error in the reuse commit is recorded like a failed render."""

    def rolled_back(self, title="Rollback fixture"):
        game = self.f.create_game(title=title)
        self.s.run_batch(lambda *_: capture())
        self.replace_code(game)
        self.s.run_batch(lambda *_: capture("#e63946"))
        self.edit(game, "rollback", version_number="1")
        return self.f.game(game["id"])

    def test_f06a_database_error_in_the_reuse_commit_is_recorded_and_the_tick_continues(self):
        first = self.rolled_back()
        later = self.f.create_game(title="Later new upload")
        real_commit = self.s._commit
        statement = "UPDATE games SET thumbnail_path = 'games/x/thumb-auto-v1-0123456789ab.webp'"

        def commit(game, key, *, reused=False):
            if reused:
                raise sqlite3.OperationalError("database is locked [SQL: " + statement + "]")
            return real_commit(game, key, reused=reused)
        rendered = []

        def render(game, _version):
            rendered.append(game["id"])
            return capture("#ffd23f")
        with mock.patch.object(self.s, "_commit", side_effect=commit):
            result = self.s.run_batch(render)
        self.assertEqual((result["failed"], result["saved"]), (1, 1))
        self.assertEqual(rendered, [later["id"]])  # no render for the failed reuse; the tick went on
        state = self.state(first)
        self.assertEqual((state["state"], state["attempts"], state["error_type"]),
                         ("failed", 1, "OperationalError"))
        self.assertGreater(state["next_at"], time.time())
        self.assertNotIn("UPDATE games", json.dumps(state))
        self.assertIn("last_tick", self.s._read(self.s._state_dir() / "worker.json"))

    def test_f06b_failed_state_write_after_a_committed_reuse_never_buys_a_render(self):
        game = self.rolled_back()
        real_write = self.s._write

        def write(path, payload):
            history = payload.get("history") if isinstance(payload, dict) else None
            if isinstance(history, list) and history and history[-1].get("outcome") == "reused":
                raise OSError(errno.EDQUOT, "Disk quota exceeded")
            return real_write(path, payload)
        render = mock.Mock(return_value=capture("#ffd23f"))
        with mock.patch.object(self.s, "_write", side_effect=write):
            result = self.s.run_batch(render)
        render.assert_not_called()
        self.assertEqual(result.get("reused"), 1)
        self.assertEqual(self.s.auto_version(self.f.game(game["id"])["thumbnail_path"]), 1)

    def test_f06c_an_unexpected_tick_error_prints_only_its_class_name(self):
        leak = ("[SQL: UPDATE games SET thumbnail_path = ?] "
                "[parameters: ('games/a1b2c3d4e5f60718/thumb-auto-v1-0123456789ab.webp', 12)]")
        output = io.StringIO()
        with mock.patch.object(self.s, "run_batch", side_effect=sqlite3.OperationalError(leak)), \
                mock.patch.object(sys, "argv", ["run_screenshots.py"]), redirect_stdout(output):
            code = self.script.main()
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output.getvalue()), {"failed": True, "error_type": "OperationalError"})
        self.assertNotIn("a1b2c3d4e5f60718", output.getvalue())


class F07ColourBlankCheckTests(Fixture):
    """f07: screens whose shapes differ mainly in hue are not blank."""
    heartbeat = False

    def test_f07_colourful_screens_without_text_are_usable(self):
        tiles = Image.new("RGB", FRAME, "#6c757d")
        draw = ImageDraw.Draw(tiles)
        colours = ("#e63946", "#2a9d8f", "#457b9d", "#9b5de5")
        for row in range(3):
            for column in range(4):
                left, top = 210 + column * 220, 135 + row * 160
                draw.rounded_rectangle((left, top, left + 200, top + 140), 18, fill=colours[(row + column) % 4])
        cases = {"colour tiles": tiles}
        for grey in ("#444444", "#333333", "#222222"):
            panel = Image.new("RGB", FRAME, "#133c61")
            ImageDraw.Draw(panel).rectangle((190, 135, 1089, 584), fill=grey)
            cases[grey + " panel"] = panel
        for name, image in cases.items():
            with self.subTest(name):
                self.assertGreaterEqual(self.s.edge_fraction(image), self.s.MIN_EDGE_FRACTION)
                self.s.normalise_image(png(image))


class F08RefreshProbeScaleTests(Fixture):
    """f08: the per-tick refresh probe is cheap and never starves new uploads."""

    def published_with_covers(self, count):
        for number in range(count):
            self.f.create_game(title=f"Published cover {number}")
        self.assertEqual(self.s.run_batch(lambda *_: capture(), limit=count)["saved"], count)

    def test_f08a_idle_tick_does_not_list_the_games_folder_per_published_game(self):
        self.published_with_covers(4)
        games_folder = (self.f.config.STORAGE / "games").resolve()
        listings = []
        real_listdir = os.listdir

        def listdir(path="."):
            if Path(path).resolve() == games_folder:
                listings.append(path)
            return real_listdir(path)
        render = mock.Mock()
        with mock.patch.object(os, "listdir", side_effect=listdir):
            self.s.run_batch(render)
        render.assert_not_called()
        self.assertEqual(listings, [], "each published game's probe listed the whole games folder")

    def test_f08b_new_upload_is_not_starved_by_refresh_probes(self):
        self.published_with_covers(3)
        newest = self.f.create_game(title="Newest upload")
        real_read = self.s._read

        def slow_read(path):
            if "-v" in path.name:  # a per-version state file, as on a large, slow disk
                time.sleep(0.4)
            return real_read(path)
        render = mock.Mock(return_value=capture("#ffd23f"))
        with mock.patch.object(self.s, "_read", side_effect=slow_read):
            result = self.s.run_batch(render, max_seconds=0.6)
        render.assert_called_once()
        self.assertEqual(render.call_args.args[0]["id"], newest["id"])
        self.assertEqual(result["saved"], 1)


class Deadline(BaseException):
    """Stands in for the scheduler's TickDeadline."""


SESSION_ID = "12345678-1234-1234-1234-123456789abc"


class FakeConnection:
    def __init__(self, log, *, status=200, body=b'{"success": true, "result": {}}',
                 on_connect=None, on_response=None):
        self.log, self.status, self.body = log, status, body
        self.on_connect, self.on_response = on_connect, on_response

    def connect(self):
        if self.on_connect:
            self.on_connect()

    def request(self, method, path, body=None, headers=None):
        self.log.append(method)

    def getresponse(self):
        if self.on_response:
            self.on_response()
        reply = mock.Mock(status=self.status)
        reply.read.return_value = self.body
        reply.getheader.return_value = None
        return reply

    def close(self):
        pass


class F11SessionDeadlineTests(unittest.TestCase):
    """f11: a tick deadline must never strand a live Cloudflare session."""

    def setUp(self):
        self.f = fixtures.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        from app.services import cloudflare_screenshots
        self.cf = cloudflare_screenshots
        self.f.config.AUTO_SCREENSHOT_CF_ACCOUNT_ID = "a" * 32
        self.f.config.AUTO_SCREENSHOT_CF_API_TOKEN = "synthetic-test-token-not-a-real-key"
        self.addCleanup(signal.signal, signal.SIGALRM, signal.signal(signal.SIGALRM, self.expire))
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
        self.addCleanup(signal.pthread_sigmask, signal.SIG_UNBLOCK, {signal.SIGALRM})
        self.log = []

    def expire(self, *_):
        """What the scheduler's deadline handler does with an open session."""
        error = Deadline()
        hold = getattr(self.cf, "hold_deadline", None)
        if hold is not None and hold(error):
            return
        raise error

    @staticmethod
    def deadline_soon():
        signal.setitimer(signal.ITIMER_REAL, 0.05)

    def deadline_then_wait(self):
        self.deadline_soon()
        time.sleep(0.3)

    def created(self, **options):
        body = json.dumps({"success": True, "result": {"sessionId": SESSION_ID}}).encode()
        return FakeConnection(self.log, body=body, **options)

    def run_session(self, *connections):
        with mock.patch.object(self.cf.http.client, "HTTPSConnection", side_effect=list(connections)), \
                self.assertRaises(Deadline):
            with self.cf.session(deadline=time.monotonic() + 40):
                pass
        self.assertNotIn(signal.SIGALRM, signal.pthread_sigmask(signal.SIG_BLOCK, []))
        return self.log

    def test_f11a_deadline_after_the_create_request_was_sent_still_deletes_the_session(self):
        post = self.created(on_response=self.deadline_then_wait)
        self.assertEqual(self.run_session(post, FakeConnection(self.log)), ["POST", "DELETE"])

    def test_f11b_deadline_while_the_delete_is_connecting_still_sends_it(self):
        delete = FakeConnection(self.log, on_connect=self.deadline_then_wait)
        self.assertEqual(self.run_session(self.created(), delete), ["POST", "DELETE"])

    def test_f11c_deadline_in_the_pause_between_delete_attempts_still_sends_the_second(self):
        failing = FakeConnection(self.log, status=503, body=b"{}", on_response=self.deadline_soon)
        self.assertEqual(self.run_session(self.created(), failing, FakeConnection(self.log)),
                         ["POST", "DELETE", "DELETE"])

    def test_r3_deadline_as_cleanup_begins_still_deletes_the_session(self):
        # The instant between the end of the session's work and its DELETE.
        real_close = self.cf._close

        def close(*args):
            signal.raise_signal(signal.SIGALRM)
            return real_close(*args)
        with mock.patch.object(self.cf, "_close", side_effect=close):
            self.assertEqual(self.run_session(self.created(), FakeConnection(self.log)), ["POST", "DELETE"])

    def render_under_deadline(self, post):
        with mock.patch.object(self.cf.http.client, "HTTPSConnection",
                               side_effect=[post, FakeConnection(self.log)]), \
                self.assertRaises(Deadline):
            with self.cf.session(deadline=time.monotonic() + 40):
                signal.raise_signal(signal.SIGALRM)  # due while the render runs
                self.log.append("render finished")
        self.assertNotIn(signal.SIGALRM, signal.pthread_sigmask(signal.SIG_BLOCK, []))
        return self.log

    def test_r3_deadline_during_the_render_interrupts_it_and_deletes_the_session(self):
        self.assertEqual(self.render_under_deadline(self.created()), ["POST", "DELETE"])

    def test_r3_deadline_during_the_create_skips_the_render_and_deletes_the_session(self):
        post = self.created(on_response=self.deadline_then_wait)
        self.assertEqual(self.render_under_deadline(post), ["POST", "DELETE"])


DRIPPING_CREATE = """import importlib.util, sys, time
sys.argv = ["run_screenshots.py"]
spec = importlib.util.spec_from_file_location("tick", "scripts/run_screenshots.py")
tick = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tick)
from app import config
from app.services import cloudflare_screenshots as cf
config.AUTO_SCREENSHOT_CF_ACCOUNT_ID = "a" * 32
config.AUTO_SCREENSHOT_CF_API_TOKEN = "synthetic-test-token-not-a-real-key"


class Reply:
    status = 200

    def read(self, amount=None):
        return b'{"success": true, "result": {"sessionId": "12345678-1234-1234-1234-123456789abc"}}'

    def getheader(self, name, default=None):
        return default


class Dripping:
    \"\"\"A create reply that keeps arriving, a byte at a time, for 30 s.\"\"\"
    def __init__(self, *args, **kwargs):
        pass

    def connect(self):
        pass

    def request(self, *args, **kwargs):
        pass

    def getresponse(self):
        time.sleep(30)
        return Reply()

    def close(self):
        pass


cf.http.client.HTTPSConnection = Dripping
tick.CLEANUP_GRACE_SECONDS = 1
hold = getattr(cf, "hold_deadline", None)
tick._arm_deadline(1, **({"hold": hold} if hold else {}))
with cf.session(deadline=time.monotonic() + 40):
    pass
"""

C_LEVEL_STALL = """import importlib.util, signal, sys, time
spec = importlib.util.spec_from_file_location("tick", "scripts/run_screenshots.py")
tick = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tick)
tick.CLEANUP_GRACE_SECONDS = 1
tick.WATCHDOG_MARGIN_SECONDS = 1
tick._arm_deadline(1)
# Never back in Python for signals: like a stall inside C code.
signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
time.sleep(30)
"""


class R1HardExitNeverWaitsTests(Fixture):
    """Re-review 1: nothing may keep the worker (and its lock) past the hard exit."""
    heartbeat = False

    def run_child(self, code):
        started = time.monotonic()
        child = subprocess.run([sys.executable, "-c", code], cwd=PORTAL, capture_output=True,
                               env=dict(os.environ), timeout=120)
        return child.returncode, time.monotonic() - started

    def test_r1a_a_dripping_session_reply_cannot_hold_the_worker_past_the_hard_exit(self):
        code, elapsed = self.run_child(DRIPPING_CREATE)
        self.assertEqual(code, 124)
        self.assertLess(elapsed, 15, "the hard exit waited for a dripping Cloudflare reply")

    def test_r1b_a_watchdog_ends_a_process_that_never_returns_to_python(self):
        code, elapsed = self.run_child(C_LEVEL_STALL)
        self.assertNotEqual(code, 0)
        self.assertLess(elapsed, 15, "nothing ended a process stuck outside Python")


class R2R4R5R6SchedulerAndStatusTests(ScriptFixture):
    """Re-review 2 (crash family), 4 (--status report), 5 (trace freshness), 6 (SQLite files)."""

    def test_r1c_ticks_and_checks_let_an_open_session_finish_first(self):
        armed = []
        with mock.patch.object(self.script, "_arm_deadline", lambda seconds, **options: armed.append(options)), \
                mock.patch.object(self.s, "run_batch", return_value={"saved": 0}):
            self.main()
            self.main("--check")
        from app.services.cloudflare_screenshots import hold_deadline
        self.assertEqual([options.get("hold") for options in armed], [hold_deadline, hold_deadline])

    def test_r2_a_crash_in_the_runtimeerror_family_is_traced_not_blamed_on_the_browser(self):
        from app.db import DatabaseDependencyError
        self.f.create_game()
        with mock.patch.object(self.s, "fetchall", side_effect=DatabaseDependencyError("driver missing")):
            code, output = self.main()
        self.assertEqual((code, output), (1, {"failed": True, "error_type": "DatabaseDependencyError"}))
        self.assertFalse(self.s.worker_ready())
        trace = self.s.worker_summary(database=False)["last_unfinished_tick"]
        self.assertEqual((trace["reason"], trace["error_type"]), ("error", "DatabaseDependencyError"))
        # A real local preflight failure is still reported as one.
        self.s.heartbeat(ready=True)
        with mock.patch("app.services.screenshot_renderer.preflight", side_effect=RuntimeError("no browser")):
            code, output = self.main()
        self.assertEqual((code, output), (1, {"ready": False, "reason": "Screenshot browser preflight failed"}))

    def test_r4a_a_damaged_worker_file_is_not_reported_as_a_database_failure(self):
        (self.s._state_dir() / "worker.json").write_text('{"time": ')
        code, summary = self.main("--status")
        self.assertEqual(summary["database"], "ok")
        self.assertEqual(summary["unreadable"], ["worker.json"])
        self.assertIs(summary["lock"]["held"], False)
        self.assertIn("last_unfinished_tick", summary)
        self.assertEqual(code, 1)

    def test_r4b_status_exit_code_tells_a_ready_worker_from_a_dead_one(self):
        code, summary = self.main("--status")
        self.assertEqual((code, summary["worker_ready"]), (0, True))
        path = self.s._state_dir() / "worker.json"
        state = self.s._read(path)
        state["time"] = time.time() - 3600  # no tick for an hour
        self.s._write(path, state)
        code, summary = self.main("--status")
        self.assertEqual((summary["database"], summary["worker_ready"]), ("ok", False))
        self.assertEqual(code, 2, "--status exited 0 for a worker that is not running")

    def test_r5_a_clock_step_back_does_not_leave_the_worker_unavailable(self):
        # The clock was 10 minutes fast when a tick timed out; NTP then set it back.
        now = time.time()
        with mock.patch.object(self.s.time, "time", return_value=now + 600):
            self.s.heartbeat(tick_started=True)
            self.s.note_unfinished_tick("timeout")
        self.f.create_game()
        code, output = self.main()  # a healthy tick finishes
        self.assertEqual((code, output["saved"]), (0, 1))
        self.assertTrue(self.s.worker_ready(), "a finished tick did not clear a future-dated trace")
        self.assertEqual(self.s.worker_summary(database=False)["unfinished_ticks_since_last_finished"], 0)

    def test_r6_status_leaves_no_sqlite_side_files(self):
        database = Path(self.f.config.DB_PATH)
        self.f.create_game()
        before = sorted(path.name for path in database.parent.iterdir())
        self.assertFalse([name for name in before if name.endswith(("-wal", "-shm"))],
                         "precondition: no connection holds the database open")
        code, summary = self.main("--status")
        self.assertEqual((summary["database"], summary["queue"]["waiting"]), ("ok", 1))
        self.assertEqual(sorted(path.name for path in database.parent.iterdir()), before,
                         "--status created SQLite side files")


if __name__ == "__main__":
    unittest.main()
