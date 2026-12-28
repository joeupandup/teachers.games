"""Games of other websites: links from sixteen services, and playing inside our page (28 Dec 2026).

Run with the portal's Python and -B. Made-up teachers and addresses in a temporary folder, no server and no network:
the site only compares an address with the services it knows and never opens it.
"""
import unittest
from unittest.mock import patch
from urllib.parse import quote

if __package__:
    from . import quarantine_test
else:
    import quarantine_test

ID = "0b1c2d3e-aaaa-4bbb-8ccc-0123456789ab"
# (service, address, the game plays inside our page)
PUBLISHED = (
    ("Lovable", "https://owl-count.lovable.app/", True), ("Lovable", "https://owl-count.lovable.app/play/level-1", True),
    ("Base44", "https://owl-count-1a2b3c4d.base44.app/", True), ("Bolt", "https://owl-count-k4z8.bolt.host/", True),
    ("Replit", "https://owl-count.replit.app/", True), ("Google AI Studio", "https://owl-count.ai.studio/", True),
    ("Google Cloud Run", "https://owl-count-nmwigfcu2a-ts.a.run.app/", True),
    ("Google Cloud Run", "https://owl-count-1234567890.us-west1.run.app/", True),
    ("YouWare", "https://owlcount7.youware.app/", True), ("Websim", "https://owl-count--teacher.on.websim.com/", True),
    ("Websim", "https://websim.com/@teacher/owl_count", False),
    ("Netlify", "https://owl-count.netlify.app/", True), ("Netlify", "https://owl-count.netlify.app/games/owl.html", True),
    ("Cloudflare", "https://owl-count.pages.dev/", True), ("Cloudflare", "https://1a2b3c4d.owl-count.pages.dev/", True),
    ("Cloudflare", "https://owl-count.teacher.workers.dev/", True), ("tiiny.host", "https://owl-count.tiiny.site/", True),
    ("GitHub Pages", "https://teacher.github.io/owl-count/", True), ("GitHub Pages", "https://teacher.github.io/", True),
    ("EdgeOne Pages", "https://owl-count.edgeone.app/", True), ("EdgeOne Pages", "https://owl-count.edgeone.dev/", True),
    ("Vercel", "https://owl-count.vercel.app/", True), ("ChatGPT", "https://owl-count.teacher.chatgpt.site/", True),
    ("ChatGPT", "https://owl-count.chatgpt.site/", True),
    ("ChatGPT", "https://chatgpt.com/canvas/shared/0123456789abcdef0123456789abcdef", False),
    ("Claude", f"https://claude.ai/public/artifacts/{ID}", False), ("Claude", f"https://claude.ai/code/artifact/{ID}", False),
    ("Claude", f"https://claude.site/artifacts/{ID}", False), ("Claude", f"https://claude.site/public/artifacts/{ID}/embed", True),
    ("Gemini", "https://gemini.google.com/share/0123456789ab", False), ("Gemini", "https://g.co/gemini/share/0123456789ab", False),
    ("Canva", "https://owl-count.my.canva.site/", False),
)
WORKSHOP = (
    ("Lovable", f"https://lovable.dev/projects/{ID}"), ("Lovable", f"https://id-preview--{ID}.lovable.app/"),
    ("Lovable", f"https://{ID}.lovableproject.com/"), ("Base44", "https://app.base44.com/apps/68a1b2/editor/preview"),
    ("Bolt", "https://bolt.new/~/sb1-abcdef"), ("Replit", "https://replit.com/@teacher/Owl-Count"),
    ("Replit", "https://0a1b-00-abc.picard.replit.dev/"), ("Google AI Studio", "https://aistudio.google.com/apps/drive/1abc"),
    ("Google AI Studio", "https://ai.studio/apps/drive/1abc"), ("Google AI Studio", "https://ais-dev-abc123-456.us-west2.run.app/"),
    ("Netlify", "https://app.netlify.com/sites/owl-count/overview"), ("Cloudflare", "https://dash.cloudflare.com/123/pages"),
    ("tiiny.host", "https://tiiny.host/manage"), ("GitHub Pages", "https://github.com/teacher/owl-count"),
    ("EdgeOne Pages", "https://owl-count-1a2b.edgeone.app/?eo_token=abc&eo_time=1"), ("Vercel", "https://vercel.com/teacher/owl-count"),
    ("v0", "https://v0.app/chat/owl-count-abc"), ("Claude", f"https://claude.ai/chat/{ID}"),
    ("ChatGPT", "https://chatgpt.com/c/68a1b2c3"), ("Gemini", "https://gemini.google.com/app/0123456789ab"),
)
# A person looks at these first: other websites, and addresses that only look like one of the services.
REVIEW = (
    "https://school.example.org/owls", "https://owl-count.vercel.app.example.org/", "https://claude.ai/",
    "https://owl-count.vercel.app/?redirect=https%3A%2F%2Fexample.org%2F", "https://www.lovable.app/", "https://lovable.app/",
    "https://docs.netlify.app/", "https://xn--80ak6aa92e.netlify.app/", "https://a.b.lovable.app/", "https://a.b.c.chatgpt.site/",
    "https://owl-count.run.app/", "https://ais-pre-abc-1.us-west2.run.app/", "https://owl-count.lovable.app/login",
    "https://owl-count.lovable.app/admin/users", "https://owl-count.lovable.app/%E9%81%8A", "https://owl-count.netlify.app/a/b/c/d/e/f",
    "https://websim.com/", "https://github.io/", "https://notlovable.app/", "https://owl-count.lovable.app.evil.example/",
)
FRAME = {"Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "same-origin"}


class OutsideGamesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = quarantine_test.QuarantineTest()
        cls.addClassCleanup(cls.fixture.doCleanups)
        cls.fixture.setUp()
        for target in ("socket.getaddrinfo", "socket.socket.connect"):
            blocked = patch(target, side_effect=AssertionError("The site must never open a teacher's link"))
            cls.addClassCleanup(blocked.stop)
            blocked.start()

    def get(self, client, path, headers=None):
        return client.get(path, base_url=quarantine_test.ORIGIN, headers=headers)

    def fields(self, title, url, runtime="external_embed"):
        return {"title": title, "summary": "Demo classroom activity", "licence_id": str(self.fixture.licence),
                "action": "publish", "ownership_attested": "1", "ingest_path": "external", "external_url": url,
                "runtime_type": runtime}

    def publish(self, title, url):
        fx = self.fixture
        fx.post(fx.owner, "/dashboard/games/new", self.fields(title, url))
        with fx.db() as db:
            return dict(fx.one(db, """SELECT g.*, v.external_url, v.runtime_type FROM games g JOIN game_versions v
                                ON v.game_id=g.id AND v.version_number=g.current_version WHERE g.title=?""", (title,)))

    def test_every_service(self):
        from app.services import link_services, link_review
        for name, url, inside in PUBLISHED:
            with self.subTest(url=url):
                service = link_services.published(url)
                self.assertIsNotNone(service)
                self.assertEqual((service.name, service.inside), (name, inside))
                self.assertIsNone(link_services.workshop(url))
                self.assertTrue(link_review.published_project(url))
                self.assertEqual(link_services.may_play_inside(url), inside)
        for name, url in WORKSHOP:
            with self.subTest(url=url):
                self.assertEqual(link_services.workshop(url).name, name)
                self.assertFalse(link_review.published_project(url))
        for url in REVIEW:
            with self.subTest(url=url):
                self.assertIsNone(link_services.workshop(url))
                self.assertFalse(link_review.published_project(url))
        self.assertEqual(len(link_services.names()), 17)

    def test_websim_page_becomes_the_game(self):
        from app.services.link_services import playable
        self.assertEqual(playable("https://websim.com/@Teacher/Owl-Count"), "https://owl-count--teacher.on.websim.com/")
        for same in ("https://websim.com/@teacher/owl_count", "https://websim.com/@teacher/owl-count?v=2",
                     "https://owl-count.lovable.app/", f"https://websim.com/@teacher/{'a' * 60}"):
            self.assertEqual(playable(same), same)
        game = self.publish("Websim Owls", "https://websim.com/@Teacher/Owl-Count")
        self.assertEqual((game["external_url"], game["runtime_type"], game["status"]),
                         ("https://owl-count--teacher.on.websim.com/", "external_embed", "published"))

    def test_game_that_plays_inside(self):
        fx = self.fixture
        game = self.publish("Owl Count", "https://owl-count.lovable.app/")
        self.assertEqual(game["status"], "published")
        for client in (fx.guest, fx.other, fx.owner):
            with self.get(client, f"/games/{game['slug']}/inside", headers=FRAME) as page:
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page.headers["Content-Security-Policy"],
                                 "default-src 'none'; style-src 'self'; frame-src https://owl-count.lovable.app; "
                                 "frame-ancestors 'self'; base-uri 'none'; object-src 'none'; form-action 'none'")
                self.assertEqual(page.headers["X-Frame-Options"], "SAMEORIGIN")
                self.assertEqual(page.headers["Referrer-Policy"], "no-referrer")
                self.assertIn("no-store", page.headers["Cache-Control"])
                self.assertIn(b'src="https://owl-count.lovable.app/"', page.data)
                self.assertIn(b'sandbox="allow-scripts allow-same-origin allow-forms allow-pointer-lock"', page.data)
                self.assertNotIn(b"<script", page.data)
        # By itself it would show another website under our address.
        with self.get(fx.guest, f"/games/{game['slug']}/inside", headers={"Sec-Fetch-Dest": "document"}) as page:
            self.assertEqual((page.status_code, page.headers["Location"]), (302, f"/games/{game['slug']}"))
        with self.get(fx.guest, f"/games/{game['slug']}/play?go=1") as page:
            self.assertEqual(page.status_code, 200)
            self.assertIn(f'data-inside data-src="/games/{game["slug"]}/inside"'.encode(), page.data)
            self.assertIn("frame-src 'self';", page.headers["Content-Security-Policy"])
        with self.get(fx.guest, f"/games/{game['slug']}/play?go=out&url=https://elsewhere.example/") as page:
            self.assertEqual((page.status_code, page.headers["Location"]), (302, "https://owl-count.lovable.app/"))
        with self.get(fx.guest, f"/api/library/game/{game['slug']}") as page:
            self.assertTrue(page.get_json()["external"]["inside"])
        with self.get(fx.guest, "/api/library/catalogue") as page:
            card = next(card for card in page.get_json()["games"] if card["slug"] == game["slug"])
            self.assertIs(card["external"], True)
            self.assertIs(card["inside"], True)
            self.assertNotIn(b"lovable.app", page.data)

    def test_service_that_refuses_frames(self):
        fx = self.fixture
        for title, url in (("Paper Boats", f"https://claude.ai/public/artifacts/{ID}"),
                           ("Paper Kites", "https://gemini.google.com/share/0123456789ab")):
            game = self.publish(title, url)
            self.assertEqual((game["runtime_type"], game["status"]), ("external_launch", "published"))
            with fx.db() as db:  # an older game that was stored for a frame opens in a new tab as well
                fx.write(db, "UPDATE game_versions SET runtime_type='external_embed' WHERE game_id=?", (game["id"],))
            with self.get(fx.guest, f"/games/{game['slug']}/inside", headers=FRAME) as page:
                self.assertEqual(page.status_code, 404)
            with self.get(fx.guest, f"/games/{game['slug']}/play?go=1") as page:
                self.assertEqual((page.status_code, page.headers["Location"]), (302, url))
            with self.get(fx.guest, f"/api/library/game/{game['slug']}") as page:
                self.assertFalse(page.get_json()["external"]["inside"])

    def test_hidden_game_has_no_inside_page(self):
        fx = self.fixture
        waiting = self.publish("School Owls", "https://school.example.org/owls")
        self.assertEqual(waiting["status"], "pending_review")
        for client in (fx.guest, fx.other, fx.owner):
            with self.get(client, f"/games/{waiting['slug']}/inside", headers=FRAME) as page:
                self.assertEqual(page.status_code, 404)
        game = self.publish("Copper Owls", "https://copper-owls.lovable.app/")
        fx.post(fx.admin, f"/admin/games/{game['id']}/status", {
            "moderation": "quarantine", "serial": game["status_serial"], "version": game["current_version"]})
        for path in ("inside", "play?go=out"):
            with self.get(fx.guest, f"/games/{game['slug']}/{path}", headers=FRAME) as page:
                self.assertEqual(page.status_code, 404)
                self.assertNotIn("Location", page.headers)

    def test_workshop_link_is_refused_with_words(self):
        fx = self.fixture
        with self.get(fx.other, "/api/studio/state") as state:
            csrf = state.get_json()["csrf"]
        form = {**self.fields("Half Done", "https://aistudio.google.com/apps/drive/1abc"), "csrf_token": csrf}
        for language, words in (("en", b"Publish the game in Google AI Studio, then paste the address it gives you. "
                                       b"It looks like this: my-game.ai.studio"),
                                ("zh-TW", "請先在 Google AI Studio 發布遊戲".encode())):
            with fx.other.post("/dashboard/games/new?lang=" + language, base_url=quarantine_test.ORIGIN, data=form) as page:
                self.assertEqual(page.status_code, 200)
                self.assertIn(words, page.data)
        with fx.db() as db:
            self.assertIsNone(fx.one(db, "SELECT id FROM games WHERE title='Half Done'"))

    def test_the_form_asks_about_a_link(self):
        fx = self.fixture
        ask = lambda client, url: self.get(client, "/api/studio/link?url=" + quote(url, safe=""))
        with ask(fx.guest, "https://owl-count.lovable.app/") as page:
            self.assertEqual(page.status_code, 401)
        with self.get(fx.owner, "/api/library/link?url=x") as page:
            self.assertEqual(page.status_code, 404)
        for url, answer in (
            ("https://owl-count.lovable.app/", {"known": True, "service": "Lovable", "inside": True, "claim": False,
                                                "address": "https://owl-count.lovable.app/"}),
            ("https://websim.com/@teacher/owl-count", {"known": True, "service": "Websim", "inside": True, "claim": False,
                                                       "address": "https://owl-count--teacher.on.websim.com/"}),
            (f"https://claude.ai/public/artifacts/{ID}", {"known": True, "service": "Claude", "inside": False, "claim": False,
                                                          "address": f"https://claude.ai/public/artifacts/{ID}"}),
            ("https://replit.com/@teacher/Owl", {"workshop": True, "service": "Replit", "example": "my-game.replit.app"}),
            ("https://school.example.org/", {"known": False}),
        ):
            with ask(fx.owner, url) as page:
                self.assertEqual(page.get_json(), answer, url)
        with ask(fx.owner, "http://school.example.org/") as page:
            self.assertIn("HTTPS", page.get_json()["problem"])

    def test_the_look_before_publishing(self):
        fx = self.fixture
        path = "/dashboard/link-preview?url=" + quote("https://owl-count.lovable.app/", safe="")
        with self.get(fx.owner, path, headers=FRAME) as page:
            self.assertEqual(page.status_code, 200)
            self.assertIn("frame-src https://owl-count.lovable.app; frame-ancestors 'self'", page.headers["Content-Security-Policy"])
        for client, address, headers in (
            (fx.owner, path, {}), (fx.owner, path, {"Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "same-origin"}),
            (fx.owner, path, {"Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "cross-site"}),
            (fx.owner, "/dashboard/link-preview?url=" + quote("https://school.example.org/", safe=""), FRAME),
            (fx.owner, "/dashboard/link-preview?url=" + quote(f"https://claude.ai/public/artifacts/{ID}", safe=""), FRAME),
            (fx.owner, "/dashboard/link-preview?url=" + quote("javascript:alert(1)", safe=""), FRAME),
            (fx.owner, "/dashboard/link-preview", FRAME)):
            with self.get(client, address, headers=headers) as page:
                self.assertEqual(page.status_code, 404, (address, headers))
        with self.get(fx.guest, path, headers=FRAME) as page:
            self.assertEqual(page.status_code, 302)
            self.assertIn("/login", page.headers["Location"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
