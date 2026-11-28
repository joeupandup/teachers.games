"""WAVE-2 LOOP-2 round 2 Lane H: portal UI XSS leftovers (CBG-SEC-103–107).

Round-1 043–045 stayed escaped; 046–047 stayed fixed. These tests pin the
round-2 seeds, not those original PoCs:

103  encoding differentials in titles used as attributes
104  JSON / remaining inline script
105  `/play-frame/` and `/game-asset/` inside *game slugs* vs portal CSP
106  leftover `next` encodings (unicode slash, overlong, nested percent, `..`)
107  admin views of attacker titles + mXSS textarea / `<pre>` redisplay
"""
from __future__ import annotations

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
PORTAL_CSP_SCRIPT = "script-src 'self'"
PLAYER_SANDBOX = "sandbox"

ATTR_BREAK_TITLE = 'foo"\n onfocus=alert(7) autofocus="bar'
JS_URL_TITLE = "javascript:alert(3)"
DATA_URL_TITLE = "data:text/html,<script>alert(4)</script>"
TICK_TITLE = "foo` onfocus=alert(7) x=`"
SQUOTE_TITLE = "foo' onfocus=alert(7) x='"
SVG_TITLE = '"><svg/onload=alert(1)>'
ENTITY_TITLE = "&#60;script&#62;alert(5)&#60;/script&#62;"
NULL_TITLE = "null\x00</title><script>alert(11)</script>"
MXSS_TEXTAREA = "</textarea><script>alert(8)</script><img src=x onerror=alert(8)>"
MXSS_NOSCRIPT = '<noscript><p title="</noscript><img src=x onerror=alert(13)>">'
MXSS_MATH = "<math><mtext></table><img src=x onerror=alert(14)>"
MXSS_SVG_STYLE = "<svg><style><img src=x onerror=alert(15)>"
MXSS_FORM = (
    "<form><math><mtext></form><form><mglyph><svg><mtext>"
    "<textarea></title><img src=x onerror=alert(16)>"
)
MXSS_PRE = "</pre><script>alert(17)</script>"
MXSS_NULL = "\x00</textarea><script>alert(26)</script>"
MXSS_CASE = "</TEXTAREA><script>alert(27)</script>"
XSS_REPORT = '</div><script>alert(12)</script><img src=x onerror=alert(12)>'
XSS_DISPLAY = 'Name"><img src=x onerror=alert(11)>'
XSS_BIO = "Line one\n</textarea><script>alert(10)</script>"

URL_ATTR_RE = re.compile(
    r"""\b(?:href|src|action)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.I,
)
INLINE_SCRIPT_RE = re.compile(
    r"<script(?![^>]*\bsrc=)[^>]*>.*?</script>",
    re.I | re.S,
)
BREAKOUT_RE = re.compile(
    r"""(?i)(?:["']\s+(?:onfocus|onerror|onload|onclick|onmouseover)\s*="""
    r"""|</textarea\s*>\s*<script|</pre\s*>\s*<script)"""
)


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "r2h.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "security-gauntlet-secret-key-32chars!!",
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
        "PLAYER_BASE_URL": "",
        "MAIL_ENABLED": "0",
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
        "CBG_DEV": "1",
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


class Round2PortalUiTests(unittest.TestCase):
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
            "summary": fields.get("summary", fields.get("title", "")),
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

    def _assert_portal_csp(self, response, *, html=True):
        csp = response.headers.get("Content-Security-Policy") or ""
        self.assertIn(PORTAL_CSP_SCRIPT, csp)
        self.assertNotIn("sandbox allow-scripts", csp)
        self.assertNotIn("allow-same-origin", csp)
        if html:
            self.assertIn(b"<html", response.data.lower())

    def _assert_not_executed(self, body, *payloads):
        for payload in payloads:
            if payload and any(marker in payload for marker in "<>\"'"):
                with self.subTest(raw_payload=payload[:80]):
                    self.assertNotIn(payload, body)
        self.assertNotIn("<script>alert(", body)
        self.assertNotIn("<img src=x", body)
        self.assertNotIn("<svg/onload", body)
        self.assertNotIn("<svg onload=", body)
        self.assertIsNone(BREAKOUT_RE.search(body), body[:400])
        self.assertEqual(INLINE_SCRIPT_RE.findall(body), [])
        for match in URL_ATTR_RE.finditer(body):
            value = match.group(1) or match.group(2) or match.group(3) or ""
            lower = value.strip().lower()
            self.assertFalse(
                lower.startswith(("javascript:", "data:text", "vbscript:")),
                value,
            )
            self.assertFalse(value.startswith("//"), value)

    def _login_next_location(self, username, candidate):
        client = self.app.test_client()
        token = self._csrf(client)
        response = client.post(
            "/login",
            query_string={"next": candidate},
            data={
                "csrf_token": token,
                "login": username,
                "password": "SecurePass!23",
            },
        )
        location = response.headers["Location"]
        self.assertEqual(response.status_code, 302)
        response.close()
        return location

    def _assert_internal_location(self, location):
        self.assertTrue(location.startswith("/"), location)
        self.assertFalse(location.startswith("//"), location)
        self.assertNotIn("\\", location)
        parts = urlsplit(location)
        self.assertFalse(parts.scheme)
        self.assertFalse(parts.netloc)
        self.assertNotIn("evil.example", (parts.netloc or "").lower())

    # --- CBG-SEC-103 attribute encoding differentials ---

    def test_titles_in_quoted_attributes_do_not_break_out(self):
        self._create_user("attrenc")
        teacher = self._login("attrenc", client=self.app.test_client())
        titles = (
            ATTR_BREAK_TITLE,
            JS_URL_TITLE,
            DATA_URL_TITLE,
            TICK_TITLE,
            SQUOTE_TITLE,
            SVG_TITLE,
            ENTITY_TITLE,
            NULL_TITLE,
            '/play-frame/x " onclick=alert(1)',
        )
        for title in titles:
            with self.subTest(title=title[:60]):
                created = self._create_game(
                    teacher,
                    title=title,
                    summary=title,
                    description=title,
                    made_with=title[:60],
                    html=PORTAL_HTML,
                )
                self.assertEqual(created.status_code, 302, created.get_data(as_text=True)[:400])
                created.close()
                game = self._last_game("attrenc")
                for path in (
                    f"/games/{game['slug']}",
                    f"/games/{game['slug']}/play",
                    f"/dashboard/games/{game['id']}/edit",
                    "/",
                    "/explore?sort=discover&seed=00000000",
                    "/dashboard",
                ):
                    response = teacher.get(path)
                    self.assertEqual(response.status_code, 200, path)
                    body = response.get_data(as_text=True)
                    self._assert_portal_csp(response)
                    self._assert_not_executed(body, title if "\x00" not in title else "")
                    if path.endswith("/play"):
                        self.assertIn('src="/play-frame/', body)
                        self.assertNotIn("src=\"javascript:", body.lower())
                    response.close()

    def test_iframe_src_is_never_a_game_title(self):
        self._create_user("ifsrc")
        teacher = self._login("ifsrc", client=self.app.test_client())
        created = self._create_game(teacher, title=JS_URL_TITLE, html=PORTAL_HTML)
        self.assertEqual(created.status_code, 302)
        created.close()
        game = self._last_game("ifsrc")
        play = teacher.get(f"/games/{game['slug']}/play")
        body = play.get_data(as_text=True)
        iframe = re.search(r"<iframe\b[^>]*>", body, re.I | re.S)
        self.assertIsNotNone(iframe)
        tag = iframe.group(0)
        src = re.search(r'\bsrc="([^"]*)"', tag)
        self.assertIsNotNone(src)
        self.assertTrue(src.group(1).startswith("/play-frame/"), src.group(1))
        self.assertNotIn(":", src.group(1))
        title_attr = re.search(r'\btitle="([^"]*)"', tag)
        self.assertIsNotNone(title_attr)
        self.assertNotIn("<script", title_attr.group(1))
        play.close()

    def test_templates_quote_every_dynamic_attribute(self):
        templates = list((ROOT / "app" / "templates").rglob("*.html"))
        self.assertGreater(len(templates), 10)
        for path in templates:
            text = path.read_text(encoding="utf-8")
            with self.subTest(template=str(path.relative_to(ROOT))):
                self.assertIsNone(
                    re.search(r"""=\s*\{\{""", text),
                    "unquoted attribute interpolation",
                )

    # --- CBG-SEC-104 JSON / remaining inline script ---

    def test_no_remaining_inline_json_or_dom_sinks(self):
        templates = list((ROOT / "app" / "templates").rglob("*.html"))
        combined = "\n".join(path.read_text(encoding="utf-8") for path in templates)
        self.assertNotIn("|safe", combined)
        self.assertNotIn("|tojson", combined)
        self.assertNotIn("{% autoescape false %}", combined)
        self.assertNotIn("{% autoescape off %}", combined)
        js = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (ROOT / "app" / "static" / "js").glob("*.js")
        )
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("document.write", js)
        self.assertNotIn("eval(", js)
        self.assertNotIn("JSON.parse", js)

        self._create_user("jsonr2")
        teacher = self._login("jsonr2", client=self.app.test_client())
        created = self._create_game(
            teacher,
            title='</script><script>alert(20)</script>',
            html=PORTAL_HTML,
        )
        self.assertEqual(created.status_code, 302)
        created.close()
        game = self._last_game("jsonr2")
        for path in (f"/games/{game['slug']}", f"/games/{game['slug']}/play", "/dashboard"):
            page = teacher.get(path)
            body = page.get_data(as_text=True)
            self.assertEqual(INLINE_SCRIPT_RE.findall(body), [])
            self._assert_not_executed(body, "</script><script>alert(20)</script>")
            page.close()

        with self.app.test_request_context("/"):
            from flask import render_template

            launched = render_template(
                "terminal_integration/launch.html",
                project_name='</h1><script>alert(1)</script>',
                launch_url="https://terminal.example/v1/launch",
                capability='aaa.bbb."><script>alert(1)</script>',
            )
        self._assert_not_executed(
            launched,
            "</h1><script>alert(1)</script>",
            '"><script>alert(1)</script>',
        )
        self.assertIn("https://terminal.example/v1/launch", launched)
        self.assertNotIn("<script>alert(1)</script>", launched)

    # --- CBG-SEC-105 play-frame / game-asset in slugs ---

    def test_game_slug_play_frame_keeps_portal_csp(self):
        self._create_user("slugcsp")
        teacher = self._login("slugcsp", client=self.app.test_client())
        for title in ("Play Frame", "Game Asset", "xx play-frame yy", "game-asset pack"):
            created = self._create_game(teacher, title=title, html=PORTAL_HTML)
            self.assertEqual(created.status_code, 302, title)
            created.close()
            game = self._last_game("slugcsp")
            slug = game["slug"]
            with self.subTest(title=title, slug=slug):
                self.assertTrue("play-frame" in slug or "game-asset" in slug, slug)
                for path in (
                    f"/games/{slug}",
                    f"/games/{slug}/play",
                    f"/games/{slug}/source",
                    f"/dashboard/games/{game['id']}/edit",
                ):
                    response = teacher.get(path)
                    self.assertEqual(response.status_code, 200, path)
                    self._assert_portal_csp(response)
                    if path.endswith("/play"):
                        body = response.get_data(as_text=True)
                        self.assertIn(f'src="/play-frame/{slug}"', body)
                        csp = response.headers.get("Content-Security-Policy", "")
                        self.assertNotIn("sandbox allow-scripts allow-pointer-lock", csp)
                    response.close()
                frame = teacher.get(f"/play-frame/{slug}")
                player_csp = frame.headers.get("Content-Security-Policy", "")
                self.assertIn(PLAYER_SANDBOX, player_csp)
                self.assertIn("default-src 'none'", player_csp)
                frame.close()

    def test_prefix_play_frame_slug_404_still_has_portal_csp(self):
        self._create_user("slug404")
        teacher = self._login("slug404", client=self.app.test_client())
        for path in (
            "/games/play-frame/not-a-real-game/play",
            "/x/play-frame/play-frame",
            "/games/game-asset/missing/play",
            "/explore/play-frame/play-frame",
        ):
            response = teacher.get(path)
            with self.subTest(path=path):
                self._assert_portal_csp(response, html=response.status_code in {200, 404})
            response.close()

    # --- CBG-SEC-106 leftover next encodings ---

    def test_leftover_next_encodings_do_not_leave_origin(self):
        self._create_user("nextleft")
        leftovers = (
            "/／evil.example",
            "/＼evil.example",
            "/%EF%BC%8Fevil.example",
            "/%EF%BC%BCevil.example",
            "/javascript：alert(1)",
            "/\u200d/\u200d/evil.example",
            "/\ufeff//evil.example",
            "/\ufeffdashboard",
            "/∕∕evil.example",
            "/⁄⁄evil.example",
            "/╱╱evil.example",
            "/%c0%af%c0%afevil.example",
            "/%e0%80%af%e0%80%afevil.example",
            "/%u002f%u002fevil.example",
            "/%2e%2e/%2e%2e/evil.example",
            "/../evil.example",
            "/play-frame/../dashboard",
            "/game-asset/../login",
            "/%252f%252fevil.example",
            "/%255cevil.example",
            "/%2F%2Fevil.example",
            "/foo//evil.example",
            "/http://evil.example",
            "/javascript:alert(1)",
            "//evil.example",
            "/\\evil.example",
            "/ //evil.example",
            "/@evil.example",
            "/%40evil.example",
            "//[::1]",
            "/[::1]",
            "/explore?q=//evil.example",
            "/%00//evil.example",
        )
        with self.app.test_request_context("/"):
            from app.routes.auth import _safe_internal_next
            from flask import url_for

            fallback = url_for("dashboard.home")
            self.assertEqual(_safe_internal_next("/dashboard/games"), "/dashboard/games")
            self.assertEqual(_safe_internal_next("/explore?q=phonics"), "/explore?q=phonics")
            for candidate in leftovers:
                with self.subTest(helper=candidate):
                    self.assertEqual(_safe_internal_next(candidate), fallback)

        for candidate in leftovers:
            with self.subTest(login=candidate):
                location = self._login_next_location("nextleft", candidate)
                self.assertTrue(
                    location.endswith("/dashboard"),
                    f"{candidate!r} -> {location!r}",
                )
                self._assert_internal_location(location)

        safe = self._login_next_location("nextleft", "/dashboard/games")
        self.assertEqual(safe, "/dashboard/games")
        qsafe = self._login_next_location("nextleft", "/explore?q=phonics")
        self.assertEqual(qsafe, "/explore?q=phonics")

    # --- CBG-SEC-107 admin titles + mXSS redisplay ---

    def test_admin_and_textarea_mxss_stay_text(self):
        self._create_user("mxssowner", display_name=XSS_DISPLAY, bio=XSS_BIO)
        self._create_user("mxssreporter")
        self._create_user("mxssadmin", role="admin")
        teacher = self._login("mxssowner", client=self.app.test_client())
        created = self._create_game(
            teacher,
            title=SVG_TITLE,
            summary=MXSS_TEXTAREA,
            description=MXSS_NOSCRIPT,
            html="<!DOCTYPE html><html><body>" + MXSS_FORM + MXSS_PRE + "</body></html>",
        )
        self.assertEqual(created.status_code, 302, created.get_data(as_text=True)[:400])
        created.close()
        game = self._last_game("mxssowner")
        reporter = self._login("mxssreporter", client=self.app.test_client())
        reported = self._post(
            f"/games/{game['slug']}/report",
            {"reason": "other", "details": XSS_REPORT},
            client=reporter,
        )
        self.assertEqual(reported.status_code, 302)
        reported.close()

        admin = self._login("mxssadmin", client=self.app.test_client())
        for path in (
            "/admin",
            "/admin/games",
            "/admin/reports",
            "/admin/users",
            "/admin/audit",
            f"/games/{game['slug']}",
            f"/games/{game['slug']}/source",
            f"/dashboard/games/{game['id']}/edit",
            "/teachers/mxssowner",
        ):
            client = admin if path.startswith("/admin") else teacher
            response = client.get(path)
            with self.subTest(path=path):
                self.assertEqual(response.status_code, 200, path)
                body = response.get_data(as_text=True)
                self._assert_portal_csp(response)
                self._assert_not_executed(
                    body,
                    SVG_TITLE,
                    MXSS_TEXTAREA,
                    XSS_REPORT,
                    XSS_DISPLAY,
                    XSS_BIO,
                    MXSS_PRE,
                )
            response.close()

        profile = teacher.get("/settings/profile")
        self._assert_not_executed(profile.get_data(as_text=True), XSS_BIO, XSS_DISPLAY)
        profile.close()

        for payload in (
            MXSS_TEXTAREA,
            MXSS_NOSCRIPT,
            MXSS_MATH,
            MXSS_SVG_STYLE,
            MXSS_FORM,
            MXSS_PRE,
            MXSS_NULL,
            MXSS_CASE,
            "</textarea\t<script>alert(28)</script>",
            "<!--</textarea><script>alert(30)</script>-->",
        ):
            with self.subTest(redisplay=payload[:50]):
                rejected = self._post(
                    "/dashboard/games/new",
                    {
                        "title": "AB",
                        "ingest_path": "paste",
                        "html": payload,
                        "licence_id": str(self._licence_id()),
                        "action": "draft",
                    },
                    client=teacher,
                    content_type="multipart/form-data",
                )
                self.assertEqual(rejected.status_code, 200)
                page = rejected.get_data(as_text=True)
                self.assertNotIn("</textarea><script>", page)
                self.assertNotIn("</TEXTAREA><script>", page)
                self._assert_not_executed(page, payload if "\x00" not in payload else "")
                rejected.close()

    # --- iteration 2 mutations ---

    def test_iteration2_split_and_entity_mutations_stay_text(self):
        self._create_user("mut2")
        teacher = self._login("mut2", client=self.app.test_client())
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
        game = self._last_game("mut2")
        for path in (
            f"/games/{game['slug']}",
            f"/games/{game['slug']}/play",
            f"/games/{game['slug']}/source",
            f"/dashboard/games/{game['id']}/edit",
            "/admin/games",
        ):
            client = teacher
            if path.startswith("/admin"):
                self._create_user("mut2admin", role="admin")
                client = self._login("mut2admin", client=self.app.test_client())
            response = client.get(path)
            body = response.get_data(as_text=True)
            self._assert_portal_csp(response)
            self._assert_not_executed(
                body,
                "<script>alert(21)</script>",
                "<script>alert(25)</script>",
                "<img src=x oNeRrOr=alert(23)>",
            )
            self.assertNotIn("</textarea><script>", body)
            response.close()

        extra_next = (
            "/\\uFF0Fevil.example",
            "/%ef%bc%8fevil.example",
            "/%EF%BC%8F/%EF%BC%8Fevil.example",
            "/..%2f%2fevil.example",
            "/play-frame/..%2f../login",
            "/././evil.example",
        )
        with self.app.test_request_context("/"):
            from app.routes.auth import _safe_internal_next
            from flask import url_for

            fallback = url_for("dashboard.home")
            for candidate in extra_next:
                got = _safe_internal_next(candidate)
                with self.subTest(iter2_next=candidate):
                    if got != fallback:
                        self._assert_internal_location(got)
                    else:
                        self.assertEqual(got, fallback)

    # --- iteration 3 remaining surface ---

    def test_iteration3_errors_flash_zip_and_search_keep_policy(self):
        self._create_user("iter3")
        teacher = self._login("iter3", client=self.app.test_client())
        archive = _zip_bytes([
            ("index.html", PORTAL_HTML),
            ("<img src=x onerror=alert(13)>.txt", "not-js"),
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
        self._assert_not_executed(
            rejected.get_data(as_text=True),
            "<img src=x onerror=alert(13)>.txt",
            "<script>alert(13)</script>",
        )
        rejected.close()

        search = teacher.get("/explore", query_string={
            "q": '"><img src=x onerror=alert(14)>',
            "sort": "discover",
            "seed": "00000000",
        })
        self.assertEqual(search.status_code, 200)
        searched = search.get_data(as_text=True)
        self._assert_portal_csp(search)
        self._assert_not_executed(searched, '"><img src=x onerror=alert(14)>')
        search.close()

        missing = self.client.get("/no-such-page")
        self.assertEqual(missing.status_code, 404)
        self._assert_portal_csp(missing)
        missing.close()
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self._assert_portal_csp(health, html=False)
        health.close()

        self._create_user("catadmin3", role="admin")
        admin = self._login("catadmin3", client=self.app.test_client())
        added = self._post(
            "/admin/categories",
            {
                "name": '<img src=x onerror=alert(31)>',
                "slug": "xss-cat-r2",
                "description": "</p><script>alert(32)</script>",
                "sort_order": "200",
            },
            client=admin,
        )
        self.assertEqual(added.status_code, 302)
        added.close()
        listing = admin.get("/admin/categories")
        self._assert_not_executed(
            listing.get_data(as_text=True),
            "<img src=x onerror=alert(31)>",
            "<script>alert(32)</script>",
        )
        listing.close()


class Round2BasePathSlugCspTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name, BASE_PATH="/upload")
        from app import create_app

        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def test_prefixed_play_frame_paths_do_not_drop_portal_csp(self):
        for path, expect_player in (
            ("/upload/", False),
            ("/upload/login", False),
            ("/upload/x/play-frame/y", False),
            ("/upload/games/play-frame/play", False),
            ("/upload/not/game-asset/foo", False),
            ("/upload/play-frame/missing", True),
        ):
            response = self.client.get(path)
            csp = response.headers.get("Content-Security-Policy") or ""
            with self.subTest(path=path):
                if expect_player:
                    self.assertIn(PLAYER_SANDBOX, csp)
                    self.assertNotIn("text/html", response.content_type)
                else:
                    self.assertIn(PORTAL_CSP_SCRIPT, csp)
                    self.assertNotIn("sandbox allow-scripts", csp)
            response.close()


if __name__ == "__main__":
    unittest.main()
