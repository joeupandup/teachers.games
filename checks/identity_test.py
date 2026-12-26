"""Browser identity, public share metadata and cover withdrawal on an isolated clean app."""
from html.parser import HTMLParser
from io import BytesIO
import json
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from flask import Response
from PIL import Image
if __package__:
    from . import quarantine_test, paper_test
else:
    import quarantine_test, paper_test

ORIGIN = quarantine_test.ORIGIN


class Head(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.links, self.tags = [], {}
        self.feed(response.get_data(as_text=True).split("</head>", 1)[0])

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "link":
            self.links.append(values)
        if tag == "meta":
            key = values.get("property") or values.get("name", "")
            if key.startswith(("og:", "twitter:")):
                assert key not in self.tags, key
                self.tags[key] = values["content"]


class IdentityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = quarantine_test.QuarantineTest()
        cls.addClassCleanup(cls.fx.doCleanups)
        cls.fx.setUp()
        from app.routes import identity
        cls.identity = identity

    def get(self, path, client=None, **kw):
        return (client or self.fx.guest).get(path, base_url=ORIGIN, **kw)

    def card(self, path, client=None):
        with self.get(path, client, follow_redirects=True) as page:
            self.assertEqual(page.status_code, 200, path)
            head = Head(page)
            self.assertIn("/favicon.svg", [l["href"] for l in head.links if l.get("rel") == "icon"])
            self.assertEqual(page.headers["X-Robots-Tag"], "noindex, nofollow")
        tags = head.tags
        for key in ("title", "description", "image", "image:alt"):
            self.assertTrue(tags["og:" + key], path)
            self.assertEqual(tags["og:" + key], tags["twitter:" + key])
        self.assertEqual(tags["twitter:card"], "summary_large_image")
        self.assertEqual(tags["og:image:type"], "image/jpeg")
        self.assertEqual((tags["og:image:width"], tags["og:image:height"]), ("1200", "630"))
        self.assertTrue(tags["og:image"].startswith(ORIGIN + "/"))
        self.assertTrue(tags["og:url"].startswith(ORIGIN + "/"))
        self.assertNotIn("PRIVATE", str(tags))
        self.assertNotIn("PRIVATE", tags["og:url"])
        return tags

    def test_release_identity(self):
        for path in ("/health", "/health/ready"):
            with self.get(path) as result:
                self.assertEqual(result.status_code, 200)
                self.assertTrue(result.json["ok"])
                self.assertEqual(result.json["version"], "3.5.2")

    def test_tab_bookmark_icons_and_manifest(self):
        visitor = self.fx.admin
        for path, (_, kind) in self.identity.FILES.items():
            with self.subTest(path=path), self.get(path, visitor) as res:
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.mimetype, kind)
                self.assertNotIn("Set-Cookie", res.headers)
                self.assertNotIn("Cookie", res.headers.get("Vary", ""))
                self.assertIn("public", res.headers["Cache-Control"])
                if path == "/favicon.ico":
                    with Image.open(BytesIO(res.data)) as icon:
                        self.assertEqual(icon.ico.sizes(), {(16, 16), (32, 32), (48, 48)})
                        for size in icon.ico.sizes():
                            self.assertIsNotNone(icon.ico.getimage(size).getbbox())
                if "apple-" in path:
                    with Image.open(BytesIO(res.data)) as icon:
                        self.assertEqual(icon.size, (180, 180))
                        self.assertNotIn("transparency", icon.info)
                if path == "/site.webmanifest":
                    manifest = json.loads(res.data)
                with self.get(path, visitor, headers={"If-None-Match": res.headers["ETag"]}) as again:
                    self.assertEqual(again.status_code, 304)
                    self.assertNotIn("Set-Cookie", again.headers)
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual(manifest["name"], "Teachers.games")
        self.assertEqual({x["purpose"] for x in manifest["icons"]}, {"any", "maskable"})
        for icon in manifest["icons"]:
            with self.get(icon["src"]) as res, Image.open(BytesIO(res.data)) as img:
                self.assertEqual(img.size, tuple(map(int, icon["sizes"].split("x"))))

    def test_languages_native_pages_and_query_privacy(self):
        from app.i18n import LOCALES
        self.assertEqual(set(LOCALES), set(self.identity.WELL_TEXT))
        for lang in LOCALES:
            with self.subTest(locale=lang):
                card = self.card("/?lang=" + lang + "&token=PRIVATE&next=PRIVATE&q=PRIVATE")
                self.assertEqual(card["og:locale"], self.identity.LOCALES[lang])
                self.assertEqual(card["og:url"], ORIGIN + "/?lang=" + lang)
                self.assertTrue(card["og:image"].endswith("/teachers-games.jpg"))
                self.assertIn("Teachers.games", card["og:title"])
        for path in ("/about", "/ludusbench", "/ludusbench/how-it-works", "/how-it-works",
                     "/teachers/creator", "/@creator", "/teachers/creator?classic=1",
                     "/make-a-game", "/for-creators", "/collections", "/games?sort=newest",
                     "/games?type=paper&sort=newest&seed=PRIVATE", "/recipes"):
            with self.subTest(path=path):
                card = self.card(path)
                expected = "ludusbench.jpg" if "ludusbench" in path else "teachers-games.jpg"
                self.assertTrue(card["og:image"].endswith(expected))
                if "paper" in path:
                    self.assertIn("type=paper", card["og:url"])
        with patch.object(self.identity.config, "PUBLIC_BASE_URL", "https://teachersgames.org"):
            with self.get("/?lang=en&token=PRIVATE") as page:
                tags = Head(page).tags
                self.assertEqual(tags["og:image:secure_url"], tags["og:image"])
                self.assertTrue(tags["og:image"].startswith("https://teachersgames.org/"))
                self.assertNotIn("PRIVATE", str(tags))

    def test_a_shared_activity_in_the_well_has_its_own_title(self):
        # This app has no compiled world, so only the head of its page is made here.
        titles = self.identity._well_titles()["titles"]
        for place, activity in (("sunflowers", "farm.food"), ("beehive", "hive.honey"),
                                ("mathmarket", "maths.scale"), ("mathmarket", "maths.stall"),
                                ("alexandria", "write.desk"), ("nightmarket", "market.fair"),
                                ("nightmarket", "market.stories"), ("lab", "lab.tests"), ("lab", "lab.cook"),
                                ("giza", "giza.build"), ("moon", "moon.rover")):
            name = activity.partition(".")[2]
            for lang, words in titles.items():
                with self.subTest(activity=activity, locale=lang):
                    path = f"/game-well/?lang={lang}&at=place:{place}&activity={name}&token=PRIVATE"
                    with self.fx.app.test_request_context(path, base_url=ORIGIN):
                        page = Response(self.identity.well_head("index.html", b"<title></title></head>"))
                    tags = Head(page).tags
                    self.assertTrue(tags["og:title"].startswith(words[activity] + " · "), tags["og:title"])
                    self.assertTrue(tags["og:url"].endswith("&activity=" + name), tags["og:url"])
                    self.assertNotIn("PRIVATE", str(tags))

    def test_public_paper_has_no_external_image(self):
        paper = paper_test.PaperTest()
        paper.fx = self.fx
        row = paper.create("Pairs and fraction drawings")
        original = self.identity.get_db
        # Rendering the native paper page cannot consume a second pool slot.
        with patch.object(self.identity, "get_db", side_effect=AssertionError("nested DB")):
            card = self.card("/games/" + row["slug"])
        self.assertIs(self.identity.get_db, original)
        self.assertIn(row["title"], card["og:title"])
        self.assertTrue(card["og:image"].endswith("teachers-games.jpg"))

    def test_starter_page_only_adds_metadata(self):
        from app.services import starter_quizzes
        base = (starter_quizzes.ROOT / "index.html").read_bytes()
        path = "/starter-quizzes/cbg-quiz/"
        self.card(path)
        with self.get(path) as hosted:
            before, style, rest = base.partition(b"<style>")
            self.assertTrue(hosted.data.startswith(before))
            self.assertTrue(hosted.data.endswith(style + rest))
            self.assertIn(b'property="og:image"', hosted.data[:4096])
            self.assertNotIn(b'rel="manifest"', hosted.data)
            self.assertIn("script-src 'sha256-", hosted.headers["Content-Security-Policy"])
        self.assertEqual((starter_quizzes.ROOT / "index.html").read_bytes(), base)

    def test_no_personal_metadata(self):
        for path, client in (("/login", self.fx.guest), ("/admin", self.fx.admin),
                             ("/dashboard", self.fx.owner), ("/dashboard/games/new", self.fx.owner),
                             ("/ludusbench/submit", self.fx.owner), ("/page-does-not-exist", self.fx.guest)):
            with self.subTest(path=path), self.get(path, client, follow_redirects=True) as page:
                head = Head(page)
                self.assertFalse(head.tags)
                self.assertTrue(any(l.get("rel") == "apple-touch-icon" for l in head.links))

    def test_preview_reads_are_not_plays(self):
        slug = self.fx.slug
        before = self.fx.current()["play_count"]
        path = "/games/" + slug + "/play"
        with self.fx.guest.head(path, base_url=ORIGIN) as res:
            self.assertEqual(res.status_code, 200)
        for agent in ("Twitterbot/1.0", "facebookexternalhit/1.1", "Slackbot-LinkExpanding 1.0", "WhatsApp/2.23"):
            with self.get(path, headers={"User-Agent": agent}) as res:
                self.assertEqual(Head(res).tags["og:url"], ORIGIN + "/games/" + slug)
        self.assertEqual(self.fx.current()["play_count"], before)
        with self.get(path, headers={"Sec-Fetch-Mode": "navigate"}) as player:
            self.assertEqual(player.status_code, 200)
        self.assertEqual(self.fx.current()["play_count"], before + 1)

    def test_discovery_stays_closed_for_search(self):
        with self.get("/robots.txt") as res:
            sharing, general = res.get_data(as_text=True).strip().split("\n\n")
        self.assertEqual(general, "User-agent: *\nDisallow: /")
        self.assertIn("User-agent: Twitterbot\n", sharing)
        self.assertIn("Allow: /share/games/", sharing)
        self.assertNotIn("Allow: /admin", sharing)
        self.assertNotIn("Allow: /ludusbench/results", sharing)
        self.assertNotIn("Googlebot", sharing)
        with self.get("/sitemap.xml") as closed:
            self.assertEqual(closed.status_code, 404)

    def test_screenshot_labels_validation_and_quarantine(self):
        fx = self.fx
        game = fx.upload("Orchard game")
        slug, num = game["slug"], game["current_version"]
        path = "/games/" + slug
        self.assertTrue(self.card(path)["og:image"].endswith("teachers-games.jpg"))
        # Synthetic content is stored only inside this disposable instance.
        key = "games/" + game["public_id"] + "/test-cover.png"
        cover = fx.root / "storage" / key
        Image.new("RGB", (420, 630), "#f61852").save(cover)
        with fx.db() as db:
            fx.write(db, "UPDATE games SET title=?, summary=?, thumbnail_path=? WHERE id=?",
                     ('Which "fruit" & what colour?', 'Pair up <choose> & play.', key, game["id"]))
        tags = self.card(path + "?token=PRIVATE&lang=en")
        self.assertIn('Which "fruit" & what colour?', tags["og:title"])
        self.assertEqual(tags["og:description"], 'Pair up <choose> & play.')
        image = urlsplit(tags["og:image"]).path
        self.assertEqual(image, f"/share/games/{slug}/v{num}.jpg")
        with self.get(image, fx.admin) as rendered:
            self.assertEqual(rendered.status_code, 200)
            self.assertNotIn("Set-Cookie", rendered.headers)
            self.assertEqual(rendered.headers["Cache-Control"], "private, no-cache, must-revalidate")
            with Image.open(BytesIO(rendered.data)) as photo:
                self.assertEqual(photo.size, (1200, 630))
                self.assertEqual(photo.format, "JPEG")
                self.assertGreater(photo.getpixel((600, 345))[0], 230)
                self.assertLess(photo.getpixel((410, 345))[0], 60)
            etag = {"If-None-Match": rendered.headers["ETag"]}
        with self.get(image, headers=etag) as unchanged:
            self.assertEqual(unchanged.status_code, 304)
        with self.get(image.replace("/v1.", "/v2.")) as future:
            self.assertEqual(future.status_code, 404)
        cover.write_bytes(b"unreadable image")
        with self.get(image, headers=etag) as fallback:
            self.assertEqual(fallback.status_code, 200)
            self.assertEqual(fallback.data, (self.identity.ROOT / "teachers-games.jpg").read_bytes())
        fx.post(fx.admin, f"/admin/games/{game['id']}/status",
                dict(moderation="quarantine", serial=game["status_serial"], version=num, note="hold"))
        for client in (fx.guest, fx.owner, fx.admin):
            with self.get(image, client, headers=etag) as refused:
                self.assertEqual(refused.status_code, 404)
                self.assertIn("no-store", refused.headers["Cache-Control"])
            with self.get(path, client) as page:
                self.assertFalse(Head(page).tags)


def load_tests(loader, tests, pattern):
    if not pattern or __name__ == "__main__":
        return tests

    def isolated_identity_suite():
        subprocess.run([sys.executable, "-B", __file__], check=True, timeout=120)

    return unittest.TestSuite([unittest.FunctionTestCase(isolated_identity_suite)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
