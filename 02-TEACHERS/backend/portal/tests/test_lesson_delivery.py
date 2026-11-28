"""Schemas and lifecycle for board requests and phone-confirmed deliveries."""
import json
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from tests.publication_route_matrix import PUBLICATION_ROUTES
from tests import test_security_remediation as fixtures

OWNER = "/api/community/lesson-records"
BOARD = "/api/public/v1/"
PHONE = "/api/v1/pairings/"
ORIGIN = "https://classboardgames.com"
WORKTREE = Path(__file__).resolve().parents[4]
BODY = "LESSON\nTitle: Apples\nTaught in: en\nWORDS\napple\npear\norange\nEND LESSON"


class LessonDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        from app.services.lesson_seals import PureSigningKey
        self.fixture.app.config.update(
            LESSON_BOARD_LIVE=True,
            LESSON_BOARD_SEARCH_LIVE=True,
            LESSON_CODE_SHARE=True,
            LESSON_PAIRED_PLAYLIST_SAVE=True,
            LESSON_SIGNER=("fixture", PureSigningKey(bytes(range(32)))),
            LESSON_PAIR_SIGNER=("pair-fixture", PureSigningKey(bytes(reversed(range(32))))),
        )
        self.phone = self.fixture.owner
        self.board = self.fixture.app.test_client()

    def _board(self, path, body, origin=ORIGIN, client=None):
        return (client or self.board).post(
            BOARD + path, data=json.dumps(body), content_type="text/plain;charset=UTF-8",
            headers={"Origin": origin},
        )

    def _private(self, path, body, client=None):
        client = client or self.phone
        return client.post(path, json=body, headers={"X-CSRF-Token": self.fixture.csrf(client)})

    def _lesson(self, source="teacher-notes", *, text=BODY):
        answer = self.fixture.post(self.phone, OWNER, {"text": text, "source": source})
        self.assertEqual(answer.status_code, 201, answer.get_data(as_text=True))
        return answer.json["public_id"]

    def _valid(self, definition, answer):
        contracts = WORKTREE / "03-SHARED" / "contracts"
        resources = [json.loads((contracts / filename).read_bytes())
                     for filename in ("lesson-v1.4.schema.json", "lesson-link-v4.schema.json")]
        registry = Registry().with_resources((doc["$id"], Resource.from_contents(doc)) for doc in resources)
        schema = {"$ref": resources[-1]["$id"] + f"#/$defs/{definition}"}
        Draft202012Validator(schema, registry=registry).validate(answer)

    def test_public_requests_do_not_use_the_portal_session(self):
        request = {"format": "cbg-lesson-search/1", "q": "apple", "ui": "en", "fits": None,
                   "page": 1, "token": None}
        self.fixture.app.extensions["lesson_board_search"] = lambda **query: {
            "format": "cbg-lesson-search/1", "reading": [], "sections": [], "next_page": None,
        }
        response = self._board("lessons/search", request, client=self.phone)
        self.assertEqual(response.status_code, 200)
        self._valid("lessonSearchAnswer", response.json)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], ORIGIN)
        self.assertEqual(response.headers["Access-Control-Expose-Headers"], "Retry-After")
        self.assertIn("Origin", response.vary)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertNotIn("Access-Control-Allow-Credentials", response.headers)
        foreign = self._board("lessons/search", request, origin="https://untrusted.example.invalid")
        self.assertEqual(foreign.status_code, 403)
        self.assertNotIn("Access-Control-Allow-Origin", foreign.headers)
        self.assertNotIn("Access-Control-Expose-Headers", foreign.headers)
        for body in (b'{"odd":1,"odd":2}', b'{"odd":"\\ud800"}', b'{"odd":1e400}'):
            malformed = self.board.post(BOARD + "pairings", data=body,
                content_type="text/plain;charset=UTF-8", headers={"Origin": ORIGIN})
            self.assertEqual(malformed.status_code, 400)
        self.assertEqual(self._board("pairings?code=private-marker", {}).status_code, 400)
        self.assertEqual(self.board.get(BOARD + "pairings").status_code, 405)

    def test_launch_search_and_legacy_codes_rest_independently(self):
        self.fixture.app.config.update(LESSON_BOARD_SEARCH_LIVE=False, LESSON_CODE_SHARE=False)
        request = {"format": "cbg-lesson-search/1", "q": "apple", "ui": "en", "fits": None,
                   "page": 1, "token": None}
        resting = self._board("lessons/search", request)
        self.assertEqual((resting.status_code, resting.headers["Retry-After"]), (503, "30"))
        for selector in ({"share": "tg." + "a" * 22}, {"code": "bad"}):
            denied = self._board("lesson-codes/lookup", {**selector, "token": None})
            self.assertEqual((denied.status_code, denied.data), (404, b""))
        self.assertEqual(self._board("lesson-codes/lookup", {"share": "x", "code": "bad", "token": None}).status_code, 400)
        self.assertEqual(self._board("pairings", {}).status_code, 200)

    def test_lesson_route_switch_preserves_the_ground_route_inventory(self):
        from app.factory import create_app
        with patch.dict("os.environ", {"CBG_LESSONS_ENABLED": "0"}):
            app = create_app()
        ground = json.loads((Path(__file__).parent / "fixtures/lessons-phase0.json").read_text())["routes"]
        renamed = ["GET,HEAD,OPTIONS revival.make_lesson /make-a-lesson",
                   "GET,HEAD,OPTIONS revival.my_lessons /dashboard/lessons",
                   "GET,HEAD,OPTIONS revival.lesson_edit /dashboard/lessons/<cartridge_id>"]
        routes = sorted(f"{','.join(sorted(rule.methods))} {rule.endpoint} {rule.rule}" for rule in app.url_map.iter_rules())
        self.assertEqual(routes, sorted(ground + renamed + PUBLICATION_ROUTES))

    def test_own_board_challenge_is_private_revision_bound_and_replay_safe(self):
        text = BODY.replace("apple", "Call 0912345678")
        selector = self._lesson(text=text)
        bad = self._lesson(text=BODY.replace("apple", "teacher@example.invalid"))
        open_pair = self._board("pairings", {}).json
        claim = self._private(PHONE + "claim", {"code": open_pair["code"]}).json["claim"]
        send = {"claim": claim, "lessons": [selector], "playlists": []}
        self.assertEqual(self._private(OWNER + "/file", {"id": selector}).status_code, 403)
        self.assertEqual(self._private(OWNER + "/link", {"id": selector}).status_code, 403)
        self.assertEqual(self._private(PHONE + "send", {**send, "lessons": [bad]}).status_code, 403)
        challenge = self._private(PHONE + "send", send)
        self.assertEqual(challenge.status_code, 409, challenge.get_data(as_text=True))
        self._valid("pairingOwnSendChallenge", challenge.json)
        self.assertEqual(set(challenge.json), {"confirm_own", "marks"})
        self.assertEqual(challenge.json["marks"][0]["lesson"], selector)
        self.assertIn("/cards/0/word", [red["field"] for red in challenge.json["marks"][0]["red"]])
        self.assertNotIn("0912345678", challenge.get_data(as_text=True))
        self.assertEqual(self._board("pairings/poll", {"pair": open_pair["pair"]}).json["state"], "paired")

        replay = {**send, "confirm_own": challenge.json["confirm_own"]}
        self._valid("pairingSendRequest", replay)
        successor = self._board("pairings", {}).json
        other_claim = self._private(PHONE + "claim", {"code": successor["code"]}).json["claim"]
        self.assertEqual(self._private(PHONE + "send", {**replay, "claim": other_claim}).status_code, 409)
        self.assertEqual(self._private(PHONE + "send", replay).status_code, 204)
        self.assertEqual(self._private(PHONE + "send", replay).status_code, 204)
        packed = self._board("pairings/poll", {"pair": open_pair["pair"]}).json
        shared = packed["lessons"][0]["lesson"]
        self.assertEqual(shared["seal"]["kid"], "pair-fixture")
        self.assertEqual(self._board("lesson-codes/lookup", {"share": shared["share"]["id"], "token": None}).status_code, 404)
        self.assertNotIn(selector, json.dumps(packed))
        with self.fixture.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_seal_log WHERE channel='own-board'").fetchone()[0], 1)

        stale = self._private(PHONE + "send", {**send, "claim": other_claim})
        self.assertEqual(stale.status_code, 409)
        saved = self.fixture.post(self.phone, OWNER + "/save", {"id": selector, "revision": "1",
                                  "text": text.replace("pear", "plum"), "source": "teacher-notes"})
        self.assertEqual(saved.status_code, 200, saved.get_data(as_text=True))
        self.assertEqual(self._private(PHONE + "send", {**send, "claim": other_claim,
                         "confirm_own": stale.json["confirm_own"]}).status_code, 409)

    def test_own_board_challenge_expires_when_a_checker_changes(self):
        from app.services.lesson_records import check

        selector = self._lesson(text=BODY.replace("apple", "Call 0912345678"))
        pairing = self._board("pairings", {}).json
        claim = self._private(PHONE + "claim", {"code": pairing["code"]}).json["claim"]
        send = {"claim": claim, "lessons": [selector], "playlists": []}
        first = self._private(PHONE + "send", send)
        self.assertEqual(first.status_code, 409)
        versions = {**check.review_versions(), "consumer_policy": "later-checker-version"}
        with patch.object(check, "review_versions", return_value=versions):
            stale = self._private(PHONE + "send", {**send, "confirm_own": first.json["confirm_own"]})
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(self._board("pairings/poll", {"pair": pairing["pair"]}).json["state"], "paired")
            fresh = self._private(PHONE + "send", send)
            self.assertEqual(fresh.status_code, 409)
            self.assertEqual(fresh.json["marks"], first.json["marks"])
            accepted = self._private(PHONE + "send", {**send, "confirm_own": fresh.json["confirm_own"]})
            self.assertEqual(accepted.status_code, 204)

    def test_pair_poll_rechecks_consumer_reds_on_an_older_sealed_delivery(self):
        from app.services.lesson_records import check, consumer_safety

        selector = self._lesson(text=BODY.replace("apple", "example.org"))
        pairing = self._board("pairings", {}).json
        claim = self._private(PHONE + "claim", {"code": pairing["code"]}).json["claim"]
        send = {"claim": claim, "lessons": [selector], "playlists": []}
        # Simulate a delivery staged before the current policy detected this text.
        with patch.object(consumer_safety, "lesson_errors", return_value={}), patch.object(
            check, "_teacher_marks", return_value=[]
        ):
            self.assertEqual(self._private(PHONE + "send", send).status_code, 204)
            self.assertEqual(self._board("pairings/poll", {"pair": pairing["pair"]}).json["state"], "sent")
        live = self._board("pairings/poll", {"pair": pairing["pair"]})
        self.assertEqual(live.json["state"], "paired")
        self.assertNotIn("example.org", live.get_data(as_text=True))

    def test_seals_code_file_and_fragment_and_stop_sharing(self):
        selector = self._lesson()
        result = self._private(OWNER + "/share", {"id": selector, "written": True, "no_names": True})
        self.assertEqual(result.status_code, 200, result.get_data(as_text=True))
        code = result.json["code"]
        dotted = "-".join(code[offset:offset + 3] for offset in (0, 3, 6)).upper()
        loaded = self._board("lesson-codes/lookup", {"code": dotted, "token": None})
        self.assertEqual(loaded.status_code, 200, loaded.get_data(as_text=True))
        self._valid("lessonCodeAnswer", loaded.json)
        self.assertNotIn("meta", loaded.json)
        self.assertNotIn(selector, loaded.get_data(as_text=True))
        self.fixture.app.config["LESSON_CODE_SHARE"] = False
        self.assertEqual(self._board("lesson-codes/lookup", {"code": code, "token": None}).status_code, 404)
        self.fixture.app.config["LESSON_CODE_SHARE"] = True
        file = self._private(OWNER + "/file", {"id": selector})
        self.assertEqual(file.status_code, 200)
        self.assertEqual(file.mimetype, "application/vnd.cbg.lesson+json")
        self._valid("sealedLesson", json.loads(file.data))
        link = self._private(OWNER + "/link", {"id": selector})
        self.assertEqual(link.status_code, 200)
        self.assertTrue(link.json["link"].startswith(ORIGIN + "/#lesson="))
        self.assertNotIn(selector, link.json["link"])
        self.assertEqual(self._private(OWNER + "/stop-share", {"id": selector}).status_code, 204)
        stopped = self._board("lesson-codes/lookup", {"code": code, "token": None})
        unknown = self._board("lesson-codes/lookup", {"code": "bad", "token": None})
        self.assertEqual((stopped.status_code, stopped.data), (unknown.status_code, unknown.data))
        self.assertEqual(stopped.status_code, 404)

    def test_code_misses_cross_window_boundary_and_cool_down(self):
        from app.services import lesson_board
        clock = lesson_board.utcnow()
        clock = clock.replace(microsecond=0) - timedelta(seconds=int(clock.timestamp()) % 600)
        with patch.object(lesson_board, "utcnow") as now:
            now.return_value = clock - timedelta(seconds=1)
            for _ in range(19):
                self.assertEqual(self._board("lesson-codes/lookup", {"code": "bad", "token": None}).status_code, 404)
            now.return_value = clock + timedelta(seconds=1)
            self.assertEqual(self._board("lesson-codes/lookup", {"code": "bad", "token": None}).status_code, 404)
            blocked = self._board("lesson-codes/lookup", {"code": "bad", "token": None})
            self.assertEqual((blocked.status_code, blocked.headers["Retry-After"]), (429, "600"))
            now.return_value += timedelta(seconds=600)
            self.assertEqual(self._board("lesson-codes/lookup", {"code": "bad", "token": None}).status_code, 404)

    def test_pairing_delivery_and_phone_confirmation(self):
        selector = self._lesson()
        pair = self._board("pairings", {}).json
        self._valid("pairingCreated", pair)
        board_body = {"pair": pair["pair"]}
        waiting = self._board("pairings/poll", board_body)
        self.assertEqual(waiting.json, {"state": "waiting"})
        claimed = self._private(PHONE + "claim", {"code": pair["code"]})
        self._valid("pairingClaimed", claimed.json)
        claim = claimed.json["claim"]
        self.assertNotEqual(claim, pair["pair"])
        self.assertEqual(self._private(PHONE + "claim", {"code": pair["code"]}).status_code, 404)
        paired = self._board("pairings/poll", board_body)
        self._valid("pairingAnswer", paired.json)
        self.assertEqual(paired.json["state"], "paired")
        other = self.fixture.login("operator")
        send = {"claim": claim, "lessons": [selector], "playlists": []}
        self.assertEqual(self._private(PHONE + "send", send, other).status_code, 404)
        self.assertEqual(self._private(PHONE + "send", send).status_code, 204)
        delivered = self._board("pairings/poll", board_body)
        self._valid("pairingAnswer", delivered.json)
        self.assertEqual(delivered.json["lessons"][0]["lesson"]["title"], "Apples")
        self.assertIsNone(delivered.json["lessons"][0]["pack"])
        self.assertNotIn(selector, delivered.get_data(as_text=True))
        playlist = {"format": "cbg-playlist/1", "lesson": {"ready": "starter.standard.questions"},
                    "party": False, "length": "normal"}
        wrong = self._board("pairings/save-playlist", {**board_body, "playlist": {**playlist, "title": "Typed title"}})
        self.assertEqual(wrong.status_code, 400)
        proposal = {**board_body, "playlist": playlist}
        self.assertEqual(self._board("pairings/save-playlist", proposal).status_code, 202)
        self.assertEqual(self._board("pairings/save-playlist", proposal).status_code, 202)
        pending = self._private(PHONE + "pending-save", {"claim": claim})
        self._valid("pairingPendingSaveAnswer", pending.json)
        self.assertEqual(pending.json["title"], "Everyday questions")
        confirm = {"claim": claim, "request_id": pending.json["request_id"], "confirm": True}
        self.assertEqual(self._private(PHONE + "save-confirm", confirm).status_code, 204)
        self.assertEqual(self._private(PHONE + "save-confirm", confirm).status_code, 204)
        with self.fixture.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM board_playlists").fetchone()[0], 1)
        from app.services import lesson_board
        with patch.object(lesson_board, "utcnow", return_value=lesson_board.utcnow() + timedelta(minutes=2)):
            self.assertTrue(self._board("pairings/poll", board_body).json["saved"])
        self.assertEqual(self._private(PHONE + "stop", {"claim": claim}).status_code, 204)
        self.assertEqual(self._board("pairings/poll", board_body).status_code, 404)

    def test_four_slot_limit_and_private_provenance(self):
        from contextlib import ExitStack
        from app.services import lesson_board
        with ExitStack() as locks:
            for _ in range(4):
                self.assertTrue(locks.enter_context(lesson_board.board_slot()))
            resting = self._board("pairings", {})
            self.assertEqual(resting.status_code, 503)
            self.assertEqual(resting.headers["Retry-After"], "30")
        self.assertEqual(self._board("pairings", {}).status_code, 200)
        selector = self._lesson("book-pages")
        self.assertEqual(self._private(OWNER + "/share", {
            "id": selector, "written": True, "no_names": True,
        }).status_code, 403)
        self.assertEqual(self._private(OWNER + "/link", {"id": selector}).status_code, 403)
        self.assertEqual(self._private(OWNER + "/file", {"id": selector}).status_code, 403)

    def test_own_class_provenance_uses_only_the_private_pair(self):
        from app.services.lesson_records import check

        self.fixture.app.config["LESSON_LISTING_MODE"] = "open"
        retold = BODY.replace("WORDS", "NOTE: Retold from the page in new words.\nWORDS")
        records = [
            self._lesson("book-pages"),
            self._lesson("book-rewritten"),
            self._lesson("unknown"),
            self._lesson("teacher-notes", text=retold),
        ]
        with patch.object(check, "book_evidence", return_value=False), patch.object(
            check, "_CHECKER", "cbg-lesson-check/4"
        ):
            historical = self._lesson("teacher-notes", text=retold)
        records.append(historical)
        for selector in records[-2:]:
            opened = self.fixture.post(self.phone, OWNER + "/open", {"id": selector})
            self.assertEqual(opened.json["source"], "book-rewritten")
        for selector in records:
            with self.subTest(selector=selector):
                self.assertFalse(self._private(OWNER + "/sharing", {"id": selector}).json["public_allowed"])
                self.assertEqual(self._private(OWNER + "/share", {
                    "id": selector, "written": True, "no_names": True,
                }).status_code, 403)
                for action in ("/file", "/link"):
                    self.assertEqual(self._private(OWNER + action, {"id": selector}).status_code, 403)
        with self.fixture.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_seal_log").fetchone()[0], 0)
        pair = self._board("pairings", {}).json
        claim = self._private(PHONE + "claim", {"code": pair["code"]}).json["claim"]
        # Same classroom content with public provenance must not replace its private envelope.
        public = self._lesson()
        send = {"claim": claim, "lessons": [public, historical], "playlists": []}
        self.assertEqual(self._private(PHONE + "send", send).status_code, 204)
        delivered = self._board("pairings/poll", {"pair": pair["pair"]}).json
        self.assertEqual(len(delivered["lessons"]), 1)
        envelope = delivered["lessons"][0]["lesson"]
        self.assertEqual(envelope["seal"]["kid"], "pair-fixture")
        self.assertEqual(envelope["share"]["made_from"], "book-rewritten")
        self.assertNotIn("meta", envelope)
        self.assertNotIn("Retold from the page", json.dumps(delivered))
        self.assertNotIn(historical, json.dumps(delivered))
        self.assertEqual(self._board("lesson-codes/lookup", {
            "share": envelope["share"]["id"], "token": None,
        }).status_code, 404)

    def test_signout_ends_pairing_and_releases_the_server_delivery(self):
        selector = self._lesson()
        pair = self._board("pairings", {}).json
        claim = self._private(PHONE + "claim", {"code": pair["code"]}).json["claim"]
        prepared = self._private(PHONE + "send", {"claim": claim, "lessons": [selector], "playlists": []})
        self.assertEqual(prepared.status_code, 204)
        self.assertEqual(self.fixture.post(self.phone, "/logout").status_code, 302)
        revoked = self._board("pairings/poll", {"pair": pair["pair"]})
        self.assertEqual((revoked.status_code, revoked.data), (404, b""))
        with self.fixture.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_pairings").fetchone()[0], 0)
