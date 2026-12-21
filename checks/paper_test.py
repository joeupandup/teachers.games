"""Local Teachers.games paper activity checks. Run with the portal Python and -B.

Each exercise, account and game is synthetic. The test client uses the isolated
clean install fixture and cannot visit a website or start a browser.
"""
from html.parser import HTMLParser
import subprocess
import sys
import unittest
from unittest.mock import patch

if __package__:
    from . import quarantine_test
else:
    import quarantine_test


NEW = "/dashboard/activities/new"
INVALID = (200, 400, 422)
REDIRECT = (302, 303)


class MainText(HTMLParser):
    """Read the visible lesson from the server response before any scripts run."""
    def __init__(self):
        super().__init__()
        self.parts = []
        self.in_main = False
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag == "main":
            self.in_main = True
        if tag in {"style", "script", "template"}:
            self.hidden = True

    def handle_endtag(self, tag):
        if tag == "main":
            self.in_main = False
        if tag in {"style", "script", "template"}:
            self.hidden = False

    def handle_data(self, data):
        if self.in_main and not self.hidden:
            self.parts.append(data)

    def text(self):
        return " ".join(" ".join(self.parts).split())


class PaperTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx = cls.fx = quarantine_test.QuarantineTest()
        cls.addClassCleanup(fx.doCleanups)
        fx.setUp()
        for target in ("socket.getaddrinfo", "socket.socket.connect"):
            block = patch(target, side_effect=AssertionError("Paper activities must work locally"))
            cls.addClassCleanup(block.stop)
            cls.addClassCleanup(block.start().assert_not_called)

    def form(self, title, **changes):
        return {
            "title": title, "summary": "Estimate, draw and explain with a partner.",
            "activity_format": "whiteboard", "students": "Pairs of students",
            "learning_objective": "Explain equivalent fractions using equal parts.",
            "language_focus": "Maths", "materials": "Whiteboard & two markers",
            "steps": "Draw two equal rectangles.\nAsk pairs to shade the same amount in different ways.",
            "prompts": "Show 2/4 and 1/2. Are the shaded areas equal?",
            "scoring": "Both areas cover one half. Give a point for explaining why.",
            "duration_minutes": "15", "prep_minutes": "0",
            "licence_id": str(self.fx.licence), "ownership_attested": "1",
            "action": "publish", **changes,
        }

    def row(self, title):
        with self.fx.db() as db:
            item = self.fx.one(db, """SELECT g.*,v.runtime_type,v.external_url FROM games g
                JOIN game_versions v ON g.id=v.game_id AND g.current_version=v.version_number
                WHERE g.title=?""", (title,))
        return dict(item) if item else None

    def create(self, title, **changes):
        self.fx.post(self.fx.owner, NEW, self.form(title, **changes), REDIRECT)
        item = self.row(title)
        self.assertIsNotNone(item)
        self.assertEqual(item["creation_type"], "paper")
        self.assertEqual(item["owner_id"], self.fx.ids["creator"])
        self.assertFalse(item["external_url"])
        self.assertNotIn(item["runtime_type"], ("external_launch", "external_embed"))
        return item

    @staticmethod
    def edit_path(item):
        return f"/dashboard/activities/{item['id']}/edit"

    def update(self, item, **changes):
        data = self.form(item["title"], version=str(item["current_version"]), **changes)
        self.fx.post(self.fx.owner, self.edit_path(item), data, REDIRECT)
        return self.row(item["title"])

    def public(self, path):
        with self.fx.get(self.fx.guest, path) as response:
            self.assertEqual(response.status_code, 200, path)
            return response.get_json()

    def catalogue(self, query=""):
        result = self.public("/api/library/catalogue?type=paper" + query)
        self.assertTrue(all(row["creation_type"] == "paper" for row in result["games"]))
        return {row["slug"] for row in result["games"]}

    def hidden(self, item):
        self.assertNotIn(item["slug"], self.catalogue())
        for viewer in (self.fx.guest, self.fx.other):
            for path in ("/games/{}", "/games/{}/play", "/api/library/game/{}", "/api/studio/game/{}"):
                with self.fx.get(viewer, path.format(item["slug"])) as page:
                    self.assertEqual(page.status_code, 404, path)
                    self.assertNotIn(b"shaded areas", page.data)

    def test_activity_label_payloads(self):
        import json
        import re
        from app.i18n import LOCALES
        from app.services.paper_copy import _BROWSE, browse_copy
        def embedded(path):
            # Catalogue navigation may redirect to add its discovery seed.
            with self.fx.guest.get(path, base_url=quarantine_test.ORIGIN, follow_redirects=True) as page:
                self.assertEqual(page.status_code, 200)
                raw = re.search(r'id="paper-labels">([^<]+)</script>', page.get_data(as_text=True))
                self.assertIsNotNone(raw)
                return json.loads(raw[1])
        switchable = embedded("/games?type=paper&lang=es")
        raw = str(browse_copy())
        self.assertLess(len(raw.encode()), len(json.dumps(switchable).encode()))
        self.assertFalse(any(c in raw for c in "<>&"))
        self.assertEqual(len(switchable), len(_BROWSE))
        for code in LOCALES:
            native = embedded("/login?lang=" + code)
            self.assertEqual(set(native), set(switchable))
            for key, row in switchable.items():
                expected = key if code == "en" else _BROWSE[key][code]
                self.assertEqual(row[code], expected)
                self.assertEqual(native[key], {code: expected})

    def test_public_text_and_filters(self):
        item = self.create("Equal Areas Relay")
        second = self.create("Folding Relay", activity_format="paper")
        self.assertEqual(item["status"], "published")
        self.assertEqual(item["classroom_mode"], "whiteboard")
        self.assertIn(item["slug"], self.catalogue())
        self.assertIn(second["slug"], self.catalogue())
        self.assertNotIn(self.fx.control["slug"], self.catalogue())
        matching = self.catalogue("&mode=whiteboard&q=Relay")
        self.assertEqual(matching, {item["slug"]})
        self.assertEqual(self.catalogue("&mode=paper&q=Relay"), {second["slug"]})
        data = self.public(f"/api/library/game/{item['slug']}")
        self.assertFalse(data.get("external"))
        self.assertIsInstance(data["paper"], dict)
        with self.fx.get(self.fx.guest, f"/games/{item['slug']}") as page:
            self.assertEqual(page.status_code, 200)
            lesson = MainText()
            lesson.feed(page.get_data(as_text=True))
        expected = self.form(item["title"])
        for field in ("title", "learning_objective", "students", "materials", "steps", "prompts", "scoring"):
            for line in expected[field].splitlines():
                self.assertIn(line, lesson.text(), field)

    def test_drafts_and_on_site_only(self):
        fx = self.fx
        title = "Spring Data Exercise"
        fx.post(fx.owner, NEW, {"title": title, "licence_id": str(fx.licence), "action": "draft"}, REDIRECT)
        draft = self.row(title)
        self.hidden(draft)
        fx.post(fx.admin, f"/admin/games/{draft['id']}/status", {"status": "published"}, 409)
        self.hidden(draft)
        for extra in ({"ingest_path": "external"}, {"html": "<b>content</b>"},
                      {"external_url": "https://example.org/lesson"}, {"runtime_type": "external_launch"}):
            fx.post(fx.owner, self.edit_path(draft), self.form(title, version="1", **extra), INVALID)
        self.assertEqual(self.row(title)["current_version"], 1)
        item = self.update(draft, prompts="Use this data: 3 < 5 and 8 > 4. Give another example.")
        self.assertEqual(item["status"], "published")
        self.assertIn(item["slug"], self.catalogue())
        from app.services import automatic_screenshots
        with fx.db() as db:
            self.assertNotIn(item["id"], [row["id"] for row in automatic_screenshots._queue_games(db)])
        with fx.get(fx.owner, f"/dashboard/games/{item['id']}/screenshot") as page:
            self.assertEqual(page.status_code, 404)
        ordinary = self.public("/api/library/catalogue")
        self.assertNotIn(item["slug"], {x["slug"] for x in ordinary["games"]})
        profile = self.public("/api/library/creators/creator?type=paper")
        self.assertIn(item["slug"], {x["slug"] for x in profile["games"]})
        with fx.get(fx.guest, "/games/" + item["slug"]) as page:
            self.assertIn(b"3 &lt; 5 and 8 &gt; 4", page.data)
        with fx.get(fx.owner, f"/edit/{item['slug']}") as response:
            self.assertEqual(response.status_code, 302)
            self.assertIn(self.edit_path(item), response.headers["Location"])

    def test_draft_edit_publish_unpublish(self):
        draft = self.create("Fraction Trail", action="draft", ownership_attested="")
        self.assertEqual(draft["status"], "draft")
        self.hidden(draft)
        with self.fx.get(self.fx.owner, self.edit_path(draft)) as editor:
            self.assertEqual(editor.status_code, 200)
            self.assertIn(b"shaded areas", editor.data)
        question = "Which area is larger, one half or three quarters?"
        saved = self.update(draft, action="save", prompts=question)
        self.assertEqual(saved["status"], "draft")
        self.hidden(saved)
        with self.fx.get(self.fx.owner, self.edit_path(saved)) as editor:
            self.assertIn(question.encode(), editor.data)
        item = self.update(saved, prompts=question)
        self.assertEqual(item["status"], "published")
        updated = self.update(item, action="save", prompts="Compare one third and two thirds.")
        self.assertEqual(updated["status"], "published")
        self.assertGreater(updated["current_version"], item["current_version"])
        self.assertEqual(updated["slug"], draft["slug"])
        old_form = self.form(item["title"], version=str(item["current_version"]), action="save")
        self.fx.post(self.fx.owner, self.edit_path(item), old_form, (200, 302, 303, 400, 409, 422))
        self.assertEqual(self.row(item["title"])["current_version"], updated["current_version"])
        data = self.public(f"/api/library/game/{item['slug']}")
        self.assertIn("Compare one third and two thirds.", str(data["paper"]))
        self.assertNotIn(question, str(data["paper"]))
        withdrawn = self.update(updated, action="unpublish", ownership_attested="")
        self.assertEqual(withdrawn["status"], "unpublished")
        self.hidden(withdrawn)

    def test_form_access_and_rights(self):
        fx = self.fx
        with fx.get(fx.guest, NEW) as page:
            self.assertIn(page.status_code, (302, 303, 401, 403))
        with fx.get(fx.owner, NEW) as page:
            self.assertEqual(page.status_code, 200)
            for field in ("materials", "prompts", "steps", "scoring", "activity_format"):
                self.assertIn(f'name="{field}"'.encode(), page.data)
            self.assertNotIn(b'name="external_url"', page.data)
        data = self.form("Newtown Shares")
        fx.post(fx.owner, NEW, data, 400, csrf=False)
        fx.post(fx.owner, NEW, {**data, "ownership_attested": ""}, INVALID)
        self.assertIsNone(self.row(data["title"]))
        item = self.create(data["title"])
        edit = self.edit_path(item)
        proposed = {**data, "version": str(item["current_version"]), "steps": "Compare the rectangles and write an explanation."}
        with fx.get(fx.other, edit) as denied:
            self.assertIn(denied.status_code, (403, 404))
        fx.post(fx.other, edit, proposed, (403, 404))
        fx.post(fx.owner, edit, {**proposed, "ownership_attested": ""}, INVALID)
        fx.post(fx.owner, edit, {**proposed, "prompts": "Use https://example.org/questions"}, INVALID)
        self.assertEqual(self.row(item["title"])["current_version"], item["current_version"])

    def test_complete_activity_required(self):
        fields = ("learning_objective", "students", "materials", "steps", "prompts", "scoring")
        invalid = [(name, "  ") for name in fields] + [
            ("activity_format", "external"), ("prep_minutes", "-1"), ("duration_minutes", "0"),
            ("duration_minutes", "601"), ("steps", "See elsewhere."), ("prompts", "None"),
            ("prompts", "Visit https://example.org/exercise for all of the questions."),
            ("steps", "Find the full set of instructions at www.example.org/quiz."),
            ("summary", "All details at https://example.org/quiz"),
        ]
        for i, (field, value) in enumerate(invalid):
            with self.subTest(field=field, value=value):
                title = f"Incomplete Paper Lesson {i}"
                self.fx.post(self.fx.owner, NEW, self.form(title, **{field: value}), INVALID)
                self.assertIsNone(self.row(title))

    def test_other_upload_forms_cannot_bypass_activity_rules(self):
        fx = self.fx
        other_form = {
            "creation_type": "paper", "title": "Empty Paper Shell", "action": "publish",
            "licence_id": str(fx.licence), "ownership_attested": "1",
            "ingest_path": "external", "runtime_type": "external_launch",
            "external_url": "https://project.vercel.app/",
        }
        denied = (200, 302, 303, 400, 403, 404, 409, 422)
        fx.post(fx.owner, "/dashboard/games/new", other_form, denied)
        self.assertIsNone(self.row(other_form["title"]))
        game = fx.control
        fx.post(fx.owner, f"/dashboard/games/{game['id']}/edit",
                {**other_form, "title": game["title"]}, denied)
        self.assertEqual(self.row(game["title"])["creation_type"], "game")
        activity = self.create("Stable Fractions")
        fx.post(fx.owner, f"/dashboard/games/{activity['id']}/edit",
                {**other_form, "title": activity["title"], "action": "replace_code"}, denied)
        same = self.row(activity["title"])
        self.assertEqual(same["current_version"], activity["current_version"])
        self.assertFalse(same["external_url"])

    def test_quarantine_prevents_reading_and_editing(self):
        fx = self.fx
        item = self.create("Marker Turnaround")
        fx.post(fx.admin, f"/admin/games/{item['id']}/status", {
            "moderation": "quarantine", "serial": item["status_serial"], "version": item["current_version"],
        })
        self.hidden(item)
        with fx.get(fx.owner, self.edit_path(item)) as denied:
            self.assertIn(denied.status_code, (403, 404))
        fx.post(fx.owner, self.edit_path(item), self.form(item["title"], version=str(item["current_version"])),
                (403, 404))
        self.assertEqual(self.row(item["title"])["status"], "quarantined")


def load_tests(loader, tests, pattern):
    # The clean installer requires each app in a fresh process during discovery.
    if not pattern or __name__ == "__main__":
        return tests

    def isolated_paper_suite():
        subprocess.run([sys.executable, "-B", __file__], check=True, timeout=90)

    return unittest.TestSuite([unittest.FunctionTestCase(isolated_paper_suite)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
