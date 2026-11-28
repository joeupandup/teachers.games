"""Wave-2 Lane I round 2: Worker encoding, nested preview, CORS/cookie, drift."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_security_gauntlet_w2i_worker import (
    DEPLOYABLE_WORKER,
    EXISTING_GAUNTLET,
    FIXTURE_WORKER,
    REVIEWED_PLAYER_WORKER_SHA256 as W2I_REVIEWED_PLAYER_WORKER_SHA256,
    V32_TEST,
    assert_reviewed_worker_pair,
    sha256_file,
)

REVIEWED_PLAYER_WORKER_SHA256 = (
    "f428fe7a022327ebfb1b7fc1df14cb87fdb7f2d1ba2c0b26866f30d5e2853d02"
)


W2I_TEST = Path(__file__).resolve().parent / "test_security_gauntlet_w2i_worker.py"
R3I_TEST = Path(__file__).resolve().parent / "test_security_gauntlet_r3i.py"
PINNED_SHA_RE = re.compile(
    r'REVIEWED_PLAYER_WORKER_SHA256\s*=\s*\(\s*"([0-9a-f]{64})"\s*\)'
)
STRIPPED_RESPONSE_HEADERS = (
    "set-cookie",
    "set-cookie2",
    "clear-site-data",
    "www-authenticate",
    "timing-allow-origin",
    "access-control-allow-credentials",
    "access-control-allow-headers",
    "access-control-allow-methods",
    "access-control-allow-private-network",
    "access-control-expose-headers",
)


def _execute_r2i_worker() -> dict:
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest("Node.js is required for Worker execution tests")
    encoded = base64.b64encode(DEPLOYABLE_WORKER.read_bytes()).decode("ascii")
    harness = f"""
const mod = await import("data:text/javascript;base64,{encoded}");
const worker = mod.default;
const calls = [];
globalThis.fetch = async (url, init = {{}}) => {{
  const target = String(url);
  calls.push({{
    url: target,
    method: init.method || "GET",
    headers: Object.fromEntries(new Headers(init.headers).entries()),
  }});
  const isFrame = target.includes("/play-frame/");
  const headers = {{
    "set-cookie": "portal_session=must-not-cross",
    "set-cookie2": "obsolete=1",
    "x-frame-options": "SAMEORIGIN",
    "access-control-allow-origin": "https://evil.example",
    "access-control-allow-credentials": "true",
    "access-control-allow-headers": "cookie, authorization",
    "access-control-allow-methods": "GET, POST",
    "access-control-allow-private-network": "true",
    "access-control-expose-headers": "set-cookie, set-cookie2",
    "timing-allow-origin": "*",
    "clear-site-data": '"cookies"',
    "www-authenticate": 'Basic realm="portal"',
    "server": "origin-server",
    "content-type": isFrame ? "text/html; charset=utf-8" : "application/javascript",
  }};
  if (target.toLowerCase().includes(".svg")) headers["content-type"] = "image/svg+xml";
  return new Response(isFrame ? "<html>game</html>" : "ok", {{ status: 200, headers }});
}};
const env = {{
  ORIGIN_BASE_URL: "https://classboardgames.com/upload",
  PLAYER_MOUNT_PATH: "/",
  PORTAL_ORIGINS: "https://classboardgames.com",
}};
async function run(path, init = {{}}, customEnv = env) {{
  const before = calls.length;
  const response = await worker.fetch(new Request(`https://play.classboardgames.com${{path}}`, init), customEnv);
  return {{
    status: response.status,
    headers: Object.fromEntries(response.headers.entries()),
    body: await response.text(),
    fetches: calls.length - before,
    lastFetch: calls.length > before ? calls[calls.length - 1] : null,
  }};
}}
const token = "a".repeat(40);
const preview = {{}};
for (const [name, path] of Object.entries({{
  nested: `/game-asset/draft/foo/_preview_session/${{token}}/game.js`,
  nestedUpper: `/game-asset/draft/foo/_PREVIEW_SESSION/${{token}}/game.js`,
  nestedEncodedV: `/game-asset/draft/foo/_pre%76iew_session/${{token}}/game.js`,
  nestedEncodedUnderscore: `/game-asset/draft/foo/_preview%5fsession/${{token}}/game.js`,
  collapsedDots: `/game-asset/draft/foo/%2e%2e/_preview_session/${{token}}/game.js`,
  collapsedLiteral: `/game-asset/draft/foo/../_preview_session/${{token}}/game.js`,
  encodedPrefix: `/game-asset/draft/%5f%70review_session/${{token}}/game.js`,
  mixedEncode: `/game-asset/draft/_Preview%5FSession/${{token}}/game.js`,
  encodedDotPreview: `/game-asset/draft/_preview_session%2ejs`,
  doubleEncodedDots: `/game-asset/draft/%252e%252e/_preview_session/${{token}}/game.js`,
  encodedSlash: `/game-asset/draft/_preview_session%2f${{token}}/game.js`,
  overlongSlash: `/game-asset/draft/_preview_session%c0%af${{token}}/game.js`,
}})) {{
  preview[name] = await run(path);
}}
const traversal = {{}};
for (const [name, path] of Object.entries({{
  encodedDotDotAsset: `/game-asset/math-game/%2e%2e/secret.js`,
  encodedDotDotSlash: `/game-asset/math-game/%2e%2e%2fsecret.js`,
  encodedSlashDotDot: `/game-asset/math-game/foo/%2e%2e/%2e%2e/etc/passwd`,
  playFrameCollapsed: `/play-frame/draft/%2e%2e/login`,
  playFrameEscape: `/play-frame/../login`,
  loginEscape: `/%2e%2e/login`,
}})) {{
  traversal[name] = await run(path);
}}
const asset = await run("/game-asset/math-game/game.js", {{
  headers: {{ Origin: "https://evil.example", Cookie: "portal_session=steal-me", Authorization: "Bearer secret" }},
}});
const frame = await run("/play-frame/math-game", {{
  headers: {{ Origin: "https://evil.example", Cookie: "portal_session=steal-me" }},
}});
const svg = await run("/game-asset/math-game/icon.svg");
const backupName = await run("/game-asset/draft/_preview_session_backup/game.js");
const previewJs = await run("/game-asset/draft/_preview_session.js");
console.log(JSON.stringify({{ preview, traversal, asset, frame, svg, backupName, previewJs }}));
"""
    completed = subprocess.run(
        [node, "--input-type=module", "-"],
        input=harness,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout)


class R2IWorkerDriftGuardTests(unittest.TestCase):
    def test_reviewed_pin_is_a_64_char_hex_literal_in_every_contract_file(self):
        self.assertEqual(REVIEWED_PLAYER_WORKER_SHA256, W2I_REVIEWED_PLAYER_WORKER_SHA256)
        for path in (W2I_TEST, V32_TEST, EXISTING_GAUNTLET, Path(__file__), R3I_TEST):
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.name):
                self.assertIsNone(
                    re.search(r"REVIEWED_PLAYER_WORKER_SHA256\s*=\s*sha256", text)
                )
                self.assertIsNone(
                    re.search(r"REVIEWED_PLAYER_WORKER_SHA256\s*=\s*hashlib", text)
                )
                match = PINNED_SHA_RE.search(text)
                self.assertIsNotNone(match, f"missing literal pin in {path.name}")
                self.assertEqual(match.group(1), REVIEWED_PLAYER_WORKER_SHA256)

    def test_pin_is_not_derived_from_hashing_the_file_under_test(self):
        source = W2I_TEST.read_text(encoding="utf-8")
        assignment = PINNED_SHA_RE.search(source)
        self.assertIsNotNone(assignment)
        self.assertNotIn("sha256_file(", assignment.group(0))
        self.assertNotEqual(
            REVIEWED_PLAYER_WORKER_SHA256,
            hashlib.sha256(b"").hexdigest(),
        )

    def test_drift_guard_fails_when_copies_share_an_inode(self):
        original = DEPLOYABLE_WORKER.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.js"
            deployable = Path(tmp) / "deployable.js"
            fixture.write_bytes(original)
            try:
                os.link(fixture, deployable)
            except OSError as error:
                raise unittest.SkipTest(f"hardlink unavailable: {error}") from error
            self.assertEqual(fixture.stat().st_ino, deployable.stat().st_ino)
            with self.assertRaises(AssertionError) as raised:
                assert_reviewed_worker_pair(
                    fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256
                )
            self.assertIn("inode", str(raised.exception).lower())

    def test_equality_without_the_reviewed_pin_is_vacuous_and_rejected(self):
        drifted = DEPLOYABLE_WORKER.read_bytes() + b"\n// joint-drift\n"
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.js"
            deployable = Path(tmp) / "deployable.js"
            fixture.write_bytes(drifted)
            deployable.write_bytes(drifted)
            self.assertEqual(sha256_file(fixture), sha256_file(deployable))
            with self.assertRaises(AssertionError):
                assert_reviewed_worker_pair(
                    fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256
                )

    def test_deployable_and_fixture_still_match_the_reviewed_pin(self):
        assert_reviewed_worker_pair(
            FIXTURE_WORKER, DEPLOYABLE_WORKER, REVIEWED_PLAYER_WORKER_SHA256
        )
        self.assertIn(
            "parts.some((part) => /^_preview_session$/i.test(part))",
            DEPLOYABLE_WORKER.read_text(encoding="utf-8"),
        )


class R2IDeployableWorkerBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = _execute_r2i_worker()

    def _assert_denied(self, name: str) -> None:
        row = self.result["preview"][name]
        self.assertEqual(row["status"], 404, name)
        self.assertEqual(row["fetches"], 0, name)

    def test_nested_preview_session_components_are_denied_without_origin_fetch(self):
        for name in (
            "nested",
            "nestedUpper",
            "nestedEncodedV",
            "nestedEncodedUnderscore",
            "collapsedDots",
            "collapsedLiteral",
            "encodedPrefix",
            "mixedEncode",
        ):
            with self.subTest(name=name):
                self._assert_denied(name)

    def test_encoded_preview_and_dot_mutations_fail_closed(self):
        self.assertEqual(self.result["preview"]["encodedDotPreview"]["status"], 400)
        self.assertEqual(self.result["preview"]["encodedDotPreview"]["fetches"], 0)
        self.assertEqual(self.result["preview"]["doubleEncodedDots"]["status"], 400)
        self.assertEqual(self.result["preview"]["encodedSlash"]["status"], 400)
        self.assertEqual(self.result["preview"]["overlongSlash"]["status"], 400)
        self.assertEqual(self.result["traversal"]["encodedDotDotSlash"]["status"], 400)
        self.assertEqual(self.result["traversal"]["encodedDotDotSlash"]["fetches"], 0)

    def test_url_normalized_dotdot_cannot_escape_the_player_surface(self):
        self.assertEqual(self.result["traversal"]["playFrameEscape"]["status"], 404)
        self.assertEqual(self.result["traversal"]["playFrameEscape"]["fetches"], 0)
        self.assertEqual(self.result["traversal"]["loginEscape"]["status"], 404)
        self.assertEqual(self.result["traversal"]["loginEscape"]["fetches"], 0)
        self.assertEqual(self.result["traversal"]["encodedDotDotAsset"]["status"], 404)
        self.assertEqual(self.result["traversal"]["encodedDotDotAsset"]["fetches"], 0)
        collapsed = self.result["traversal"]["encodedSlashDotDot"]
        # %2e%2e path segments are collapsed by the URL parser into another
        # allowlisted /game-asset/<slug>/<file> URL, never the origin filesystem.
        self.assertEqual(collapsed["status"], 200)
        self.assertEqual(
            collapsed["lastFetch"]["url"],
            "https://classboardgames.com/upload/game-asset/etc/passwd",
        )
        frame = self.result["traversal"]["playFrameCollapsed"]
        self.assertIn(frame["status"], (200, 404))
        if frame["fetches"]:
            self.assertEqual(
                frame["lastFetch"]["url"],
                "https://classboardgames.com/upload/play-frame/login",
            )
            self.assertNotIn("/login", frame["lastFetch"]["url"].rsplit("/play-frame", 1)[0])

    def test_preview_shaped_filenames_that_are_not_session_components_still_proxy(self):
        # Round-3 CBG-SEC-168 closed the prefix residual: these are 404 / 0 fetches.
        self.assertEqual(self.result["backupName"]["status"], 404)
        self.assertEqual(self.result["backupName"]["fetches"], 0)
        self.assertEqual(self.result["previewJs"]["status"], 404)
        self.assertEqual(self.result["previewJs"]["fetches"], 0)

    def test_assets_and_frames_strip_cookie_and_cors_companion_headers(self):
        for label in ("asset", "frame", "svg"):
            headers = self.result[label]["headers"]
            with self.subTest(label=label):
                for name in STRIPPED_RESPONSE_HEADERS:
                    self.assertNotIn(name, headers)
                self.assertEqual(headers["cross-origin-resource-policy"], "cross-origin")
        asset = self.result["asset"]["headers"]
        self.assertEqual(asset["access-control-allow-origin"], "*")
        self.assertNotIn("access-control-allow-credentials", asset)
        self.assertNotIn("access-control-allow-origin", self.result["frame"]["headers"])
        self.assertNotIn("cookie", self.result["asset"]["lastFetch"]["headers"])
        self.assertNotIn("authorization", self.result["asset"]["lastFetch"]["headers"])
        self.assertNotIn("origin", self.result["asset"]["lastFetch"]["headers"])

    def test_runtime_loads_deployable_bytes(self):
        source = Path(__file__).read_text(encoding="utf-8")
        self.assertIn("base64.b64encode(DEPLOYABLE_WORKER.read_bytes())", source)
        fixture_loader = "base64.b64encode(" + "FIXTURE_WORKER.read_bytes())"
        self.assertNotIn(fixture_loader, source)


if __name__ == "__main__":
    unittest.main()
