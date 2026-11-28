"""Wave-2 Lane D: authorization, IDOR, tenancy, and unpublished leakage.

Every non-static Flask endpoint must appear in ROUTE_MATRIX. Cells are executed
HTTP results, not inferences. A new route without a matrix row fails.
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.lesson_route_matrix import BOARD, BOARD_ORIGIN, PHASE3_ROUTES, PHASE4_ROUTES, PHASE5_ROUTES, PHONE, RECORDS

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "w2d-authz-secret-key-32chars!!!!")


HTML = "<!DOCTYPE html><html><body><button>Play W2D</button></body></html>"
DRAFT_HTML = "<!DOCTYPE html><html><body>SECRET_DRAFT_BODY</body></html>"
PARENT_HTML = "<!DOCTYPE html><html><body>PARENT_UNPUB_SECRET_CONTENT</body></html>"
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)

# endpoint -> (methods tuple). Completeness compares names to Flask url_map.
ROUTE_MATRIX_ENDPOINTS = {
    "public.home",
    "public.explore",
    "public.game_detail",
    "public.game_play",
    "public.game_source",
    "public.profile_photo",
    "public.profile_cover",
    "public.teacher_profile",
    "public.category_page",
    "public.about",
    "public.how_it_works",
    "public.publish_guide",
    "public.terms",
    "public.privacy",
    "public.community_guidelines",
    "public.report_game",
    "public.report_page",
    "public.health",
    "public.readiness",
    "auth.register",
    "auth.login",
    "auth.logout",
    "auth.verify_email",
    "auth.resend_verification",
    "auth.forgot_password",
    "auth.reset_password",
    "dashboard.home",
    "dashboard.games_list",
    "dashboard.games_new",
    "dashboard.game_edit",
    "dashboard.game_delete",
    "dashboard.automatic_screenshot",
    "dashboard.remix_create",
    "dashboard.settings_profile",
    "dashboard.settings_security",
    "admin.home",
    "admin.users",
    "admin.user_status",
    "admin.games",
    "admin.game_status",
    "admin.listing_queue",
    "admin.listing_review",
    "admin.listing_preview",
    "admin.categories",
    "admin.categories_add",
    "admin.reports",
    "admin.report_status",
    "admin.ratings",
    "admin.rating_action",
    "admin.feedback",
    "admin.feedback_comment",
    "admin.feedback_stars",
    "admin.audit_log",
    # D94 (26 Nov 2026): copyright checks, bans and the teacher's answer.
    "admin.copyright", "admin.copyright_through", "admin.game_ban", "admin.game_unban", "dashboard.copyright_note",
    "play_api.play_frame",
    "play_api.preview_bootstrap",
    "play_api.play_frame_preview_session",
    "play_api.game_asset",
    "play_api.game_asset_preview_session",
    "play_api.game_thumb",
    "play_api.download_source",
    "play_api.download_html",
    "terminal_integration.staging_identity",
    "terminal_integration.launch_terminal",
    "discovery.robots_txt", "discovery.sitemap_index", "discovery.sitemap_pages", "discovery.sitemap_collection",
    "community.recipe_list", "community.my_recipes", "community.recipe_detail",
    "community.recipe_create", "community.recipe_update", "community.recipe_delete",
    "community.save_game_recipe", "ratings.save_rating_route", "ratings.delete_rating_route",
    "feedback.star_vote", "feedback.star_remove", "feedback.comment_create",
    "feedback.comment_delete", "feedback.comment_report",
    "revival.library", "revival.studio", "revival.recipes", "revival.profile_data", "revival.teacher_shares",
    "revival.recipe", "revival.recipe_new", "revival.recipe_edit", "revival.creators",
    "revival.published", "revival.edit", "revival.profile_page",
    "revival.collections", "revival.folders", "revival.collection", "revival.make_game",
    "collections.mutate", "collections.resource_file",
    "public.short_game", "public.record_game_activity", "revival.school_it",
    "revival.starter_quiz", "revival.starter_quiz_asset", "revival.starter_quiz_source",
    "revival.lessons", "revival.lesson_play", "collections.save_lesson", "revival.class_cup",
    "revival.make_cartridge", "cartridges.check", "revival.cartridges", "revival.cartridge_edit",
    "cartridges.create", "cartridges.mutate",
    "revival.make_lesson", "revival.my_lessons", "revival.lesson_edit",
    "revival.fixed_lesson_edit", "lesson_records.check", "lesson_records.create",
    "lesson_records.open_record", "lesson_records.save", "lesson_records.archive",
    "lesson_records.restore", "lesson_records.delete", "lesson_records.play",
    *(endpoint for _methods, endpoint, _path in PHASE3_ROUTES + PHASE4_ROUTES + PHASE5_ROUTES),
}


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "w2d.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "w2d-authz-secret-key-32chars!!!!",
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
        "PLAYER_BASE_URL": "",
        "MAIL_ENABLED": "1",
        "SMTP_HOST": "smtp.test.local",
        "SMTP_PORT": "587",
        "SMTP_USERNAME": "user",
        "SMTP_PASSWORD": "pass",
        "SMTP_FROM": "noreply@test.local",
        "SMTP_REQUIRE_STARTTLS": "1",
        "CBG_DEV": "1",
        "SESSION_COOKIE_SECURE": "0",
        "ADMIN_BOOTSTRAP_USERNAME": "",
        "ADMIN_BOOTSTRAP_EMAIL": "",
        "ADMIN_BOOTSTRAP_PASSWORD": "",
        "RATE_WINDOW_SECONDS": "900",
        "RATE_LOGIN_PER_IP": "100",
        "RATE_REGISTER_PER_IP": "100",
        "RATE_RESET_PER_IP": "100",
        "RATE_RESEND_PER_IP": "100",
        "RESEND_COOLDOWN_SECONDS": "0",
        "TRUST_PROXY": "0",
        "CBG_SKIP_DOTENV": "1",
        "TERMINAL_LAUNCH_ENABLED": "0",
        "CBG_ENVIRONMENT": "",
        "PORTAL_ORIGIN": "",
        "PORTAL_RELEASE": "",
        "TERMINAL_ORIGIN": "",
        "LAUNCH_HMAC_KEYRING": "",
        "LAUNCH_HMAC_ACTIVE_KID": "",
    }
    env.update(extra)
    os.environ.update(env)
    for key in (
        "CBG_ENVIRONMENT",
        "PORTAL_ORIGIN",
        "PORTAL_RELEASE",
        "TERMINAL_ORIGIN",
        "LAUNCH_HMAC_KEYRING",
        "LAUNCH_HMAC_ACTIVE_KID",
    ):
        if not os.environ.get(key):
            os.environ.pop(key, None)
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]


class _AuthzApp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app

        self.app = create_app()
        self.app.testing = True
        self.anon = self.app.test_client()
        self.alice_user = self._create_user("alice")
        self.bob_user = self._create_user("bob")
        self.mod_user = self._create_user("moduser", role="moderator")
        self.admin_user = self._create_user("adminuser", role="admin")
        self.alice = self._login("alice")
        self.bob = self._login("bob")
        self.mod = self._login("moduser")
        self.admin = self._login("adminuser")
        self.clients = {
            "anon": self.anon,
            "owner": self.alice,
            "other": self.bob,
            "moderator": self.mod,
            "admin": self.admin,
        }

    def tearDown(self):
        self._tmp.cleanup()

    def _csrf(self, client):
        response = client.get("/")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _post(self, client, path, data=None, **kwargs):
        payload = dict(data or {})
        payload["csrf_token"] = self._csrf(client)
        return client.post(path, data=payload, **kwargs)

    def _create_user(self, username, role="teacher"):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        with get_db() as db:
            execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                (
                    username,
                    f"{username}@example.com",
                    hash_password("SecurePass!23"),
                    username,
                    role,
                    now,
                    now,
                    now,
                ),
            )
            return fetchone(db, "SELECT * FROM users WHERE username = ?", (username,))

    def _login(self, username):
        client = self.app.test_client()
        response = self._post(
            client, "/login", {"login": username, "password": "SecurePass!23"}
        )
        response.close()
        return client

    def _licence_id(self, slug="cc-by-4"):
        from app.db import fetchone, get_db

        with get_db() as db:
            return fetchone(db, "SELECT id FROM licences WHERE slug = ?", (slug,))["id"]

    def _create_game(self, client, title, action="draft", attested=False, html=None, licence_slug="cc-by-4"):
        payload = {
            "title": title,
            "ingest_path": "paste",
            "html": html or HTML,
            "licence_id": str(self._licence_id(licence_slug)),
            "action": action,
        }
        if attested:
            payload["ownership_attested"] = "1"
        return self._post(
            client,
            "/dashboard/games/new",
            payload,
            content_type="multipart/form-data",
        )

    def _game(self, slug):
        from app.db import fetchone, get_db

        with get_db() as db:
            return fetchone(db, "SELECT * FROM games WHERE slug = ?", (slug,))

    def _set_status(self, slug, status):
        from app.db import execute, get_db

        with get_db() as db:
            execute(db, "UPDATE games SET status = ? WHERE slug = ?", (status, slug))


class RouteInventoryTests(_AuthzApp):
    def test_every_live_route_has_a_matrix_entry(self):
        live = {
            rule.endpoint
            for rule in self.app.url_map.iter_rules()
            if rule.endpoint and rule.endpoint != "static"
        }
        missing = sorted(live - ROUTE_MATRIX_ENDPOINTS)
        extra = sorted(ROUTE_MATRIX_ENDPOINTS - live)
        self.assertEqual(
            missing,
            [],
            f"New route(s) missing from ROUTE_MATRIX: {missing}",
        )
        self.assertEqual(
            extra,
            [],
            f"ROUTE_MATRIX lists endpoints that are not registered: {extra}",
        )


class UnpublishedLineageTests(_AuthzApp):
    """CBG-SEC-023: unpublished parent/root metadata must not appear on public remix pages."""

    def _published_remix_with_hidden_parent(self, parent_status="unpublished"):
        created = self._create_game(
            self.alice, "Lineage Parent Secret", action="publish", attested=True, html=PARENT_HTML
        )
        created.close()
        parent = self._game("lineage-parent-secret")
        remixed = self._post(self.bob, f"/dashboard/games/{parent['id']}/remix-from", {})
        remixed.close()
        remix = self._game("lineage-parent-secret-remix")
        published = self._post(
            self.bob,
            f"/dashboard/games/{remix['id']}/edit",
            {
                "action": "publish",
                "title": "Classroom Remix Title",
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
            },
        )
        published.close()
        if parent_status == "unpublished":
            self._post(
                self.alice,
                f"/dashboard/games/{parent['id']}/edit",
                {
                    "action": "unpublish",
                    "title": "Lineage Parent Secret",
                    "licence_id": str(self._licence_id()),
                },
            ).close()
        else:
            self._set_status(parent["slug"], parent_status)
        parent = self._game(parent["slug"])
        remix = self._game(remix["slug"])
        return parent, remix

    def test_unpublished_parent_title_and_slug_are_not_public(self):
        parent, remix = self._published_remix_with_hidden_parent("unpublished")
        parent_href = f'href="/games/{parent["slug"]}"'
        for role in ("anon", "other"):
            page = self.clients[role].get(f"/games/{remix['slug']}")
            body = page.get_data(as_text=True)
            self.assertEqual(page.status_code, 200, role)
            self.assertNotIn(parent_href, body)
            self.assertNotIn("Remixed from", body)
            self.assertNotIn("PARENT_UNPUB_SECRET_CONTENT", body)
            page.close()

    def test_archived_quarantined_and_pending_parents_are_not_public(self):
        for status in ("archived", "quarantined", "pending_review", "draft"):
            with self.subTest(status=status):
                self.tearDown()
                self.setUp()
                parent, remix = self._published_remix_with_hidden_parent(status)
                page = self.anon.get(f"/games/{remix['slug']}")
                body = page.get_data(as_text=True)
                self.assertEqual(page.status_code, 200)
                self.assertNotIn(f'href="/games/{parent["slug"]}"', body)
                self.assertNotIn("Remixed from", body)
                page.close()

    def test_unpublished_root_is_hidden_on_grandchild_page(self):
        parent, remix = self._published_remix_with_hidden_parent("unpublished")
        grandchild_resp = self._post(
            self.alice, f"/dashboard/games/{remix['id']}/remix-from", {}
        )
        grandchild_resp.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            child = fetchone(
                db,
                "SELECT * FROM games WHERE parent_game_id = ? ORDER BY id DESC LIMIT 1",
                (remix["id"],),
            )
        self._post(
            self.alice,
            f"/dashboard/games/{child['id']}/edit",
            {
                "action": "publish",
                "title": child["title"],
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
            },
        ).close()
        page = self.anon.get(f"/games/{child['slug']}")
        body = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(f'href="/games/{parent["slug"]}"', body)
        self.assertNotIn("Original game:", body)
        page.close()

    def test_published_parent_lineage_remains_visible(self):
        created = self._create_game(
            self.alice, "Still Public Parent", action="publish", attested=True
        )
        created.close()
        parent = self._game("still-public-parent")
        self._post(self.bob, f"/dashboard/games/{parent['id']}/remix-from", {}).close()
        remix = self._game("still-public-parent-remix")
        self._post(
            self.bob,
            f"/dashboard/games/{remix['id']}/edit",
            {
                "action": "publish",
                "title": remix["title"],
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
            },
        ).close()
        page = self.anon.get(f"/games/{remix['slug']}")
        body = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Still Public Parent", body)
        self.assertIn(f'href="/games/{parent["slug"]}"', body)
        page.close()

    def test_parent_owner_and_staff_may_still_see_unpublished_lineage(self):
        parent, remix = self._published_remix_with_hidden_parent("unpublished")
        for role in ("owner", "moderator", "admin"):
            page = self.clients[role].get(f"/games/{remix['slug']}")
            body = page.get_data(as_text=True)
            self.assertEqual(page.status_code, 200, role)
            self.assertIn("Lineage Parent Secret", body)
            self.assertIn(f'href="/games/{parent["slug"]}"', body)
            page.close()

    def test_remix_owner_does_not_see_unpublished_parent_metadata(self):
        parent, remix = self._published_remix_with_hidden_parent("unpublished")
        page = self.bob.get(f"/games/{remix['slug']}")
        body = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(f'href="/games/{parent["slug"]}"', body)
        self.assertNotIn("Remixed from", body)
        page.close()


class OwnershipIDORTests(_AuthzApp):
    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True
        ).close()
        self._create_game(
            self.alice, "Alice View Only", action="publish", attested=True, licence_slug="view-only"
        ).close()
        self.draft = self._game("alice-draft-secret")
        self.published = self._game("alice-public-game")
        self.viewonly = self._game("alice-view-only")
        self._create_game(
            self.alice, "Alice Soon Unpub", action="publish", attested=True
        ).close()
        unpub = self._game("alice-soon-unpub")
        self._post(
            self.alice,
            f"/dashboard/games/{unpub['id']}/edit",
            {
                "action": "unpublish",
                "title": "Alice Soon Unpub",
                "licence_id": str(self._licence_id()),
            },
        ).close()
        self.unpub = self._game("alice-soon-unpub")

    def test_other_teacher_cannot_mutate_or_read_dashboard_of_foreign_game(self):
        gid = self.draft["id"]
        self.assertEqual(self.bob.get(f"/dashboard/games/{gid}/edit").status_code, 404)
        for payload in (
            {"action": "publish", "title": "Stolen", "licence_id": str(self._licence_id()), "ownership_attested": "1"},
            {"action": "save", "title": "Stolen Title", "licence_id": str(self._licence_id())},
            {"action": "unpublish", "title": "Alice Draft Secret", "licence_id": str(self._licence_id())},
            {"action": "archive", "title": "Alice Draft Secret", "licence_id": str(self._licence_id())},
            {"action": "rollback", "version_number": "1"},
            {
                "action": "replace_code",
                "ingest_path": "paste",
                "html": "<!DOCTYPE html><html><body>HACK</body></html>",
            },
        ):
            response = self._post(
                self.bob,
                f"/dashboard/games/{gid}/edit",
                payload,
                content_type="multipart/form-data",
            )
            self.assertEqual(response.status_code, 404, payload["action"])
            response.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            row = fetchone(db, "SELECT owner_id, title, status FROM games WHERE id = ?", (gid,))
        self.assertEqual(row["owner_id"], self.alice_user["id"])
        self.assertEqual(row["title"], "Alice Draft Secret")
        self.assertEqual(row["status"], "draft")

    def test_staff_cannot_edit_via_creator_dashboard_of_another_teacher(self):
        gid = self.draft["id"]
        for client in (self.mod, self.admin):
            self.assertEqual(client.get(f"/dashboard/games/{gid}/edit").status_code, 404)
            response = self._post(
                client,
                f"/dashboard/games/{gid}/edit",
                {
                    "action": "save",
                    "title": "Staff Hijack",
                    "licence_id": str(self._licence_id()),
                },
            )
            self.assertEqual(response.status_code, 404)
            response.close()

    def test_parent_owner_cannot_mutate_someone_elses_remix(self):
        self._create_game(self.alice, "Share Me", action="publish", attested=True).close()
        parent = self._game("share-me")
        self._post(self.bob, f"/dashboard/games/{parent['id']}/remix-from", {}).close()
        remix = self._game("share-me-remix")
        self.assertEqual(self.alice.get(f"/dashboard/games/{remix['id']}/edit").status_code, 404)
        stolen = self._post(
            self.alice,
            f"/dashboard/games/{remix['id']}/edit",
            {"action": "unpublish", "title": "Hijack", "licence_id": str(self._licence_id())},
        )
        self.assertEqual(stolen.status_code, 404)
        stolen.close()

    def test_remix_of_unpublished_or_view_only_is_denied(self):
        for game in (self.draft, self.unpub, self.viewonly):
            response = self._post(self.bob, f"/dashboard/games/{game['id']}/remix-from", {})
            self.assertEqual(response.status_code, 404, game["slug"])
            response.close()
        anon = self._post(self.anon, f"/dashboard/games/{self.published['id']}/remix-from", {})
        self.assertIn(anon.status_code, (302, 400))
        self.assertIn("/login", anon.headers.get("Location", ""))
        anon.close()

    def test_encoded_and_confused_game_ids_do_not_bypass_owner_check(self):
        gid = self.draft["id"]
        paths = [
            f"/dashboard/games/0{gid}/edit",
            f"/dashboard/games/{gid}/edit/",
            f"/dashboard/games/{gid}%2fedit",
            "/dashboard/games/-1/edit",
            "/dashboard/games/0/edit",
            "/dashboard/games/999999999/edit",
            "/dashboard/games/1.0/edit",
            f"/dashboard/games/{self.draft['public_id']}/edit",
            f"/dashboard/games/{gid};foo/edit",
        ]
        for path in paths:
            response = self.bob.get(path)
            self.assertIn(response.status_code, (404, 308, 301), path)
            response.close()


class UnpublishedSurfaceTests(_AuthzApp):
    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True
        ).close()
        self.published = self._game("alice-public-game")
        for title, status in (
            ("Alice Pending Review", "pending_review"),
            ("Alice Archived Game", "archived"),
            ("Alice Quarantined Game", "quarantined"),
        ):
            self._create_game(self.alice, title, action="draft").close()
            slug = title.lower().replace(" ", "-")
            self._set_status(slug, status)
        self._create_game(
            self.alice, "Alice Soon Unpub", action="publish", attested=True
        ).close()
        unpub = self._game("alice-soon-unpub")
        self._post(
            self.alice,
            f"/dashboard/games/{unpub['id']}/edit",
            {
                "action": "unpublish",
                "title": "Alice Soon Unpub",
                "licence_id": str(self._licence_id()),
            },
        ).close()

    def test_unpublished_states_are_404_for_anon_and_other_teacher(self):
        slugs = [
            "alice-draft-secret",
            "alice-soon-unpub",
            "alice-pending-review",
            "alice-archived-game",
            "alice-quarantined-game",
        ]
        suffixes = [
            "/games/{slug}",
            "/games/{slug}/play",
            "/games/{slug}/source",
            "/play-frame/{slug}",
            "/game-asset/{slug}/index.html",
            "/game-thumb/{slug}",
            "/download/{slug}.zip",
            "/download/{slug}.html",
        ]
        for slug in slugs:
            for role in ("anon", "other"):
                for template in suffixes:
                    path = template.format(slug=slug)
                    response = self.clients[role].get(path)
                    self.assertEqual(response.status_code, 404, f"{role} {path}")
                    if "SECRET_DRAFT_BODY" in response.get_data(as_text=True):
                        self.fail(f"draft body leaked at {role} {path}")
                    response.close()

    def test_explore_home_and_profile_omit_unpublished_titles(self):
        home = self.anon.get("/")
        home_body = home.get_data(as_text=True)
        self.assertNotIn("Alice Draft Secret", home_body)
        self.assertNotIn("/games/alice-draft-secret", home_body)
        self.assertIn("Alice Public Game", home_body)
        home.close()
        explore = self.anon.get("/explore?q=Alice+Draft+Secret")
        explore_body = explore.get_data(as_text=True)
        self.assertNotIn('href="/games/alice-draft-secret"', explore_body)
        explore.close()
        profile = self.anon.get("/teachers/alice")
        profile_body = profile.get_data(as_text=True)
        self.assertEqual(profile.status_code, 200)
        self.assertNotIn("Alice Draft Secret", profile_body)
        self.assertIn("Alice Public Game", profile_body)
        profile.close()
        pending = self.anon.get("/teachers/nosuchuser")
        self.assertEqual(pending.status_code, 404)
        pending.close()

    def test_featured_unpublished_game_is_not_on_the_homepage(self):
        from app.db import execute, get_db

        with get_db() as db:
            execute(
                db,
                "UPDATE games SET featured = 1 WHERE slug = ?",
                ("alice-soon-unpub",),
            )
        home = self.anon.get("/")
        self.assertNotIn("Alice Soon Unpub", home.get_data(as_text=True))
        home.close()

    def test_view_only_licence_blocks_foreign_source_and_download(self):
        self._create_game(
            self.alice, "Alice View Only", action="publish", attested=True, licence_slug="view-only"
        ).close()
        slug = "alice-view-only"
        for role in ("anon", "other"):
            self.assertEqual(self.clients[role].get(f"/games/{slug}").status_code, 200)
            self.assertEqual(self.clients[role].get(f"/play-frame/{slug}").status_code, 200)
            self.assertEqual(self.clients[role].get(f"/games/{slug}/source").status_code, 404)
            self.assertEqual(self.clients[role].get(f"/download/{slug}.html").status_code, 404)
            self.assertEqual(self.clients[role].get(f"/download/{slug}.zip").status_code, 404)
        self.assertEqual(self.alice.get(f"/games/{slug}/source").status_code, 200)

    def test_report_unpublished_is_404_and_reporter_id_cannot_be_forged(self):
        denied = self._post(
            self.bob,
            "/games/alice-draft-secret/report",
            {"reason": "broken", "details": "xxxxxxxxxx"},
        )
        self.assertEqual(denied.status_code, 404)
        denied.close()
        ok = self._post(
            self.bob,
            "/games/alice-public-game/report",
            {
                "reason": "broken",
                "details": "xxxxxxxxxx",
                "reporter_id": str(self.alice_user["id"]),
            },
        )
        self.assertEqual(ok.status_code, 302)
        ok.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            row = fetchone(db, "SELECT reporter_id FROM reports ORDER BY id DESC LIMIT 1")
        self.assertEqual(row["reporter_id"], self.bob_user["id"])


class PrivilegeTests(_AuthzApp):
    def test_teacher_cannot_reach_admin_surface(self):
        for path in (
            "/admin",
            "/admin/users",
            "/admin/games",
            "/admin/categories",
            "/admin/reports",
            "/admin/audit",
        ):
            self.assertEqual(self.alice.get(path).status_code, 403, path)
            self.assertEqual(self.anon.get(path).status_code, 302, path)

    def test_moderator_cannot_manage_users_categories_or_audit_via_get_or_post(self):
        for path in ("/admin/users", "/admin/categories", "/admin/audit"):
            self.assertEqual(self.mod.get(path).status_code, 403, path)
        suspend = self._post(
            self.mod,
            f"/admin/users/{self.alice_user['id']}/status",
            {"status": "suspended"},
        )
        self.assertEqual(suspend.status_code, 403)
        suspend.close()
        added = self._post(self.mod, "/admin/categories", {"name": "Evil", "slug": "evil"})
        self.assertEqual(added.status_code, 403)
        added.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            self.assertIsNone(fetchone(db, "SELECT id FROM categories WHERE slug = 'evil'"))
            alice = fetchone(db, "SELECT status FROM users WHERE id = ?", (self.alice_user["id"],))
        self.assertEqual(alice["status"], "active")

    def test_teacher_cannot_feature_or_status_someone_elses_game_via_admin(self):
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True
        ).close()
        game = self._game("alice-public-game")
        response = self._post(
            self.bob,
            f"/admin/games/{game['id']}/status",
            {"status": "unpublished", "featured": "1"},
        )
        self.assertEqual(response.status_code, 403)
        response.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            row = fetchone(db, "SELECT status, featured FROM games WHERE id = ?", (game["id"],))
        self.assertEqual(row["status"], "published")
        self.assertEqual(row["featured"], 0)

    def test_header_role_forgery_does_not_grant_admin(self):
        response = self.bob.get(
            "/admin/users",
            headers={"X-Role": "admin", "Role": "admin", "X-User-Id": str(self.admin_user["id"])},
        )
        self.assertEqual(response.status_code, 403)
        response.close()

    def test_register_ignores_forged_role_and_status(self):
        with mock.patch(
            "app.services.mailer.verification_email", return_value={"ok": True}
        ):
            response = self._post(
                self.anon,
                "/register",
                {
                    "username": "hackeradmin",
                    "email": "hax@example.com",
                    "password": "SecurePass!23",
                    "password2": "SecurePass!23",
                    "accept": "1",
                    "role": "admin",
                    "status": "active",
                },
            )
        self.assertIn(response.status_code, (200, 302))
        response.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            user = fetchone(db, "SELECT role, status FROM users WHERE username = 'hackeradmin'")
        if user is not None:
            self.assertEqual(user["role"], "teacher")
            self.assertEqual(user["status"], "pending")


class MassAssignmentTests(_AuthzApp):
    def test_create_ignores_owner_public_id_featured_and_status(self):
        response = self._post(
            self.bob,
            "/dashboard/games/new",
            {
                "title": "Bob Mass Game",
                "ingest_path": "paste",
                "html": HTML,
                "licence_id": str(self._licence_id()),
                "action": "draft",
                "owner_id": str(self.alice_user["id"]),
                "public_id": "../alice",
                "featured": "1",
                "status": "published",
                "slug": "alice-draft-secret",
                "current_version": "99",
                "play_count": "9999",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        response.close()
        game = self._game("bob-mass-game")
        self.assertEqual(game["owner_id"], self.bob_user["id"])
        self.assertNotIn("..", game["public_id"])
        self.assertEqual(game["featured"], 0)
        self.assertEqual(game["status"], "draft")
        self.assertEqual(game["play_count"], 0)
        self.assertEqual(len(game["public_id"]), 16)

    def test_edit_save_cannot_reassign_owner_status_or_pointer(self):
        self._create_game(self.alice, "Mass Edit Target").close()
        game = self._game("mass-edit-target")
        response = self._post(
            self.alice,
            f"/dashboard/games/{game['id']}/edit",
            {
                "action": "save",
                "title": "Mass Edit Target",
                "licence_id": str(self._licence_id()),
                "owner_id": str(self.bob_user["id"]),
                "featured": "1",
                "status": "published",
                "public_id": "stolen",
                "slug": "stolen-slug",
                "current_version": "99",
                "play_count": "12345",
                "parent_game_id": "1",
            },
        )
        self.assertEqual(response.status_code, 302)
        response.close()
        row = self._game("mass-edit-target")
        self.assertEqual(row["owner_id"], self.alice_user["id"])
        self.assertEqual(row["featured"], 0)
        self.assertEqual(row["status"], "draft")
        self.assertEqual(row["public_id"], game["public_id"])
        self.assertEqual(row["slug"], "mass-edit-target")
        self.assertEqual(row["current_version"], 1)
        self.assertEqual(row["play_count"], 0)
        self.assertIsNone(row["parent_game_id"])

    def test_profile_cannot_change_another_user_or_self_role(self):
        response = self._post(
            self.bob,
            "/settings/profile",
            {
                "display_name": "BobHax",
                "bio": "x",
                "user_id": str(self.alice_user["id"]),
                "role": "admin",
                "email": "alice@example.com",
                "username": "alice",
            },
        )
        self.assertIn(response.status_code, (200, 302))
        response.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            alice = fetchone(
                db, "SELECT username, role, display_name FROM users WHERE id = ?", (self.alice_user["id"],)
            )
            bob = fetchone(
                db, "SELECT username, role, display_name FROM users WHERE id = ?", (self.bob_user["id"],)
            )
        self.assertEqual(alice["username"], "alice")
        self.assertEqual(alice["role"], "teacher")
        self.assertEqual(alice["display_name"], "alice")
        self.assertEqual(bob["role"], "teacher")
        self.assertEqual(bob["display_name"], "BobHax")


class PreviewVersionPublicIdTests(_AuthzApp):
    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True
        ).close()
        self.published = self._game("alice-public-game")

    def test_preview_bootstrap_is_bound_to_the_issuing_viewer(self):
        play = self.alice.get(f"/games/{self.draft['slug']}/play")
        html = play.get_data(as_text=True)
        play.close()
        match = re.search(r'<iframe[^>]+src="([^"]+)"', html, re.S)
        self.assertIsNotNone(match)
        bootstrap = match.group(1).replace("&amp;", "&")
        self.assertIn("/player-preview/", bootstrap)
        for role in ("anon", "other", "moderator", "admin"):
            response = self.clients[role].get(bootstrap)
            self.assertEqual(response.status_code, 404, role)
            self.assertNotIn("cbg_player_preview", response.headers.get("Set-Cookie", ""))
            response.close()
        exchanged = self.alice.get(bootstrap, follow_redirects=False)
        self.assertEqual(exchanged.status_code, 302)
        location = exchanged.headers["Location"]
        self.assertIn("_preview_session/", location)
        exchanged.close()
        for role in ("anon", "other"):
            frame = self.clients[role].get(location)
            self.assertEqual(frame.status_code, 404, role)
            frame.close()
        handle = location.split("_preview_session/")[-1]
        swapped = self.anon.get(
            f"/play-frame/{self.published['slug']}/_preview_session/{handle}"
        )
        self.assertEqual(swapped.status_code, 404)
        swapped.close()
        self._create_game(self.bob, "Bob Draft").close()
        cross = self.anon.get(f"/play-frame/bob-draft/_preview_session/{handle}")
        self.assertEqual(cross.status_code, 404)
        cross.close()

    def test_rolled_back_version_is_not_reachable_by_path_traversal(self):
        self._create_game(
            self.alice,
            "Versioned Public",
            action="publish",
            attested=True,
            html="<!DOCTYPE html><html><body>ORIGINAL-V1</body></html>",
        ).close()
        game = self._game("versioned-public")
        self._post(
            self.alice,
            f"/dashboard/games/{game['id']}/edit",
            {
                "action": "replace_code",
                "ingest_path": "paste",
                "html": "<!DOCTYPE html><html><body>UPDATED-V2-SECRET</body></html>",
                "changelog": "v2",
                "ownership_attested": "1",
            },
            content_type="multipart/form-data",
        ).close()
        self._post(
            self.alice,
            f"/dashboard/games/{game['id']}/edit",
            {"action": "rollback", "version_number": "1"},
        ).close()
        hijack = self._post(
            self.bob,
            f"/dashboard/games/{game['id']}/edit",
            {"action": "rollback", "version_number": "2"},
        )
        self.assertEqual(hijack.status_code, 404)
        hijack.close()
        frame = self.anon.get(f"/play-frame/{game['slug']}")
        body = frame.get_data(as_text=True)
        self.assertEqual(frame.status_code, 200)
        self.assertIn("ORIGINAL-V1", body)
        self.assertNotIn("UPDATED-V2-SECRET", body)
        frame.close()
        for path in (
            f"/game-asset/{game['slug']}/../v2/index.html",
            f"/game-asset/{game['slug']}/%2e%2e/v2/index.html",
            f"/game-asset/{game['slug']}/v2/index.html",
        ):
            response = self.anon.get(path)
            self.assertEqual(response.status_code, 404, path)
            self.assertNotIn("UPDATED-V2-SECRET", response.get_data(as_text=True))
            response.close()

    def test_public_id_is_unguessable_and_not_embedded_in_public_html(self):
        pid = self.published["public_id"]
        self.assertEqual(len(pid), 16)
        self.assertTrue(all(c in "0123456789abcdef" for c in pid))
        page = self.anon.get(f"/games/{self.published['slug']}")
        self.assertNotIn(pid, page.get_data(as_text=True))
        page.close()
        edit = self.alice.get(f"/dashboard/games/{self.draft['id']}/edit")
        self.assertNotIn(self.draft["public_id"], edit.get_data(as_text=True))
        edit.close()
        self.assertEqual(self.anon.get(f"/play-frame/{pid}").status_code, 404)

    def test_get_query_cannot_publish(self):
        response = self.alice.get(
            f"/dashboard/games/{self.draft['id']}/edit?action=publish&ownership_attested=1"
        )
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertEqual(self._game(self.draft["slug"])["status"], "draft")

    def test_disabled_terminal_launch_is_not_an_idor(self):
        anon = self._post(
            self.anon, f"/dashboard/games/{self.draft['id']}/terminal", {}
        )
        self.assertIn(anon.status_code, (302, 400, 404))
        anon.close()
        other = self._post(
            self.bob, f"/dashboard/games/{self.draft['id']}/terminal", {}
        )
        self.assertEqual(other.status_code, 404)
        other.close()
        owner = self._post(
            self.alice, f"/dashboard/games/{self.draft['id']}/terminal", {}
        )
        self.assertEqual(owner.status_code, 404)
        owner.close()


class ExecutedRouteMatrixTests(_AuthzApp):
    """Hit every in-scope endpoint as each principal. Results must match policy."""

    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True
        ).close()
        self.published = self._game("alice-public-game")
        self._post(
            self.bob,
            f"/games/{self.published['slug']}/report",
            {"reason": "broken", "details": "xxxxxxxxxx"},
        ).close()
        from app.db import fetchone, get_db

        with get_db() as db:
            self.report = fetchone(db, "SELECT * FROM reports ORDER BY id DESC LIMIT 1")

    def test_executed_carousel_matrix(self):
        """The owner's Game carousel games (6 Nov 2026): listed for everyone, played by signed-in teachers
        through their own pass, never served by slug alone, copied by nobody but their owner and admins."""
        import html
        from app.db import execute, get_db
        from app.services.security import iso

        self._create_game(self.alice, "Alice Cup Game", action="publish", attested=True).close()
        cup = self._game("alice-cup-game")
        with get_db() as db:
            execute(db, "INSERT INTO game_carousel (game_id, added_by, added_at) VALUES (?, ?, ?)",
                    (cup["id"], self.admin_user["id"], iso()))
        slug = cup["slug"]
        for role in self.clients:
            self._expect(role, "GET", f"/games/{slug}", {200})
            self._expect(role, "GET", f"/games/{slug}/play", {401} if role == "anon" else {200})
            self._expect(role, "GET", f"/play-frame/{slug}", {404})
            self._expect(role, "GET", f"/game-asset/{slug}/index.html", {404})
            for path in (f"/download/{slug}.html", f"/download/{slug}.zip", f"/games/{slug}/source"):
                self._expect(role, "GET", path, {200} if role in ("owner", "admin") else {404})
        for role, allowed in (("anon", {302}), ("other", {404}), ("moderator", {404})):
            self._expect(role, "POST", f"/dashboard/games/{cup['id']}/remix-from", allowed)
        page = self.bob.get(f"/games/{slug}/play")
        bootstrap = html.unescape(re.search(r'data-src="([^"]+)"', page.get_data(as_text=True)).group(1))
        page.close()
        self.assertTrue(bootstrap.startswith(f"/player-preview/{slug}/"), bootstrap)
        for role in self.clients:
            self._expect(role, "GET", bootstrap, {302} if role == "other" else {404})

    def _expect(self, role, method, path, allowed, data=None):
        client = self.clients[role]
        if method == "GET":
            response = client.get(path)
        else:
            response = self._post(client, path, data or {})
        try:
            self.assertIn(
                response.status_code,
                allowed,
                f"{role} {method} {path} -> {response.status_code} not in {allowed}",
            )
        finally:
            response.close()
        return response.status_code

    def _lesson_json(self, role, path, body, status):
        client = self.clients[role]
        with client.post(path, json=body, headers={"X-CSRF-Token": self._csrf(client)}) as response:
            self.assertEqual(response.status_code, status, f"{role} {path}: {response.get_data(as_text=True)}")
            return response.get_json(silent=True)

    def test_executed_lesson_sharing_matrix(self):
        from app.services.lesson_seals import PureSigningKey

        self.app.config.update(
            LESSON_BOARD_LIVE=True, LESSON_CODE_SHARE=True,
            LESSON_SIGNER=("matrix", PureSigningKey(bytes(range(32)))),
            LESSON_PAIR_SIGNER=("matrix-pair", PureSigningKey(bytes(reversed(range(32))))),
        )
        lesson = "LESSON\nTitle: Matrix private lesson\nWORDS\napple\npear\norange\nEND LESSON"
        with self._post(self.alice, RECORDS, {"text": lesson, "source": "teacher-notes"}) as made:
            self.assertEqual(made.status_code, 201)
            selector = {"id": made.json["public_id"]}
        check = {**selector, "written": True, "no_names": True}
        sharing = {"sharing": selector, "share": check, "move-code": check,
                   "file": selector, "link": selector, "stop-share": selector}
        for suffix, body in sharing.items():
            self._lesson_json("owner", RECORDS + "/" + suffix, body, 204 if suffix == "stop-share" else 200)

        with self.anon.post(BOARD + "pairings", data="{}", content_type="text/plain; charset=utf-8",
                            headers={"Origin": BOARD_ORIGIN}) as created:
            self.assertEqual(created.status_code, 200)
            code = {"code": created.json["code"]}
        claimed = self._lesson_json("owner", PHONE + "claim", code, 200)
        claim = {"claim": claimed["claim"]}
        send = {**claim, "lessons": [selector["id"]], "playlists": []}
        confirm = {**claim, "request_id": "a" * 32, "confirm": True}
        phone = {"claim": code, "send": send, "stop": claim, "pending-save": claim, "save-confirm": confirm}
        self._lesson_json("owner", PHONE + "send", send, 204)
        self._lesson_json("owner", PHONE + "pending-save", claim, 204)
        for role in self.clients:
            with self.subTest(role=role):
                self._expect(role, "GET", "/send", {302} if role == "anon" else {200})
                if role != "owner":
                    denied = 401 if role == "anon" else 404
                    for suffix, body in sharing.items():
                        self._lesson_json(role, RECORDS + "/" + suffix, body, denied)
                    for suffix, body in phone.items():
                        self._lesson_json(role, PHONE + suffix, body, denied)
        self._lesson_json("owner", PHONE + "stop", claim, 204)

    def test_executed_lesson_preview_matrix(self):
        source = (ROOT / "tests" / "fixtures" / "lesson-ready-preview.html").read_text(encoding="utf-8")
        with self._create_game(self.alice, "Matrix lesson preview", action="publish", attested=True,
                               html=source) as created:
            self.assertEqual(created.status_code, 302)
        game = self._game("matrix-lesson-preview")
        lesson = "LESSON\nTitle: Matrix preview lesson\nWORDS\napple\npear\norange\nEND LESSON"
        with self._post(self.alice, RECORDS, {"text": lesson}) as made:
            self.assertEqual(made.status_code, 201)
            selector = {"id": made.json["public_id"]}
        slug = game["slug"]
        trust = f"/admin/games/{game['id']}/lesson-trust"
        wrapper = f"/lesson-player/{slug}/1"
        frame = f"/play-frame/{slug}/_lesson/1"
        asset = f"/game-asset/{slug}/_lesson/1/index.html"
        for role in self.clients:
            self._expect(role, "POST", trust, {302} if role in {"admin", "anon"} else {403},
                         {"trusted": "1", "version": "1"})
        for role in self.clients:
            with self.subTest(role=role):
                preview = {"anon": 401, "owner": 200}.get(role, 404)
                self._expect(role, "POST", RECORDS + "/preview", {preview}, selector)
                self._expect(role, "GET", wrapper, {404} if role == "anon" else {200})
                self._expect(role, "GET", frame, {200})
                self._expect(role, "GET", asset, {415})
                self._expect(role, "GET", frame[:-1] + "2", {404})
        self._expect("admin", "POST", trust, {302}, {"trusted": "0", "version": "1"})
        self._expect("owner", "GET", wrapper, {404})
        self._expect("anon", "GET", frame, {404})

    def test_executed_lesson_library_matrix(self):
        sample = "LESSON\nTitle: Papaya vocabulary\nWORDS\npapaya\nfruit\nsweet\nEND LESSON"
        with self._post(self.alice, RECORDS, {"text": sample}) as made:
            self.assertEqual(made.status_code, 201)
            private_id = made.json["public_id"]
        pages = ("/library", "/library/topic", "/library/topic/weather", "/library/book/hl-dino",
                 "/library/book/hl-dino/1", "/library/book/hl-dino/1/1", "/library/categories.json",
                 "/library/ready/standard/questions")
        for role in self.clients:
            with self.subTest(role=role):
                for path in pages:
                    self._expect(role, "GET", path, {200})
                self._expect(role, "GET", "/library/lesson/lesson-" + private_id, {404})
                self._lesson_json(role, "/api/lesson-library/search", {"query": "papaya"}, 503)
                mine = self._lesson_json(role, RECORDS + "/search", {"query": "papaya"},
                                         401 if role == "anon" else 200)
                if role != "anon":
                    self.assertEqual([item["public_id"] for item in mine["active"]],
                                     [private_id] if role == "owner" else [])

    def test_executed_lesson_moderation_matrix(self):
        from app.db import get_db
        from app.services.lesson_seals import PureSigningKey

        self.app.config.update(LESSON_LISTING="review", LESSON_APPROVED_LISTING_LANGUAGES=("en",),
                               LESSON_SIGNER=("listing-matrix", PureSigningKey(bytes(range(32)))))
        title = "Matrix orchard vocabulary"
        source = f"LESSON\nTitle: {title}\nWORDS\napple\npear\nplum\npeach\norange\nlemon\nEND LESSON"
        with self._post(self.alice, RECORDS, {"text": source, "source": "teacher-notes"}) as made:
            self.assertEqual(made.status_code, 201)
            selector = {"id": made.json["public_id"]}
        proposal = {**selector, "rights": True, "no_names": True, "ages": {"min": 7, "max": 9},
                    "categories": ["food"], "credit": False}
        queue_path = "/admin/lesson-reviews"
        editor_action = "/api/admin/lesson-reviews/action"
        checks = {"/list": proposal, "/update-listing": proposal, "/list-preview": selector}
        waiting = self._lesson_json("owner", RECORDS + "/list", proposal, 200)
        public = {"public_id": waiting["public_id"]}
        read = {**public, "action": "list", "read": True, "reason": "Synthetic review",
                "submission_id": waiting["submission_id"], "version": waiting["version"]}

        for role, client in self.clients.items():
            with self.subTest(role=role):
                signed_in = role != "anon"
                self._expect(role, "GET", queue_path, {302} if not signed_in else {200} if role == "admin" else {403})
                self._expect(role, "GET", "/dashboard/lesson-organize", {200} if signed_in else {302})
                self._expect(role, "GET", "/library/rights", {200})
                with client.get("/dashboard/lesson-listing") as listing:
                    self.assertEqual(listing.status_code, 200 if signed_in else 302)
                    self.assertEqual(title in listing.get_data(as_text=True), role == "owner")
                for suffix, body in checks.items():
                    status = 200 if role == "owner" else 404 if signed_in else 401
                    self._lesson_json(role, RECORDS + suffix, body, status)
                if role != "admin":
                    self._lesson_json(role, editor_action, read, 403 if signed_in else 401)
                if role != "owner":
                    self._lesson_json(role, RECORDS + "/unlist", public, 404 if signed_in else 401)
        self._lesson_json("admin", editor_action, read, 200)
        for role in self.clients:
            copied = self._lesson_json(role, RECORDS + "/copy-listed", {**public, "version": waiting["version"]},
                                       401 if role == "anon" else 201)
            if role != "anon":
                self.assertNotEqual(copied["public_id"], selector["id"])

        library = "/api/community/lesson-library/"
        collection = self._lesson_json("owner", library + "collection", {"title": "Only Alice’s collection"}, 201)
        classroom = self._lesson_json("owner", "/api/community/lesson-classes/save", {"title": "Only Alice’s class"}, 200)
        standard = {"format": "cbg-playlist/1", "lesson": {"ready": "starter.standard.questions"},
                    "party": False, "length": "normal"}
        for role in self.clients:
            with self.subTest(role=role):
                signed_in = role != "anon"
                self._expect(role, "GET", "/library/report/" + public["public_id"], {200})
                self._lesson_json(role, "/api/community/lesson-reports",
                                  {**public, "reason": "spelling", "line": "cards/0"}, 200)
                self._lesson_json(role, "/api/community/lesson-rights",
                                  {**public, "contact": "fixture@example.invalid", "details": "Synthetic rights report"}, 201)
                for suffix in ("save", "merit", "unsave"):
                    data = self._lesson_json(role, library + suffix, public, 200 if signed_in else 401)
                    if suffix == "merit" and signed_in:
                        self.assertEqual(data["recorded"], role != "owner")
                status = 200 if role == "owner" else 404 if signed_in else 401
                self._lesson_json(role, library + "collect", {**public, "collection_id": collection["id"]}, status)
                self._lesson_json(role, "/api/community/lesson-classes/save", classroom, status)
                self._lesson_json(role, "/api/community/lesson-playlists", {"playlist": standard},
                                  201 if signed_in else 401)
                if role != "owner":
                    self._lesson_json(role, library + "collection", {"title": "New collection"},
                                      201 if signed_in else 401)

        with get_db() as db:
            report_id = db.execute("SELECT id FROM lesson_reports ORDER BY id LIMIT 1").fetchone()[0]
            rights_id = db.execute("SELECT id FROM lesson_rights_requests ORDER BY id LIMIT 1").fetchone()[0]
        for role in self.clients:
            decide = 200 if role == "admin" else 401 if role == "anon" else 403
            self._lesson_json(role, "/api/admin/lesson-reviews/report",
                              {"request_id": report_id, "action": "clear", "reason": "Synthetic report resolved"}, decide)
            self._lesson_json(role, "/api/admin/lesson-reviews/rights",
                              {"request_id": rights_id, "action": "resolve", "reason": "Synthetic rights resolved"}, decide)
        self._lesson_json("owner", RECORDS + "/unlist", public, 200)
        self._expect("anon", "GET", "/library/report/" + public["public_id"], {404})

    def test_executed_route_matrix(self):
        pub = self.published["slug"]
        draft = self.draft["slug"]
        gid = self.draft["id"]
        pid = self.published["id"]
        uid = self.alice_user["id"]
        rid = self.report["id"]

        public_gets = [
            "/",
            "/about",
            "/how-it-works",
            "/make-a-game",
            "/starter-quizzes/cbg-quiz/",
            "/starter-quizzes/cbg-quiz/assets/cbg-screen.png",
            "/starter-quizzes/cbg-quiz/source.zip",
            "/publish-guide",
            "/terms",
            "/privacy",
            "/community-guidelines",
            "/health",
            "/health/ready",
            "/categories/esl-efl",
            f"/teachers/alice",
            f"/games/{pub}",
            f"/games/{pub}/play",
        ]
        for path in public_gets:
            for role in self.clients:
                self._expect(role, "GET", path, {200})

        # Discovery redirects unseeded requests to a stable, shareable order.
        # Exercise both the redirect and the rendered catalogue for every role.
        for path in ("/explore", "/games", "/categories/esl-efl?sort=discover"):
            for role, client in self.clients.items():
                response = client.get(path)
                try:
                    self.assertEqual(response.status_code, 302, f"{role} GET {path}")
                    target = response.location
                    self.assertEqual(urlsplit(target).path, urlsplit(path).path)
                    self.assertRegex(target, r"[?&]seed=[0-9a-f]{8}(?:&|$)")
                finally:
                    response.close()
                self._expect(role, "GET", target, {200})

        for role in self.clients:
            self._expect(role, "GET", "/.well-known/classboard-terminal-staging.json", {404})
            self._expect(role, "GET", f"/games/{draft}", {200, 404})
            self._expect(role, "GET", f"/play-frame/{pub}", {200})
            self._expect(role, "GET", f"/play-frame/{draft}", {404})
            self._expect(role, "GET", f"/game-asset/{pub}/index.html", {415, 404})
            self._expect(role, "GET", f"/game-asset/{draft}/index.html", {404})
            self._expect(role, "GET", f"/game-thumb/{pub}", {404})
            # Downloading and reading the code need a free account (the owner's rule, 6 Nov 2026).
            self._expect(role, "GET", f"/download/{pub}.html", {302} if role == "anon" else {200})
            self._expect(role, "GET", f"/download/{draft}.html", {200, 404})
            self._expect(role, "GET", f"/games/{pub}/source", {302} if role == "anon" else {200})
            self._expect(role, "GET", f"/games/{draft}/source", {200, 404})
            self._expect(role, "GET", "/forgot-password", {200})
            self._expect(role, "GET", "/resend-verification", {200})
            self._expect(role, "GET", "/verify-email", {200})
            self._expect(role, "GET", "/reset-password", {200})
            self._expect(role, "GET", "/avatars/alice/not-a-photo.webp", {404})
            self._expect(role, "GET", "/covers/alice/not-a-photo.webp", {404})
            self._expect(role, "GET", "/teachers/missing-user", {404})
            self._expect(role, "GET", "/starter-quizzes/cbg-quiz/assets/not-supplied.png", {404})
            self._expect(role, "GET", "/player-preview/nope/token", {404})
            self._expect(role, "GET", "/play-frame/nope/_preview_session/x", {404})
            self._expect(
                role, "GET", "/game-asset/nope/_preview_session/x/game.js", {404}
            )

        # Auth pages: anonymous 200, signed-in users bounce to the dashboard.
        for path in ("/login", "/register"):
            self._expect("anon", "GET", path, {200})
            for role in ("owner", "other", "moderator", "admin"):
                self._expect(role, "GET", path, {302})

        # login_required
        for path in ("/dashboard", "/dashboard/games", "/dashboard/games/new", "/settings/profile", "/settings/security"):
            self._expect("anon", "GET", path, {302})
            for role in ("owner", "other", "moderator", "admin"):
                self._expect(role, "GET", path, {200})

        self._expect("anon", "GET", f"/dashboard/games/{gid}/edit", {302})
        self._expect("owner", "GET", f"/dashboard/games/{gid}/edit", {200})
        for role in ("other", "moderator", "admin"):
            self._expect(role, "GET", f"/dashboard/games/{gid}/edit", {404})

        # Permanent deletion is an owner-only, CSRF-protected route with a
        # separate confirmation page. Staff cannot delete a creator's game.
        delete_path = f"/dashboard/games/{gid}/delete"
        self._expect("anon", "GET", delete_path, {302})
        self._expect("owner", "GET", delete_path, {200})
        for role in ("other", "moderator", "admin"):
            self._expect(role, "GET", delete_path, {404})
        with self.alice.post(delete_path, data={"confirm_title": self.draft["title"]}) as response:
            self.assertEqual(response.status_code, 400)
        for role, allowed in (("anon", {302}), ("other", {404}),
                              ("moderator", {404}), ("admin", {404})):
            self._expect(role, "POST", delete_path, allowed,
                         {"confirm_title": self.draft["title"]})
        self._expect("owner", "POST", delete_path, {302}, {"confirm_title": "wrong title"})
        self.assertIsNotNone(self._game(draft))

        # Screenshot status and retry are owner-only, including for staff.
        from app import config
        from app.services import automatic_screenshots as screenshots
        screenshot_path = f"/dashboard/games/{gid}/screenshot"
        with mock.patch.object(config, "AUTO_SCREENSHOTS_ENABLED", True):
            screenshots.heartbeat(ready=True)
            for method in ("GET", "POST"):
                self._expect("anon", method, screenshot_path, {302})
                for role in ("other", "moderator", "admin"):
                    self._expect(role, method, screenshot_path, {404})
            self._expect("owner", "GET", screenshot_path, {200})
            # Only the owner can request a fresh attempt; CSRF is required.
            self._expect("owner", "POST", screenshot_path, {200})
            with self.alice.post(screenshot_path) as response:
                self.assertEqual(response.status_code, 400)

        # Admin GET
        admin_get = {
            "/admin": {"anon": {302}, "owner": {403}, "other": {403}, "moderator": {200}, "admin": {200}},
            "/admin/games": {"anon": {302}, "owner": {403}, "other": {403}, "moderator": {200}, "admin": {200}},
            "/admin/reports": {"anon": {302}, "owner": {403}, "other": {403}, "moderator": {200}, "admin": {200}},
            "/admin/ratings": {"anon": {302}, "owner": {403}, "other": {403}, "moderator": {200}, "admin": {200}},
            "/admin/feedback": {"anon": {302}, "owner": {403}, "other": {403}, "moderator": {200}, "admin": {200}},
            "/admin/users": {"anon": {302}, "owner": {403}, "other": {403}, "moderator": {403}, "admin": {200}},
            "/admin/categories": {"anon": {302}, "owner": {403}, "other": {403}, "moderator": {403}, "admin": {200}},
            "/admin/audit": {"anon": {302}, "owner": {403}, "other": {403}, "moderator": {403}, "admin": {200}},
        }
        for path, policy in admin_get.items():
            for role, allowed in policy.items():
                self._expect(role, "GET", path, allowed)

        # POSTs
        self._expect("anon", "POST", "/logout", {302})
        disposable = self._login("alice")
        logged_out = self._post(disposable, "/logout", {})
        self.assertEqual(logged_out.status_code, 302)
        logged_out.close()

        self._expect(
            "anon",
            "POST",
            f"/games/{pub}/report",
            {302},
            {"reason": "broken", "details": "xxxxxxxxxx"},
        )
        self._expect(
            "other",
            "POST",
            f"/games/{draft}/report",
            {404},
            {"reason": "broken", "details": "xxxxxxxxxx"},
        )

        self._expect("anon", "POST", f"/dashboard/games/{gid}/edit", {302}, {"action": "save", "title": "Nope", "licence_id": str(self._licence_id())})
        self._expect("other", "POST", f"/dashboard/games/{gid}/edit", {404}, {"action": "save", "title": "Nope", "licence_id": str(self._licence_id())})
        self._expect("anon", "POST", f"/dashboard/games/{gid}/remix-from", {302})
        self._expect("other", "POST", f"/dashboard/games/{gid}/remix-from", {404})
        self._expect("other", "POST", f"/dashboard/games/{pid}/remix-from", {302})

        self._expect("anon", "POST", f"/dashboard/games/{gid}/terminal", {302, 400, 404})
        self._expect("other", "POST", f"/dashboard/games/{gid}/terminal", {404})
        self._expect("owner", "POST", f"/dashboard/games/{gid}/terminal", {404})

        self._expect("other", "POST", f"/admin/users/{uid}/status", {403}, {"status": "suspended"})
        self._expect("moderator", "POST", f"/admin/users/{uid}/status", {403}, {"status": "suspended"})
        self._expect("anon", "POST", f"/admin/users/{uid}/status", {302}, {"status": "suspended"})
        self._expect("other", "POST", f"/admin/games/{pid}/status", {403}, {"status": "unpublished", "featured": "0"})
        self._expect("moderator", "POST", f"/admin/games/{pid}/status", {302}, {"status": "published", "featured": "0"})
        self._expect("other", "POST", "/admin/categories", {403}, {"name": "Nope", "slug": "nope"})
        self._expect("moderator", "POST", "/admin/categories", {403}, {"name": "Nope", "slug": "nope"})
        self._expect("other", "POST", f"/admin/reports/{rid}/status", {403}, {"status": "dismissed"})
        self._expect("moderator", "POST", f"/admin/reports/{rid}/status", {302}, {"status": "reviewing"})
        # D94: staff (moderators too) see the copyright checks and ban; only admins lift a ban; a reason is required.
        self._expect("anon", "GET", "/admin/copyright", {302})
        self._expect("other", "GET", "/admin/copyright", {403})
        self._expect("moderator", "GET", "/admin/copyright", {200})
        self._expect("other", "POST", f"/admin/copyright/{pid}/through", {403})
        self._expect("moderator", "POST", f"/admin/copyright/{pid}/through", {302})
        self._expect("anon", "POST", f"/admin/games/{pid}/ban", {302}, {"reason": "pictures"})
        self._expect("other", "POST", f"/admin/games/{pid}/ban", {403}, {"reason": "pictures"})
        self._expect("moderator", "POST", f"/admin/games/{pid}/ban", {400}, {"reason": "not-a-reason"})
        self._expect("moderator", "POST", f"/admin/games/{pid}/unban", {403})
        self._expect("other", "POST", f"/admin/games/{pid}/unban", {403})
        self._expect("admin", "POST", f"/admin/games/{pid}/unban", {302})
        self._expect("anon", "POST", f"/dashboard/games/{gid}/copyright-note", {302}, {"note": "I made it."})
        self._expect("other", "POST", f"/dashboard/games/{gid}/copyright-note", {404}, {"note": "I made it."})
        self._expect("owner", "POST", f"/dashboard/games/{gid}/copyright-note", {409}, {"note": "I made it."})

        # Draft surfaces by role (owner/staff may read metadata; play-frame stays capability-only).
        self._expect("owner", "GET", f"/games/{draft}", {200})
        self._expect("moderator", "GET", f"/games/{draft}", {200})
        self._expect("admin", "GET", f"/games/{draft}", {200})
        self._expect("other", "GET", f"/games/{draft}", {404})
        self._expect("anon", "GET", f"/games/{draft}", {404})
        for role in self.clients:
            self._expect(role, "GET", f"/play-frame/{draft}", {404})

        # Exercise the successful POST using a disposable fixture so the
        # draft above remains available for the full route matrix.
        self._create_game(self.alice, "Matrix Delete Fixture", html=HTML).close()
        disposable = self._game("matrix-delete-fixture")
        self._expect("owner", "POST", f"/dashboard/games/{disposable['id']}/delete",
                     {302}, {"confirm_title": disposable["title"]})
        self.assertIsNone(self._game("matrix-delete-fixture"))

        # Revival adapters execute the same owner/other/staff/anonymous matrix.
        # These are synthetic prompts; no original game content is changed.
        draft_prompt = self._post(self.alice, '/api/community/recipes',
            {'title':'Matrix private prompt', 'prompt':'Private matrix text', 'action':'draft'})
        self.assertEqual(draft_prompt.status_code, 201)
        recipe_id = draft_prompt.json['id']; draft_prompt.close()
        rp = f'/api/community/recipes/{recipe_id}'
        for role in self.clients:
            for path in ('/robots.txt', '/sitemap.xml', '/sitemaps/pages.xml',
                         '/sitemaps/games/1.xml', '/recipes', '/for-creators',
                         '/api/community/recipes', '/api/library/catalogue', '/api/library/state'):
                self._expect(role, 'GET', path, {200})
            self._expect(role, 'GET', '/api/library/game/'+draft, {404})
            self._expect(role, 'GET', '/api/library/recipes/'+str(recipe_id), {404})
            self._expect(role, 'GET', '/api/studio/dashboard', {401} if role=='anon' else {200})
            self._expect(role, 'GET', '/api/community/my-recipes', {401} if role=='anon' else {200})
            self._expect(role, 'GET', '/recipes/new', {302} if role=='anon' else {200})
            self._expect(role, 'GET', rp, {200} if role=='owner' else {404})
            self._expect(role, 'GET', '/recipes/'+str(recipe_id), {200} if role=='owner' else {404})
            for path in ('/recipes/'+str(recipe_id)+'/edit', '/edit/'+draft, '/published/'+pub):
                self._expect(role, 'GET', path, {302} if role=='anon' else {200} if role=='owner' else {404})
            payload={'title':'Matrix private prompt','prompt':'Private matrix text','action':'draft'}
            self._expect(role, 'POST', rp, {401} if role=='anon' else {200} if role=='owner' else {404}, payload)
            self._expect(role, 'POST', rp+'/delete', {401} if role=='anon' else {400} if role=='owner' else {404}, {'confirm_title':'wrong'})
            self._expect(role, 'POST', '/api/community/game/'+draft+'/recipe',
                         {401} if role=='anon' else {200} if role=='owner' else {404}, {'prompt':'', 'share':'0'})
        self._expect('owner', 'POST', rp, {200},
                     {'title':'Matrix private prompt','prompt':'Private matrix text','action':'publish'})
        for role in self.clients:
            self._expect(role, 'GET', rp, {200})
            self._expect(role, 'GET', '/recipes/'+str(recipe_id), {200})
        self._expect('owner', 'POST', rp+'/delete', {200}, {'confirm_title':'Matrix private prompt'})
        self._expect('anon', 'POST', '/api/community/recipes', {401},
                     {'title':'Unauthorized', 'prompt':'No', 'action':'publish'})

        # The optional main-site profile facade is public and stateless for every
        # role. Its route still belongs in the matrix when the flag is off.
        with mock.patch.object(config, "SHORT_PROFILE_URLS_ENABLED", True):
            for role in self.clients:
                self._expect(role, 'GET', '/api/library/profile-page/alice', {200})
                self._expect(role, 'GET', '/api/profile/page/alice', {200})
                self._expect(role, 'GET', '/api/profile/alice', {200})
                self._expect(role, 'GET', '/api/teacher-shares/collections', {200})
                self._expect(role, 'GET', '/api/teacher-shares/my-folders', {404})

        # Teacher ratings. The play requests above already recorded a signed-in open.
        rating_body = {'recommend': '1', 'comment': 'Clear on the board.'}
        rating_path = '/api/community/game/' + pub + '/rating'
        self._expect('anon', 'POST', rating_path, {401}, rating_body)
        self._expect('owner', 'POST', rating_path, {403}, rating_body)
        self._expect('other', 'POST', '/api/community/game/' + draft + '/rating', {404}, rating_body)
        self._expect('moderator', 'POST', '/api/community/game/' + draft + '/rating', {404}, rating_body)
        self._expect('admin', 'POST', '/api/community/game/' + draft + '/rating', {404}, rating_body)
        self._expect('other', 'POST', rating_path, {200}, rating_body)
        self._expect('moderator', 'POST', rating_path, {200}, rating_body)
        self._expect('admin', 'POST', rating_path, {200}, rating_body)
        from app.db import fetchone, get_db
        with get_db() as db:
            bob_rating = fetchone(db, """SELECT r.id FROM game_ratings r JOIN users u ON u.id=r.user_id
                                          WHERE u.username='bob' ORDER BY r.id DESC LIMIT 1""")
        bob_rating_id = bob_rating['id']
        self._expect('anon', 'POST', f'/admin/ratings/{bob_rating_id}', {302}, {'action': 'approve_comment'})
        self._expect('owner', 'POST', f'/admin/ratings/{bob_rating_id}', {403}, {'action': 'approve_comment'})
        self._expect('other', 'POST', f'/admin/ratings/{bob_rating_id}', {403}, {'action': 'hide_comment'})
        self._expect('moderator', 'POST', f'/admin/ratings/{bob_rating_id}', {302}, {'action': 'approve_comment'})
        self._expect('admin', 'POST', f'/admin/ratings/{bob_rating_id}', {302}, {'action': 'hide_comment'})
        self._expect('anon', 'POST', rating_path + '/delete', {401})
        self._expect('owner', 'POST', rating_path + '/delete', {404})
        self._expect('other', 'POST', rating_path + '/delete', {200})
        self._expect('moderator', 'POST', rating_path + '/delete', {200})
        self._expect('admin', 'POST', rating_path + '/delete', {200})

        # Game stars: anyone may star a published game after opening it to play,
        # except its creator. Drafts can never be starred. Removing a star that
        # is not there changes nothing and answers with the current state.
        stars_path = '/api/community/game/' + pub + '/stars'
        for role in self.clients:
            self._expect(role, 'GET', '/games/' + pub + '/play', {200})
            self._expect(role, 'POST', '/api/community/game/' + draft + '/stars', {404})
            self._expect(role, 'POST', '/api/community/game/' + draft + '/stars/delete', {404})
        self._expect('owner', 'POST', stars_path, {403})
        for role in ('anon', 'other', 'moderator', 'admin'):
            self._expect(role, 'POST', stars_path, {200})
            self._expect(role, 'POST', stars_path + '/delete', {200})
        self._expect('owner', 'POST', stars_path + '/delete', {200})

        # Comments: signed-in accounts only; authors delete their own; anyone
        # reports visible comments; only staff moderate.
        comments_path = '/api/community/game/' + pub + '/comments'
        comment_body = {'body': 'Matrix comment about the class game.'}
        self._expect('anon', 'POST', comments_path, {401}, comment_body)
        for role in self.clients:
            self._expect(role, 'POST', '/api/community/game/' + draft + '/comments', {404}, comment_body)
        for role in ('owner', 'other', 'moderator', 'admin'):
            self._expect(role, 'POST', comments_path, {201}, comment_body)
        with get_db() as db:
            bob_comment = fetchone(db, """SELECT c.id FROM game_comments c JOIN users u ON u.id=c.user_id
                                          WHERE u.username='bob' ORDER BY c.id DESC LIMIT 1""")['id']
            visible = [row['id'] for row in db.execute("SELECT id FROM game_comments WHERE status='visible' ORDER BY id")]
        # Staff comments publish at once. Three distinct reports send one back to
        # the queue, so each comment here receives at most three.
        targets = {'anon': visible[0], 'owner': visible[0], 'other': visible[1], 'moderator': visible[1], 'admin': visible[0]}
        for role in self.clients:
            self._expect(role, 'POST', f'/api/community/comments/{bob_comment}/report', {404}, {'reason': 'spam'})
            self._expect(role, 'POST', f'/api/community/comments/{targets[role]}/report', {200}, {'reason': 'other'})
        moderate = f'/admin/feedback/comments/{bob_comment}'
        self._expect('anon', 'POST', moderate, {302}, {'action': 'approve'})
        self._expect('owner', 'POST', moderate, {403}, {'action': 'approve'})
        self._expect('other', 'POST', moderate, {403}, {'action': 'approve'})
        self._expect('moderator', 'POST', moderate, {302}, {'action': 'approve'})
        # Approve (not hide): an author may delete only a pending or visible comment.
        self._expect('admin', 'POST', moderate, {302}, {'action': 'approve'})
        star_admin = f'/admin/feedback/stars/{pid}'
        self._expect('anon', 'POST', star_admin, {302}, {'action': 'restore_votes'})
        self._expect('owner', 'POST', star_admin, {403}, {'action': 'restore_votes'})
        self._expect('other', 'POST', star_admin, {403}, {'action': 'hide_visitor_votes'})
        self._expect('moderator', 'POST', star_admin, {302}, {'action': 'hide_visitor_votes'})
        self._expect('admin', 'POST', star_admin, {302}, {'action': 'restore_votes'})
        delete_comment = f'/api/community/comments/{bob_comment}/delete'
        self._expect('anon', 'POST', delete_comment, {401})
        for role in ('owner', 'moderator', 'admin'):
            self._expect(role, 'POST', delete_comment, {404})
        self._expect('other', 'POST', delete_comment, {200})
        self._expect('other', 'POST', delete_comment, {404})

        # Teacher-owned curriculum organisation. Staff do not inherit access to
        # another teacher's private tree; files have the same inherited policy.
        import io
        created = self._post(self.alice, '/api/community/collections',
                             {'title': 'Matrix private curriculum', 'kind': 'curriculum'})
        self.assertEqual(created.status_code, 201)
        key = created.json['public_id']; created.close()
        route = '/api/community/collections/' + key
        resource = self._post(self.alice, route + '/items',
            {'revision': 1, 'kind': 'file', 'title': 'Matrix private worksheet',
             'file': (io.BytesIO(b'Private worksheet bytes'), 'worksheet.txt')})
        self.assertEqual(resource.status_code, 200); resource.close()
        child = self._post(self.alice, '/api/community/collections',
            {'title': 'Matrix nested unit', 'kind': 'unit', 'parent': key, 'revision': 2})
        self.assertEqual(child.status_code, 201)
        child_key = child.json['public_id']; child.close()
        detail = self.alice.get('/api/studio/collections/' + key)
        file_id = detail.json['items'][0]['id']
        revision = detail.json['revision']; detail.close()
        file_route = '/collection-files/' + str(file_id)
        for role in self.clients:
            self._expect(role, 'GET', '/collections', {200})
            self._expect(role, 'GET', '/api/library/collections', {200})
            self._expect(role, 'GET', '/dashboard/folders', {302} if role == 'anon' else {200})
            for resource in ('my-folders', 'my-folder-tree', 'collection-choices'):
                self._expect(role, 'GET', '/api/studio/' + resource, {401} if role == 'anon' else {200})
            for path in ('/collections/' + key, '/collections/' + child_key,
                         '/api/studio/collections/' + key, file_route):
                self._expect(role, 'GET', path, {200} if role == 'owner' else {404})
            self._expect(role, 'GET', '/api/library/collections/' + key, {404})
            self._expect(role, 'POST', '/api/community/collections', {401} if role == 'anon' else {201},
                         {'title': 'Matrix owned folder ' + role})
            # A stale owner's revision fails; other principals cannot reach the
            # record. Exercise every mutation URL pattern without changing it.
            for path in (route, route + '/items', route + '/reorder',
                         route + '/items/' + str(file_id) + '/edit'):
                self._expect(role, 'POST', path,
                    {401} if role == 'anon' else {409} if role == 'owner' else {404},
                    {'revision': 999999, 'title': 'No change'})
        self._expect('owner', 'POST', route, {200},
            {'revision': revision, 'title': 'Matrix private curriculum', 'kind': 'curriculum',
             'visibility': 'public', 'share_confirm': '1'})
        for role in self.clients:
            for path in ('/collections/' + key, '/collections/' + child_key,
                         '/api/library/collections/' + key, file_route):
                self._expect(role, 'GET', path, {200})
        self._expect('owner', 'POST', route, {200},
            {'revision': revision + 1, 'title': 'Matrix private curriculum', 'kind': 'curriculum',
             'visibility': 'private'})
        for role in self.clients:
            for path in ('/collections/' + key, '/collections/' + child_key, file_route):
                self._expect(role, 'GET', path, {200} if role == 'owner' else {404})

        # Lesson bags: public games only, the same for every principal; saving
        # needs a session and creates a private folder owned by the saver.
        for role in self.clients:
            self._expect(role, 'GET', '/lessons', {200})
            self._expect(role, 'GET', '/lessons/play?games=' + pub + ',' + draft, {200})
            self._expect(role, 'GET', '/api/library/lesson-search?q=w2d', {200})
            self._expect(role, 'GET', '/api/library/lesson?games=' + pub + ',' + draft, {200})
            lesson = self.clients[role].get('/api/library/lesson?games=' + draft)
            self.assertEqual(lesson.json['games'], [], role); lesson.close()
            self._expect(role, 'POST', '/api/community/lessons', {401} if role == 'anon' else {400},
                         {'title': 'Matrix draft lesson', 'games': draft})
        published_lesson_game = self._create_game(self.alice, 'Matrix lesson game', action='publish', attested=True)
        self.assertEqual(published_lesson_game.status_code, 302); published_lesson_game.close()
        lesson_slug = self._game('matrix-lesson-game')['slug']
        for role in self.clients:
            self._expect(role, 'POST', '/api/community/lessons', {401} if role == 'anon' else {201},
                         {'title': 'Matrix lesson ' + role, 'games': lesson_slug})

        # The Class Cup plays the owner's Game carousel selection for signed-in teachers only; the
        # public API never lists the selection.
        for role in self.clients:
            self._expect(role, 'GET', '/class-cup', {302} if role == 'anon' else {200})
            self._expect(role, 'GET', '/api/library/carousel', {401})
            self._expect(role, 'GET', '/api/studio/carousel', {401} if role == 'anon' else {200})

        # Game cartridges (7 Nov 2026): Make a cartridge is a public page; checking a pasted reply needs a
        # session (and the site's CSRF check) and stores nothing.
        for role in self.clients:
            self._expect(role, 'GET', '/make-a-cartridge', {301})
            self._expect(role, 'GET', '/make-a-lesson', {200})
            self._expect(role, 'POST', '/api/community/cartridges/check', {401} if role == 'anon' else {200},
                         {'text': 'GAME CARTRIDGE\nTitle: Matrix\nWORDS\ncat | 貓\nEND CARTRIDGE'})
        # Saved cartridges are private: only their own teacher reads, edits or archives them (staff included:
        # everyone else gets 404), and the public library never serves one.
        made = self._post(self.alice, '/api/community/cartridges',
                          {'text': 'GAME CARTRIDGE\nTitle: Matrix cartridge\nWORDS\ncat | 貓\nEND CARTRIDGE'})
        self.assertEqual(made.status_code, 201)
        cart_key = made.json['public_id']; made.close()
        for role in self.clients:
            self._expect(role, 'GET', '/dashboard/cartridges', {301})
            self._expect(role, 'GET', '/dashboard/cartridges/' + cart_key, {301})
            self._expect(role, 'GET', '/dashboard/lessons', {302} if role == 'anon' else {200})
            self._expect(role, 'GET', '/dashboard/lessons/' + cart_key, {302} if role == 'anon' else {200} if role == 'owner' else {404})
            self._expect(role, 'GET', '/api/studio/cartridges/' + cart_key, {401} if role == 'anon' else {200} if role == 'owner' else {404})
            self._expect(role, 'GET', '/api/studio/cartridges/' + cart_key + '/play', {401} if role == 'anon' else {200} if role == 'owner' else {404})
            self._expect(role, 'GET', '/api/library/cartridges/' + cart_key, {404})
            self._expect(role, 'GET', '/api/library/my-cartridges', {404})
            self._expect(role, 'POST', '/api/community/cartridges/' + cart_key + '/archive', {401} if role == 'anon' else {404},
                         {'revision': 1}) if role != 'owner' else None
            self._expect(role, 'POST', '/api/community/cartridges', {401} if role == 'anon' else {201},
                         {'text': 'GAME CARTRIDGE\nTitle: Matrix ' + role + '\nWORDS\ndog | 狗\nEND CARTRIDGE'})
        self._expect('owner', 'POST', '/api/community/cartridges/' + cart_key + '/archive', {200}, {'revision': 1})

        # Lesson record selectors travel in signed-in form bodies.
        records = "/api/community/lesson-records"
        lesson_text = "LESSON\nTitle: Matrix animals\nWORDS\ncat | 貓\nEND LESSON"
        with self._post(self.alice, records, {"text": lesson_text}) as saved:
            self.assertEqual(saved.status_code, 201)
            lesson_id = saved.json["public_id"]
        selector = {"id": lesson_id, "revision": 1}
        edited = {**selector, "text": lesson_text.replace("Matrix animals", "Matrix animal practice")}
        for role, client in self.clients.items():
            signed_in = role != "anon"
            self._expect(role, "GET", "/dashboard/lessons/edit", {200} if signed_in else {302})
            self._expect(role, "POST", records + "/check", {200} if signed_in else {401}, {"text": lesson_text})
            self._expect(role, "POST", records, {201} if signed_in else {401}, {"text": lesson_text})
            self._expect(role, "GET", "/api/library/my-lessons", {404})
            with client.get("/api/studio/my-lessons") as listed:
                self.assertEqual(listed.status_code, 200 if signed_in else 401, role)
                if signed_in:
                    ids = {lesson["public_id"] for lesson in listed.json["lessons"]}
                    self.assertEqual(lesson_id in ids, role == "owner", role)
            if role == "owner":
                self._expect(role, "POST", records + "/open", {200}, selector)
                self._expect(role, "POST", records + "/play", {200}, selector)
            else:
                status = {404} if signed_in else {401}
                for action in ("open", "play", "save", "archive", "restore", "delete"):
                    self._expect(role, "POST", records + "/" + action, status, edited if action == "save" else selector)
        self._expect("owner", "POST", records + "/save", {200}, edited)
        for action, revision in (("archive", 2), ("restore", 3), ("archive", 4), ("delete", 5)):
            self._expect("owner", "POST", records + "/" + action, {200}, {"id": lesson_id, "revision": revision})
        self._expect("owner", "POST", records + "/open", {404}, selector)

        # Discovery and activity remain public-only for every principal.
        from app.services.game_activity import short_code
        for role in self.clients:
            self._expect(role, 'GET', '/school-it', {200})
            self._expect(role, 'GET', '/api/library/school-it', {200})
            self._expect(role, 'GET', '/api/library/popular', {200})
            # The published fixture may have been moderated during this matrix;
            # use a fresh public game for the short-link and activity checks.
        created_chart = self._create_game(self.alice, 'Matrix public chart', action='publish', attested=True)
        self.assertEqual(created_chart.status_code, 302)
        created_chart.close()
        chart_game = self._game('matrix-public-chart')
        for role in self.clients:
            self._expect(role, 'GET', '/g/' + short_code(chart_game['id']), {302})
            self._expect(role, 'POST', '/api/community/game/' + chart_game['slug'] + '/activity',
                         {200}, {'event': 'play_start'})
            self._expect(role, 'POST', '/api/community/game/' + draft + '/activity',
                         {404}, {'event': 'play_start'})
        for role in self.clients:
            code = 302 if role == "anon" else 200 if role in ("moderator", "admin") else 403
            self._expect(role, "GET", "/admin/listings", {code})
            self._expect(role, "GET", f"/games/{pub}/report", {200})
            self._expect(role, "GET", "/admin/listings/0", {404 if code == 200 else code})
            self._expect(role, "POST", "/admin/listings/0", {404 if code == 200 else code})
            self._expect(role, "GET", "/admin/listings/0/_preview_session/x/index.html", {404})

        # Confirm every endpoint was at least referenced by using url_map.
        seen = {rule.endpoint for rule in self.app.url_map.iter_rules() if rule.endpoint != "static"}
        self.assertEqual(seen, ROUTE_MATRIX_ENDPOINTS)


class TerminalCrossUserTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._patch = mock.patch.dict(
            os.environ,
            {
                "CBG_SKIP_DOTENV": "1",
                "CBG_DEV": "0",
                "CBG_ENVIRONMENT": "staging",
                "SECRET_KEY": "integration-only-flask-secret-material-0001",
                "BASE_PATH": "",
                "PUBLIC_BASE_URL": "https://portal-staging.classboardgames.com",
                "PORTAL_ORIGIN": "https://portal-staging.classboardgames.com",
                "PORTAL_RELEASE": "w2d-authz-terminal",
                "TERMINAL_ORIGIN": "https://classboard-terminal-worker-staging.joeupandup.workers.dev",
                "TERMINAL_LAUNCH_ENABLED": "0",
                "LAUNCH_HMAC_KEYRING": '{"stage_2026": "integration-only-launch-secret-material-0002"}',
                "LAUNCH_HMAC_ACTIVE_KID": "stage_2026",
                "SESSION_COOKIE_SECURE": "1",
                "STORAGE_ROOT": str(Path(self._tmp.name) / "storage"),
                "DATABASE_PATH": str(Path(self._tmp.name) / "portal.sqlite3"),
                "DATABASE_URL": "",
                "MAIL_ENABLED": "0",
                "ADMIN_BOOTSTRAP_USERNAME": "",
                "ADMIN_BOOTSTRAP_EMAIL": "",
                "ADMIN_BOOTSTRAP_PASSWORD": "",
            },
            clear=True,
        )
        self._patch.start()
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        from app import create_app
        from app import config as app_config

        self.app = create_app()
        self.app.testing = True
        self._launch_patch = mock.patch.object(app_config, "TERMINAL_LAUNCH_ENABLED", True)
        self._launch_patch.start()

    def tearDown(self):
        self._launch_patch.stop()
        self._patch.stop()
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        self._tmp.cleanup()

    def _create_user_and_game(self, username):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        with get_db() as db:
            execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?, 'teacher','active',?,1,?,?)""",
                (username, f"{username}@example.test", hash_password("SecurePass!23"), username, now, now, now),
            )
            user = fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))
            licence = fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")
            cursor = execute(
                db,
                """INSERT INTO games(public_id,slug,owner_id,title,description,status,licence_id,
                   ingest_path,current_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,'draft',?,'paste',1,?,?)""",
                (
                    f"game_{username}_0001",
                    username.replace("_", "-"),
                    user["id"],
                    f"{username} game",
                    "test",
                    licence["id"],
                    now,
                    now,
                ),
            )
            return int(user["id"]), int(cursor.lastrowid)

    def test_other_teacher_cannot_launch_foreign_terminal(self):
        owner_id, owner_game = self._create_user_and_game("owner_one")
        other_id, _other_game = self._create_user_and_game("owner_two")
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["uid"] = other_id
            session["auth_v"] = 1
            session["_csrf"] = "terminal-test-csrf-token"
        response = client.post(
            f"/dashboard/games/{owner_game}/terminal",
            data={"csrf_token": "terminal-test-csrf-token"},
            base_url="https://portal-staging.classboardgames.com",
        )
        # Owner check 404, or fail-closed login/CSRF if the host-only cookie is not replayed.
        self.assertIn(response.status_code, (302, 400, 403, 404))
        response.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            self.assertIsNone(fetchone(db, "SELECT id FROM sandbox_runs"))


if __name__ == "__main__":
    unittest.main()
