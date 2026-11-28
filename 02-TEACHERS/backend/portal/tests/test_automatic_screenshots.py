"""Automatic thumbnail state, ownership, concurrency and public-network bounds."""
from contextlib import nullcontext
import importlib.util
import io
import json
from pathlib import Path
import socket
import unittest
from unittest import mock

from PIL import Image, ImageDraw
from tests import test_security_remediation as fixtures


def image_bytes():
    image = Image.new("RGB", (1280, 720), "#133c61")
    ImageDraw.Draw(image).rectangle((200, 150, 800, 500), fill="#37bb9a")
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


class AutomaticScreenshotTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        from app.services import automatic_screenshots as screenshots
        self.s = screenshots
        self.f.config.AUTO_SCREENSHOTS_ENABLED = True
        self.s.heartbeat(ready=True)

    def test_idle_queue_uses_real_mysql_driver_formatting_without_a_browser(self):
        import pymysql
        from sqlalchemy import create_engine
        from app.db import SQLAlchemyConnection

        queries = []

        class OfflineCursor(pymysql.cursors.Cursor):
            def _query(self, query):
                # Keep the real PyMySQL execute/mogrify path, replacing only
                # socket I/O. A literal % in this query fails before this point.
                queries.append(query)
                self.rowcount = 0
                self.description = ()
                self.lastrowid = 0
                self._rows = ()

        driver = pymysql.Connection(defer_connect=True, cursorclass=OfflineCursor)
        driver.server_status = 0
        driver.rollback = lambda: None
        driver.close = lambda: None
        driver.set_character_set = lambda *_: None
        engine = create_engine("mysql+pymysql://", creator=lambda: driver)
        engine.dialect.initialize = lambda *_: None
        self.addCleanup(engine.dispose)
        render, preflight = mock.Mock(), mock.Mock()
        with engine.connect() as connection:
            queries.clear()
            with mock.patch.object(self.s, "get_db", return_value=nullcontext(SQLAlchemyConnection(connection))):
                result = self.s.run_batch(render, check=preflight)
        self.assertEqual(result, {"saved": 0, "failed": 0, "superseded": 0})
        self.assertEqual(len(queries), 1)
        self.assertTrue(queries[0].startswith("SELECT g.*"))
        self.assertIn("g.thumbnail_path LIKE '%/thumb-auto-v%'", queries[0])
        render.assert_not_called()
        preflight.assert_not_called()

    def test_no_browser_needed_after_save_and_source_account_fields_survive(self):
        game = self.f.create_game()
        with self.f.db() as db:
            users = [dict(x) for x in db.execute("SELECT * FROM users").fetchall()]
            versions = [dict(x) for x in db.execute("SELECT * FROM game_versions").fetchall()]
        files = {p: p.read_bytes() for p in self.f.config.STORAGE.rglob("*") if p.is_file()}
        result = self.s.run_batch(lambda *_: image_bytes())
        self.assertEqual(result["saved"], 1)
        current = self.f.game(game["id"])
        self.assertEqual(self.s.auto_version(current["thumbnail_path"]), 1)
        self.assertEqual(self.s.status(current), {"state": "ready", "automatic": True})
        for key in game:
            if key != "thumbnail_path":
                self.assertEqual(current[key], game[key], key)
        with self.f.db() as db:
            self.assertEqual(users, [dict(x) for x in db.execute("SELECT * FROM users").fetchall()])
            self.assertEqual(versions, [dict(x) for x in db.execute("SELECT * FROM game_versions").fetchall()])
        for path, value in files.items():
            if path.name != "worker.json":
                self.assertEqual(path.read_bytes(), value)
        image = self.f.anon.get("/game-thumb/" + game["slug"])
        self.assertEqual(image.status_code, 200)
        self.assertEqual(Image.open(io.BytesIO(image.data)).size, (1280, 720))
        image.close()
        renderer = mock.Mock()
        self.s.run_batch(renderer)
        renderer.assert_not_called()

    def test_manual_image_wins_before_and_during_render(self):
        game = self.f.create_game()
        def manual_upload(*_):
            response = self.f.edit(game, "save", thumbnail=(io.BytesIO(image_bytes()), "chosen.png"))
            self.assertEqual(response.status_code, 302)
            return image_bytes()
        result = self.s.run_batch(manual_upload)
        self.assertEqual(result["superseded"], 1)
        chosen = self.f.game(game["id"])["thumbnail_path"]
        self.assertIsNone(self.s.auto_version(chosen))
        renderer = mock.Mock()
        self.s.run_batch(renderer)
        renderer.assert_not_called()
        self.assertEqual(self.f.game(game["id"])["thumbnail_path"], chosen)

    def test_stale_version_and_quarantined_game_cannot_receive_image(self):
        game = self.f.create_game()
        response = self.f.edit(game, "replace_code", ingest_path="paste", html=fixtures.HTML + "<!-- v2 -->")
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.s.save_result(game, image_bytes()))
        game = self.f.game(game["id"])
        self.f.moderate(game, "quarantined")
        self.assertFalse(self.s.save_result(game, image_bytes()))
        self.assertIsNone(self.f.game(game["id"])["thumbnail_path"])

    def test_new_version_refreshes_only_automatic_image_and_retains_old_bytes(self):
        game = self.f.create_game()
        self.s.run_batch(lambda *_: image_bytes())
        first = self.f.game(game["id"])
        old = self.f.config.STORAGE / first["thumbnail_path"]
        before = old.read_bytes()
        self.f.edit(first, "replace_code", ingest_path="paste", html=fixtures.HTML + "<!-- v2 -->")
        self.s.run_batch(lambda *_: image_bytes())
        second = self.f.game(game["id"])
        self.assertEqual(self.s.auto_version(second["thumbnail_path"]), 2)
        self.assertEqual(old.read_bytes(), before)
        self.assertNotEqual(first["thumbnail_path"], second["thumbnail_path"])

    def test_failure_retries_are_bounded_and_owner_can_retry(self):
        game = self.f.create_game()
        render = mock.Mock(side_effect=RuntimeError("private URL must not be logged"))
        for attempt in range(3):
            self.s.run_batch(render)
            state = self.s._read(self.s._state_path(game))
            self.assertEqual(state["attempts"], attempt + 1)
            self.assertNotIn("private URL", json.dumps(state))
            state["next_at"] = 0
            self.s._write(self.s._state_path(game), state)
        self.s.run_batch(render)
        self.assertEqual(render.call_count, 3)
        self.assertEqual(self.s.status(game)["state"], "failed")
        response = self.f.post(self.f.owner, f"/dashboard/games/{game['id']}/screenshot")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["state"], "queued")
        self.assertIsNone(self.f.game(game["id"])["thumbnail_path"])

    def test_provider_backoff_preserves_attempts_blocks_all_dispatch_and_resumes(self):
        from app.services.cloudflare_screenshots import ScreenshotServiceUnavailable
        first = self.f.create_game(title='First queued game')
        second = self.f.create_game(title='Second queued game')
        self.s._write(self.s._state_path(first), {'state': 'failed', 'attempts': 1, 'next_at': 0})
        renderer = mock.Mock(side_effect=ScreenshotServiceUnavailable('capacity', 900))
        result = self.s.run_batch(renderer)
        self.assertTrue(result['paused'])
        self.assertEqual(result['failed'], 0)
        self.assertEqual(renderer.call_count, 1)
        state = self.s._read(self.s._state_path(first))
        self.assertEqual((state['state'], state['attempts']), ('queued', 1))
        self.assertFalse(self.s._state_path(second).exists())
        self.assertEqual(self.s.status(first)['state'], 'unavailable')
        self.assertEqual(self.s.status(second)['state'], 'unavailable')
        self.assertTrue(self.s.run_batch(renderer)['paused'])
        self.assertEqual(renderer.call_count, 1)
        # Even manual retry cannot bypass an account-wide provider cooldown.
        self.assertTrue(self.s.retry(first))
        self.assertTrue(self.s.run_batch(renderer)['paused'])
        self.assertEqual(renderer.call_count, 1)
        worker = self.s._read(self.s._state_dir() / 'worker.json')
        resume_at = worker['provider_backoff_until'] + 1
        with mock.patch.object(self.s.time, 'time', return_value=resume_at):
            result = self.s.run_batch(lambda *_: image_bytes())
            self.assertEqual(result['saved'], 2)
        self.assertNotIn('provider_backoff_until', self.s._read(self.s._state_dir() / 'worker.json'))
        self.assertEqual(self.s.status(self.f.game(first['id']))['state'], 'ready')

    def test_provider_pause_does_not_replace_a_custom_image_uploaded_during_capture(self):
        from app.services.cloudflare_screenshots import ScreenshotServiceUnavailable
        game = self.f.create_game()
        def paused_capture(*_):
            self.assertEqual(self.f.edit(game, 'save', thumbnail=(io.BytesIO(image_bytes()), 'chosen.png')).status_code, 302)
            raise ScreenshotServiceUnavailable('network', 120)
        result = self.s.run_batch(paused_capture)
        self.assertTrue(result['paused'])
        current = self.f.game(game['id'])
        self.assertEqual(self.s.status(current), {'state': 'ready', 'automatic': False})
        self.assertEqual(self.s._read(self.s._state_path(game))['attempts'], 0)

    def test_status_is_owner_only_and_retry_requires_csrf(self):
        game = self.f.create_game(action="draft")
        url = f"/dashboard/games/{game['id']}/screenshot"
        self.assertEqual(self.f.anon.get(url).status_code, 302)
        other = self.f.login("moderator")
        self.assertEqual(other.get(url).status_code, 404)
        self.assertEqual(self.f.post(other, url).status_code, 404)
        self.assertEqual(self.f.owner.post(url).status_code, 400)
        response = self.f.owner.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(response.json, {"state": "queued"})
        self.s.heartbeat(ready=False)
        self.assertEqual(self.f.owner.get(url).json["state"], "unavailable")

    def test_private_screenshots_remain_private_and_blank_images_are_rejected(self):
        game = self.f.create_game(action="draft")
        empty = io.BytesIO()
        Image.new("RGB", (1280, 720), "white").save(empty, "PNG")
        with self.assertRaises(ValueError):
            self.s.save_result(game, empty.getvalue())
        self.s.run_batch(lambda *_: image_bytes())
        url = "/game-thumb/" + game["slug"]
        self.assertEqual(self.f.anon.get(url).status_code, 404)
        with self.f.owner.get(url) as response:
            self.assertEqual(response.status_code, 200)

    def test_process_death_lease_and_disabled_worker(self):
        game = self.f.create_game()
        path = self.s._state_path(game)
        self.s._write(path, {"state": "processing", "attempts": 0, "next_at": 0})
        self.s.run_batch(lambda *_: image_bytes())
        self.assertEqual(self.s.status(self.f.game(game["id"]))["state"], "ready")
        self.f.config.AUTO_SCREENSHOTS_ENABLED = False
        renderer = mock.Mock()
        self.assertEqual(self.s.run_batch(renderer), {"disabled": True})
        renderer.assert_not_called()

    def test_missing_renderer_does_not_claim_work_or_mutate_game(self):
        game = self.f.create_game()
        renderer = mock.Mock()
        with self.assertRaises(RuntimeError):
            self.s.run_batch(renderer, check=mock.Mock(side_effect=RuntimeError("missing browser")))
        renderer.assert_not_called()
        self.assertEqual(self.f.game(game["id"]), game)
        self.assertEqual(self.s.status(game)["state"], "unavailable")

    def test_overlapping_scheduler_ticks_cannot_launch_another_browser(self):
        self.f.create_game()
        preflight = mock.Mock()
        with self.s.worker_lock(), self.assertRaises(BlockingIOError):
            self.s.run_batch(mock.Mock(), check=preflight)
        preflight.assert_not_called()

    def test_empty_queue_never_preflights_and_preserves_last_browser_health(self):
        check, render = mock.Mock(), mock.Mock()
        previous = self.s._read(self.s._state_dir() / "worker.json")
        self.assertEqual(self.s.run_batch(render, check=check), {"saved": 0, "failed": 0, "superseded": 0})
        check.assert_not_called()
        render.assert_not_called()
        current = self.s._read(self.s._state_dir() / "worker.json")
        self.assertEqual(current["browser_checked_at"], previous["browser_checked_at"])
        self.assertTrue(self.s.worker_ready())
        self.s.heartbeat(ready=False)
        self.s.run_batch(render, check=check)
        self.assertFalse(self.s.worker_ready())

    def test_not_due_and_exhausted_jobs_do_not_acquire_idle_browser(self):
        game = self.f.create_game()
        check, render = mock.Mock(), mock.Mock()
        for state in ({"attempts": 1, "state": "failed", "next_at": self.s.time.time() + 600},
                      {"attempts": 3, "state": "failed", "next_at": 0}):
            self.s._write(self.s._state_path(game), state)
            self.s.run_batch(render, check=check)
        check.assert_not_called()
        render.assert_not_called()

    def test_fresh_remote_scheduler_does_not_need_idle_paid_browser_check(self):
        self.s._write(self.s._state_dir() / "worker.json", {})
        check = mock.Mock()
        self.s.run_batch(mock.Mock(), check=check)
        self.assertTrue(self.s.worker_ready())
        self.assertNotIn("browser_checked_at", self.s._read(self.s._state_dir() / "worker.json"))
        check.assert_not_called()
        game = self.f.create_game()
        self.s.run_batch(mock.Mock(side_effect=RuntimeError("game cannot load")))
        self.assertEqual(self.s.status(game)["state"], "queued")


class ScreenshotNetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        filename = Path(__file__).resolve().parents[1] / "scripts/screenshot_network.py"
        spec = importlib.util.spec_from_file_location("cbg_screenshot_network_test", filename)
        cls.net = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.net)

    def addresses(self, *ips):
        return lambda *a, **kw: [(socket.AF_INET6 if ":" in ip else socket.AF_INET,
                                  socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips]

    def test_local_private_mixed_and_transition_addresses_are_denied(self):
        for ip in ["127.0.0.1", "10.0.0.4", "192.168.1.1", "169.254.169.254", "100.64.0.1",
                   "0.0.0.0", "::1", "fc00::1", "fe80::1", "::ffff:127.0.0.1", "2002:7f00:1::",
                   "64:ff9b::7f00:1"]:
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                self.net.public_target("https://example.com/", resolver=self.addresses(ip))
        with self.assertRaises(ValueError):
            self.net.public_target("https://example.com/", resolver=self.addresses("93.184.216.34", "127.0.0.1"))

    def test_schemes_credentials_ports_and_local_names_are_denied(self):
        for url in ["http://example.com", "file:///etc/passwd", "https://user:secret@example.com",
                    "https://example.com:444/", "https://localhost", "https://x.internal",
                    "https://example.com/\nsecret", "https://example.com\\@localhost", "https://example.com./"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.net.public_target(url, resolver=self.addresses("93.184.216.34"))

    def test_tls_connect_uses_validated_address_with_hostname_verification(self):
        host, address, path = self.net.public_target("https://example.com/game?q=1", resolver=self.addresses("93.184.216.34"))
        self.assertEqual((host, address, path), ("example.com", "93.184.216.34", "/game?q=1"))
        with mock.patch.object(self.net.socket, "create_connection") as connect:
            connection = self.net.PinnedHTTPS(host, address, 4)
            with mock.patch.object(connection._context, "wrap_socket") as tls:
                connection.connect()
                connect.assert_called_once_with((address, 443), 4)
                tls.assert_called_once_with(connect.return_value, server_hostname=host)

    def test_relative_and_cross_host_redirects_are_resolved_inside_broker(self):
        replies = [(302, {"location": "/lib-v1.js"}, b"redirect"),
                   (307, {"location": "https://cdn.example.org/lib.js"}, b""),
                   (200, {"content-type": "application/javascript"}, b"game()")]
        with mock.patch.object(self.net, "_fetch_once", side_effect=replies) as fetch:
            self.assertEqual(self.net.fetch("https://example.com/lib.js"), replies[-1])
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [
            "https://example.com/lib.js", "https://example.com/lib-v1.js", "https://cdn.example.org/lib.js"])
        budgets = [call.kwargs for call in fetch.call_args_list]
        self.assertEqual([item["max_bytes"] for item in budgets], [self.net.MAX_RESOURCE,
                         self.net.MAX_RESOURCE - 8, self.net.MAX_RESOURCE - 8])
        self.assertGreaterEqual(budgets[0]["timeout"], budgets[-1]["timeout"])

    def test_redirects_to_private_hosts_and_unsafe_schemes_never_connect(self):
        for location in ("https://private.example/", "http://example.com/", "file:///etc/passwd",
                         "https://user:password@example.com/", "https://example.com:444/"):
            response = mock.Mock(status=302)
            response.getheader.side_effect = lambda name, default=None: {
                "Location": location, "location": location}.get(name, default)
            response.read.return_value = b""
            def resolve(url):
                return original(url, resolver=self.addresses("127.0.0.1" if "private.example" in url else "93.184.216.34"))
            original = self.net.public_target
            with self.subTest(location=location), mock.patch.object(self.net, "public_target", side_effect=resolve), \
                    mock.patch.object(self.net, "PinnedHTTPS") as connection:
                connection.return_value.getresponse.return_value = response
                with self.assertRaises(ValueError):
                    self.net.fetch("https://example.com/lib.js")
                self.assertEqual(connection.call_count, 1)
                connection.return_value.close.assert_called_once()

    def test_redirect_loops_missing_locations_limits_and_deadlines_are_bounded(self):
        for replies in ([(302, {"location": "/lib.js"}, b"")], [(302, {}, b"")],
                       [(302, {"location": "/a" + str(i)}, b"") for i in range(self.net.MAX_REDIRECTS + 1)]):
            with self.subTest(replies=replies), mock.patch.object(self.net, "_fetch_once", side_effect=replies):
                with self.assertRaises(ValueError):
                    self.net.fetch("https://example.com/lib.js")
        with mock.patch.object(self.net.time, "monotonic", side_effect=[0, 1, 9]), \
                mock.patch.object(self.net, "_fetch_once", return_value=(302, {"location": "/next"}, b"")) as fetch:
            with self.assertRaises(TimeoutError):
                self.net.fetch("https://example.com/lib.js", timeout=8)
            self.assertEqual(fetch.call_count, 1)

    def test_resource_size_budget_is_enforced_at_response_read(self):
        response = mock.Mock(status=200)
        response.getheader.side_effect = lambda name, default=None: default
        response.read.return_value = b"12345"
        with mock.patch.object(self.net, "public_target", return_value=("example.com", "93.184.216.34", "/lib.js")), \
                mock.patch.object(self.net, "PinnedHTTPS") as connection:
            connection.return_value.getresponse.return_value = response
            with self.assertRaises(ValueError):
                self.net._fetch_once("https://example.com/lib.js", timeout=5, max_bytes=4)
            response.read.assert_called_once_with(5)
            connection.return_value.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
