"""Wave-2 Lane D round 2: IDOR mutations of encoding, casefold, substring, FS ids, CSRF methods, lineage.

IDs CBG-SEC-083–087. Round-1 CBG-SEC-023 stays in w2d and is not re-filed.
These tests hit live Flask responses (status + body + DB row). They fail if a
control is deleted (PUT without CSRF must be 400, not 405).
"""
from __future__ import annotations

import os
import re
import sys
import unittest
from io import BytesIO
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "w2d-authz-secret-key-32chars!!!!")

from tests.test_security_gauntlet_w2d_authz import (  # noqa: E402
    DRAFT_HTML,
    HTML,
    PARENT_HTML,
    PNG,
    ROUTE_MATRIX_ENDPOINTS,
    _AuthzApp,
)

V2_HTML = "<!DOCTYPE html><html><body>UPDATED-V2-SECRET</body></html>"
SECRETS = ("SECRET_DRAFT_BODY", "PARENT_UNPUB_SECRET_CONTENT", "UPDATED-V2-SECRET")


def _text(response):
    raw = response.get_data()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", "replace")


def _has_game_href(body, slug):
    """True only for an href to this exact slug, not a `{slug}-remix` prefix match."""
    return re.search(rf'href="/games/{re.escape(slug)}(?:["?#]|$)', body) is not None


class Round2RouteInventoryTests(_AuthzApp):
    def test_round2_still_has_no_unmatrixed_routes(self):
        live = {
            rule.endpoint
            for rule in self.app.url_map.iter_rules()
            if rule.endpoint and rule.endpoint != "static"
        }
        self.assertEqual(sorted(live), sorted(ROUTE_MATRIX_ENDPOINTS))


class Round2EncodingCaseSubstringTests(_AuthzApp):
    """Seed 1–3: encoded slugs/ids, case-insensitive preview/admin, substring classifiers."""

    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True
        ).close()
        self.published = self._game("alice-public-game")

    def _assert_no_secret(self, response, label):
        body = _text(response)
        for needle in SECRETS:
            self.assertNotIn(needle, body, label)
        return body

    def test_encoded_and_unicode_slugs_do_not_serve_foreign_drafts(self):
        slug = self.draft["slug"]
        gid = self.draft["id"]
        pid = self.draft["public_id"]
        paths = [
            f"/games/{slug.upper()}",
            f"/GAMES/{slug}",
            f"/games/%2e%2e/{slug}",
            f"/games/%252e%252e/{slug}",
            f"/games/{slug}%2f..%2f{slug}",
            f"/games/{slug}%00",
            f"/games/{slug}%20",
            f"/games/{slug}%2e",
            f"/games/{slug}\u212a",
            f"/games/{slug}%E2%84%AA",
            f"/play-frame/{slug.upper()}",
            f"/play-frame/%2e%2e/{slug}",
            f"/play-frame/{pid}",
            f"/play-frame/{gid}",
            f"/game-asset/{slug}/%2e%2e/v1/index.html",
            f"/game-asset/{slug}/%252e%252e/v1/index.html",
            f"/dashboard/games/0{gid}/edit",
            f"/dashboard/games/+{gid}/edit",
            f"/dashboard/games/{pid}/edit",
            f"/dashboard/games/{slug}/edit",
            f"/dashboard/games/{gid}%2fedit",
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self.bob.get(path)
                self.assertIn(response.status_code, (404, 308, 301, 400), path)
                self._assert_no_secret(response, path)
                response.close()
        row = self._game(slug)
        self.assertEqual(row["status"], "draft")
        self.assertEqual(row["owner_id"], self.alice_user["id"])

    def test_case_and_percent_admin_paths_do_not_grant_teacher_admin(self):
        for path in (
            "/ADMIN",
            "/Admin",
            "/ADMIN/users",
            "/Admin/users",
            "/admin/USERS",
            "/admin/Users",
            "/%61dmin/users",
            "/admin%2fusers",
            "//admin/users",
            "/x/admin/users",
            "/administrator",
            "/dashboard/admin",
        ):
            with self.subTest(path=path):
                response = self.bob.get(path)
                body = _text(response)
                self.assertNotEqual(response.status_code, 200, path)
                self.assertNotIn("alice@example.com", body)
                self.assertNotIn(self.alice_user["email"], body)
                response.close()
        # Canonical admin surface still 403 for a teacher (control is not vacuous).
        denied = self.bob.get("/admin/users")
        self.assertEqual(denied.status_code, 403)
        denied.close()

    def test_substring_play_frame_paths_do_not_serve_drafts(self):
        slug = self.draft["slug"]
        for path in (
            f"/x/play-frame/{slug}",
            f"/explore/play-frame/{slug}",
            f"/dashboard/play-frame/{slug}",
            f"/games/{slug}/play-frame/x",
            f"/play-frame-not/{slug}",
            f"/not/game-asset/{slug}/index.html",
            f"/PLAY-FRAME/{slug}",
            f"/Play-Frame/{slug}",
        ):
            with self.subTest(path=path):
                response = self.anon.get(path)
                self.assertNotEqual(response.status_code, 200, path)
                self._assert_no_secret(response, path)
                response.close()
        real = self.anon.get(f"/play-frame/{slug}")
        self.assertEqual(real.status_code, 404)
        self._assert_no_secret(real, "canonical draft frame")
        real.close()

    def test_preview_session_path_is_case_sensitive_and_not_a_draft_bypass(self):
        play = self.alice.get(f"/games/{self.draft['slug']}/play")
        html = _text(play)
        play.close()
        match = re.search(r'<iframe[^>]+src="([^"]+)"', html, re.S)
        self.assertIsNotNone(match)
        bootstrap = match.group(1).replace("&amp;", "&")
        exchanged = self.alice.get(bootstrap, follow_redirects=False)
        self.assertEqual(exchanged.status_code, 302)
        location = exchanged.headers["Location"]
        exchanged.close()
        self.assertIn("_preview_session/", location)
        handle = location.split("_preview_session/")[-1]
        mutated = [
            location.replace("_preview_session", "_PREVIEW_SESSION"),
            location.replace("_preview_session", "_Preview_Session"),
            f"/PLAY-FRAME/{self.draft['slug']}/_preview_session/{handle}",
            f"/play-frame/{self.draft['slug']}/_PREVIEW_SESSION/{handle}",
            f"/game-asset/{self.draft['slug']}/_PREVIEW_SESSION/{handle}/index.html",
        ]
        for path in mutated:
            with self.subTest(path=path):
                response = self.anon.get(path)
                self.assertIn(response.status_code, (404, 405), path)
                self._assert_no_secret(response, path)
                response.close()
        # Stolen handle on the canonical asset route is a bearer (residual) but
        # HTML is never an asset. Anon must not receive the draft document.
        html_asset = self.anon.get(
            f"/game-asset/{self.draft['slug']}/_preview_session/{handle}/index.html"
        )
        self.assertEqual(html_asset.status_code, 415)
        self._assert_no_secret(html_asset, "html asset")
        html_asset.close()


class Round2FilesystemAndCsrfMethodTests(_AuthzApp):
    """Seed 4–5: public_id / vN as filesystem; PUT/PATCH/DELETE CSRF gap."""

    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice,
            "Versioned Public",
            action="publish",
            attested=True,
            html="<!DOCTYPE html><html><body>ORIGINAL-V1</body></html>",
        ).close()
        self.versioned = self._game("versioned-public")
        self._post(
            self.alice,
            f"/dashboard/games/{self.versioned['id']}/edit",
            {
                "action": "replace_code",
                "ingest_path": "paste",
                "html": V2_HTML,
                "changelog": "v2",
                "ownership_attested": "1",
            },
            content_type="multipart/form-data",
        ).close()
        self._post(
            self.alice,
            f"/dashboard/games/{self.versioned['id']}/edit",
            {"action": "rollback", "version_number": "1"},
        ).close()
        self.versioned = self._game("versioned-public")
        self._post(
            self.alice,
            f"/dashboard/games/{self.draft['id']}/edit",
            {
                "action": "save",
                "title": "Alice Draft Secret",
                "licence_id": str(self._licence_id()),
                "thumbnail": (BytesIO(PNG), "t.png"),
            },
            content_type="multipart/form-data",
        ).close()
        self.draft = self._game("alice-draft-secret")

    def test_public_id_and_vn_paths_do_not_read_another_version_or_draft(self):
        pid = self.draft["public_id"]
        slug = self.draft["slug"]
        vslug = self.versioned["slug"]
        paths = [
            f"/play-frame/{pid}",
            f"/game-asset/{pid}/index.html",
            f"/game-thumb/{pid}",
            f"/download/{pid}.html",
            f"/download/{pid}.zip",
            f"/download/{slug}.html",
            f"/download/{slug}.zip",
            f"/game-thumb/{slug}",
            f"/game-asset/{vslug}/../v2/index.html",
            f"/game-asset/{vslug}/%2e%2e/v2/index.html",
            f"/game-asset/{vslug}/%2e%2e%2fv2%2findex.html",
            f"/game-asset/{vslug}/v2/index.html",
            f"/download/../v2/{vslug}.html",
            f"/game-thumb/{vslug}/../v2",
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self.anon.get(path)
                body = _text(response)
                self.assertNotIn("SECRET_DRAFT_BODY", body, path)
                self.assertNotIn("UPDATED-V2-SECRET", body, path)
                live_download = path in {
                    f"/download/{vslug}.html",
                    f"/download/{vslug}.zip",
                }
                if live_download:
                    self.assertEqual(response.status_code, 200, path)
                    if path.endswith(".html"):
                        self.assertIn("ORIGINAL-V1", body)
                else:
                    self.assertIn(response.status_code, (404, 415, 400), path)
                response.close()
        frame = self.anon.get(f"/play-frame/{vslug}")
        body = _text(frame)
        self.assertEqual(frame.status_code, 200)
        self.assertIn("ORIGINAL-V1", body)
        self.assertNotIn("UPDATED-V2-SECRET", body)
        frame.close()
        owner_thumb = self.alice.get(f"/game-thumb/{slug}")
        self.assertEqual(owner_thumb.status_code, 200)
        owner_thumb.close()
        other_thumb = self.bob.get(f"/game-thumb/{slug}")
        self.assertEqual(other_thumb.status_code, 404)
        other_thumb.close()

    def test_put_patch_delete_are_csrf_gated_and_do_not_mutate_foreign_rows(self):
        gid = self.draft["id"]
        targets = [
            f"/dashboard/games/{gid}/edit",
            f"/dashboard/games/{self.versioned['id']}/remix-from",
            f"/admin/games/{self.versioned['id']}/status",
            f"/admin/users/{self.alice_user['id']}/status",
            "/settings/profile",
            "/admin/categories",
        ]
        for method in ("PUT", "PATCH", "DELETE"):
            for path in targets:
                with self.subTest(method=method, path=path, csrf="missing"):
                    response = self.bob.open(
                        path,
                        method=method,
                        data={"action": "publish", "status": "published", "featured": "1", "title": "Hacked"},
                    )
                    # CSRF must run even when the method is not routed (400, not 405).
                    self.assertEqual(response.status_code, 400, f"{method} {path}")
                    response.close()
                with self.subTest(method=method, path=path, csrf="present"):
                    token = self._csrf(self.bob)
                    response = self.bob.open(
                        path,
                        method=method,
                        data={
                            "csrf_token": token,
                            "action": "unpublish",
                            "status": "unpublished",
                            "featured": "1",
                            "title": "Hacked",
                            "licence_id": str(self._licence_id()),
                            "ownership_attested": "1",
                        },
                    )
                    self.assertIn(response.status_code, (403, 404, 405), f"{method}+csrf {path}")
                    response.close()
        # Method-override headers on GET must not publish Alice's draft.
        overridden = self.bob.open(
            f"/dashboard/games/{gid}/edit",
            method="GET",
            data={
                "action": "publish",
                "ownership_attested": "1",
                "title": "Hacked",
                "licence_id": str(self._licence_id()),
            },
            headers={"X-HTTP-Method-Override": "POST"},
        )
        self.assertEqual(overridden.status_code, 404)
        overridden.close()
        row = self._game(self.draft["slug"])
        self.assertEqual(row["status"], "draft")
        self.assertEqual(row["title"], "Alice Draft Secret")
        self.assertEqual(row["featured"], 0)
        self.assertEqual(row["owner_id"], self.alice_user["id"])
        pub = self._game(self.versioned["slug"])
        self.assertEqual(pub["status"], "published")
        self.assertEqual(pub["current_version"], 1)


class Round2LineageMutationTests(_AuthzApp):
    """Seed 6: 023 mutations — JSON, RSS, explore cards, remix API — must not re-open parent IDOR."""

    def _published_remix_keeping_default_summary(self):
        created = self._create_game(
            self.alice, "Lineage Parent Secret", action="publish", attested=True, html=PARENT_HTML
        )
        created.close()
        parent = self._game("lineage-parent-secret")
        remixed = self._post(self.bob, f"/dashboard/games/{parent['id']}/remix-from", {})
        remixed.close()
        remix = self._game("lineage-parent-secret-remix")
        self._post(
            self.bob,
            f"/dashboard/games/{remix['id']}/edit",
            {
                "action": "publish",
                "title": "Classroom Remix Title",
                "summary": remix["summary"],
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
            },
        ).close()
        self._post(
            self.alice,
            f"/dashboard/games/{parent['id']}/edit",
            {
                "action": "unpublish",
                "title": "Lineage Parent Secret",
                "licence_id": str(self._licence_id()),
            },
        ).close()
        return self._game(parent["slug"]), self._game(remix["slug"])

    def test_json_rss_explore_and_remix_api_do_not_expose_unpublished_parent(self):
        parent, remix = self._published_remix_keeping_default_summary()
        surfaces = [
            f"/games/{remix['slug']}",
            f"/games/{remix['slug']}?format=json",
            f"/games/{remix['slug']}.json",
            f"/games/{remix['slug']}/play",
            "/explore",
            "/explore?sort=remixed",
            "/explore?q=Lineage+Parent+Secret",
            f"/explore?q={parent['slug']}",
            "/games?q=Lineage+Parent+Secret",
            "/",
            "/teachers/bob",
            "/feed",
            "/rss",
            "/atom.xml",
            "/sitemap.xml",
            f"/api/games/{remix['slug']}",
        ]
        for path in surfaces:
            with self.subTest(path=path):
                response = self.anon.get(
                    path, headers={"Accept": "application/json, application/rss+xml, */*"}
                )
                body = _text(response)
                self.assertFalse(_has_game_href(body, parent["slug"]), path)
                self.assertNotIn('class="lineage"', body, path)
                self.assertNotIn("PARENT_UNPUB_SECRET_CONTENT", body, path)
                response.close()
        # Unpublished parent itself stays 404 on every public object path.
        for template in (
            "/games/{slug}",
            "/games/{slug}/play",
            "/games/{slug}/source",
            "/play-frame/{slug}",
            "/game-asset/{slug}/index.html",
            "/game-thumb/{slug}",
            "/download/{slug}.html",
            "/download/{slug}.zip",
        ):
            path = template.format(slug=parent["slug"])
            with self.subTest(parent_path=path):
                response = self.anon.get(path)
                self.assertEqual(response.status_code, 404, path)
                self.assertNotIn("PARENT_UNPUB_SECRET_CONTENT", _text(response))
                response.close()
        json_remix = self.bob.post(
            f"/dashboard/games/{parent['id']}/remix-from",
            json={"csrf_token": self._csrf(self.bob)},
            headers={"Accept": "application/json"},
        )
        self.assertIn(json_remix.status_code, (400, 404))
        json_remix.close()
        form_remix = self._post(self.bob, f"/dashboard/games/{parent['id']}/remix-from", {})
        self.assertEqual(form_remix.status_code, 404)
        form_remix.close()
        detail = self.anon.get(
            f"/games/{remix['slug']}", headers={"Accept": "application/json"}
        )
        self.assertEqual(detail.status_code, 200)
        self.assertIn("text/html", detail.content_type)
        body = _text(detail)
        self.assertFalse(_has_game_href(body, parent["slug"]))
        self.assertNotIn('class="lineage"', body)
        self.assertNotIn("parent_game_id", body)
        detail.close()

    def test_remix_source_copy_is_not_a_parent_object_idor(self):
        parent, remix = self._published_remix_keeping_default_summary()
        # The code view needs a free account (6 Nov 2026); a third teacher reads it.
        visitor = self.anon.get(f"/games/{remix['slug']}/source")
        self.assertEqual(visitor.status_code, 302)
        visitor.close()
        self._create_user("carol")
        carol = self._login("carol")
        copied = carol.get(f"/games/{remix['slug']}/source")
        self.assertEqual(copied.status_code, 200)
        self.assertIn("PARENT_UNPUB_SECRET_CONTENT", _text(copied))
        copied.close()
        hidden = self.anon.get(f"/games/{parent['slug']}/source")
        self.assertEqual(hidden.status_code, 404)
        self.assertNotIn("PARENT_UNPUB_SECRET_CONTENT", _text(hidden))
        hidden.close()
        hidden = carol.get(f"/games/{parent['slug']}/source")
        self.assertEqual(hidden.status_code, 404)
        self.assertNotIn("PARENT_UNPUB_SECRET_CONTENT", _text(hidden))
        hidden.close()


if __name__ == "__main__":
    unittest.main()
