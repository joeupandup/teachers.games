"""D101 follow-up (27 Nov 2026): no page of the site opens inside a frame unless it names its framers.

A game may send its own frame to any address on the site. WebKit (Safari, and every browser on an iPad) still sends the
teacher's session there: on 27 Nov 2026, with WebKit 2287, the site's signed-in dashboard opened inside a game's frame
and its Sign out form signed the teacher out. So every page of the site refuses every frame: CSP frame-ancestors
'none', and X-Frame-Options DENY for browsers that do not read frame-ancestors. That holds in every browser, old ones
included. The exceptions are named: pages that name their framers themselves say frame-ancestors 'self', the
player's own documents set their own rule (pinned by the player tests), and a redirect shows nothing.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures  # noqa: E402

# Pages that name their framers ('self') themselves; any other value is a failure, and so is a site form on them. With
# this walk's placeholder arguments only the starter quiz answers 200; the lesson wrapper and the listing preview
# answer 404 here and are pinned by request in test_lesson_preview.py and test_publication_queue.py. The terminal
# launch, a POST answer that a frame's navigation cannot reach, also says 'self'.
FRAMED_ON_PURPOSE = {
    "game_lessons.wrapper",    # the lesson preview dialog frames it (lesson-preview.js, lesson-bridge.js)
    "admin.listing_preview",   # the listing review frames the listed game's page (listing_review.html)
    "revival.starter_quiz",    # the owner's starter quiz: static, no session, form-action 'none'
}


def frame_ancestors(response):
    from app.factory import _frame_ancestors
    return _frame_ancestors(response.headers.get("Content-Security-Policy"))


class SitePagesRefuseFramesTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.game = self.fx.create_game()

    def assert_refuses_every_frame(self, response, label):
        self.assertEqual(frame_ancestors(response), "'none'", label)
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY", label)

    def test_every_page_of_the_site_refuses_every_frame(self):
        from app.routes.api_play import player_surface_kind
        clients = {"visitor": self.fx.anon, "teacher": self.fx.owner, "admin": self.fx.login("operator")}
        values = {"slug": self.game["slug"], "username": "creator", "game_id": self.game["id"], "id": self.game["id"]}
        checked, framed = 0, set()
        for rule in sorted(self.fx.app.url_map.iter_rules(), key=lambda rule: rule.rule):
            if "GET" not in rule.methods or rule.endpoint == "static":
                continue
            arguments = {name: values.get(name, 1 if type(converter).__name__ == "IntegerConverter" else "x")
                         for name, converter in rule._converters.items()}
            path = rule.build(arguments, append_unknown=False)[1]
            for who, client in clients.items():
                label = f"{who} GET {path} ({rule.endpoint})"
                with self.subTest(label), client.get(path) as response:
                    if 300 <= response.status_code < 400:
                        continue  # a redirect shows nothing; where it leads is checked as its own page
                    if player_surface_kind(path):
                        self.assertIsNotNone(frame_ancestors(response), label)
                        continue
                    if rule.endpoint in FRAMED_ON_PURPOSE and response.status_code == 200:
                        self.assertEqual(frame_ancestors(response), "'self'", label)
                        self.assertEqual(response.headers.get("X-Frame-Options"), "SAMEORIGIN", label)
                        self.assertIn("form-action 'none'", response.headers["Content-Security-Policy"], label)
                        framed.add(rule.endpoint)
                        continue
                    self.assert_refuses_every_frame(response, label)
                    checked += 1
        self.assertGreater(checked, 150, "the walk must reach the site's pages")
        self.assertIn("revival.starter_quiz", framed, "the walk must reach a page that names its framers")

    def test_the_pages_a_game_could_send_its_frame_to(self):
        teacher = self.fx.owner
        slug = self.game["slug"]
        pages = (
            "/", "/dashboard", "/dashboard/games", "/settings/profile", f"/games/{slug}", f"/games/{slug}/play",
            f"/lessons/play?games={slug}", "/verify-email", "/reset-password", "/api/studio/state",
            "/no-such-page", f"/teachers/creator",
        )
        for path in pages:
            with self.subTest(path=path), teacher.get(path) as response:
                self.assertLess(response.status_code, 500, path)
                self.assertNotIn(response.status_code, (301, 302, 303, 307, 308), path)
                self.assert_refuses_every_frame(response, path)
        with self.fx.login("operator").get("/admin/users") as response:
            self.assertEqual(response.status_code, 200)
            self.assert_refuses_every_frame(response, "/admin/users")
        # A form refused for its token gets the site's 400 page, which refuses frames too.
        with teacher.post("/logout", data={"csrf_token": "wrong"}) as response:
            self.assertEqual(response.status_code, 400)
            self.assert_refuses_every_frame(response, "POST /logout without its token")

    def test_the_players_own_documents_keep_their_rule(self):
        with self.fx.anon.get(f"/play-frame/{self.game['slug']}") as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(frame_ancestors(response), "'self' http://localhost")
            self.assertIsNone(response.headers.get("X-Frame-Options"))

    def test_a_redirect_keeps_what_it_had(self):
        with self.fx.anon.get("/dashboard") as response:
            self.assertEqual(response.status_code, 302)
            self.assertIsNone(frame_ancestors(response))
            self.assertEqual(response.headers.get("X-Frame-Options"), "SAMEORIGIN")


if __name__ == "__main__":
    unittest.main()
