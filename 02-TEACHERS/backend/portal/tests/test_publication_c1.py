"""Local first-release checks for C1's dormant read and B5 operations."""
from datetime import timedelta
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from scripts import demo_publish_locally as demo
from tests.test_security_gauntlet_w2d_authz import _AuthzApp


class PublicationC1Tests(_AuthzApp):
    def setUp(self):
        super().setUp()
        self.scratch = Path(self.enterContext(TemporaryDirectory()))
        self.public = self.scratch / "public"
        self.publisher, self.clock, self.game, self.release = demo.setup(self, self.public, self.scratch)
        self.paths = self.publisher.paths

    def test_s17_stateless_public_reads_ignore_cookie_and_query_language(self):
        from app.i18n import COOKIE

        for path in ("/api/profile/alice", "/api/teacher-shares/collections"):
            self.anon.set_cookie(COOKIE, "ja")
            response = self.anon.get(path + "?lang=zh-TW")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertNotIn("Content-Language", response.headers)
            self.assertNotIn("Cookie", response.vary)
            self.assertEqual(response.json, self.anon.get(path + "?lang=en").json)

    def test_c1_approved_library_changes_neither_profile_data_nor_studio(self):
        from app.db import get_db

        self.assertEqual(self.publisher.run(), "published")
        self.app.extensions["publication_keyring"] = self.publisher.signer
        control = self.paths.control
        (control / "kill-log").touch()
        title = "Edited title from a live row"
        with get_db() as db:
            db.execute("UPDATE games SET title=? WHERE id=?", (title, self.game))
        self.assertEqual(self.anon.get("/api/library/game/publisher-demo").json["title"], title)
        profile = self.anon.get("/api/profile/alice", headers={"Origin": "https://classboardgames.com"})
        self.assertEqual(profile.status_code, 200)
        self.assertNotIn("Set-Cookie", profile.headers)
        self.assertEqual(profile.headers["Access-Control-Allow-Origin"], "https://classboardgames.com")
        folders = self.anon.get("/api/teacher-shares/collections")
        self.assertEqual(folders.status_code, 200)
        (control / "api-library-approved-only").touch()
        self.assertEqual(self.anon.get("/api/library/collections").status_code, 404)
        self.assertEqual(self.anon.get("/api/teacher-shares/collections").json, folders.json)
        board = self.anon.get("/api/library/game/publisher-demo", headers={"Origin": "https://classboardgames.com"})
        self.assertEqual(board.json["title"], "Publisher demo")
        self.assertEqual(board.headers["Access-Control-Allow-Origin"], profile.headers["Access-Control-Allow-Origin"])
        self.assertEqual(self.anon.get("/api/profile/alice").json, profile.json)
        self.assertEqual(self.anon.get("/api/studio/game/publisher-demo").json["title"], title)
        self.assertEqual(self.anon.get("/api/library/game/members-fixture").status_code, 404)
        self.assertEqual(self.anon.get("/api/library/profile-page/alice").status_code, 404)
        self.assertEqual(self.anon.get("/api/profile/page/alice").status_code, 200)
        with get_db() as db:
            db.execute("UPDATE games SET status='quarantined' WHERE id=?", (self.game,))
        self.assertEqual(self.anon.get("/api/library/game/publisher-demo").status_code, 404)

    def test_s21_board_profiles_and_collections_project_only_signed_games(self):
        from app.db import get_db
        from app.storage_paths import resolve_under_game_version

        self.assertEqual(self.publisher.run(), "published")
        self.app.extensions["publication_keyring"] = self.publisher.signer
        (self.paths.control / "kill-log").touch()
        self.assertEqual(self._create_game(self.alice, "Unlisted on board", action="publish", attested=True).status_code, 302)
        unlisted = self._game("unlisted-on-board")["id"]
        with get_db() as db:
            db.execute("UPDATE games SET title=? WHERE id=?", ("Live edit only", self.game))
            version = db.execute("SELECT v.html_path,g.public_id FROM game_versions v JOIN games g ON v.game_id=g.id"
                                 " WHERE g.id=?", (unlisted,)).fetchone()
        upload = resolve_under_game_version(version["html_path"], version["public_id"], 1)
        (upload.parent / "content.json").write_text('{"label":"Unlisted fixture asset"}')
        legacy_asset = "/game-asset/unlisted-on-board/content.json"
        with self.anon.get(legacy_asset, headers={"Origin": "https://classboardgames.com"}) as before:
            self.assertEqual(before.headers.get("Access-Control-Allow-Origin"), "*")
        endpoint = "/api/community/collections"
        response = self._post(self.alice, endpoint, {"title": "Test shelf", "kind": "curriculum",
                              "visibility": "public", "share_confirm": "1"})
        self.assertEqual(response.status_code, 201)
        key = response.json["public_id"]
        collection = "/api/teacher-shares/collections/" + key
        for game in (self.game, unlisted):
            revision = self.anon.get(collection).json["revision"]
            saved = self._post(self.alice, f"{endpoint}/{key}/items",
                               {"kind": "game", "target_id": game, "revision": revision})
            self.assertEqual(saved.status_code, 200, saved.data[:500])
        (self.paths.control / "api-library-approved-only").touch()
        for origin in ("https://classboardgames.com", "https://www.classboardgames.com"):
            headers = {"Origin": origin}
            profile = self.anon.get("/api/profile/alice", headers=headers)
            self.assertEqual(profile.headers.get("Access-Control-Allow-Origin"), origin)
            self.assertEqual([game["title"] for game in profile.json["games"]], ["Publisher demo"])
            shared = self.anon.get(collection, headers=headers)
            self.assertEqual(shared.headers.get("Access-Control-Allow-Origin"), origin)
            self.assertEqual(shared.json["game_count"], 1)
            self.assertEqual([item["game"]["title"] for item in shared.json["items"]], ["Publisher demo"])
            legacy = self.anon.get("/api/teacher-shares/collection-weeks/" + key, headers=headers)
            self.assertNotIn("Access-Control-Allow-Origin", legacy.headers)
            with self.anon.get(legacy_asset, headers=headers) as asset:
                self.assertEqual(asset.status_code, 200)
                self.assertNotIn("Access-Control-Allow-Origin", asset.headers)
                self.assertIn("Origin", asset.vary)
        with self.anon.get(legacy_asset, headers={"Origin": "null"}) as asset:
            self.assertEqual(asset.headers.get("Access-Control-Allow-Origin"), "*")
        self.assertEqual(self.anon.get(collection).json["game_count"], 2)
        self.assertIn("Origin", self.anon.get(collection).vary)
        self.assertIn("Unlisted on board",
                      [game["title"] for game in self.anon.get("/api/profile/alice").json["games"]])

    def test_s21_board_poll_drops_saved_games_absent_from_the_signed_catalogue(self):
        from app.db import get_db
        from app.services.lesson_pairings import poll

        self.assertEqual(self.publisher.run(), "published")
        self.app.extensions["publication_keyring"] = self.publisher.signer
        (self.paths.control / "kill-log").touch()
        (self.paths.control / "api-library-approved-only").touch()
        starter = {"format": "cbg-playlist/1", "length": "normal", "party": False,
                   "lesson": {"ready": "starter.standard.questions"}}
        delivery = {"lessons": [], "playlists": [
            {**starter, "games": ["members-fixture", "publisher-demo"]},
            {**starter, "games": ["members-fixture"]},
            {**starter, "first": "members-fixture"},
        ]}
        row = {"claim_hash": "fixture", "expires_at": "2099-01-01T00:00:00Z", "saved": False,
               "delivery": json.dumps(delivery)}
        with self.app.test_request_context("/api/public/v1/pairings/poll",
              headers={"Origin": "https://classboardgames.com"}), get_db() as db:
            result = poll(db, row)
        self.assertEqual(result["playlists"], [{**starter, "games": ["publisher-demo"]}, starter])
        self.assertEqual(row["delivery"], json.dumps(delivery))

    def test_creator_kill_moves_lesson_and_pack_with_db_unavailable_and_revokes_share(self):
        from app.db import get_db
        from app.services.lesson_sharing import reserve_code
        from app.services.publication.producer import _current

        self.enterContext(demo.fixture_lesson_signer(self.scratch))
        row = demo.reviewed_lesson(self)
        lesson, pack = demo.prepare_voice(self, row, self.scratch)
        with self.app.app_context(), get_db() as db:
            code = reserve_code(db, row, lesson)["code"]
        self.assertEqual(self.publisher.run(), "published")
        _, docs = _current(self.paths, self.publisher.signer)
        ref, = {entry["lesson"]["path"] for shelf in docs["lesson-shelves"][0]["shelves"]
                for entry in shelf["entries"] if "lesson" in entry}
        shelf = self.public / "catalogue" / "v4" / ref
        share = json.loads(shelf.read_bytes())["share"]["id"]
        voice = self.public / "v" / "1" / (pack["sha256"] + ".json")
        self.assertEqual(voice.read_bytes(), bytes(pack["payload"]))
        targets = [shelf, voice]
        tool = Path(demo.__file__).with_name("cbg-kill")
        subprocess.run([tool, self.paths.public, self.paths.private, self.paths.control, "creator", "ALICE"],
                       env={"PATH": "/usr/bin:/bin:/sbin"}, check=True, timeout=15)
        self.assertTrue(all(not path.exists() for path in targets))
        self.assertIn(f"\tderived\tlesson {code}\tlesson {code}\n",
                      (self.paths.control / "kill-log").read_text())
        self.clock[0] += timedelta(minutes=1)
        self.assertEqual(self.publisher.run(), "published")
        with get_db() as db:
            self.assertTrue(db.execute("SELECT 1 FROM lesson_revocations WHERE kind='share' AND target_id=?",
                                       (share,)).fetchone())

    def test_e14_creator_kill_removes_code_free_shelf_with_a_derived_key(self):
        from app.db import get_db
        from app.services.publication.producer import _current

        self.enterContext(demo.fixture_lesson_signer(self.scratch))
        demo.reviewed_lesson(self)
        self.assertEqual(self.publisher.run(), "published")
        _, docs = _current(self.paths, self.publisher.signer)
        entry = next(entry for shelf in docs["lesson-shelves"][0]["shelves"]
                     for entry in shelf["entries"] if "key" in entry)
        target = self.public / "catalogue/v4" / entry["lesson"]["path"]
        tool = Path(demo.__file__).with_name("cbg-kill")
        subprocess.run([tool, self.paths.public, self.paths.private, self.paths.control, "creator", "alice"],
                       env={"PATH": "/usr/bin:/bin:/sbin"}, check=True, timeout=15)
        self.assertFalse(target.exists())
        key = entry["key"]
        self.assertIn(f"\tderived\tlesson {key}\tlesson {key}\n",
                      (self.paths.control / "kill-log").read_text())
        self.clock[0] += timedelta(minutes=1)
        self.assertEqual(self.publisher.run(), "published")
        with get_db() as db:
            self.assertTrue(db.execute("SELECT 1 FROM lesson_revocations WHERE kind='key' AND target_id=?",
                                       (key,)).fetchone())

    def test_lead_report_survives_unavailable_alert_work_and_retries(self):
        from sqlite3 import OperationalError
        from unittest.mock import patch

        from app.db import get_db
        from app.services.publication import observations
        from app.services.publication.operations import Alerts, LocalMonitor

        self.assertEqual(self.publisher.run(), "published")
        with patch.object(observations, "record_report", side_effect=OperationalError("alert work is busy"),
                          create=True):
            for address in ("192.0.2.11", "198.51.100.12"):
                with self._post(self.anon, "/games/publisher-demo/report",
                               {"reason": "privacy", "details": "Synthetic report from " + address},
                               environ_overrides={"REMOTE_ADDR": address}) as response:
                    self.assertEqual(response.status_code, 302)
        with get_db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports WHERE game_id=?", (self.game,)).fetchone()[0], 2)
        monitor = LocalMonitor(self.scratch / "report-alerts")
        alerts = Alerts(self.paths, monitor, clock=lambda: self.clock[0] + timedelta(minutes=1), emit=lambda _: None)
        with patch.object(observations, "reports", side_effect=OperationalError("alert work is busy")):
            self.assertIn("database-unavailable", alerts.update())
        alerts.update()
        accepted = [json.loads(receipt.read_text())["message"] for receipt in (monitor.root / "accepted").glob("*.json")]
        self.assertEqual(sum(message.startswith("Safety report about") for message in accepted), 1)
        with get_db() as db:
            self.assertEqual(observations.reports(db, self.clock[0] + timedelta(days=2)), [])
            rows = db.execute("SELECT meta_json FROM audit_events WHERE action='game.report'").fetchall()
            self.assertEqual(len(rows), 2)
            self.assertTrue(all("publication_network" not in json.loads(row[0]) for row in rows))

    def test_s11_report_failures_and_over_cap_games_are_retryable(self):
        from app.services.publication.operations import Alerts
        from app.services.publication_inventory import canonical
        from app.services.security import iso

        class Channel:
            fail = True
            keys = []

            def deliver(self, key, message, now):
                self.keys.append(key)
                if self.fail:
                    raise TimeoutError()
                return {"status": 202, "message_id": key, "accepted_at": iso(now)}

        channel = Channel()
        alerts = Alerts(self.paths, channel, emit=lambda _: None)
        now = self.clock[0]
        event = {"state_key": "safety-report:1", "issued_at": iso(now),
                 "value_bytes": canonical({"game": 45, "network": "test-network"})}
        state = {"report_urgent": [iso(now)] * 12}
        alerts._reports(state, [event], now)
        self.assertNotIn("45", state["report_games"])
        later = now + timedelta(hours=1, minutes=1)
        alerts._reports(state, [event], later)
        self.assertNotIn("45", state["report_games"])
        first = channel.keys[-1]
        channel.fail = False
        alerts._reports(state, [event], later + timedelta(minutes=1))
        self.assertEqual(channel.keys[-1], first)
        self.assertIn("45", state["report_games"])

    def test_observations_and_report_delivery_are_thresholded(self):
        from unittest.mock import patch

        from app.db import get_db
        from app.services.auth_service import audit
        from app.services.publication.operations import Alerts, LocalMonitor
        from app.services.security import iso

        self.assertEqual(self.publisher.run(), "published")
        clock = self.clock
        monitor = LocalMonitor(self.scratch / "monitor")
        alerts = Alerts(self.paths, monitor, clock=lambda: clock[0], emit=lambda _: None)
        readings = {"account_entries": 595001, "lesson_api_status": 503,
                    "certificate_expiry": {"play.example.test": iso(clock[0] + timedelta(days=13))}}
        (self.paths.control / "observations.json").write_text(json.dumps(readings))
        with get_db() as db:
            for report_id, network in ((81, "a" * 64), (82, "a" * 64), (83, "b" * 64)):
                audit(db, None, "game.report", "report", str(report_id),
                      {"game_id": self.game, "publication_network": network})
        with patch("app.services.publication.observations.file_count", return_value=84001):
            first = alerts.update()
        self.assertTrue({"account-budget", "certificate-expiry", "publication-budget"} <= first)
        self.assertNotIn("lesson-api-overloaded", first)
        accepted = [json.loads(file.read_text()) for file in (monitor.root / "accepted").glob("*.json")]
        self.assertEqual(sum(item["message"].startswith("Safety report about") for item in accepted), 1)
        clock[0] += timedelta(minutes=5)
        self.assertIn("lesson-api-overloaded", alerts.update())
        readings["lesson_api_status"] = 200
        (self.paths.control / "observations.json").write_text(json.dumps(readings))
        self.assertNotIn("lesson-api-overloaded", alerts.update())
