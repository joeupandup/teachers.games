"""Wave-2 Lane C: player sandbox, CSP directive effects, iframe isolation.

Browser execution is covered by scripts/verify_player_browser.py in the
required workspace gate and the dedicated browser CI job. Historical placeholder
methods remain explicit skips so their names are not mistaken for browser proof.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_WORKER = ROOT / "tests/fixtures/cloudflare-player/player-worker.js"
DEPLOYABLE_WORKER = ROOT.parent / "cloudflare/player-worker.js"
PORTAL_JS = ROOT / "app/static/js/portal.js"
PLAY_TEMPLATE = ROOT / "app/templates/public/play.html"

sys.path.insert(0, str(ROOT))

PLAYWRIGHT_SKIP = (
    "Historical placeholder; actual Chromium checks run in "
    "scripts/verify_player_browser.py. Physical pointer capture still needs "
    "a headed/manual check; a unit header assertion is not browser proof."
)

GAME_CSP_DIRECTIVES = (
    "sandbox",
    "default-src",
    "img-src",
    "media-src",
    "style-src",
    "script-src",
    "font-src",
    "worker-src",
    "connect-src",
    "form-action",
    "frame-src",
    "child-src",
    "frame-ancestors",
    "base-uri",
    "object-src",
)

# D101 (owner, 27 Nov 2026): games on our servers may use their own Submit buttons. form-action 'none' stays: the
# tests of the game's own pages assert it beside this box (the frame attribute cannot carry it; the site's pages refuse
# every frame, test_site_pages_refuse_frames.py). Other sites' pages keep the stricter box.
SANDBOX_ALLOWED = frozenset({"allow-scripts", "allow-pointer-lock", "allow-forms"})
SANDBOX_FORBIDDEN = (
    "allow-same-origin",
    "allow-popups",
    "allow-popups-to-escape-sandbox",
    "allow-top-navigation",
    "allow-top-navigation-by-user-activation",
    "allow-top-navigation-to-custom-protocols",
    "allow-downloads",
    "allow-modals",
    "allow-presentation",
    "allow-orientation-lock",
)


def parse_csp(header: str) -> dict[str, str]:
    parsed = {}
    for part in (header or "").split(";"):
        part = part.strip()
        if not part:
            continue
        name, _, rest = part.partition(" ")
        parsed[name.lower()] = rest.strip()
    return parsed


def sandbox_tokens(value: str) -> set[str]:
    return {token for token in (value or "").split() if token}


class _IframeParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.iframes = []

    def handle_starttag(self, tag, attrs):
        if tag == "iframe":
            self.iframes.append(dict(attrs))


class _BaseParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.bases = []

    def handle_starttag(self, tag, attrs):
        if tag == "base":
            self.bases.append(dict(attrs))


def parse_iframes(html: str) -> list[dict[str, str]]:
    parser = _IframeParser()
    parser.feed(html)
    return parser.iframes


def _fresh_env(storage: str) -> None:
    os.environ.update({
        "STORAGE_ROOT": storage,
        "DATABASE_PATH": str(Path(storage) / "w2c-player.sqlite3"),
        "SECRET_KEY": "w2c-player-security-test-key-32chars!!",
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
        "PLAYER_BASE_URL": "",
        "PLAYER_FRAME_ANCESTORS": "",
        "CBG_DEV": "1",
        "SESSION_COOKIE_SECURE": "0",
        "MAIL_ENABLED": "0",
        "ADMIN_BOOTSTRAP_USERNAME": "",
        "ADMIN_BOOTSTRAP_EMAIL": "",
        "ADMIN_BOOTSTRAP_PASSWORD": "",
        "CBG_SKIP_DOTENV": "1",
    })
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]


class _PlayerAppMixin:
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmp.name)
        from app import create_app
        from app import config

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.storage = Path(config.STORAGE)
        cls._create_game(
            "w2c-pub",
            "published",
            "w2c_pub_owner",
            "<!doctype html><html><head><script src='game.js'></script></head>"
            "<body>ok</body></html>",
        )
        cls._create_game(
            "w2c-draft",
            "draft",
            "w2c_draft_owner",
            "<!doctype html><html><head><script src='game.js'></script></head>"
            "<body>draft</body></html>",
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    @classmethod
    def _create_game(cls, slug, status, username, html, title=None):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        public_id = secrets.token_hex(10)
        game_dir = cls.storage / "games" / public_id / "v1"
        game_dir.mkdir(parents=True, exist_ok=True)
        (game_dir / "index.html").write_text(html, encoding="utf-8")
        (game_dir / "game.js").write_text("window.gameLoaded=true", encoding="utf-8")
        with get_db() as db:
            existing = fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))
            if existing:
                owner = existing
            else:
                execute(
                    db,
                    """INSERT INTO users(username,email,password_hash,display_name,role,status,
                       email_verified_at,auth_version,created_at,updated_at)
                       VALUES (?,?,?,?, 'teacher','active',?,1,?,?)""",
                    (
                        username,
                        f"{username}@example.test",
                        hash_password("SecurePass!23"),
                        username,
                        now,
                        now,
                        now,
                    ),
                )
                owner = fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))
            licence = fetchone(db, "SELECT id FROM licences WHERE is_default = 1 LIMIT 1")
            execute(
                db,
                """INSERT INTO games(public_id,slug,owner_id,title,summary,description,status,
                   licence_id,ingest_path,ownership_attested,current_version,published_at,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?, 'static_zip',1,1,?,?,?)""",
                (
                    public_id,
                    slug,
                    owner["id"],
                    title or slug,
                    "w2c",
                    "w2c",
                    status,
                    licence["id"],
                    now if status == "published" else None,
                    now,
                    now,
                ),
            )
            game = fetchone(db, "SELECT id FROM games WHERE slug = ?", (slug,))
            execute(
                db,
                """INSERT INTO game_versions(game_id,version_number,changelog,html_path,
                   playable_entry,file_count,byte_size,validation_json,created_at,created_by)
                   VALUES (?,1,'initial',?,'index.html',2,120,'{}',?,?)""",
                (
                    game["id"],
                    (game_dir / "index.html").relative_to(cls.storage).as_posix(),
                    now,
                    owner["id"],
                ),
            )
        return game_dir

    def _login(self, username):
        from app.db import fetchone, get_db

        client = self.app.test_client()
        with get_db() as db:
            user = fetchone(db, "SELECT id, auth_version FROM users WHERE username = ?", (username,))
        from app.services.auth_service import persist_login_session

        with client.session_transaction() as session:
            persist_login_session(session, user["id"], auth_version=user["auth_version"])
            session.permanent = True
        return client

    def _overwrite_html(self, slug, html):
        from app.db import fetchone, get_db
        from app.storage_paths import resolve_storage_path

        with get_db() as db:
            game = fetchone(db, "SELECT current_version FROM games WHERE slug = ?", (slug,))
            version = fetchone(
                db,
                "SELECT html_path FROM game_versions WHERE game_id = "
                "(SELECT id FROM games WHERE slug = ?) AND version_number = ?",
                (slug, game["current_version"]),
            )
        path = resolve_storage_path(version["html_path"])
        if path.is_dir():
            path = path / "index.html"
        path.write_text(html, encoding="utf-8")


class Wave2CCspDirectiveTests(_PlayerAppMixin, unittest.TestCase):
    def test_every_game_csp_directive_is_present_and_has_an_effect(self):
        response = self.app.test_client().get("/play-frame/w2c-pub")
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        csp = parse_csp(response.headers.get("Content-Security-Policy", ""))
        for directive in GAME_CSP_DIRECTIVES:
            with self.subTest(directive=directive):
                self.assertIn(directive, csp)

        self.assertEqual(sandbox_tokens(csp["sandbox"]), SANDBOX_ALLOWED)
        for token in SANDBOX_FORBIDDEN:
            self.assertNotIn(token, csp["sandbox"])
            self.assertNotIn(token, response.headers.get("Content-Security-Policy", ""))
        self.assertEqual(csp["form-action"], "'none'")

        # default-src 'none' is the fallback deny for unspecified fetch directives.
        self.assertEqual(csp["default-src"], "'none'")
        self.assertNotIn("*", csp["default-src"])

        # Published HTTPS CDNs are explicit; http: and * are not.
        for name in ("img-src", "media-src"):
            self.assertEqual(csp[name], "'self' data: blob: https:")
        self.assertEqual(csp["style-src"], "'unsafe-inline' 'self' https:")
        self.assertEqual(csp["script-src"], "'unsafe-inline' 'self' https: 'unsafe-eval'")
        self.assertEqual(csp["font-src"], "'self' data: https:")
        for name in ("img-src", "media-src", "style-src", "script-src", "font-src"):
            self.assertNotIn("*", csp[name])
            self.assertNotIn("http:", csp[name])

        # Workers may be local or blob (classroom engines); remote workers are not.
        self.assertEqual(csp["worker-src"], "'self' blob:")
        self.assertNotIn("https:", csp["worker-src"])
        self.assertNotIn("*", csp["worker-src"])

        for name in ("connect-src", "form-action", "frame-src", "child-src", "object-src"):
            self.assertEqual(csp[name], "'none'", name)

        self.assertEqual(csp["base-uri"], "'self'")
        self.assertNotIn("https:", csp["base-uri"])
        self.assertIn("'self'", csp["frame-ancestors"])
        self.assertNotIn("https://classboardgames.com", csp["frame-ancestors"])
        self.assertNotIn("*", csp["frame-ancestors"])
        self.assertNotIn("https://evil.example", csp["frame-ancestors"])

        self.assertEqual(response.headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(response.headers.get("Cross-Origin-Resource-Policy"), "cross-origin")
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertNotIn("X-Frame-Options", response.headers)

    def test_draft_csp_effect_is_to_drop_https_wildcards(self):
        owner = self._login("w2c_draft_owner")
        play = owner.get("/games/w2c-draft/play")
        self.addCleanup(play.close)
        iframe, fallback = parse_iframes(play.get_data(as_text=True))
        self.assertNotIn("src", iframe)
        self.assertEqual(fallback["src"], iframe["data-src"])
        bootstrap = owner.get(iframe["data-src"], follow_redirects=False)
        self.addCleanup(bootstrap.close)
        frame = owner.get(bootstrap.headers["Location"])
        self.addCleanup(frame.close)
        header = frame.headers.get("Content-Security-Policy", "")
        fetch_part, _, ancestors = header.partition("frame-ancestors")
        self.assertNotIn("https:", fetch_part)
        parsed = parse_csp(header)
        # D101: a draft's frame gets the same box, with form-action 'none' beside it.
        self.assertEqual(header.split(";", 1)[0], "sandbox allow-scripts allow-pointer-lock allow-forms")
        self.assertEqual(parsed["form-action"], "'none'")
        self.assertEqual(parsed["script-src"], "'unsafe-inline' 'self' 'unsafe-eval'")
        self.assertEqual(parsed["img-src"], "'self' data: blob:")
        self.assertEqual(parsed["connect-src"], "'none'")
        self.assertEqual(parsed["child-src"], "'none'")
        self.assertNotIn("https://classboardgames.com", ancestors)

    def test_child_src_none_is_regression_pinned_on_flask_and_worker(self):
        flask_csp = self.app.test_client().get("/play-frame/w2c-pub").headers.get(
            "Content-Security-Policy", ""
        )
        self.assertIn("child-src 'none'", flask_csp)
        self.assertEqual(parse_csp(flask_csp)["child-src"], "'none'")
        self.assertEqual(parse_csp(flask_csp)["frame-src"], "'none'")
        worker = FIXTURE_WORKER.read_text(encoding="utf-8")
        self.assertIn("child-src 'none'", worker)
        self.assertIn("frame-src 'none'", worker)
        self.assertNotIn("allow-same-origin", worker)

    def test_iframe_sandbox_is_exactly_scripts_pointer_lock_and_forms(self):
        page = self.app.test_client().get("/games/w2c-pub/play")
        self.addCleanup(page.close)
        iframes = parse_iframes(page.get_data(as_text=True))
        self.assertEqual(len(iframes), 2)
        self.assertNotIn("src", iframes[0])
        self.assertEqual(iframes[1]["src"], iframes[0]["data-src"])
        for iframe in iframes:
            self.assertEqual(sandbox_tokens(iframe.get("sandbox", "")), SANDBOX_ALLOWED)
            for token in SANDBOX_FORBIDDEN:
                self.assertNotIn(token, iframe.get("sandbox", ""))
            allow = iframe.get("allow") or ""
            self.assertNotIn("fullscreen", allow)
            self.assertNotIn("allowfullscreen", iframe)
            self.assertIsNone(iframe.get("allowfullscreen"))
            self.assertEqual(iframe.get("referrerpolicy"), "no-referrer")
        markup = PLAY_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn('sandbox="allow-scripts allow-pointer-lock allow-forms"', markup)
        # The frame for another site's page keeps the stricter box: that page has no form-action 'none' of ours.
        self.assertIn('data-src="{{ external.url }}" sandbox="allow-scripts allow-pointer-lock"', markup)
        self.assertNotIn("allow-same-origin", markup)
        self.assertNotIn("allowfullscreen", markup.lower())


class Wave2C018WorkerChildSrcTests(unittest.TestCase):
    """CBG-SEC-018: dedicated player host overwrites Flask CSP and omitted child-src."""

    def test_worker_source_and_runtime_pin_child_src_none(self):
        from tests.test_security_gauntlet_w2i_worker import REVIEWED_PLAYER_WORKER_SHA256

        fixture = FIXTURE_WORKER.read_text(encoding="utf-8")
        deployable = DEPLOYABLE_WORKER.read_text(encoding="utf-8")
        self.assertEqual(
            hashlib.sha256(FIXTURE_WORKER.read_bytes()).hexdigest(),
            REVIEWED_PLAYER_WORKER_SHA256,
        )
        self.assertEqual(
            hashlib.sha256(DEPLOYABLE_WORKER.read_bytes()).hexdigest(),
            REVIEWED_PLAYER_WORKER_SHA256,
        )
        self.assertIn("child-src 'none'", fixture)
        self.assertIn("child-src 'none'", deployable)
        # Worker-src remains the dedicated-worker allowlist; child-src none
        # is the frame/worker fallback for browsers that ignore worker-src.
        self.assertIn("worker-src 'self' blob:", fixture)
        match = re.search(
            r"return \(\s*\"sandbox allow-scripts allow-pointer-lock; \" \+([\s\S]+?)`frame-ancestors",
            fixture,
        )
        self.assertIsNotNone(match)
        policy = match.group(1)
        self.assertIn("child-src 'none'", policy)
        self.assertIn("frame-src 'none'", policy)
        self.assertIn("connect-src 'none'", policy)

        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js is required for Worker execution tests")
        encoded = base64.b64encode(DEPLOYABLE_WORKER.read_bytes()).decode("ascii")
        harness = f"""
const mod = await import("data:text/javascript;base64,{encoded}");
const worker = mod.default;
globalThis.fetch = async (url) => new Response("<html>game</html>", {{
  status: 200,
  headers: {{
    "content-type": "text/html",
    "content-security-policy": "default-src *; sandbox allow-scripts allow-same-origin",
  }},
}});
const env = {{
  ORIGIN_BASE_URL: "https://classboardgames.com/upload",
  PLAYER_MOUNT_PATH: "/",
  PORTAL_ORIGINS: "https://classboardgames.com",
}};
const response = await worker.fetch(
  new Request("https://play.classboardgames.com/play-frame/math-game"),
  env
);
const csp = response.headers.get("content-security-policy") || "";
console.log(JSON.stringify({{ status: response.status, csp }}));
"""
        completed = subprocess.run(
            [node, "--input-type=module", "-"],
            input=harness,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], 200)
        parsed = parse_csp(result["csp"])
        self.assertEqual(parsed.get("child-src"), "'none'")
        self.assertEqual(parsed.get("frame-src"), "'none'")
        self.assertEqual(parsed.get("connect-src"), "'none'")
        self.assertNotIn("allow-same-origin", result["csp"])
        # Origin's permissive CSP must not survive the Worker overwrite.
        self.assertNotIn("default-src *", result["csp"])

    def test_worker_fail_closed_csp_keeps_child_src_none(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js is required for Worker execution tests")
        encoded = base64.b64encode(DEPLOYABLE_WORKER.read_bytes()).decode("ascii")
        harness = f"""
const mod = await import("data:text/javascript;base64,{encoded}");
const worker = mod.default;
const env = {{
  ORIGIN_BASE_URL: "https://classboardgames.com/upload",
  PLAYER_MOUNT_PATH: "/",
  PORTAL_ORIGINS: "https://ignored.example/path, https://*.wild.example",
}};
const response = await worker.fetch(
  new Request("https://play.classboardgames.com/play-frame/math-game"),
  env
);
console.log(JSON.stringify({{
  status: response.status,
  csp: response.headers.get("content-security-policy") || "",
}}));
"""
        completed = subprocess.run(
            [node, "--input-type=module", "-"],
            input=harness,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], 500)
        parsed = parse_csp(result["csp"])
        self.assertEqual(parsed.get("child-src"), "'none'")
        self.assertEqual(parsed.get("frame-ancestors"), "'none'")
        self.assertNotIn("allow-same-origin", result["csp"])


class Wave2C019FullscreenPolicyTests(_PlayerAppMixin, unittest.TestCase):
    """CBG-SEC-019: top-level play-frame could requestFullscreen; PP omitted it."""

    def test_player_permissions_policy_disables_fullscreen_and_display_capture(self):
        response = self.app.test_client().get("/play-frame/w2c-pub")
        self.addCleanup(response.close)
        policy = response.headers.get("Permissions-Policy", "")
        self.assertIn("fullscreen=()", policy)
        self.assertIn("display-capture=()", policy)
        self.assertIn("clipboard-write=()", policy)
        missing = self.app.test_client().get("/play-frame/no-such-game")
        self.addCleanup(missing.close)
        self.assertGreaterEqual(missing.status_code, 400)
        self.assertIn("fullscreen=()", missing.headers.get("Permissions-Policy", ""))
        self.assertIn("sandbox", missing.headers.get("Content-Security-Policy", ""))
        # Parent chrome still owns fullscreen via #player-wrap, not the game document.
        page = self.app.test_client().get("/games/w2c-pub/play")
        self.addCleanup(page.close)
        iframe = parse_iframes(page.get_data(as_text=True))[0]
        self.assertNotIn("fullscreen", iframe.get("allow") or "")
        self.assertIsNone(iframe.get("allowfullscreen"))

    def test_worker_permissions_policy_disables_fullscreen(self):
        text = FIXTURE_WORKER.read_text(encoding="utf-8")
        self.assertIn("fullscreen=()", text)
        self.assertIn("display-capture=()", text)
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js is required for Worker execution tests")
        encoded = base64.b64encode(DEPLOYABLE_WORKER.read_bytes()).decode("ascii")
        harness = f"""
const mod = await import("data:text/javascript;base64,{encoded}");
globalThis.fetch = async () => new Response("<html>game</html>", {{
  status: 200,
  headers: {{ "content-type": "text/html" }},
}});
const response = await mod.default.fetch(
  new Request("https://play.classboardgames.com/play-frame/math-game"),
  {{
    ORIGIN_BASE_URL: "https://classboardgames.com/upload",
    PLAYER_MOUNT_PATH: "/",
    PORTAL_ORIGINS: "https://classboardgames.com",
  }}
);
console.log(JSON.stringify({{ pp: response.headers.get("permissions-policy") || "" }}));
"""
        completed = subprocess.run(
            [node, "--input-type=module", "-"],
            input=harness,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        policy = json.loads(completed.stdout)["pp"]
        self.assertIn("fullscreen=()", policy)
        self.assertIn("display-capture=()", policy)


class Wave2C020BaseTagTests(_PlayerAppMixin, unittest.TestCase):
    """CBG-SEC-020: substring skip left attacker <base href> in control."""

    def test_attacker_base_is_stripped_and_player_base_is_forced(self):
        payloads = {
            "prefix": '<!doctype html><base href="https://evil.example/"><html><head></head>'
            '<body><script src="steal.js"></script></body></html>',
            "uppercase": '<!doctype html><html><head><BASE HREF="https://evil.example/steal/">'
            "</head><body><script src='x.js'></script></body></html>",
            "unquoted": "<!doctype html><html><head><base href=https://evil.example/ ></head>"
            "<body>x</body></html>",
            "self_closing": '<html><head><base href="https://evil.example/" /></head><body>x</body></html>',
            "double": '<base href="https://evil.example/a/"><html><head>'
            '<base href="https://evil.example/b/"></head><body>x</body></html>',
            "comment_skip": '<!-- <base href="https://evil.example/"> --><html><head>'
            "<script src='game.js'></script></head><body>x</body></html>",
            "target_top": '<html><head><base target="_top"></head><body>'
            '<a href="https://evil.example/">x</a></body></html>',
            "protocol_relative": '<html><head><base href="//evil.example/"></head><body>x</body></html>',
            "root_same_origin": '<html><head><base href="/"></head><body>'
            "<script src='static/js/portal.js'></script></body></html>",
            "portal_absolute": '<html><head><base href="https://classboardgames.com/"></head>'
            "<body>x</body></html>",
            "newline": '<html><head><base\nhref="https://evil.example/"\n></head><body>x</body></html>',
            "target_parent": "<html><head><base href='https://evil.example/' target=_parent></head>"
            "<body>x</body></html>",
            "data_href": '<html><head><base href="data:text/html,steal"></head><body>x</body></html>',
            "two_heads": '<html><head></head><head><base href="https://evil.example/"></head>'
            "<body>x</body></html>",
            "unclosed": '<html><head><base href="https://evil.example/" <script src="x.js">'
            "</head><body>x</body></html>",
            "long_quoted": '<html><head><base title="' + 'x>' * 1000 + '" href="/">'
            '<script src="game.js"></script></head><body>x</body></html>',
            "unicode_prefix": 'İ' * 2000 + '<html><head><base href="/"></head>'
            '<body>x</body></html>',
        }
        for label, html in payloads.items():
            with self.subTest(label=label):
                self._overwrite_html("w2c-pub", html)
                response = self.app.test_client().get("/play-frame/w2c-pub")
                self.addCleanup(response.close)
                body = response.get_data(as_text=True)
                parser = _BaseParser()
                parser.feed(body)
                bases = parser.bases
                self.assertTrue(bases, body[:300])
                self.assertEqual(len(bases), 1, bases)
                self.assertEqual(bases[0].get("href"), "/game-asset/w2c-pub/")
                self.assertNotIn("target", bases[0])
                parsed = parse_csp(response.headers.get("Content-Security-Policy", ""))
                self.assertEqual(parsed["base-uri"], "'self'")

    def test_validator_still_rejects_base_at_publish(self):
        from app.services.game_validate import validate_html_document

        result = validate_html_document(
            '<!doctype html><html><base href="https://evil.example/"></html>'
        )
        self.assertFalse(result["ok"])

    def test_draft_frame_also_forces_player_base(self):
        self._overwrite_html(
            "w2c-draft",
            '<base href="javascript:alert(1)"><html><head></head><body>'
            "<script src='game.js'></script></body></html>",
        )
        owner = self._login("w2c_draft_owner")
        play = owner.get("/games/w2c-draft/play")
        self.addCleanup(play.close)
        iframe, fallback = parse_iframes(play.get_data(as_text=True))
        self.assertNotIn("src", iframe)
        self.assertEqual(fallback["src"], iframe["data-src"])
        bootstrap = owner.get(iframe["data-src"], follow_redirects=False)
        self.addCleanup(bootstrap.close)
        frame = owner.get(bootstrap.headers["Location"])
        self.addCleanup(frame.close)
        body = frame.get_data(as_text=True)
        bases = re.findall(r"<base\b[^>]*>", body, flags=re.I)
        self.assertEqual(len(bases), 1, bases)
        self.assertIn("/game-asset/w2c-draft/_preview_session/", bases[0])
        self.assertNotIn("javascript:", bases[0].lower())
        parsed = parse_csp(frame.headers.get("Content-Security-Policy", ""))
        self.assertEqual(parsed["base-uri"], "'self'")
        fetch_part, _, _ = frame.headers.get("Content-Security-Policy", "").partition(
            "frame-ancestors"
        )
        self.assertNotIn("https:", fetch_part)


class Wave2C021ParentClickjackingTests(_PlayerAppMixin, unittest.TestCase):
    """CBG-SEC-021: parent play document CSP omitted frame-ancestors.

    D101 follow-up (27 Nov 2026): nothing frames the play page, and a game could send its own frame to it, so it
    refuses every frame, like every page of the site that names no framer.
    """

    def test_play_page_csp_refuses_every_frame(self):
        response = self.app.test_client().get("/games/w2c-pub/play")
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        csp = parse_csp(response.headers.get("Content-Security-Policy", ""))
        self.assertIn("frame-ancestors", csp)
        self.assertEqual(csp["frame-ancestors"], "'none'")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")

    def test_player_origin_frame_src_does_not_drop_frame_ancestors(self):
        self.app.config["PLAYER_BASE_URL"] = "https://play.classboardgames.com"
        try:
            response = self.app.test_client().get("/games/w2c-pub/play")
            self.addCleanup(response.close)
            header = response.headers.get("Content-Security-Policy", "")
            parsed = parse_csp(header)
            self.assertEqual(parsed.get("frame-ancestors"), "'none'")
            self.assertIn("https://play.classboardgames.com", parsed.get("frame-src", ""))
        finally:
            self.app.config["PLAYER_BASE_URL"] = ""


class Wave2C022HttpsWildcardResidualTests(_PlayerAppMixin, unittest.TestCase):
    """CBG-SEC-022: https: subresources are not an origin escape.

    Published games may load explicit HTTPS scripts/images (CDN). That is not
    allow-same-origin. connect-src 'none' plus the unique-origin sandbox remain
    the network/origin brakes; drafts omit https: entirely.
    """

    def test_https_wildcard_does_not_grant_same_origin_or_connect(self):
        response = self.app.test_client().get("/play-frame/w2c-pub")
        self.addCleanup(response.close)
        parsed = parse_csp(response.headers.get("Content-Security-Policy", ""))
        self.assertIn("https:", parsed["script-src"])
        self.assertIn("https:", parsed["img-src"])
        self.assertEqual(parsed["connect-src"], "'none'")
        self.assertNotIn("allow-same-origin", parsed["sandbox"])
        self.assertEqual(parsed["form-action"], "'none'")
        self.assertEqual(parsed["child-src"], "'none'")

    def test_title_attribute_cannot_inject_sandbox_tokens(self):
        evil_title = (
            'x" sandbox="allow-scripts allow-same-origin allow-top-navigation" dummy="'
        )
        self._create_game(
            "w2c-title",
            "published",
            "w2c_title_owner",
            "<!doctype html><html><body>t</body></html>",
            title=evil_title,
        )
        page = self.app.test_client().get("/games/w2c-title/play")
        self.addCleanup(page.close)
        iframe = parse_iframes(page.get_data(as_text=True))[0]
        self.assertEqual(sandbox_tokens(iframe.get("sandbox", "")), SANDBOX_ALLOWED)
        self.assertNotIn("allow-same-origin", iframe.get("sandbox", ""))
        self.assertIn("allow-same-origin", iframe.get("title", ""))


class Wave2CEscapeVectorNegatives(_PlayerAppMixin, unittest.TestCase):
    def test_portal_js_has_no_postmessage_listener(self):
        source = PORTAL_JS.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"addEventListener\(\s*['\"]message['\"]", source))
        self.assertNotIn("window.onmessage", source)
        self.assertNotIn("parent.postMessage", source)

    def test_logged_in_play_frame_does_not_set_or_refresh_portal_cookie(self):
        client = self._login("w2c_pub_owner")
        dash = client.get("/dashboard")
        self.addCleanup(dash.close)
        self.assertEqual(dash.status_code, 200)
        frame = client.get("/play-frame/w2c-pub")
        self.addCleanup(frame.close)
        self.assertEqual(frame.status_code, 200)
        self.assertNotIn("Set-Cookie", frame.headers)
        asset = client.get("/game-asset/w2c-pub/game.js")
        self.addCleanup(asset.close)
        self.assertEqual(asset.status_code, 200)
        self.assertNotIn("Set-Cookie", asset.headers)
        still = client.get("/dashboard")
        self.addCleanup(still.close)
        self.assertEqual(still.status_code, 200)

    def test_relaxing_meta_csp_cannot_add_allow_same_origin_to_header(self):
        self._overwrite_html(
            "w2c-pub",
            "<!doctype html><html><head>"
            '<meta http-equiv="Content-Security-Policy" '
            'content="sandbox allow-scripts allow-same-origin allow-top-navigation; default-src *">'
            "</head><body>x</body></html>",
        )
        response = self.app.test_client().get("/play-frame/w2c-pub")
        self.addCleanup(response.close)
        header = response.headers.get("Content-Security-Policy", "")
        parsed = parse_csp(header)
        self.assertNotIn("allow-same-origin", parsed["sandbox"])
        self.assertEqual(parsed["default-src"], "'none'")
        self.assertEqual(parsed["child-src"], "'none'")

    def test_runtime_escape_markup_is_still_constrained_by_header_csp(self):
        self._overwrite_html(
            "w2c-pub",
            "<!doctype html><html><body>"
            "<script>top.location='https://evil.example/'</script>"
            "<script>parent.document.write('x')</script>"
            "<script>window.open('https://evil.example/')</script>"
            "<script>navigator.serviceWorker.register('/sw.js')</script>"
            "<script>localStorage.setItem('k','v')</script>"
            "<script>parent.postMessage(document.cookie,'*')</script>"
            "<a target='_top' href='https://evil.example/'>go</a>"
            "<form action='https://evil.example/' method='post'><button>s</button></form>"
            "<iframe src='https://evil.example/'></iframe>"
            "</body></html>",
        )
        response = self.app.test_client().get("/play-frame/w2c-pub")
        self.addCleanup(response.close)
        parsed = parse_csp(response.headers.get("Content-Security-Policy", ""))
        tokens = sandbox_tokens(parsed["sandbox"])
        self.assertEqual(tokens, SANDBOX_ALLOWED)
        self.assertEqual(parsed["connect-src"], "'none'")
        self.assertEqual(parsed["form-action"], "'none'")
        self.assertEqual(parsed["frame-src"], "'none'")
        self.assertEqual(parsed["child-src"], "'none'")
        self.assertNotIn("Set-Cookie", response.headers)

    def test_wildcard_frame_ancestors_config_is_discarded(self):
        from app.services.player_security import frame_ancestor_sources

        self.app.config["PLAYER_FRAME_ANCESTORS"] = (
            "https://evil.example/path, https://*.wild.example, https://ok.example"
        )
        with self.app.app_context():
            ancestors = frame_ancestor_sources()
        self.assertIn("https://ok.example", ancestors)
        self.assertNotIn("https://evil.example", ancestors)
        self.assertFalse(any("wild.example" in item for item in ancestors))
        self.app.config["PLAYER_FRAME_ANCESTORS"] = ""


class Wave2CSkippedPlaywrightTests(unittest.TestCase):
    def test_browser_top_navigation_from_game(self):
        raise unittest.SkipTest(PLAYWRIGHT_SKIP)

    def test_browser_window_open_from_game(self):
        raise unittest.SkipTest(PLAYWRIGHT_SKIP)

    def test_browser_parent_dom_access(self):
        raise unittest.SkipTest(PLAYWRIGHT_SKIP)

    def test_browser_service_worker_registration(self):
        raise unittest.SkipTest(PLAYWRIGHT_SKIP)

    def test_browser_storage_partition_and_cookie_read(self):
        raise unittest.SkipTest(PLAYWRIGHT_SKIP)

    def test_browser_pointer_lock_cannot_click_parent_chrome(self):
        raise unittest.SkipTest(PLAYWRIGHT_SKIP)

    def test_browser_game_request_fullscreen_is_denied(self):
        raise unittest.SkipTest(PLAYWRIGHT_SKIP)


if __name__ == "__main__":
    unittest.main()
