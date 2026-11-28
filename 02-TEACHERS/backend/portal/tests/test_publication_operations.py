"""PB-13 and PB-14 exercise operator commands and independent local stand-ins."""
from datetime import timedelta
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from scripts import demo_publish_locally as demo
from tests import test_security_gauntlet_w2d_authz as authz


class PublicationOperationTests(authz._AuthzApp):
    def setUp(self):
        super().setUp()
        self.scratch = Path(self.enterContext(TemporaryDirectory()))
        self.public = self.scratch / "public"
        self.publisher, self.clock, self.game_id, self.release = demo.setup(self, self.public, self.scratch)
        self.paths = self.publisher.paths

    def shell(self, command, *args, status=0):
        command = Path(demo.__file__).with_name(command)
        roots = (self.paths.public, self.paths.private, self.paths.control)
        result = subprocess.run([command, *roots, *args], timeout=15, capture_output=True, text=True)
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_pb13_phone_code_removes_game_and_clear_needs_moderation(self):
        from unittest.mock import patch
        from app.services.game_activity import short_code
        from app.services.publication.control import kill_state
        from app.services.publication.producer import _current

        self.assertEqual(self.publisher.run(), "published")
        code = short_code(self.game_id).upper()
        path = self.paths.control / "kill-list.txt"
        path.write_bytes(f"\ufeff  Game\t {code}   # phone\r\n".encode())
        # The shell receives only paths. It can enforce while DB access fails.
        with patch("app.db.connect", side_effect=AssertionError("database stopped")):
            self.shell("cbg-kill-enforce")
            self.shell("cbg-kill-enforce")
        kill = kill_state(self.paths.control)
        self.assertFalse((self.public / "r" / self.release).exists())
        self.assertEqual(kill.events[0].line, "game " + code.lower())
        self.assertEqual(len(kill.events), 1)
        self.assertEqual(self.anon.get("/games/publisher-demo").status_code, 404)
        self.assertEqual(self.anon.get(f"/g/{code}").status_code, 404)
        self.assertEqual(self.anon.get("/play-frame/publisher-demo").status_code, 404)
        path.write_text("")
        self.shell("cbg-kill-enforce")
        self.assertEqual(self.anon.get("/games/publisher-demo").status_code, 404)
        self.shell("cbg-kill", "clear", "game", code, "Cleared by operator")
        self.assertEqual(self.anon.get("/games/publisher-demo").status_code, 200)
        self.clock[0] += timedelta(minutes=1)
        self.assertEqual(self.publisher.run(), "published")
        manifest, _ = _current(self.paths, self.publisher.signer)
        self.assertEqual(manifest["counts"]["listed"], 0)

    def test_s02_all_registered_game_selectors_and_json_loaders_refuse_a_kill(self):
        from app.services.game_activity import short_code

        self.assertEqual(self.publisher.run(), "published")
        slug = "publisher-demo"
        code = short_code(self.game_id)
        self.shell("cbg-kill", "game", str(self.game_id))
        values = {"slug": slug, "game_id": str(self.game_id), "code": code,
                  "asset_path": "index.html", "preview_token": "fixture", "preview_handle": "fixture",
                  "asset": "index.html", "capability": "fixture", "number": "1"}
        import re
        for rule in self.app.url_map.iter_rules():
            game_selector = rule.arguments & {"game_id", "slug"}
            if rule.endpoint == "public.category_page":
                continue
            if not game_selector and rule.endpoint != "public.short_game":
                continue
            url = re.sub(r"<(?:[^:<>]+:)?([^<>]+)>", lambda m: values[m[1]], rule.rule)
            for method in rule.methods & {"GET", "HEAD", "POST"}:
                with self.subTest(rule=rule.rule, method=method):
                    if method == "POST":
                        response = self._post(self.admin, url, {})
                    else:
                        response = self.admin.open(url, method=method)
                    self.assertEqual(response.status_code, 404)
        for prefix in ("/api/library", "/api/studio"):
            for suffix in ("", "/comments", "/ratings"):
                self.assertEqual(self.alice.get(f"{prefix}/game/{slug}{suffix}").status_code, 404)
        self.assertNotIn(b"Publisher demo", self.anon.get("/api/library/games").data)
        self.shell("cbg-kill", "clear", "game", code, "Fixture completed")
        self.assertEqual(self.alice.get(f"/api/studio/game/{slug}").status_code, 200)
        with self.alice.get(f"/download/{slug}.html") as response:
            self.assertEqual(response.status_code, 200)

    def test_s07_missing_publication_roots_reports_pending_withdrawal(self):
        self.assertEqual(self.publisher.run(), "published")
        self.app.extensions.pop("publication_paths")
        self.app.config["PUBLICATION_CONTROL_ROOT"] = str(self.paths.control)
        with self._post(self.admin, f"/admin/games/{self.game_id}/status", {"status": "unpublished"}) as response:
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.headers.get("X-CBG-Withdrawal"), "pending")
        self.assertTrue((self.paths.control / "inline-pending").is_file())

    def test_e13_checking_allows_only_the_password_sign_in(self):
        roots = self.paths.control
        roots.mkdir(exist_ok=True)
        closed, checking = (roots / name for name in ("writer-freeze", "writer-freeze-checking"))
        closed.touch()
        password = {"login": "alice", "password": "SecurePass!23"}
        client = self.app.test_client()
        self.assertEqual(self._post(client, "/login", password).status_code, 503)
        closed.rename(checking)
        self.assertEqual(self._post(self.admin, f"/admin/games/{self.game_id}/status",
                                   {"status": "unpublished"}).status_code, 503)
        with self._post(client, "/login", password) as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get("/dashboard").status_code, 200)
        closed.touch()
        self.assertEqual(self._post(self.app.test_client(), "/login", password).status_code, 503)

    def test_pb13_pause_retains_catalogue_resume_checks_sizes(self):
        from app.services.publication.producer import _current

        self.assertEqual(self.publisher.run(), "published")
        derivative = self.public / "c" / str(self.game_id) / ("a" * 64 + ".webp")
        derivative.parent.mkdir(parents=True)
        derivative.write_bytes(b"fixture-card-bytes")
        self.shell("cbg-kill", "pause", "drill")
        self.clock[0] += timedelta(minutes=16)
        self.assertEqual(self.publisher.run(), "published")
        manifest, _ = _current(self.paths, self.publisher.signer)
        self.assertEqual((manifest["kind"], manifest["counts"]["listed"]), ("heartbeat", 1))
        paused = self.paths.control / "killed/paused/r" / self.release / "index.html"
        original = paused.read_bytes()
        paused.write_bytes(original + b"x")
        self.shell("cbg-kill", "resume", "drill complete", status=2)
        self.assertTrue((self.paths.control / "pause").exists())
        paused.write_bytes(original)
        saved = self.paths.control / "killed/paused" / derivative.relative_to(self.public)
        saved.write_bytes(b"short")
        self.shell("cbg-kill-enforce", status=2)
        self.assertTrue((self.paths.control / "pause").exists())
        saved.write_bytes(b"fixture-card-bytes")
        self.shell("cbg-kill-enforce")
        self.assertFalse((self.paths.control / "pause").exists())
        self.assertEqual((self.public / "r" / self.release / "index.html").read_bytes(), original)

    def test_pb13_restore_and_missing_flags_are_scoped(self):
        self.assertEqual(self.publisher.run(), "published")
        self.shell("cbg-kill", "restore", "game", str(self.game_id))
        self.assertEqual(self.anon.get("/games/publisher-demo").status_code, 200)
        hold = self.paths.control / "hold"
        hold.touch()
        denied = self.anon.post("/register")
        self.assertEqual((denied.status_code, denied.headers["Retry-After"]), (503, "300"))
        self.assertEqual(self.anon.post("/login").status_code, 400)
        (self.paths.control / "writer-freeze").touch()
        self.assertEqual(self.anon.post("/login").status_code, 503)
        self.assertEqual(self.anon.get("/games/publisher-demo").status_code, 200)

    def test_pb13_kill_receipt_retries_at_one_minute_and_uses_same_id(self):
        from app.services.publication.operations import Alerts, LocalMonitor

        self.assertEqual(self.publisher.run(), "published")
        self.shell("cbg-kill", "game", str(self.game_id))
        now = self.clock
        calls = []

        class Monitor(LocalMonitor):
            def deliver(self, event_id, message, timestamp):
                if message.startswith("game "):
                    calls.append(event_id)
                    if len(calls) == 1:
                        return {}
                return super().deliver(event_id, message, timestamp)

        monitor = Monitor(self.scratch / "monitor")
        output = []
        alerts = Alerts(self.paths, monitor, clock=lambda: now[0], emit=output.append)
        self.assertIn("kill-unconfirmed", alerts.update(collect=False))
        now[0] += timedelta(seconds=59)
        alerts.update(collect=False)
        self.assertEqual(len(calls), 1)
        now[0] += timedelta(seconds=1)
        self.assertNotIn("kill-unconfirmed", alerts.update(collect=False))
        self.assertEqual(calls, [calls[0], calls[0]])
        state = json.loads((self.paths.control / "alerts.json").read_bytes())
        self.assertEqual(state["kills"][calls[0]]["status"], 202)
        self.assertIn("CBG alert ended kill-unconfirmed", output)

    def test_pb14_checkpoints_and_witness_use_two_signed_generations(self):
        from app.services.publication.operations import Checkpoints, LocalMonitor
        from app.services.publication.witness import authenticate, observe

        monitor = LocalMonitor(self.scratch / "monitor")
        self.publisher.checkpoint = Checkpoints(self.paths, self.publisher.signer, monitor,
                                                initialize=True, clock=lambda: self.clock[0])
        self.assertEqual(self.publisher.run(), "published")
        first = monitor.read(timeout=5)
        destination = self.scratch / "witness"
        self.assertEqual(observe(self.paths, destination, self.clock[0]), (set(), []))
        self.clock[0] += timedelta(minutes=16)
        self.assertEqual(self.publisher.run(), "published")
        second = monitor.read(timeout=5)
        self.assertNotEqual(first, second)
        self.assertEqual(second, (self.paths.private / "state/acknowledged.json").read_bytes())
        self.assertEqual(self.publisher.checkpoint.read()["generation"], 2)
        self.assertEqual(observe(self.paths, destination, self.clock[0]), (set(), []))
        self.assertFalse((destination / "bundle.sig").exists())
        self.assertEqual(authenticate(self.publisher.signer, json.loads((destination / "bundle.json").read_bytes()))
                         ["generation"], 2)
        monitor.write(first, timeout=5)
        self.assertEqual(self.publisher.run(), "heartbeat-invalid")
        self.assertFalse((self.paths.control / "hold").exists())

    def test_pb14_verify_defers_then_withdraws_tampered_bytes(self):
        from app.services.publication.verification import run
        from app.services.publication.producer import _current

        self.assertEqual(self.publisher.run(), "published")
        self.assertIsNone(run(self.paths, seconds=0)["last_full_pass"])
        name = self.public / "r" / self.release / "index.html"
        before = name.read_bytes()
        name.write_bytes(before.replace(b"Numerator", b"numerator"))
        self.assertEqual(name.stat().st_size, len(before))
        result = run(self.paths)
        self.assertIsNotNone(result["last_full_pass"])
        self.assertEqual(result["mismatch"]["path"], f"r/{self.release}/index.html")
        self.assertFalse(name.exists())
        self.clock[0] += timedelta(minutes=1)
        self.assertEqual(self.publisher.run(), "published")
        self.assertEqual(_current(self.paths, self.publisher.signer)[0]["counts"]["listed"], 0)

    def test_pb14_signed_off_account_high_water_blocks_rewound_host(self):
        from app.services.publication.operations import Checkpoints, LocalMonitor

        monitor = LocalMonitor(self.scratch / "monitor")
        self.publisher.checkpoint = Checkpoints(self.paths, self.publisher.signer, monitor,
                                                initialize=True, clock=lambda: self.clock[0])
        self.assertEqual(self.publisher.run(), "published")
        existing = self.publisher.checkpoint.read()
        monitor.write(self.publisher.signer.checkpoint(dict(existing, generation=2), existing["max_game_id"]), timeout=5)
        self.assertEqual(self.publisher.run(), "R3")
        self.assertEqual((self.paths.control / "hold").read_text(), "R3")
        self.assertEqual((self.paths.control / "restore-pause").read_text(), "R3")
        self.assertEqual(self.anon.post("/register").status_code, 503)

    def test_pb13_malformed_board_code_pauses_without_game_block(self):
        from app.services.game_activity import short_code
        from app.services.publication.control import kill_state

        self.assertEqual(self.publisher.run(), "published")
        good = short_code(self.game_id)
        wrong = good[:-1] + ("a" if good[-1] != "a" else "b")
        self.shell("cbg-kill", "Game", wrong)
        state = kill_state(self.paths.control)
        self.assertTrue(state.pause)
        self.assertEqual(state.events[-1].line, "Game " + wrong)
        self.assertEqual(state.targets, frozenset())
        self.assertEqual(self.anon.get("/games/publisher-demo").status_code, 200)
        self.assertTrue((self.paths.control / "killed/paused/r" / self.release).is_dir())
