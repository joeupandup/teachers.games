"""WAVE-2 LOOP-2 round 3 Lane H: portal UI leftovers (CBG-SEC-163–167).

Round-1 043–047 and round-2 103–107 are not re-reported. These tests pin
the round-3 seeds:

163  more NFKC / compatibility `next=` encodings
164  catalogue slug vs `player_surface_kind()` (not substring `/play-frame/`)
165  admin XSS leftovers (email, public category, audit, changelog)
166  attribute breakouts (meta, alt, value, iframe title, explore `q`)
167  combined encoded leftovers (iter 2+3 mutations)
"""
from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import unicodedata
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

# Compatibility characters whose NFKC form is ASCII `/` `\` `.` `:` `@` or `..`.
# None of these were the round-2 U+FF0F / U+FF3C / overlong primary PoCs.
NFKC_SLASH_CAREOF = "\u2100"  # ℀ → a/c
NFKC_SMALL_BACKSLASH = "\uFE68"  # ﹨ → \
NFKC_TWO_DOT = "\u2025"  # ‥ → ..
NFKC_VERT_TWO_DOT = "\uFE30"  # ︰ → ..
NFKC_ONE_DOT = "\u2024"  # ․ → .
NFKC_SMALL_DOT = "\uFE52"  # ﹒ → .
NFKC_FW_DOT = "\uFF0E"  # ． → .
NFKC_VERT_COLON = "\uFE13"  # ︓ → :
NFKC_SMALL_COLON = "\uFE55"  # ﹕ → :
NFKC_COLON_EQ = "\u2A74"  # ⩴ → ::=
NFKC_SMALL_AT = "\uFE6B"  # ﹫ → @
NFKC_FW_AT = "\uFF20"  # ＠ → @
NFKC_FW_COLON = "\uFF1A"  # ： → :
NFKC_FW_SLASH = "\uFF0F"  # ／ → /  (control-gap class; already rejected)

ATTR_DQUOTE = 'r3h" autofocus onfocus=alert(41) x="'
ATTR_SQUOTE = "r3h' autofocus onfocus=alert(42) x='"
ATTR_TICK = "r3h` onfocus=alert(43) x=`"
ATTR_NEWLINE = 'r3h"\n onfocus=alert(44) autofocus="x'
ATTR_FF = 'r3h"\x0c onfocus=alert(45) x="'
ATTR_ENTITY = "&quot; onfocus=alert(46) x=&quot;"
ATTR_FW_QUOTE = "r3h\uff02 onfocus=alert(47) x=\uff02"
ATTR_LTITLE = "</title><img src=x onerror=alert(48)>"
ATTR_META = '"><meta http-equiv="refresh" content="0;url=https://evil.example">'
ATTR_JS = "javascript:alert(49)"
ATTR_DATA = "data:text/html,<script>alert(50)</script>"
ATTR_SVG = '"><svg/onload=alert(51)>'
ATTR_STYLE = 'x" style="background:url(javascript:alert(52))" y="'
ATTR_APOS_ALT = "O'Malley\" onload=alert(53) x=\""
XSS_EMAIL = 'foo"><img src=x onerror=alert(54)>@x.y'
XSS_DISPLAY = 'DN"><img src=x onerror=alert(55)>'
XSS_BIO = "bio</textarea><script>alert(56)</script>"
XSS_CAT_NAME = '<img src=x onerror=alert(57)>'
XSS_CAT_DESC = '</p><script>alert(58)</script><img src=x onerror=alert(58)>'
XSS_CHANGELOG = '</span><script>alert(59)</script>" onfocus=alert(59) x="'
XSS_AUDIT = '</td><script>alert(60)</script><img src=x onerror=alert(60)>'
XSS_REPORT = '</div><script>alert(61)</script><img src=x onerror=alert(61)>'
MXSS_TEXTAREA = "</textarea><script>alert(62)</script>"

URL_ATTR_RE = re.compile(
    r"""\b(?:href|src|action|formaction|poster|srcset|cite)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.I,
)
INLINE_SCRIPT_RE = re.compile(
    r"<script(?![^>]*\bsrc=)[^>]*>.*?</script>",
    re.I | re.S,
)
BREAKOUT_RE = re.compile(
    r"""(?i)(?:["']\s+(?:onfocus|onerror|onload|onclick|onmouseover|autofocus)\s*="""
    r"""|</textarea\s*>\s*<script|</title\s*>\s*<img|</p\s*>\s*<script"""
    r"""|<img src=x|<svg/onload)"""
)


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "r3h.sqlite3"),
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


def _nfkc_next_payloads():
    """Round-3 leftover encodings: NFKC slash/dot/colon/at plus ignorables."""
    return (
        f"/{NFKC_FW_SLASH}evil.example",
        f"/{NFKC_FW_SLASH}{NFKC_FW_SLASH}evil.example",
        f"/{NFKC_SMALL_BACKSLASH}evil.example",
        f"/{NFKC_SLASH_CAREOF}evil.example",
        "/\u2101evil.example",
        "/\u2105evil.example",
        "/\u2106evil.example",
        f"/{NFKC_TWO_DOT}/evil.example",
        f"/{NFKC_VERT_TWO_DOT}/evil.example",
        f"/{NFKC_ONE_DOT}{NFKC_ONE_DOT}/dashboard",
        f"/{NFKC_SMALL_DOT}{NFKC_SMALL_DOT}/dashboard",
        f"/{NFKC_FW_DOT}{NFKC_FW_DOT}/evil.example",
        f"/javascript{NFKC_VERT_COLON}alert(1)",
        f"/javascript{NFKC_SMALL_COLON}alert(1)",
        f"/javascript{NFKC_COLON_EQ}alert(1)",
        f"/javascript{NFKC_FW_COLON}alert(1)",
        f"/http{NFKC_FW_COLON}{NFKC_FW_SLASH}{NFKC_FW_SLASH}evil.example",
        f"/user{NFKC_SMALL_AT}evil.example",
        f"/user{NFKC_FW_AT}evil.example",
        "/\u00a0/\u00a0/evil.example",
        "/\u2000/\u2000/evil.example",
        "/\u3000/\u3000/evil.example",
        "/\u202f/\u202f/evil.example",
        "/\u00ad/\u00ad/evil.example",
        "/\u200b/\u200b/evil.example",
        "/\u2060/\u2060/evil.example",
        "/\u034f/\u034f/evil.example",
        "/\ufeff/\ufeff/evil.example",
        "/%e2%84%80evil.example",
        "/%e2%80%a5/evil.example",
        "/%ef%bc%8e%ef%bc%8e/evil.example",
        "/%ef%b9%a8evil.example",
        "/%c2%a0//evil.example",
        "/%e2%80%8b/%e2%80%8b/evil.example",
        "/%c2%ad/%c2%ad/evil.example",
        "/play-frame/\u2025\u2025/login",
        "/game-asset/\uff0e\uff0e/login",
        "/\u2028//evil.example",
        "/\u2029//evil.example",
    )


class Round3PortalUiTests(unittest.TestCase):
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

    def _create_user(
        self,
        username,
        role="teacher",
        display_name=None,
        bio="",
        email=None,
    ):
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
                    email if email is not None else f"{username}@example.com",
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

    def _assert_player_csp(self, response):
        csp = response.headers.get("Content-Security-Policy") or ""
        self.assertIn(PLAYER_SANDBOX, csp)
        self.assertIn("default-src 'none'", csp)
        self.assertNotIn(PORTAL_CSP_SCRIPT, csp)

    def _assert_not_executed(self, body, *payloads):
        for payload in payloads:
            if payload and any(marker in payload for marker in "<>\"'"):
                with self.subTest(raw_payload=payload[:80]):
                    self.assertNotIn(payload, body)
        self.assertNotIn("<script>alert(", body)
        self.assertNotIn("<img src=x", body)
        self.assertNotIn("<svg/onload", body)
        self.assertNotIn("<svg onload=", body)
        self.assertIsNone(BREAKOUT_RE.search(body), body[:500])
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
        nfkc = unicodedata.normalize("NFKC", location)
        nfkc_parts = urlsplit(nfkc)
        self.assertFalse(nfkc_parts.netloc, nfkc)
        self.assertFalse(nfkc.startswith("//"), nfkc)
        self.assertNotIn("javascript:", nfkc.lower())

    # --- CBG-SEC-163 more NFKC next= encodings ---

    def test_nfkc_next_encodings_do_not_leave_origin(self):
        self._create_user("nfkcnext")
        payloads = _nfkc_next_payloads()
        self.assertEqual(unicodedata.normalize("NFKC", f"/{NFKC_FW_SLASH}evil.example"), "//evil.example")
        self.assertEqual(unicodedata.normalize("NFKC", f"/{NFKC_TWO_DOT}/x"), "/../x")
        self.assertEqual(unicodedata.normalize("NFKC", f"/{NFKC_FW_DOT}{NFKC_FW_DOT}/x"), "/../x")
        self.assertEqual(
            unicodedata.normalize("NFKC", f"/javascript{NFKC_FW_COLON}alert(1)"),
            "/javascript:alert(1)",
        )
        self.assertEqual(unicodedata.normalize("NFKC", "\u00a0"), " ")
        self.assertEqual(unicodedata.normalize("NFKC", NFKC_SLASH_CAREOF), "a/c")
        self.assertEqual(unicodedata.normalize("NFKC", NFKC_SMALL_BACKSLASH), "\\")

        with self.app.test_request_context("/"):
            from app.routes.auth import _safe_internal_next
            from flask import url_for

            fallback = url_for("dashboard.home")
            self.assertEqual(_safe_internal_next("/dashboard/games"), "/dashboard/games")
            self.assertEqual(_safe_internal_next("/explore?q=phonics"), "/explore?q=phonics")
            self.assertEqual(_safe_internal_next("/dashboard/games/"), "/dashboard/games/")
            for candidate in payloads:
                with self.subTest(helper=candidate):
                    self.assertEqual(_safe_internal_next(candidate), fallback)

        for candidate in payloads:
            with self.subTest(login=candidate):
                location = self._login_next_location("nfkcnext", candidate)
                self.assertTrue(
                    location.endswith("/dashboard"),
                    f"{candidate!r} -> {location!r}",
                )
                self._assert_internal_location(location)

        safe = self._login_next_location("nfkcnext", "/dashboard/games")
        self.assertEqual(safe, "/dashboard/games")
        dotted = self._login_next_location("nfkcnext", "/././evil.example")
        self._assert_internal_location(dotted)

    # --- CBG-SEC-164 slug vs player_surface_kind ---

    def test_slug_vs_player_surface_kind_keeps_portal_csp(self):
        from app.routes.api_play import player_surface_kind

        self.assertEqual(player_surface_kind("/games/play-frame/play"), "")
        self.assertEqual(player_surface_kind("/games/play-frame"), "")
        self.assertEqual(player_surface_kind("/games/game-asset/play"), "")
        self.assertEqual(player_surface_kind("/teachers/play-frame"), "")
        self.assertEqual(player_surface_kind("/categories/play-frame"), "")
        self.assertEqual(player_surface_kind("/x/play-frame/y"), "")
        self.assertEqual(player_surface_kind("/explore/play-frame/"), "")
        self.assertEqual(player_surface_kind("/play-frame-not-a-player"), "")
        self.assertEqual(player_surface_kind("/PLAY-FRAME/play-frame"), "")
        self.assertEqual(player_surface_kind("/GAME-ASSET/x"), "")
        self.assertEqual(player_surface_kind("/static/play-frame/x"), "")
        self.assertEqual(player_surface_kind("/play\u2010frame/x"), "")
        self.assertEqual(player_surface_kind("/play-frame/play-frame"), "frame")
        self.assertEqual(player_surface_kind("/play-frame"), "frame")
        self.assertEqual(player_surface_kind("/game-asset/play-frame/index.html"), "asset")
        self.assertEqual(player_surface_kind("/%70lay-frame/play-frame"), "frame")
        self.assertEqual(player_surface_kind("/play-frame%2fplay-frame"), "frame")
        # Substring `/play-frame/` is present on the catalogue play wrapper.
        self.assertIn("/play-frame/", "/games/play-frame/play")
        self.assertNotEqual(player_surface_kind("/games/play-frame/play"), "frame")

        self._create_user("slugkind")
        self._create_user("play-frame", display_name=ATTR_APOS_ALT)
        teacher = self._login("slugkind", client=self.app.test_client())
        for title in ("Play Frame", "Game Asset"):
            created = self._create_game(teacher, title=title, html=PORTAL_HTML)
            self.assertEqual(created.status_code, 302, title)
            created.close()

        admin = self._login(
            self._create_user("slugadmin", role="admin")["username"],
            client=self.app.test_client(),
        )
        added = self._post(
            "/admin/categories",
            {
                "name": "Play Frame shelf",
                "slug": "play-frame",
                "description": "Games whose slug collides with the player prefix",
                "sort_order": "250",
            },
            client=admin,
        )
        self.assertEqual(added.status_code, 302)
        added.close()

        play_frame = None
        game_asset = None
        from app.db import fetchall, get_db

        with get_db() as db:
            rows = fetchall(db, "SELECT * FROM games ORDER BY id")
        for row in rows:
            if row["slug"] == "play-frame":
                play_frame = row
            if row["slug"] == "game-asset":
                game_asset = row
        self.assertIsNotNone(play_frame)
        self.assertIsNotNone(game_asset)

        portal_paths = (
            f"/games/{play_frame['slug']}",
            f"/games/{play_frame['slug']}/play",
            f"/games/{play_frame['slug']}/source",
            f"/games/{game_asset['slug']}",
            f"/games/{game_asset['slug']}/play",
            "/teachers/play-frame",
            "/categories/play-frame",
            "/explore/play-frame/",
            "/x/play-frame/y",
            "/games/play-frame/not-a-real-game/play",
        )
        for path in portal_paths:
            response = teacher.get(path)
            with self.subTest(portal=path):
                self.assertEqual(player_surface_kind(path), "")
                self._assert_portal_csp(
                    response, html=response.status_code in {200, 404}
                )
            response.close()

        frame = teacher.get("/play-frame/play-frame")
        self._assert_player_csp(frame)
        self.assertEqual(player_surface_kind("/play-frame/play-frame"), "frame")
        frame.close()
        asset_miss = teacher.get("/game-asset/play-frame/index.html")
        self._assert_player_csp(asset_miss)
        asset_miss.close()

    # --- CBG-SEC-165 admin XSS leftovers ---

    def test_admin_xss_leftovers_stay_text(self):
        from app.db import execute, get_db
        from app.services.security import iso

        owner = self._create_user(
            "admleftover",
            display_name=XSS_DISPLAY,
            bio=XSS_BIO,
            email=XSS_EMAIL,
        )
        self._create_user("admreporter")
        self._create_user("admxssadmin", role="admin")
        teacher = self._login("admleftover", client=self.app.test_client())
        created = self._create_game(
            teacher,
            title=ATTR_SVG,
            summary=ATTR_META,
            description=XSS_CAT_DESC,
            html=PORTAL_HTML,
        )
        self.assertEqual(created.status_code, 302, created.get_data(as_text=True)[:400])
        created.close()
        game = self._last_game("admleftover")
        with get_db() as db:
            execute(
                db,
                "UPDATE game_versions SET changelog = ? WHERE game_id = ?",
                (XSS_CHANGELOG, game["id"]),
            )
            execute(
                db,
                """INSERT INTO audit_events(actor_id, action, entity_type, entity_id, meta_json, created_at)
                   VALUES (?,?,?,?,?,?)""",
                (
                    owner["id"],
                    "admin.probe",
                    "game",
                    XSS_AUDIT,
                    "{}",
                    iso(),
                ),
            )
        reporter = self._login("admreporter", client=self.app.test_client())
        reported = self._post(
            f"/games/{game['slug']}/report",
            {"reason": "other", "details": XSS_REPORT},
            client=reporter,
        )
        self.assertEqual(reported.status_code, 302)
        reported.close()

        admin = self._login("admxssadmin", client=self.app.test_client())
        added = self._post(
            "/admin/categories",
            {
                "name": XSS_CAT_NAME,
                "slug": "xss-cat-r3h",
                "description": XSS_CAT_DESC,
                "sort_order": "260",
            },
            client=admin,
        )
        self.assertEqual(added.status_code, 302)
        added.close()

        pages = (
            (admin, "/admin"),
            (admin, "/admin/users"),
            (admin, "/admin/games"),
            (admin, "/admin/reports"),
            (admin, "/admin/audit"),
            (admin, "/admin/categories"),
            (admin, "/categories/xss-cat-r3h"),
            (teacher, f"/dashboard/games/{game['id']}/edit"),
            (teacher, "/teachers/admleftover"),
            (teacher, f"/games/{game['slug']}"),
        )
        for client, path in pages:
            response = client.get(path)
            with self.subTest(path=path):
                self.assertEqual(response.status_code, 200, path)
                body = response.get_data(as_text=True)
                self._assert_portal_csp(response)
                self._assert_not_executed(
                    body,
                    XSS_EMAIL,
                    XSS_DISPLAY,
                    XSS_BIO,
                    XSS_CAT_NAME,
                    XSS_CAT_DESC,
                    XSS_CHANGELOG,
                    XSS_AUDIT,
                    XSS_REPORT,
                    ATTR_SVG,
                    ATTR_META,
                )
            response.close()

    # --- CBG-SEC-166 attribute breakouts ---

    def test_attribute_breakouts_stay_inside_quoted_values(self):
        templates = list((ROOT / "app" / "templates").rglob("*.html"))
        self.assertGreater(len(templates), 10)
        for path in templates:
            text = path.read_text(encoding="utf-8")
            with self.subTest(template=str(path.relative_to(ROOT))):
                self.assertIsNone(
                    re.search(r"""=\s*\{\{""", text),
                    "unquoted attribute interpolation",
                )

        self._create_user(
            "attrbreak",
            display_name=ATTR_APOS_ALT,
            bio=XSS_BIO,
        )
        teacher = self._login("attrbreak", client=self.app.test_client())
        titles = (
            ATTR_DQUOTE,
            ATTR_SQUOTE,
            ATTR_TICK,
            ATTR_NEWLINE,
            ATTR_FF,
            ATTR_ENTITY,
            ATTR_FW_QUOTE,
            ATTR_LTITLE,
            ATTR_META,
            ATTR_JS,
            ATTR_DATA,
            ATTR_SVG,
            ATTR_STYLE,
        )
        for title in titles:
            with self.subTest(title=title[:70]):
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
                game = self._last_game("attrbreak")
                for path in (
                    f"/games/{game['slug']}",
                    f"/games/{game['slug']}/play",
                    f"/dashboard/games/{game['id']}/edit",
                    "/",
                    "/explore?seed=1a2b3c4d&creator=attrbreak",
                    "/teachers/attrbreak",
                ):
                    response = teacher.get(path)
                    self.assertEqual(response.status_code, 200, path)
                    body = response.get_data(as_text=True)
                    if path.startswith("/explore?"):
                        self.assertIn(f'/games/{game["slug"]}', body)
                    self._assert_portal_csp(response)
                    self._assert_not_executed(body, title, ATTR_APOS_ALT, XSS_BIO)
                    if path.endswith("/play"):
                        self.assertIn('src="/play-frame/', body)
                        self.assertNotIn("src=\"javascript:", body.lower())
                        iframe = re.search(r"<iframe\b[^>]*>", body, re.I | re.S)
                        self.assertIsNotNone(iframe)
                        tag = iframe.group(0)
                        src = re.search(r'\bsrc="([^"]*)"', tag)
                        self.assertIsNotNone(src)
                        self.assertTrue(src.group(1).startswith("/play-frame/"), src.group(1))
                        self.assertNotIn(":", src.group(1))
                    if 'name="description"' in body:
                        self.assertNotIn("<meta http-equiv", body.lower().split("name=\"description\"", 1)[-1][:400])
                    response.close()

        profile = teacher.get("/settings/profile")
        self._assert_not_executed(profile.get_data(as_text=True), ATTR_APOS_ALT, XSS_BIO)
        profile.close()

        rejected = self._post(
            "/register",
            {
                "username": "newr3h",
                "email": XSS_EMAIL,
                "display_name": XSS_DISPLAY,
                "password": "short",
                "password2": "mismatch",
            },
            client=self.app.test_client(),
        )
        self.assertEqual(rejected.status_code, 200)
        self._assert_not_executed(rejected.get_data(as_text=True), XSS_EMAIL, XSS_DISPLAY)
        rejected.close()

        search = teacher.get(
            "/explore",
            query_string={"q": ATTR_DQUOTE, "sort": ATTR_SVG, "category": ATTR_META},
        )
        self.assertEqual(search.status_code, 200)
        searched = search.get_data(as_text=True)
        self._assert_portal_csp(search)
        self._assert_not_executed(searched, ATTR_DQUOTE, ATTR_SVG, ATTR_META)
        search.close()

    # --- CBG-SEC-167 iteration 2 mutations ---

    def test_iteration2_encoded_slug_and_nfkc_mutations(self):
        self._create_user("mut2r3")
        teacher = self._login("mut2r3", client=self.app.test_client())
        created = self._create_game(
            teacher,
            title="<scr<script>ipt>alert(63)</script>",
            summary="&#60;script&#62;alert(64)&#60;/script&#62;",
            description="<img src=x oNeRrOr=alert(65)>",
            made_with="javascript:alert(66)",
            html=(
                "<!DOCTYPE html><html><body>"
                + MXSS_TEXTAREA
                + "</body></html>"
            ),
        )
        self.assertEqual(created.status_code, 302, created.get_data(as_text=True)[:400])
        created.close()
        game = self._last_game("mut2r3")
        self._create_user("mut2admin", role="admin")
        admin = self._login("mut2admin", client=self.app.test_client())
        for path in (
            f"/games/{game['slug']}",
            f"/games/{game['slug']}/play",
            f"/dashboard/games/{game['id']}/edit",
            "/admin/games",
        ):
            client = admin if path.startswith("/admin") else teacher
            response = client.get(path)
            body = response.get_data(as_text=True)
            self._assert_portal_csp(response)
            self._assert_not_executed(
                body,
                "<script>alert(63)</script>",
                "<img src=x oNeRrOr=alert(65)>",
            )
            self.assertNotIn("</textarea><script>", body)
            response.close()

        extra_next = (
            f"/{NFKC_FW_SLASH}%2fevil.example",
            f"/%ef%bc%8f{NFKC_FW_SLASH}evil.example",
            "/\u2100/\u2100evil.example",
            f"/javascript{NFKC_VERT_COLON}//evil.example",
            "/..%c0%afevil.example",
            "/\u00a0\u00a0//evil.example",
            "/play-frame/\u2025./login",
            "/%F0%9F%92%80//evil.example",
        )
        with self.app.test_request_context("/"):
            from app.routes.auth import _safe_internal_next
            from flask import url_for

            fallback = url_for("dashboard.home")
            for candidate in extra_next:
                got = _safe_internal_next(candidate)
                with self.subTest(iter2_next=candidate):
                    self.assertEqual(got, fallback)

        from app.routes.api_play import player_surface_kind

        self.assertEqual(player_surface_kind("/games/%70lay-frame/play"), "")
        encoded_portal = teacher.get("/games/%70lay-frame/play")
        self._assert_portal_csp(encoded_portal, html=encoded_portal.status_code in {200, 404})
        encoded_portal.close()

    # --- iteration 3 remaining surface ---

    def test_iteration3_errors_zip_search_and_404_keep_policy(self):
        self._create_user("iter3r3")
        teacher = self._login("iter3r3", client=self.app.test_client())
        archive = _zip_bytes(
            [
                ("index.html", PORTAL_HTML),
                ('"><img src=x onerror=alert(67)>.txt', "not-js"),
                ("../escape<script>alert(67)</script>.js", "x"),
            ]
        )
        rejected = self._post(
            "/dashboard/games/new",
            {
                "title": "Zip XSS r3",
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
            '"><img src=x onerror=alert(67)>.txt',
            "<script>alert(67)</script>",
        )
        rejected.close()

        missing = self.client.get("/teachers/play-frame/play")
        self._assert_portal_csp(missing, html=missing.status_code in {200, 404})
        missing.close()
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self._assert_portal_csp(health, html=False)
        health.close()

        failed_html = self._post(
            "/dashboard/games/new",
            {
                "title": "AB",
                "ingest_path": "paste",
                "html": MXSS_TEXTAREA,
                "licence_id": str(self._licence_id()),
                "action": "draft",
            },
            client=teacher,
            content_type="multipart/form-data",
        )
        self.assertEqual(failed_html.status_code, 200)
        page = failed_html.get_data(as_text=True)
        self.assertNotIn("</textarea><script>", page)
        self._assert_not_executed(page, MXSS_TEXTAREA)
        failed_html.close()


class Round3BasePathSlugCspTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name, BASE_PATH="/upload")
        from app import create_app

        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def test_prefixed_slug_paths_keep_classifier(self):
        from app.routes.api_play import player_surface_kind

        self.assertEqual(player_surface_kind("/upload/games/play-frame/play"), "")
        self.assertEqual(player_surface_kind("/upload/teachers/play-frame"), "")
        self.assertEqual(player_surface_kind("/upload/categories/play-frame"), "")
        self.assertEqual(player_surface_kind("/upload/x/play-frame/y"), "")
        self.assertEqual(player_surface_kind("/upload/play-frame/play-frame"), "frame")
        self.assertEqual(player_surface_kind("/upload/game-asset/play-frame/x.js"), "asset")

        for path, expect_player in (
            ("/upload/", False),
            ("/upload/games/play-frame/play", False),
            ("/upload/teachers/play-frame", False),
            ("/upload/categories/play-frame", False),
            ("/upload/x/play-frame/y", False),
            ("/upload/play-frame/missing", True),
            ("/upload/game-asset/play-frame/x.js", True),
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
