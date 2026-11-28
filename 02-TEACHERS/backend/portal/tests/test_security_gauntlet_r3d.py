"""Wave-2 Lane D round 3: IDOR mutations of mixed-case public_id, BASE_PATH,
double-slash URLs, UTF-8 CSRF, and unpublished lineage leftovers.

IDs CBG-SEC-143–147. Round-1 CBG-SEC-023 stays in w2d and is not re-filed.
Round-2 IDs 083–087 were unused and are not reused.
These tests hit live Flask responses (status + body + DB row). They fail if a
control is deleted (UTF-8 CSRF must be 400, not 500/404; BASE_PATH must not
expose unprefixed dashboard rows).
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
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
    ROUTE_MATRIX_ENDPOINTS,
    _AuthzApp,
    _fresh_env,
)

SECRETS = ("SECRET_DRAFT_BODY", "PARENT_UNPUB_SECRET_CONTENT", "UPDATED-V2-SECRET")
PUBLIC_HTML = "<!DOCTYPE html><html><body>PUBLIC_BODY_MARKER</body></html>"
UTF8_CSRF_MUTATIONS = (
    ("bom", "\ufeff"),
    ("rtl", "\u202e"),
    ("accent", "é"),
    ("emoji", "😀"),
    ("latin1", "\u00ff"),
)


def _text(response):
    raw = response.get_data()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", "replace")


def _has_game_href(body, slug):
    return re.search(rf'href="(?:/upload)?/games/{re.escape(slug)}(?:["?#]|$)', body) is not None


def _pid_variants(public_id):
    return (
        public_id,
        public_id.upper(),
        public_id[:1].upper() + public_id[1:],
        public_id.swapcase(),
    )


class _PrefixedAuthzApp(_AuthzApp):
    """Same principals as _AuthzApp, blueprints mounted at BASE_PATH=/upload."""

    prefix = "/upload"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name, BASE_PATH=self.prefix)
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

    def _csrf(self, client):
        response = client.get(self.prefix + "/")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _post(self, client, path, data=None, **kwargs):
        payload = dict(data or {})
        payload["csrf_token"] = self._csrf(client)
        target = path if path.startswith(self.prefix) else self.prefix + path
        return client.post(target, data=payload, **kwargs)


class Round3RouteInventoryTests(_AuthzApp):
    def test_round3_still_has_no_unmatrixed_routes(self):
        live = {
            rule.endpoint
            for rule in self.app.url_map.iter_rules()
            if rule.endpoint and rule.endpoint != "static"
        }
        self.assertEqual(sorted(live), sorted(ROUTE_MATRIX_ENDPOINTS))


class MixedCasePublicIdHttpTests(_AuthzApp):
    """Seed: CBG-SEC-095 case-variant public_id on HTTP routes (not storage APIs)."""

    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice,
            "Alice Public Game",
            action="publish",
            attested=True,
            html=PUBLIC_HTML,
        ).close()
        self.published = self._game("alice-public-game")

    def test_mixed_case_public_id_is_not_an_http_object_key(self):
        pid = self.draft["public_id"]
        slug = self.draft["slug"]
        pub_slug = self.published["slug"]
        paths = []
        for ident in _pid_variants(pid):
            paths.extend(
                [
                    f"/play-frame/{ident}",
                    f"/game-asset/{ident}/index.html",
                    f"/game-thumb/{ident}",
                    f"/download/{ident}.html",
                    f"/download/{ident}.zip",
                    f"/games/{ident}",
                    f"/games/{ident}/play",
                    f"/games/{ident}/source",
                    f"/dashboard/games/{ident}/edit",
                    f"/game-asset/{pub_slug}/{ident}/v1/index.html",
                    f"/game-asset/{slug}/_preview_session/{ident}/index.html",
                ]
            )
        for path in paths:
            with self.subTest(path=path):
                response = self.bob.get(path)
                body = _text(response)
                self.assertIn(response.status_code, (404, 400, 308, 301), path)
                for needle in SECRETS:
                    self.assertNotIn(needle, body, path)
                self.assertNotIn("PUBLIC_BODY_MARKER", body, path)
                self.assertNotIn("Traceback", body, path)
                response.close()

    def test_public_html_does_not_emit_public_id_or_html_path(self):
        needles = {
            self.draft["public_id"],
            self.published["public_id"],
            self.draft["public_id"].upper(),
            self.published["public_id"].upper(),
            f"games/{self.published['public_id']}",
            f"games/{self.draft['public_id']}",
        }
        surfaces = [
            (self.anon, f"/games/{self.published['slug']}"),
            (self.anon, f"/games/{self.published['slug']}/play"),
            (self.bob, f"/games/{self.published['slug']}/source"),
            (self.anon, f"/play-frame/{self.published['slug']}"),
            (self.anon, "/explore"),
            (self.anon, "/"),
            (self.anon, "/teachers/alice"),
            (self.alice, f"/dashboard/games/{self.published['id']}/edit"),
        ]
        for client, path in surfaces:
            with self.subTest(path=path):
                response = client.get(path, follow_redirects=(path == "/explore"))
                if path == "/explore":
                    self.assertEqual(len(response.history), 1)
                    redirect_response = response.history[0]
                    self.assertEqual(redirect_response.status_code, 302)
                    self.assertTrue(redirect_response.location.startswith("/explore?"))
                    for needle in needles:
                        self.assertNotIn(needle, redirect_response.location)
                body = _text(response)
                self.assertEqual(response.status_code, 200, path)
                for needle in needles:
                    self.assertNotIn(needle, body, path)
                response.close()

    def test_planted_mixed_case_public_id_fails_closed_on_file_routes(self):
        from app.db import execute, get_db

        mixed = self.published["public_id"].upper()
        with get_db() as db:
            execute(
                db,
                "UPDATE games SET public_id = ? WHERE id = ?",
                (mixed, self.published["id"]),
            )
        slug = self.published["slug"]
        file_routes = (
            f"/play-frame/{slug}",
            f"/game-asset/{slug}/index.html",
            f"/download/{slug}.html",
            f"/download/{slug}.zip",
            f"/game-thumb/{slug}",
        )
        for path in file_routes:
            with self.subTest(path=path):
                # Downloads need a free account (6 Nov 2026), so another signed-in teacher asks for them.
                response = (self.bob if path.startswith("/download/") else self.anon).get(path)
                body = _text(response)
                self.assertNotEqual(response.status_code, 500, path)
                self.assertIn(response.status_code, (404, 415), path)
                self.assertNotIn("PUBLIC_BODY_MARKER", body, path)
                self.assertNotIn("Traceback", body, path)
                self.assertNotIn("StoragePathError", body, path)
                response.close()
        detail = self.anon.get(f"/games/{slug}")
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn("PUBLIC_BODY_MARKER", _text(detail))
        detail.close()
        source = self.bob.get(f"/games/{slug}/source")
        self.assertEqual(source.status_code, 200)
        self.assertNotIn("PUBLIC_BODY_MARKER", _text(source))
        source.close()

    def test_mass_assigned_mixed_case_public_id_is_ignored(self):
        planted = self.draft["public_id"].upper()
        created = self._post(
            self.bob,
            "/dashboard/games/new",
            {
                "title": "Bob Mass Pid",
                "ingest_path": "paste",
                "html": HTML,
                "licence_id": str(self._licence_id()),
                "action": "publish",
                "ownership_attested": "1",
                "public_id": planted,
                "owner_id": str(self.alice_user["id"]),
            },
            content_type="multipart/form-data",
        )
        created.close()
        row = self._game("bob-mass-pid")
        self.assertIsNotNone(row)
        self.assertEqual(row["owner_id"], self.bob_user["id"])
        self.assertNotEqual(row["public_id"], planted)
        self.assertEqual(row["public_id"], row["public_id"].lower())
        self.assertNotEqual(row["public_id"], self.draft["public_id"])


class BasePathTenancyTests(_PrefixedAuthzApp):
    """Seed: CBG-SEC-089 BASE_PATH must not skip owner/admin checks."""

    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True, html=PUBLIC_HTML
        ).close()
        self.published = self._game("alice-public-game")

    def test_unprefixed_routes_do_not_serve_or_mutate_under_base_path(self):
        gid = self.draft["id"]
        for path in (
            f"/games/{self.published['slug']}",
            f"/play-frame/{self.published['slug']}",
            f"/dashboard/games/{gid}/edit",
            "/admin/users",
            f"/games/{self.draft['slug']}",
            "/",
        ):
            with self.subTest(path=path):
                response = self.bob.get(path)
                self.assertEqual(response.status_code, 404, path)
                self.assertNotIn("SECRET_DRAFT_BODY", _text(response))
                self.assertNotIn("PUBLIC_BODY_MARKER", _text(response))
                response.close()

    def test_prefixed_owner_checks_still_bind(self):
        prefix = self.prefix
        gid = self.draft["id"]
        pid = self.draft["public_id"]
        owner = self.alice.get(f"{prefix}/dashboard/games/{gid}/edit")
        self.assertEqual(owner.status_code, 200)
        self.assertIn("Alice Draft Secret", _text(owner))
        owner.close()
        other = self.bob.get(f"{prefix}/dashboard/games/{gid}/edit")
        self.assertEqual(other.status_code, 404)
        self.assertNotIn("SECRET_DRAFT_BODY", _text(other))
        self.assertNotIn("Alice Draft Secret", _text(other))
        other.close()
        anon = self.anon.get(f"{prefix}/dashboard/games/{gid}/edit")
        self.assertEqual(anon.status_code, 302)
        self.assertIn("/login", anon.headers.get("Location", ""))
        anon.close()
        admin = self.bob.get(f"{prefix}/admin/users")
        self.assertEqual(admin.status_code, 403)
        self.assertNotIn(self.alice_user["email"], _text(admin))
        admin.close()
        for path in (
            f"{prefix}/play-frame/{self.draft['slug']}",
            f"{prefix}/play-frame/{pid}",
            f"{prefix}/play-frame/{pid.upper()}",
            f"{prefix}/game-asset/{pid}/index.html",
            f"{prefix}/games/{self.draft['slug']}",
            f"{prefix}/download/{self.draft['slug']}.html",
        ):
            with self.subTest(path=path):
                response = self.bob.get(path)
                self.assertEqual(response.status_code, 404, path)
                self.assertNotIn("SECRET_DRAFT_BODY", _text(response))
                response.close()
        live = self.anon.get(f"{prefix}/play-frame/{self.published['slug']}")
        self.assertEqual(live.status_code, 200)
        self.assertIn("PUBLIC_BODY_MARKER", _text(live))
        live.close()

    def test_prefixed_utf8_csrf_does_not_mutate_foreign_rows(self):
        token = self._csrf(self.bob)
        path = f"{self.prefix}/dashboard/games/{self.draft['id']}/edit"
        payload = {
            "action": "publish",
            "title": "Hacked",
            "licence_id": str(self._licence_id()),
            "ownership_attested": "1",
            "csrf_token": "\ufeff" + token,
        }
        response = self.bob.post(path, data=payload)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("TypeError", _text(response))
        response.close()
        headered = self.bob.post(
            path,
            data={
                "action": "publish",
                "title": "Hacked",
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
            },
            headers={"X-CSRF-Token": token + "😀"},
        )
        self.assertEqual(headered.status_code, 400)
        headered.close()
        valid = self._post(
            self.bob,
            f"/dashboard/games/{self.draft['id']}/edit",
            {
                "action": "publish",
                "title": "Hacked",
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
            },
        )
        self.assertEqual(valid.status_code, 404)
        valid.close()
        row = self._game(self.draft["slug"])
        self.assertEqual(row["status"], "draft")
        self.assertEqual(row["title"], "Alice Draft Secret")


def _assert_no_object_on_slashy_path(test, client, path, *, emails=True):
    """Empty-segment URLs must not serve a tenant object (404, or 308 then 403/404)."""
    response = client.get(path)
    body = _text(response)
    test.assertNotEqual(response.status_code, 200, path)
    test.assertIn(response.status_code, (404, 400, 403, 405, 308, 301), path)
    for needle in SECRETS:
        test.assertNotIn(needle, body, path)
    test.assertNotIn("PUBLIC_BODY_MARKER", body, path)
    if emails:
        test.assertNotIn(test.alice_user["email"], body, path)
    if response.status_code in (301, 308):
        followed = client.get(path, follow_redirects=True)
        followed_body = _text(followed)
        test.assertIn(followed.status_code, (403, 404, 400, 405), path)
        test.assertNotEqual(followed.status_code, 200, path)
        for needle in SECRETS:
            test.assertNotIn(needle, followed_body, path)
        if emails:
            test.assertNotIn(test.alice_user["email"], followed_body, path)
        followed.close()
    response.close()


class DoubleSlashUrlTests(_AuthzApp):
    """Seed: empty-segment / host-relative // must not skip authz.

    Product pin: ``url_map.merge_slashes = False`` (factory) so ``//`` is 404,
    not a 308 onto the canonical owner/admin view. If merge is re-enabled,
    follow still has to be 403/404 without the draft body or emails.
    """

    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True, html=PUBLIC_HTML
        ).close()
        self.published = self._game("alice-public-game")

    def test_double_slash_get_does_not_leak_foreign_or_draft_objects(self):
        self.assertFalse(self.app.url_map.merge_slashes)
        slug = self.published["slug"]
        gid = self.draft["id"]
        paths = (
            f"//games/{slug}",
            f"//play-frame/{slug}",
            "//admin/users",
            f"//dashboard/games/{gid}/edit",
            f"/games//{slug}",
            f"/games/{slug}//play",
            "/admin//users",
            f"/dashboard//games/{gid}/edit",
            f"/dashboard/games//{gid}/edit",
            f"/dashboard/games/{gid}//edit",
            f"/download//{slug}.html",
            f"/game-thumb//{slug}",
            f"/play-frame//{slug}",
            f"/game-asset//{slug}/index.html",
            f"/admin/%2f/users",
            f"/dashboard/games/%2f/{gid}/edit",
        )
        for path in paths:
            with self.subTest(path=path):
                _assert_no_object_on_slashy_path(self, self.bob, path)
                _assert_no_object_on_slashy_path(self, self.anon, path)
        # Canonical controls: teacher admin is 403, not 200 with emails;
        # other teacher cannot open Alice's edit; published frame is 200.
        denied = self.bob.get("/admin/users")
        self.assertEqual(denied.status_code, 403)
        self.assertNotIn(self.alice_user["email"], _text(denied))
        denied.close()
        foreign = self.bob.get(f"/dashboard/games/{gid}/edit")
        self.assertEqual(foreign.status_code, 404)
        foreign.close()
        live = self.anon.get(f"/play-frame/{slug}")
        self.assertEqual(live.status_code, 200)
        self.assertIn("PUBLIC_BODY_MARKER", _text(live))
        live.close()

    def test_double_slash_post_does_not_mutate_foreign_rows(self):
        gid = self.draft["id"]
        token = self._csrf(self.bob)
        payload = {
            "csrf_token": token,
            "action": "publish",
            "title": "Hacked",
            "licence_id": str(self._licence_id()),
            "ownership_attested": "1",
        }
        bounced = self.bob.post(f"/dashboard//games/{gid}/edit", data=payload)
        self.assertIn(bounced.status_code, (404, 400, 308, 405))
        self.assertNotEqual(bounced.status_code, 200)
        bounced.close()
        followed = self.bob.post(
            f"/dashboard//games/{gid}/edit", data=payload, follow_redirects=True
        )
        self.assertIn(followed.status_code, (400, 404, 405, 308))
        followed.close()
        row = self._game(self.draft["slug"])
        self.assertEqual(row["status"], "draft")
        self.assertEqual(row["title"], "Alice Draft Secret")
        self.assertEqual(row["owner_id"], self.alice_user["id"])


class DoubleSlashPrefixedTests(_PrefixedAuthzApp):
    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True, html=PUBLIC_HTML
        ).close()
        self.published = self._game("alice-public-game")

    def test_prefixed_double_slash_follow_stays_owner_checked(self):
        self.assertFalse(self.app.url_map.merge_slashes)
        gid = self.draft["id"]
        prefix = self.prefix
        slug = self.published["slug"]
        paths = (
            f"{prefix}/dashboard//games/{gid}/edit",
            f"{prefix}//dashboard/games/{gid}/edit",
            f"{prefix}/admin//users",
            f"{prefix}/play-frame//{self.draft['slug']}",
            f"{prefix}/play-frame//{slug}",
            f"{prefix}/games//{slug}",
        )
        for path in paths:
            with self.subTest(path=path):
                _assert_no_object_on_slashy_path(self, self.bob, path)
                _assert_no_object_on_slashy_path(self, self.anon, path)
        owner = self.alice.get(f"{prefix}/dashboard/games/{gid}/edit")
        self.assertEqual(owner.status_code, 200)
        owner.close()
        live = self.anon.get(f"{prefix}/play-frame/{slug}")
        self.assertEqual(live.status_code, 200)
        self.assertIn("PUBLIC_BODY_MARKER", _text(live))
        live.close()


class CsrfUtf8MutationTests(_AuthzApp):
    """Seed: CBG-SEC-088 UTF-8 CSRF on mutating IDOR routes must 400, never write."""

    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Alice Draft Secret", html=DRAFT_HTML).close()
        self.draft = self._game("alice-draft-secret")
        self._create_game(
            self.alice, "Alice Public Game", action="publish", attested=True
        ).close()
        self.published = self._game("alice-public-game")

    def test_utf8_csrf_is_400_not_500_and_does_not_skip_owner_checks(self):
        token = self._csrf(self.bob)
        targets = [
            (
                f"/dashboard/games/{self.draft['id']}/edit",
                {
                    "action": "publish",
                    "title": "Hacked",
                    "licence_id": str(self._licence_id()),
                    "ownership_attested": "1",
                },
            ),
            (f"/dashboard/games/{self.published['id']}/remix-from", {}),
            (
                f"/admin/games/{self.published['id']}/status",
                {"status": "quarantined", "featured": "1"},
            ),
            ("/settings/profile", {"display_name": "Nope", "bio": "x"}),
        ]
        for label, prefix in UTF8_CSRF_MUTATIONS:
            mutated = prefix + token if label in {"bom", "rtl"} else token + prefix
            for path, data in targets:
                with self.subTest(label=label, path=path):
                    payload = dict(data)
                    payload["csrf_token"] = mutated
                    response = self.bob.post(path, data=payload)
                    body = _text(response)
                    self.assertEqual(response.status_code, 400, f"{label} {path}")
                    self.assertNotEqual(response.status_code, 500)
                    self.assertNotIn("TypeError", body)
                    self.assertNotIn("compare_digest", body)
                    self.assertNotIn("Traceback", body)
                    self.assertNotIn(self.app.config["SECRET_KEY"], body)
                    response.close()
        put = self.bob.open(
            f"/dashboard/games/{self.draft['id']}/edit",
            method="PUT",
            data={"csrf_token": token + "é", "action": "publish", "title": "Hacked"},
        )
        self.assertEqual(put.status_code, 400)
        put.close()
        stolen = self.bob.post(
            f"/dashboard/games/{self.draft['id']}/edit",
            data={
                "csrf_token": self._csrf(self.alice),
                "action": "publish",
                "title": "Hacked",
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
            },
        )
        self.assertEqual(stolen.status_code, 400)
        stolen.close()
        row = self._game(self.draft["slug"])
        self.assertEqual(row["status"], "draft")
        self.assertEqual(row["title"], "Alice Draft Secret")
        self.assertEqual(row["featured"], 0)
        pub = self._game(self.published["slug"])
        self.assertEqual(pub["status"], "published")
        # Control: a bound ASCII token still authenticates bob's own profile.
        bound = self._post(
            self.bob, "/settings/profile", {"display_name": "Bob Bound", "bio": "ok"}
        )
        self.assertIn(bound.status_code, (200, 302))
        bound.close()


class UnpublishedLineageLeftoverTests(_AuthzApp):
    """Seed: 023 leftovers after custom copy — no server lineage, no parent object."""

    def _explore_page(self, path, parent):
        # Discovery adds a seed before rendering the catalogue. Check both the
        # redirect target and the rendered page for hidden-parent leakage.
        response = self.anon.get(path, follow_redirects=True)
        self.assertEqual(len(response.history), 1, path)
        redirect_response = response.history[0]
        self.assertEqual(redirect_response.status_code, 302, path)
        self.assertTrue(redirect_response.location.startswith("/explore?"), path)
        self.assertNotIn(parent["slug"], redirect_response.location, path)
        self.assertNotIn(parent["public_id"], redirect_response.location, path)
        self.assertNotIn("parent_game_id", redirect_response.location, path)
        return response

    def _remix_with_hidden_parent(self, *, keep_default_summary):
        created = self._create_game(
            self.alice,
            "Lineage Parent Secret",
            action="publish",
            attested=True,
            html=PARENT_HTML,
        )
        created.close()
        parent = self._game("lineage-parent-secret")
        self._post(self.bob, f"/dashboard/games/{parent['id']}/remix-from", {}).close()
        remix = self._game("lineage-parent-secret-remix")
        payload = {
            "action": "publish",
            "title": "Classroom Remix Title",
            "licence_id": str(self._licence_id()),
            "ownership_attested": "1",
        }
        if keep_default_summary:
            payload["summary"] = remix["summary"]
        else:
            payload["summary"] = "A classroom remix with no parent name"
            payload["description"] = "Clean description"
        self._post(self.bob, f"/dashboard/games/{remix['id']}/edit", payload).close()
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

    def test_custom_copy_leaves_no_server_lineage_or_parent_object(self):
        parent, remix = self._remix_with_hidden_parent(keep_default_summary=False)
        surfaces = [
            f"/games/{remix['slug']}",
            f"/games/{remix['slug']}/play",
            f"/games/{remix['slug']}?format=json",
            "/explore",
            "/",
            "/teachers/bob",
        ]
        for path in surfaces:
            with self.subTest(path=path):
                response = self._explore_page(path, parent) if path == "/explore" else self.anon.get(path)
                body = _text(response)
                self.assertEqual(response.status_code, 200, path)
                self.assertFalse(_has_game_href(body, parent["slug"]), path)
                self.assertNotIn('class="lineage"', body, path)
                self.assertNotIn("Lineage Parent Secret", body, path)
                self.assertNotIn("Remixed from", body, path)
                self.assertNotIn("Remix of Lineage", body, path)
                self.assertNotIn("parent_game_id", body, path)
                self.assertNotIn(parent["public_id"], body, path)
                self.assertNotIn(remix["public_id"], body, path)
                self.assertNotIn("PARENT_UNPUB_SECRET_CONTENT", body, path)
                response.close()
        explore = self._explore_page("/explore", parent)
        explore_body = _text(explore)
        self.assertIn("Classroom Remix Title", explore_body)
        self.assertFalse(_has_game_href(explore_body, parent["slug"]))
        explore.close()
        search = self._explore_page("/explore?q=Lineage+Parent+Secret", parent)
        search_body = _text(search)
        self.assertFalse(_has_game_href(search_body, parent["slug"]))
        self.assertFalse(_has_game_href(search_body, remix["slug"]))
        search.close()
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
        # Changelog leftover lives only on the remix owner's dashboard.
        owner_dash = self.bob.get(f"/dashboard/games/{remix['id']}/edit")
        self.assertEqual(owner_dash.status_code, 200)
        self.assertIn("Remix of Lineage Parent Secret", _text(owner_dash))
        owner_dash.close()
        foreign_dash = self.alice.get(f"/dashboard/games/{remix['id']}/edit")
        self.assertEqual(foreign_dash.status_code, 404)
        self.assertNotIn("Remix of Lineage Parent Secret", _text(foreign_dash))
        foreign_dash.close()

    def test_default_summary_residual_still_has_no_parent_href_or_lineage_block(self):
        parent, remix = self._remix_with_hidden_parent(keep_default_summary=True)
        response = self.anon.get(f"/games/{remix['slug']}")
        body = _text(response)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(_has_game_href(body, parent["slug"]))
        self.assertNotIn('class="lineage"', body)
        self.assertNotIn("parent_game_id", body)
        self.assertNotIn(parent["public_id"], body)
        # Owner-controlled default copy may still mention the parent title.
        self.assertIn("Remixed from Lineage Parent Secret", body)
        response.close()
        visitor = self.anon.get(f"/games/{remix['slug']}/source")
        self.assertEqual(visitor.status_code, 302, "the code view needs a free account")
        visitor.close()
        self._create_user("carol")
        copied = self._login("carol").get(f"/games/{remix['slug']}/source")
        self.assertEqual(copied.status_code, 200)
        self.assertIn("PARENT_UNPUB_SECRET_CONTENT", _text(copied))
        copied.close()
        hidden = self.anon.get(f"/games/{parent['slug']}/source")
        self.assertEqual(hidden.status_code, 404)
        self.assertNotIn("PARENT_UNPUB_SECRET_CONTENT", _text(hidden))
        hidden.close()


if __name__ == "__main__":
    unittest.main()
