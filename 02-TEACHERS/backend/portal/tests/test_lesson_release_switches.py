"""Integration v1.5 §24.3 release switch behavior through the portal and board."""
import json
import os
import unittest
from unittest.mock import Mock, patch

from tests import test_security_remediation as fixtures
from tests.lesson_route_matrix import BOARD_ORIGIN


_OWN = "/api/community/lesson-records"
_PHONE = "/api/v1/pairings/"
_BOARD = "/api/public/v1/"
_SEARCH = {"format": "cbg-lesson-search/1", "q": "woodland animals", "ui": "en",
           "fits": None, "page": 1, "token": None}
_SOURCE = "LESSON\nTitle: Woodland animals\nWORDS\nfox\nhare\notter\ndeer\nbadger\nowl\nEND LESSON"
_SWITCHES = {
    "LESSON_LISTING": "review",
    "LESSON_OPEN_LISTING_APPROVED": False,
    "LESSON_APPROVED_LISTING_LANGUAGES": (),
    "LESSON_CODE_SHARE": False,
    "LESSON_BOARD_SEARCH_LIVE": False,
    "LESSON_BOARD_LIVE": False,
    "LESSON_PAIRED_PLAYLIST_SAVE": True,
}


class LessonReleaseSwitchTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {"CBG_LESSONS_ENABLED": "1"})
        environment.start()
        self.addCleanup(environment.stop)
        for name in _SWITCHES:
            os.environ.pop(name, None)
        self.fx = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        from app.services.lesson_seals import PureSigningKey

        self.app = self.fx.app
        self.owner = self.fx.owner
        self.board = self.app.test_client()
        self.app.config.update(
            LESSON_BOARD_ORIGINS=(BOARD_ORIGIN,),
            LESSON_SIGNER=("switch-fixture", PureSigningKey(bytes(range(32)))),
            LESSON_PAIR_SIGNER=("pair-switch-fixture", PureSigningKey(bytes(reversed(range(32))))),
        )

    def _post(self, route, body, client=None):
        client = client or self.owner
        return client.post(route, json=body, headers={"X-CSRF-Token": self.fx.csrf(client)})

    def _board_post(self, route, body, *, origin=BOARD_ORIGIN):
        return self.board.post(_BOARD + route, data=json.dumps(body), content_type="text/plain;charset=UTF-8",
                               headers={"Origin": origin})

    def _board_response(self, response, status, *, retry=None):
        self.assertEqual(response.status_code, status, response.get_data(as_text=True))
        self.assertEqual(response.headers.get("Retry-After"), retry)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], BOARD_ORIGIN)
        self.assertEqual(response.headers["Access-Control-Expose-Headers"], "Retry-After")
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertIn("Origin", response.vary)
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertNotIn("Access-Control-Allow-Credentials", response.headers)
        if status in {404, 503}:
            self.assertEqual(response.data, b"")

    def _make(self, source=_SOURCE):
        result = self.fx.post(self.owner, _OWN, {"source": "teacher-notes", "text": source})
        self.assertEqual(result.status_code, 201, result.get_data(as_text=True))
        return result.json["public_id"]

    def _submit(self, selector):
        return self._post(_OWN + "/list", {"id": selector, "rights": True, "no_names": True,
                          "ages": {"min": 7, "max": 10}, "categories": ["animals"]})

    def _review(self, queued, *, read=True, client=None):
        return self._post("/api/admin/lesson-reviews/action", {
            "action": "list", "public_id": queued["public_id"], "submission_id": queued["submission_id"],
            "version": queued["version"], "read": read,
        }, client=client)

    def _share(self, selector):
        return self._post(_OWN + "/share", {"id": selector, "written": True, "no_names": True})

    def _snapshot(self):
        with self.fx.db() as db:
            return (
                [tuple(row) for row in db.execute("SELECT * FROM rate_limit_buckets ORDER BY action,subject_hash,bucket_start")],
                [tuple(row) for row in db.execute("SELECT * FROM lesson_codes ORDER BY code")],
                [tuple(row) for row in db.execute("SELECT * FROM lesson_seal_log ORDER BY id")],
            )

    def test_launch_defaults_and_disabled_board_paths_leave_no_side_effects(self):
        from app.services import lesson_board

        self.assertEqual({name: self.app.config[name] for name in _SWITCHES}, _SWITCHES)
        selector = self._make()
        before = self._snapshot()
        bypass = Mock(side_effect=AssertionError("Disabled release switch entered live operation"))
        lookup = {
            "code": {"code": lesson_board.make_code(9, "chip:"), "token": "A" * 22},
            "share": {"share": "tg." + "a" * 22, "token": "A" * 22},
        }
        with patch.dict(self.app.extensions, lesson_board_search=bypass, lesson_library_lookup=bypass), patch.multiple(
            lesson_board, board_slot=bypass, read_token=bypass, search_budget=bypass, issue_token=bypass,
            code_miss_budget=bypass, note_lookup=bypass,
        ):
            for master in (False, True):
                with self.subTest(master=master):
                    self.app.config["LESSON_BOARD_LIVE"] = master
                    self._board_response(self._board_post("lessons/search", _SEARCH), 503, retry="30")
                    for body in lookup.values():
                        self._board_response(self._board_post("lesson-codes/lookup", body), 404)
            foreign = self._board_post("lessons/search", _SEARCH, origin="https://unrelated.invalid")
            self.assertEqual(foreign.status_code, 403)
            self.assertNotIn("Access-Control-Allow-Origin", foreign.headers)
            self.assertNotIn("Access-Control-Expose-Headers", foreign.headers)
            disabled = self._share(selector)
            self.assertEqual((disabled.status_code, disabled.data), (404, b""))
        bypass.assert_not_called()
        self.assertEqual(before, self._snapshot())

    def test_private_save_sealed_exports_and_pairing_are_independent(self):
        self.app.config.update(LESSON_LISTING="off", LESSON_BOARD_LIVE=True, LESSON_PAIRED_PLAYLIST_SAVE=False)
        selector = self._make()
        reopened = self.fx.post(self.owner, _OWN + "/open", {"id": selector})
        self.assertEqual(reopened.json["text"], _SOURCE)
        self.assertEqual(self._submit(selector).status_code, 403)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_submissions").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_library").fetchone()[0], 0)

        file = self._post(_OWN + "/file", {"id": selector})
        self.assertEqual(file.status_code, 200)
        self.assertEqual(file.mimetype, "application/vnd.cbg.lesson+json")
        self.assertIn("seal", json.loads(file.data))
        link = self._post(_OWN + "/link", {"id": selector})
        self.assertEqual(link.status_code, 200, link.get_data(as_text=True))
        self.assertTrue(link.json["link"].startswith(BOARD_ORIGIN + "/#lesson="))
        self.assertNotIn(selector, link.json["link"])

        made = self._board_post("pairings", {})
        self._board_response(made, 200)
        pair = {"pair": made.json["pair"]}
        claimed = self._post(_PHONE + "claim", {"code": made.json["code"]})
        self.assertEqual(claimed.status_code, 200)
        sent = self._post(_PHONE + "send", {"claim": claimed.json["claim"], "lessons": [selector], "playlists": []})
        self.assertEqual(sent.status_code, 204)
        polled = self._board_post("pairings/poll", pair)
        self._board_response(polled, 200)
        self.assertEqual(polled.json["lessons"][0]["lesson"]["title"], "Woodland animals")
        proposal = {**pair, "playlist": {"format": "cbg-playlist/1", "lesson": {"ready": "starter.standard.questions"},
                                       "party": False, "length": "normal"}}
        self._board_response(self._board_post("pairings/save-playlist", proposal), 404)
        with self.fx.db() as db:
            self.assertIsNone(db.execute("SELECT pending_id FROM lesson_pairings").fetchone()[0])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM board_playlists").fetchone()[0], 0)
        self.app.config["LESSON_PAIRED_PLAYLIST_SAVE"] = True
        self._board_response(self._board_post("pairings/save-playlist", proposal), 202)

    def test_listing_review_open_and_off_preserve_their_own_prerequisites(self):
        editor = self.fx.login("operator")
        pending = self._submit(self._make())
        self.assertEqual(pending.status_code, 200, pending.get_data(as_text=True))
        self.assertEqual(pending.json["state"], "pending")
        url = "/library/lesson/" + pending.json["public_id"]
        self.assertEqual(self.fx.anon.get(url).status_code, 404)
        self.assertEqual(self._review(pending.json).status_code, 403)
        self.assertEqual(self._review(pending.json, client=editor).status_code, 403)
        self.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        self.assertEqual(self._review(pending.json, client=editor, read=False).status_code, 400)
        self.assertEqual(self._review(pending.json, client=editor).status_code, 200)
        self.assertEqual(self.fx.anon.get(url).status_code, 200)

        other = self._make(_SOURCE.replace("Woodland animals", "Water birds").replace("fox", "swan"))
        self.app.config["LESSON_LISTING"] = "off"
        self.assertEqual(self._submit(other).status_code, 403)
        self.assertEqual(self.fx.anon.get(url).status_code, 200)
        self.app.config["LESSON_LISTING"] = "open"
        self.assertEqual(self._submit(other).status_code, 403)
        self.app.config.update(LESSON_OPEN_LISTING_APPROVED=True, LESSON_APPROVED_LISTING_LANGUAGES=())
        self.assertEqual(self._submit(other).status_code, 403)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_submissions").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_library").fetchone()[0], 1)

        self.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        accepted = self._submit(other)
        self.assertEqual(accepted.status_code, 200, accepted.get_data(as_text=True))
        self.assertEqual((accepted.json["state"], accepted.json["review"]), ("listed", "none"))
        with self.fx.db() as db:
            flags = db.execute("SELECT review,board_ok FROM lesson_library WHERE public_id=?",
                               (accepted.json["public_id"],)).fetchone()
            self.assertEqual(tuple(flags), ("none", 0))

    def test_current_search_result_and_manual_code_use_independent_lookup_switches(self):
        from app.services.lesson_library import search

        self.app.config.update(LESSON_BOARD_LIVE=True, LESSON_APPROVED_LISTING_LANGUAGES=("en",))
        selector = self._make()
        queued = self._submit(selector).json
        self.assertEqual(self._review(queued, client=self.fx.login("operator")).status_code, 200)
        with self.app.app_context(), self.fx.db() as db:
            self.assertTrue(search.build(db))
        on_portal = self._post("/api/lesson-library/search", {"query": _SEARCH["q"]})
        self.assertEqual(on_portal.status_code, 200, on_portal.get_data(as_text=True))
        self.assertEqual(on_portal.json["results"][0]["title"], "Woodland animals")

        self.app.config["LESSON_CODE_SHARE"] = True
        shared = self._share(selector)
        self.assertEqual(shared.status_code, 200, shared.get_data(as_text=True))
        code = {"code": shared.json["code"], "token": None}
        direct = self._board_post("lesson-codes/lookup", code)
        self._board_response(direct, 200)
        self.assertEqual(direct.json["title"], "Woodland animals")
        self._board_response(self._board_post("lessons/search", _SEARCH), 503, retry="30")

        self.app.config.update(LESSON_CODE_SHARE=False, LESSON_BOARD_SEARCH_LIVE=True)
        live = self._board_post("lessons/search", _SEARCH)
        self._board_response(live, 200)
        rows = [row for section in live.json["sections"] for row in section["results"]]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Woodland animals")
        self.assertNotIn("code", rows[0])
        self.assertNotIn("lesson", rows[0])
        self.assertNotIn(selector, live.get_data(as_text=True))
        public = {"share": rows[0]["share"], "token": live.json.get("token")}
        found = self._board_post("lesson-codes/lookup", public)
        self._board_response(found, 200)
        self.assertEqual(found.json["share"]["id"], public["share"])
        self._board_response(self._board_post("lesson-codes/lookup", code), 404)

        self.app.config.update(LESSON_CODE_SHARE=True, LESSON_BOARD_SEARCH_LIVE=False)
        self._board_response(self._board_post("lesson-codes/lookup", public), 404)
        self._board_response(self._board_post("lesson-codes/lookup", code), 200)
        self.app.config["LESSON_BOARD_LIVE"] = False
        self._board_response(self._board_post("lesson-codes/lookup", public), 404)
        self._board_response(self._board_post("lesson-codes/lookup", code), 503, retry="30")
