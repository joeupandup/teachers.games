"""Phase 3 preview and trust acceptance cases."""
import json
import unittest
from pathlib import Path
import sys
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tests import test_security_remediation as fixtures


GAME = (Path(__file__).parent / "fixtures" / "lesson-ready-preview.html").read_text(encoding="utf-8")
READY = 'version=3; lesson=1; views=2; turn=1; teams=1,2,3,4; plays='
LESSON_TEXT = "LESSON\nTitle: Private play\nQUESTIONS\nCan you count? | yes | no\nCan you read? | yes | no\nEND LESSON"


class LessonPreviewTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def publish(self):
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", {
            "title": "Preview fixture game", "ingest_path": "paste", "html": GAME,
            "licence_id": str(self.fx.licence), "action": "publish", "ownership_attested": "1",
        })
        self.assertEqual(response.status_code, 302)
        with self.fx.db() as db:
            return dict(self.fx.fetchone(db, "SELECT * FROM games WHERE title='Preview fixture game'"))

    def test_ls71_explicit_empty_plays_only_authorizes_the_shared_turn(self):
        from app.services.game_lesson_ready import fits, parse_line
        from app.services.lesson_records.check import inspect

        actual = parse_line(READY)
        self.assertEqual(actual, {"format": "cbg-lesson/1", "views": 2, "turn": True, "teams": [1, 2, 3, 4], "plays": []})
        published = Path(__file__).resolve().parents[4] / "03-SHARED/contracts/published-game-v5.schema.json"
        schema = json.loads(published.read_bytes())
        lesson_block = Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/lessonBlock"})
        lesson_block.validate(actual)
        self.assertFalse(lesson_block.is_valid({key: value for key, value in actual.items() if key != "plays"}))
        self.assertFalse(lesson_block.is_valid({**actual, "turn": False}))
        self.assertIsNone(parse_line(READY.rsplit(";", 1)[0]))
        self.assertIsNone(parse_line(READY + "\n"))
        self.assertIsNone(parse_line(READY.replace("1,2,3,4", "2,1")))
        self.assertIsNone(parse_line(READY.replace("turn=1", "turn=0")))
        native = parse_line(READY.replace("turn=1", "turn=0") + "quiz.multi:2")
        lesson_block.validate(native)
        lesson = inspect(LESSON_TEXT)["lesson"]
        self.assertTrue(fits(lesson, actual))
        self.assertTrue(fits(lesson, native))
        lesson["questions"].pop()
        self.assertFalse(fits(lesson, native))

    def test_ls71_version_trust_scopes_the_wrapped_release_and_the_private_preview(self):
        game = self.publish()
        admin = self.fx.login("operator")
        moderator = self.fx.login("moderator")
        prefix = "/api/community/lesson-records"
        made = self.fx.post(self.fx.owner, prefix, {"text": LESSON_TEXT, "source": "teacher-notes"})
        self.assertEqual(made.status_code, 201)
        lesson_id = made.get_json()["public_id"]
        slug = game["slug"]
        wrapper = f"/lesson-player/{slug}/1"
        frame = f"/play-frame/{slug}/_lesson/1"
        trust = f"/admin/games/{game['id']}/lesson-trust"

        def start(client):
            return self.fx.post(client, prefix + "/preview", {"id": lesson_id})

        self.assertEqual(start(self.fx.owner).get_json()["games"], [])
        self.assertEqual(self.fx.owner.get(wrapper).status_code, 404)
        self.assertEqual(self.fx.anon.get(frame).status_code, 404)
        self.assertEqual(self.fx.post(self.fx.owner, trust, {"trusted": "1", "version": "1"}).status_code, 403)
        self.assertEqual(self.fx.post(moderator, trust, {"trusted": "1", "version": "1"}).status_code, 403)
        self.assertEqual(self.fx.post(admin, trust, {"trusted": "1", "version": "2"}).status_code, 409)
        self.assertEqual(self.fx.post(admin, trust, {"trusted": "1", "version": "1"}).status_code, 302)
        self.assertEqual(start(self.fx.anon).status_code, 401)
        self.assertEqual(start(admin).status_code, 404)
        response = start(self.fx.owner)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        body = response.get_json()
        self.assertNotIn("meta", body["lesson"])
        self.assertEqual(body["lesson"]["title"], "Private play")
        self.assertEqual(body["games"][0]["wrapper"], wrapper)
        self.assertEqual(body["games"][0]["release"]["lesson"]["plays"], [])
        self.assertNotIn("needs_3d", body["games"][0]["release"]["lesson"])
        self.assertEqual(self.fx.anon.get(wrapper).status_code, 404)
        outer = self.fx.owner.get(wrapper)
        self.assertEqual(outer.status_code, 200)
        address = urlsplit(outer.request.url)
        self.assertIn(f"frame-src {address.scheme}://{address.netloc}{frame}", outer.headers["Content-Security-Policy"])
        self.assertEqual(outer.headers["Referrer-Policy"], "no-referrer")
        entry = self.fx.anon.get(frame)
        self.assertEqual(entry.status_code, 200)
        self.assertIn("Everyday questions", entry.get_data(as_text=True))
        self.assertNotIn("Private play", entry.get_data(as_text=True))
        self.assertFalse(entry.headers.getlist("Set-Cookie"))
        # D101: the lesson's own page gets the same box as every game page, with form-action 'none'. The wrapper
        # frames it with allow-scripts only (LESSON-CONTRACT-V1.4, lesson-wrapper.js), and the stricter box wins,
        # so a game's Submit button stays dead in the lesson preview. Changing that is a contract change.
        self.assertEqual(entry.headers["Content-Security-Policy"].split(";", 1)[0], "sandbox allow-scripts allow-pointer-lock allow-forms")
        self.assertIn("form-action 'none';", entry.headers["Content-Security-Policy"])
        wrapper_script = (Path(__file__).resolve().parents[1] / "app/static/revival/lesson-wrapper.js").read_text()
        self.assertIn("game.setAttribute('sandbox', 'allow-scripts');", wrapper_script)
        self.assertEqual(wrapper_script.count("'sandbox'"), 1)
        # The lesson preview frames the wrapper on purpose, so it names its framer, exactly 'self', and carries no site
        # form; a page that names no framer refuses every frame.
        from app.factory import _frame_ancestors
        self.assertEqual(_frame_ancestors(outer.headers["Content-Security-Policy"]), "'self'")
        self.assertEqual(outer.headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertIn("form-action 'none'", outer.headers["Content-Security-Policy"])
        self.assertEqual(self.fx.anon.get(frame + "?lesson=unexpected").status_code, 404)
        self.assertEqual(self.fx.anon.get(frame[:-1] + "2").status_code, 404)
        self.assertEqual(self.fx.post(admin, trust, {"trusted": "0", "version": "1"}).status_code, 302)
        self.assertEqual(start(self.fx.owner).get_json()["games"], [])
        self.assertEqual(self.fx.anon.get(frame).status_code, 404)
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, "SELECT COUNT(*) AS n FROM audit_events WHERE action='admin.lesson_trust'")["n"], 2)


if __name__ == "__main__":
    unittest.main()
