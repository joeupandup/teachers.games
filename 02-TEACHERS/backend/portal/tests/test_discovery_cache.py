"""Public discovery and thumbnail revalidation against synthetic uploads only."""
import base64
import io
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures

NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


def locations(response):
    return [item.text for item in ET.fromstring(response.data).findall(".//s:loc", NS)]


class DiscoveryCacheTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def thumbnail(self):
        game = self.fx.create_game(title="Thumbnail fixture")
        response = self.fx.edit(game, "save", thumbnail=(io.BytesIO(PNG), "cover.png"))
        self.assertEqual(response.status_code, 302)
        return self.fx.game(game["id"]), f'/game-thumb/{game["slug"]}'

    def test_published_image_revalidates_without_downloading_unchanged_bytes(self):
        game, path = self.thumbnail()
        response = self.fx.anon.get(path, buffered=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, PNG)
        self.assertEqual(response.headers["Cache-Control"], "private, no-cache, must-revalidate")
        etag = response.headers["ETag"]
        for headers in ({"If-None-Match": etag}, {"If-Modified-Since": response.headers["Last-Modified"]}):
            cached = self.fx.anon.get(path, buffered=True, headers=headers)
            self.assertEqual(cached.status_code, 304)
            self.assertEqual(cached.data, b"")
            self.assertEqual(cached.headers["Cache-Control"], response.headers["Cache-Control"])
        self.assertEqual(self.fx.anon.get(path, buffered=True, headers={"If-None-Match": '"outdated"'}).status_code, 200)
        head = self.fx.anon.head(path, buffered=True)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.data, b"")
        self.assertIn("no-store", self.fx.anon.get(f'/games/{game["slug"]}').headers["Cache-Control"])

    def test_withdrawal_never_returns_cached_image_and_private_preview_is_not_stored(self):
        game, path = self.thumbnail()
        etag = self.fx.anon.get(path, buffered=True).headers["ETag"]
        self.assertEqual(self.fx.edit(game, "unpublish").status_code, 302)
        headers = {"If-None-Match": etag}
        denied = self.fx.anon.get(path, buffered=True, headers=headers)
        self.assertEqual(denied.status_code, 404)
        self.assertIn("no-store", denied.headers["Cache-Control"])
        preview = self.fx.owner.get(path, buffered=True, headers=headers)
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.data, PNG)
        self.assertIn("no-store", preview.headers["Cache-Control"])
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE games SET status='archived' WHERE id=?", (game["id"],))
        self.assertEqual(self.fx.anon.get(path, buffered=True, headers=headers).status_code, 404)

    def test_changed_or_missing_thumbnail_cannot_reuse_stale_validator(self):
        from app.storage_paths import resolve_under_game

        game, path = self.thumbnail()
        etag = self.fx.anon.get(path, buffered=True).headers["ETag"]
        image_path = resolve_under_game(game["thumbnail_path"], game["public_id"])
        # Change only this synthetic fixture. The validator must notice new bytes.
        image_path.write_bytes(PNG + b"fixture-change")
        response = self.fx.anon.get(path, buffered=True, headers={"If-None-Match": etag})
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.headers["ETag"], etag)
        image_path.unlink()
        response = self.fx.anon.get(path, buffered=True, headers={"If-None-Match": etag})
        self.assertEqual(response.status_code, 404)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_discovery_is_stateless_and_uses_configured_origin(self):
        from app.routes.discovery import public_url

        for path in ("/robots.txt", "/sitemap.xml", "/sitemaps/pages.xml"):
            response = self.fx.anon.get(path + "?lang=ru", base_url="http://hostile.invalid")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertNotIn("Content-Language", response.headers)
            self.assertNotIn("Cookie", response.headers.get("Vary", ""))
            self.assertNotIn(b"hostile.invalid", response.data)
            self.assertEqual(response.data, self.fx.owner.get(path, buffered=True).data)
        robots = self.fx.anon.get("/robots.txt")
        self.assertEqual(robots.mimetype, "text/plain")
        self.assertIn(b"Sitemap: http://localhost/sitemap.xml", robots.data)
        self.assertEqual(self.fx.anon.get("/sitemap.xml").mimetype, "application/xml")
        with mock.patch.object(self.fx.config, "PUBLIC_BASE_URL", "https://portal.example/upload"):
            for mount in ("", "/upload"):
                with self.fx.app.test_request_context("/", environ_overrides={"SCRIPT_NAME": mount}):
                    self.assertEqual(public_url("discovery.sitemap_index"), "https://portal.example/upload/sitemap.xml")

    def test_only_published_content_populates_sitemaps_and_withdrawal_removes_it(self):
        public = self.fx.create_game(title="Public discovery fixture")
        private = self.fx.create_game(title="PRIVATE CANARY", action="draft")
        with self.fx.db() as db:
            category = self.fx.fetchone(db, "SELECT id,slug FROM categories WHERE is_active=1 LIMIT 1")
            self.fx.execute(db, "INSERT INTO game_categories (game_id,category_id) VALUES (?,?)", (public["id"], category["id"]))
        index = locations(self.fx.anon.get("/sitemap.xml"))
        urls = []
        for url in index:
            response = self.fx.anon.get(urlsplit(url).path)
            self.assertEqual(response.status_code, 200)
            urls.extend(locations(response))
        self.assertIn(f'http://localhost/games/{public["slug"]}', urls)
        self.assertIn("http://localhost/@creator", urls)
        self.assertIn(f'http://localhost/categories/{category["slug"]}', urls)
        self.assertFalse(any(private["slug"] in url for url in urls))
        self.assertFalse(any(part in url for url in urls for part in ("/dashboard", "/login", "/play", "/source", "seed=", "/@moderator", "/@operator")))
        for locale in ("en", "zh-TW", "es", "ru"):
            self.assertIn(f"http://localhost/games?lang={locale}&sort=newest", urls)
        self.assertEqual(self.fx.edit(public, "unpublish").status_code, 302)
        self.assertEqual(locations(self.fx.anon.get("/sitemap.xml")), ["http://localhost/sitemaps/pages.xml"])
        self.assertEqual(self.fx.anon.get("/sitemaps/games/1.xml").status_code, 404)

    def test_pagination_escaping_and_invalid_collections(self):
        from app.routes import discovery

        first = self.fx.create_game(title="A discovery fixture")
        second = self.fx.create_game(title="B discovery fixture")
        with mock.patch.object(discovery, "PAGE_SIZE", 1):
            index = locations(self.fx.anon.get("/sitemap.xml"))
            self.assertIn("http://localhost/sitemaps/games/2.xml", index)
            results = [locations(self.fx.anon.get(f"/sitemaps/games/{page}.xml")) for page in (1, 2)]
            self.assertEqual([len(urls) for urls in results], [1, 1])
            self.assertEqual(set(results[0] + results[1]), {f'http://localhost/games/{game["slug"]}' for game in (first, second)})
        pages = self.fx.anon.get("/sitemaps/pages.xml")
        self.assertIn(b"&amp;sort=newest", pages.data)
        for path in ("/sitemaps/users/1.xml", "/sitemaps/games/0.xml", "/sitemaps/games/50001.xml", "/sitemaps/games/999.xml"):
            self.assertEqual(self.fx.anon.get(path, buffered=True).status_code, 404)


if __name__ == "__main__":
    unittest.main()
