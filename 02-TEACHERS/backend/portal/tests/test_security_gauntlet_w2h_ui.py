"""WAVE-2 Lane H: creator portal / admin / catalogue UI XSS, JSON-in-script, CSP, login next.

Game-supplied strings (titles, descriptions, bios, filenames, report details) must
not execute in a creator or admin browser. Portal CSP is independent of the player.
"""
from __future__ import annotations

import html as html_module
import io
import os
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-secret-key-32chars!!")

PORTAL_HTML = "<!DOCTYPE html><html><body><button>Play</button></body></html>"
XSS_TITLE = '"><img src=x onerror=alert(1)><script>alert(1)</script></title>'
XSS_SUMMARY = 'summary</meta><script>alert(2)</script>"'
XSS_DESCRIPTION = "</p><img src=x onerror=alert(3)>\n<script>alert(3)</script>"
XSS_MADE_WITH = 'ChatGPT" onfocus=alert(4) autofocus="'
XSS_AGE = "<!--<script>alert(5)</script>-->"
XSS_FOCUS = "{{7*7}} ${7*7} <svg onload=alert(6)>"
XSS_MODE = "';alert(7);//"
XSS_HTML_BREAKOUT = "</textarea><script>alert(8)</script><img src=x onerror=alert(8)>"
XSS_CHANGELOG = "</span><script>alert(9)</script>"
XSS_BIO = "Line one\n<script>alert(10)</script><img src=x onerror=alert(10)>"
XSS_DISPLAY = 'Name"><img src=x onerror=alert(11)>'
XSS_REPORT = '</div><script>alert(12)</script><img src=x onerror=alert(12)>'
XSS_SOURCE = (
    "<!DOCTYPE html><html><body></pre><script>alert(99)</script>"
    "<img src=x onerror=alert(99)></body></html>"
)
XSS_SEARCH = '"><img src=x onerror=alert(14)>'
XSS_EMAIL = 'foo"><img src=x onerror=alert(15)>@x.y'
XSS_REG_NAME = 'DN"><img src=x onerror=alert(16)>'
ZIP_XSS_NAME = "<img src=x onerror=alert(13)>.txt"
PORTAL_CSP_SCRIPT = "script-src 'self'"
PLAYER_SANDBOX = "sandbox"


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "w2h.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "security-gauntlet-secret-key-32chars!!",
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
    }
    env.update(extra)
    os.environ.update(env)
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]


def _zip_bytes(files):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files:
            archive.writestr(name, content)
    return payload.getvalue()


class PortalUiGauntletTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app

        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def _csrf(self, client=None):
        client = client or self.client
        response = client.get("/")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _post(self, path, data=None, client=None, **kwargs):
        client = client or self.client
        payload = dict(data or {})
        payload["csrf_token"] = self._csrf(client)
        return client.post(path, data=payload, **kwargs)

    def _create_user(self, username, role="teacher", display_name=None, bio=""):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        with get_db() as db:
            execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,bio,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,'active',?,1,?,?)""",
                (
                    username,
                    f"{username}@example.com",
                    hash_password("SecurePass!23"),
                    display_name if display_name is not None else username,
                    bio,
                    role,
                    now,
                    now,
                    now,
                ),
            )
            return fetchone(db, "SELECT * FROM users WHERE username = ?", (username,))

    def _login(self, username, password="SecurePass!23", client=None):
        client = client or self.client
        response = self._post(
            "/login",
            {"login": username, "password": password},
            client=client,
        )
        response.close()
        return client

    def _licence_id(self):
        from app.db import fetchone, get_db

        with get_db() as db:
            return fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")["id"]

    def _create_game(self, client, **fields):
        payload = {
            "title": fields.get("title", "Safe Title"),
            "summary": fields.get("summary", ""),
            "description": fields.get("description", ""),
            "ingest_path": fields.get("ingest_path", "paste"),
            "html": fields.get("html", PORTAL_HTML),
            "licence_id": str(self._licence_id()),
            "age_band": fields.get("age_band", ""),
            "language_focus": fields.get("language_focus", ""),
            "classroom_mode": fields.get("classroom_mode", ""),
            "made_with": fields.get("made_with", ""),
            "action": fields.get("action", "publish"),
        }
        if payload["action"] == "publish":
            payload["ownership_attested"] = "1"
        if "package" in fields:
            payload["package"] = fields["package"]
        return self._post(
            "/dashboard/games/new",
            payload,
            client=client,
            content_type="multipart/form-data",
        )

    def _last_game(self, username):
        from app.db import fetchone, get_db

        with get_db() as db:
            owner = fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))
            return fetchone(
                db,
                "SELECT * FROM games WHERE owner_id = ? ORDER BY id DESC LIMIT 1",
                (owner["id"],),
            )

    def _assert_not_executed(self, body, *payloads):
        for payload in payloads:
            if not payload:
                continue
            with self.subTest(payload=payload):
                self.assertNotIn(payload, body)
        self.assertNotIn("<script>alert(", body)
        self.assertNotIn("<img src=x", body)
        self.assertNotIn("<svg onload=", body)

    def _assert_portal_csp(self, response, *, html=True):
        csp = response.headers.get("Content-Security-Policy") or ""
        self.assertIn(PORTAL_CSP_SCRIPT, csp)
        self.assertNotIn("unsafe-inline", csp.split("style-src", 1)[0])
        self.assertNotIn("sandbox allow-scripts", csp)
        self.assertNotIn("allow-same-origin", csp)
        if html:
            self.assertIn(b"<html", response.data.lower())

    def _assert_internal_login_next(self, location):
        self.assertTrue(location.startswith("/"), location)
        self.assertFalse(location.startswith("//"), location)
        self.assertNotIn("\\", location)
        parts = urlsplit(location)
        self.assertFalse(parts.scheme)
        self.assertFalse(parts.netloc)
        self.assertNotIn("evil.example", (parts.netloc or "").lower())

    # --- CBG-SEC-043 stored metadata XSS ---

    def test_game_and_profile_strings_are_escaped_in_creator_and_public_html(self):
        self._create_user("xsscreator")
        teacher = self._login("xsscreator", client=self.app.test_client())
        created = self._create_game(
            teacher,
            title=XSS_TITLE,
            summary=XSS_SUMMARY,
            description=XSS_DESCRIPTION,
            made_with=XSS_MADE_WITH,
            age_band=XSS_AGE,
            language_focus=XSS_FOCUS,
            classroom_mode=XSS_MODE,
            html=XSS_SOURCE,
        )
        self.assertEqual(created.status_code, 302, created.get_data(as_text=True)[:500])
        created.close()
        profile = self._post(
            "/settings/profile",
            {
                "display_name": XSS_DISPLAY,
                "bio": XSS_BIO,
                "avatar_action": "keep",
            },
            client=teacher,
            content_type="multipart/form-data",
        )
        self.assertEqual(profile.status_code, 302)
        profile.close()

        game = self._last_game("xsscreator")
        pages = {
            "dashboard": teacher.get("/dashboard"),
            "games": teacher.get("/dashboard/games"),
            "edit": teacher.get(f"/dashboard/games/{game['id']}/edit"),
            "detail": teacher.get(f"/games/{game['slug']}"),
            "play": teacher.get(f"/games/{game['slug']}/play"),
            "source": teacher.get(f"/games/{game['slug']}/source"),
            "home": teacher.get("/"),
            "explore": teacher.get("/explore?sort=discover&seed=00000000"),
            "teacher": teacher.get("/teachers/xsscreator"),
        }
        for name, response in pages.items():
            with self.subTest(page=name):
                self.assertEqual(response.status_code, 200, name)
                body = response.get_data(as_text=True)
                self._assert_portal_csp(response)
                self._assert_not_executed(
                    body,
                    XSS_TITLE,
                    XSS_SUMMARY,
                    XSS_DESCRIPTION,
                    XSS_MADE_WITH,
                    XSS_DISPLAY,
                    XSS_BIO,
                    XSS_SOURCE if name == "source" else "",
                )
                if name == "play":
                    self.assertIn('sandbox="allow-scripts allow-pointer-lock allow-forms"', body)
                    self.assertIn('title="Play', body)
                    self.assertIn("&#34;", body)
                if name == "detail":
                    self.assertIn("&lt;script&gt;", body)
                    self.assertIn("content=", body)
            response.close()

        edit = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {
                "action": "replace_code",
                "ingest_path": "paste",
                "html": PORTAL_HTML,
                "changelog": XSS_CHANGELOG,
                "ownership_attested": "1",
            },
            client=teacher,
            content_type="multipart/form-data",
        )
        self.assertEqual(edit.status_code, 302)
        edit.close()
        history = teacher.get(f"/dashboard/games/{game['id']}/edit")
        self._assert_not_executed(history.get_data(as_text=True), XSS_CHANGELOG)
        history.close()

    def test_admin_views_escape_titles_and_report_details(self):
        self._create_user("xsscreator")
        self._create_user("reporter")
        self._create_user("xssadmin", role="admin")
        teacher = self._login("xsscreator", client=self.app.test_client())
        created = self._create_game(teacher, title=XSS_TITLE, description=XSS_DESCRIPTION)
        self.assertEqual(created.status_code, 302)
        created.close()
        game = self._last_game("xsscreator")
        reporter = self._login("reporter", client=self.app.test_client())
        reported = self._post(
            f"/games/{game['slug']}/report",
            {"reason": "other", "details": XSS_REPORT},
            client=reporter,
        )
        self.assertEqual(reported.status_code, 302)
        reported.close()
        admin = self._login("xssadmin", client=self.app.test_client())
        for path in ("/admin", "/admin/games", "/admin/reports", "/admin/users", "/admin/audit"):
            response = admin.get(path)
            with self.subTest(path=path):
                self.assertEqual(response.status_code, 200)
                body = response.get_data(as_text=True)
                self._assert_portal_csp(response)
                self._assert_not_executed(body, XSS_TITLE, XSS_REPORT, XSS_DESCRIPTION)
            response.close()

    # --- CBG-SEC-044 filenames, source listing, form redisplay ---

    def test_zip_filename_and_html_redisplay_and_search_are_escaped(self):
        self._create_user("filexss")
        teacher = self._login("filexss", client=self.app.test_client())
        archive = _zip_bytes([
            ("index.html", PORTAL_HTML),
            (ZIP_XSS_NAME, "not-js"),
            ("../escape<script>alert(13)</script>.js", "x"),
        ])
        rejected = self._post(
            "/dashboard/games/new",
            {
                "title": "Zip XSS",
                "ingest_path": "static_zip",
                "licence_id": str(self._licence_id()),
                "action": "draft",
                "package": (io.BytesIO(archive), "game.zip"),
            },
            client=teacher,
            content_type="multipart/form-data",
        )
        self.assertEqual(rejected.status_code, 200)
        body = rejected.get_data(as_text=True)
        self._assert_not_executed(body, ZIP_XSS_NAME, "<script>alert(13)</script>")
        self.assertTrue(
            "&lt;img" in body or "&lt;script&gt;" in body or "Unsafe or forbidden path" in body
            or "not allowed" in body.lower(),
            body[body.find("error-list"): body.find("error-list") + 800] if "error-list" in body else body[:800],
        )
        rejected.close()

        redisplay = self._post(
            "/dashboard/games/new",
            {
                "title": "AB",
                "ingest_path": "paste",
                "html": XSS_HTML_BREAKOUT,
                "licence_id": str(self._licence_id()),
                "action": "draft",
            },
            client=teacher,
            content_type="multipart/form-data",
        )
        self.assertEqual(redisplay.status_code, 200)
        page = redisplay.get_data(as_text=True)
        self._assert_not_executed(page, XSS_HTML_BREAKOUT)
        self.assertNotIn("</textarea><script>", page)
        redisplay.close()

        search = teacher.get("/explore", query_string={
            "q": XSS_SEARCH, "sort": "discover", "seed": "00000000",
        })
        self.assertEqual(search.status_code, 200)
        searched = search.get_data(as_text=True)
        self._assert_not_executed(searched, XSS_SEARCH)
        self.assertIn("value=", searched)
        search.close()

        guest = self.app.test_client()
        register = self._post(
            "/register",
            {
                "username": "ab",
                "email": XSS_EMAIL,
                "display_name": XSS_REG_NAME,
                "password": "x",
                "password2": "y",
            },
            client=guest,
        )
        self.assertEqual(register.status_code, 200)
        registered = register.get_data(as_text=True)
        self._assert_not_executed(registered, XSS_EMAIL, XSS_REG_NAME)
        register.close()

    def test_templates_do_not_mark_user_text_safe_or_inline_json(self):
        templates = list((ROOT / "app" / "templates").rglob("*.html"))
        self.assertGreater(len(templates), 10)
        combined = "\n".join(path.read_text(encoding="utf-8") for path in templates)
        self.assertNotIn("|safe", combined)
        self.assertNotIn("|tojson", combined)
        self.assertNotIn("{% autoescape false %}", combined)
        self.assertNotIn("{% autoescape off %}", combined)
        js_root = ROOT / "app" / "static" / "js"
        js = "\n".join(path.read_text(encoding="utf-8") for path in js_root.glob("*.js"))
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("document.write", js)
        self.assertNotIn("eval(", js)

        self._create_user("jsonxss")
        teacher = self._login("jsonxss", client=self.app.test_client())
        created = self._create_game(teacher, title=XSS_TITLE, html=XSS_SOURCE)
        self.assertEqual(created.status_code, 302)
        created.close()
        game = self._last_game("jsonxss")
        page = teacher.get(f"/games/{game['slug']}")
        body = page.get_data(as_text=True)
        inline = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>.*?</script>", body, flags=re.I | re.S)
        self.assertEqual(inline, [], inline)
        page.close()

    # --- CBG-SEC-046 post-login open redirect ---

    def test_login_next_rejects_browser_normalized_and_whitespace_mutations(self):
        self._create_user("nextguard")
        unsafe = (
            "/\\evil.example",
            "//evil.example",
            "https://evil.example",
            "/%5cevil.example",
            "///evil.example",
            "////evil.example",
            "/\\/evil.example",
            "javascript:alert(1)",
            "data:text/html,alert(1)",
            "/javascript:alert(1)",
            "/http://evil.example",
            "/ //evil.example",
            "/\u00a0//evil.example",
            "/\u2028//evil.example",
            "/\u200b//evil.example",
            "/\t//evil.example",
            "/..//evil.example",
            "/%2f%2fevil.example",
            "/%09//evil.example",
            "/\\t//evil.example",
            "https://evil.example/dashboard",
            "//classboardgames.com.evil.example",
        )
        for candidate in unsafe:
            with self.subTest(candidate=candidate):
                client = self.app.test_client()
                token = self._csrf(client)
                response = client.post(
                    "/login",
                    query_string={"next": candidate},
                    data={
                        "csrf_token": token,
                        "login": "nextguard",
                        "password": "SecurePass!23",
                    },
                )
                self.assertEqual(response.status_code, 302)
                location = response.headers["Location"]
                self.assertTrue(
                    location.endswith("/dashboard"),
                    f"{candidate!r} -> {location!r}",
                )
                self._assert_internal_login_next(location)
                response.close()

        client = self.app.test_client()
        token = self._csrf(client)
        safe = client.post(
            "/login",
            query_string={"next": "/dashboard/games"},
            data={
                "csrf_token": token,
                "login": "nextguard",
                "password": "SecurePass!23",
            },
        )
        self.assertEqual(safe.headers["Location"], "/dashboard/games")
        safe.close()

    def test_safe_internal_next_helper_rejects_protocol_relative_mutations(self):
        with self.app.test_request_context("/"):
            from app.routes.auth import _safe_internal_next
            from flask import url_for

            fallback = url_for("dashboard.home")
            self.assertEqual(_safe_internal_next("/dashboard/games"), "/dashboard/games")
            self.assertEqual(_safe_internal_next("/explore?q=phonics"), "/explore?q=phonics")
            for candidate in (
                "/ //evil.example",
                "/\u00a0//evil.example",
                "/http://evil.example",
                "/javascript:alert(1)",
                "/..//evil.example",
                "///evil.example",
                "//evil.example",
            ):
                with self.subTest(candidate=candidate):
                    self.assertEqual(_safe_internal_next(candidate), fallback)

    # --- CBG-SEC-047 portal CSP independent of player ---

    def test_portal_csp_is_not_skipped_by_player_path_substrings(self):
        self._create_user("cspuser")
        teacher = self._login("cspuser", client=self.app.test_client())
        created = self._create_game(teacher, title="CSP Probe")
        self.assertEqual(created.status_code, 302)
        created.close()
        game = self._last_game("cspuser")

        portal_paths = (
            "/",
            "/explore",
            "/login",
            "/dashboard",
            f"/games/{game['slug']}",
            f"/games/{game['slug']}/play",
            "/x/play-frame/y",
            "/explore/play-frame/",
            "/dashboard/game-asset/x",
            "/not/game-asset/foo",
            "/does-not-exist",
        )
        for path in portal_paths:
            with self.subTest(path=path):
                response = teacher.get(path, follow_redirects=False)
                self._assert_portal_csp(response, html=response.status_code != 302)
                if path.endswith("/play"):
                    csp = response.headers.get("Content-Security-Policy", "")
                    self.assertIn("frame-src", csp)
                    self.assertNotIn("sandbox allow-scripts allow-pointer-lock", csp)
                if "play-frame" in path or "game-asset" in path:
                    self.assertEqual(response.status_code, 404)
                    self.assertIn(b"csrf_token", response.data)
                    self.assertIn(b"portal.js", response.data)
                response.close()

        frame = teacher.get("/play-frame/missing")
        player_csp = frame.headers.get("Content-Security-Policy", "")
        self.assertIn(PLAYER_SANDBOX, player_csp)
        self.assertIn("default-src 'none'", player_csp)
        self.assertNotEqual(player_csp, teacher.get("/").headers.get("Content-Security-Policy"))
        self.assertEqual(frame.content_type, "text/plain; charset=utf-8")
        frame.close()

        home_csp = teacher.get("/").headers.get("Content-Security-Policy", "")
        self.assertIn(PORTAL_CSP_SCRIPT, home_csp)
        self.assertNotIn("sandbox allow-scripts", home_csp)
        self.assertNotIn("script-src 'unsafe-inline'", home_csp)

    def test_csp_and_next_fix_mutations_still_hold(self):
        """Re-attack: original PoCs plus encodings, case, extra slash, and query forms."""
        self._create_user("mutguard")
        teacher = self._login("mutguard", client=self.app.test_client())
        created = self._create_game(teacher, title="Mutation Game")
        self.assertEqual(created.status_code, 302)
        created.close()

        for path in (
            "/prefix/play-frame/suffix",
            "/play-frame-not-a-player",
            "/game-assets/nope",
            "/GAME-ASSET/x",
            "/play-frameX/y",
            "/x/play-frame",
            "/x/play-frame/",
            "/x/game-asset",
            "/x/game-asset/",
            "/explore?next=/play-frame/y",
        ):
            with self.subTest(path=path):
                response = teacher.get(path, follow_redirects=False)
                self._assert_portal_csp(response, html=response.status_code in {200, 404})
                response.close()

        frame = teacher.get("/play-frame")
        self.assertIn(PLAYER_SANDBOX, frame.headers.get("Content-Security-Policy", ""))
        frame.close()
        asset = teacher.get("/game-asset/missing/x.js")
        self.assertIn(PLAYER_SANDBOX, asset.headers.get("Content-Security-Policy", ""))
        asset.close()

        extra_next = (
            "/ /evil.example",
            "/foo//evil.example",
            "/foo/bar//evil.example",
            "/%20//evil.example",
            "/%2F%2Fevil.example",
            "/javascript:alert(1)//",
            "/http://evil.example/dashboard",
            "/\u3000//evil.example",
            "/\u00a0evil.example",
            "/explore?q=//evil.example",
            "/%00//evil.example",
            "/\\nLocation:%20https://evil.example",
        )
        for candidate in extra_next:
            with self.subTest(next=candidate):
                client = self.app.test_client()
                token = self._csrf(client)
                response = client.post(
                    "/login",
                    query_string={"next": candidate},
                    data={
                        "csrf_token": token,
                        "login": "mutguard",
                        "password": "SecurePass!23",
                    },
                )
                self.assertEqual(response.status_code, 302)
                self.assertTrue(
                    response.headers["Location"].endswith("/dashboard"),
                    f"{candidate!r} -> {response.headers['Location']!r}",
                )
                response.close()

    def test_encoded_and_split_xss_payloads_stay_text(self):
        self._create_user("encxss")
        teacher = self._login("encxss", client=self.app.test_client())
        payloads = {
            "title": "<scr<script>ipt>alert(21)</script>",
            "summary": "&#60;script&#62;alert(22)&#60;/script&#62;",
            "description": "<img src=x oNeRrOr=alert(23)>",
            "made_with": "javascript:alert(24)",
            "html": (
                "<!DOCTYPE html><html><body>"
                "</textarea></pre><script>alert(25)</script>"
                "</body></html>"
            ),
        }
        created = self._create_game(teacher, action="publish", **payloads)
        self.assertEqual(created.status_code, 302, created.get_data(as_text=True)[:400])
        created.close()
        game = self._last_game("encxss")
        for path in (
            f"/games/{game['slug']}",
            f"/games/{game['slug']}/play",
            f"/games/{game['slug']}/source",
            f"/dashboard/games/{game['id']}/edit",
        ):
            response = teacher.get(path)
            body = response.get_data(as_text=True)
            self._assert_not_executed(
                body,
                "<script>alert(21)</script>",
                "<script>alert(25)</script>",
                "<img src=x oNeRrOr=alert(23)>",
            )
            self.assertNotIn("</textarea><script>", body)
            self.assertNotIn("</pre><script>alert(25)", body)
            response.close()

    def test_error_pages_health_and_flash_keep_portal_policy(self):
        home = self.client.get("/")
        self._assert_portal_csp(home)
        home.close()
        for path, status in (("/no-such-page", 404),):
            response = self.client.get(path)
            self.assertEqual(response.status_code, status)
            self._assert_portal_csp(response)
            self._assert_not_executed(response.get_data(as_text=True), "<script>alert(1)</script>")
            response.close()
        missing_csrf = self.client.post("/login", data={"login": "x", "password": "y"})
        self.assertEqual(missing_csrf.status_code, 400)
        self._assert_portal_csp(missing_csrf)
        missing_csrf.close()
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertIn("application/json", health.content_type)
        self.assertNotIn("text/html", health.content_type)
        self._assert_portal_csp(health, html=False)
        health.close()

        self._create_user("flashxss")
        client = self.app.test_client()
        token = self._csrf(client)
        welcome = client.post(
            "/login",
            data={"csrf_token": token, "login": "flashxss", "password": "SecurePass!23"},
            follow_redirects=True,
        )
        body = welcome.get_data(as_text=True)
        self.assertIn("Welcome back, flashxss", body)
        self._assert_not_executed(body, "<script>", "<img src=x")
        welcome.close()

    def test_admin_category_and_double_encoded_next_mutations(self):
        self._create_user("catadmin", role="admin")
        admin = self._login("catadmin", client=self.app.test_client())
        added = self._post(
            "/admin/categories",
            {
                "name": '<img src=x onerror=alert(31)>',
                "slug": "xss-cat",
                "description": "</p><script>alert(32)</script>",
                "sort_order": "200",
            },
            client=admin,
        )
        self.assertEqual(added.status_code, 302)
        added.close()
        listing = admin.get("/admin/categories")
        listed = listing.get_data(as_text=True)
        self._assert_not_executed(listed, "<img src=x onerror=alert(31)>", "<script>alert(32)</script>")
        listing.close()
        public = admin.get("/categories/xss-cat")
        if public.status_code == 200:
            self._assert_not_executed(
                public.get_data(as_text=True),
                "<img src=x onerror=alert(31)>",
                "<script>alert(32)</script>",
            )
        public.close()

        self._create_user("encnext")
        for candidate in (
            "/%252f%252fevil.example",
            "/%255cevil.example",
            "/@evil.example",
            "/\\@evil.example",
            "/%40evil.example",
            "/\ufeff//evil.example",
            "//[::1]",
            "/\\u0000//evil.example",
        ):
            with self.subTest(candidate=candidate):
                client = self.app.test_client()
                token = self._csrf(client)
                response = client.post(
                    "/login",
                    query_string={"next": candidate},
                    data={
                        "csrf_token": token,
                        "login": "encnext",
                        "password": "SecurePass!23",
                    },
                )
                self.assertEqual(response.status_code, 302)
                self.assertTrue(
                    response.headers["Location"].endswith("/dashboard"),
                    f"{candidate!r} -> {response.headers['Location']!r}",
                )
                response.close()


class TemplateSurfaceEnumerationTests(unittest.TestCase):
    """Static inventory used by LANE_H_REPORT.md — every attacker-controlled render site."""

    def test_enumerated_render_sites_still_autoescape_user_fields(self):
        root = ROOT / "app" / "templates"
        sites = {
            root / "base.html": ("message",),
            root / "_header_actions.html": ("current_user.username",),
            root / "_macros.html": ("game.title", "game.summary"),
            root / "public" / "game_detail.html": (
                "game.title", "game.summary", "game.description", "game.made_with",
            ),
            root / "public" / "play.html": ("game.title",),
            root / "public" / "source.html": ("game.title", "source", "version.playable_entry"),
            root / "public" / "teacher.html": ("teacher.display_name", "teacher.bio"),
            root / "public" / "explore.html": ("q",),
            root / "dashboard" / "home.html": ("g.title", "current_user.display_name"),
            root / "dashboard" / "games.html": ("g.title",),
            root / "dashboard" / "game_edit.html": ("game.title", "v.changelog"),
            root / "dashboard" / "game_new.html": ("form.html", "e"),
            root / "dashboard" / "_game_details.html": (
                "metadata.title", "metadata.made_with", "metadata.summary",
                "metadata.classroom_mode", "metadata.legacy_age_band",
            ),
            root / "dashboard" / "_classroom_notes.html": (
                "metadata.description", "metadata.learning_objective",
            ),
            root / "dashboard" / "settings_profile.html": ("form.display_name", "form.bio"),
            root / "admin" / "games.html": ("g.title",),
            root / "admin" / "reports.html": ("r.game_title", "r.details"),
            root / "admin" / "users.html": ("u.email", "u.username"),
            root / "auth" / "register.html": ("form.username", "form.email", "form.display_name"),
            root / "errors" / "400.html": ("message",),
        }
        for path, tokens in sites.items():
            text = path.read_text(encoding="utf-8")
            with self.subTest(template=str(path.relative_to(root))):
                self.assertNotIn("|safe", text)
                for token in tokens:
                    self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()
