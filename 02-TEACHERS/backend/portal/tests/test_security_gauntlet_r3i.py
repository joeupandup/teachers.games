"""Wave-2 Lane I round 3: leftover nested preview, Set-Cookie2, symlink drift."""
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
R2I_TEST = Path(__file__).resolve().parent / "test_security_gauntlet_r2i.py"
PINNED_SHA_RE = re.compile(
    r'REVIEWED_PLAYER_WORKER_SHA256\s*=\s*\(\s*"([0-9a-f]{64})"\s*\)'
)
COOKIE_LEFTOVER_HEADERS = (
    "set-cookie",
    "set-cookie2",
    "cookie",
    "cookie2",
    "authentication-info",
    "proxy-authentication-info",
    "authorization",
    "x-set-cookie",
    "clear-site-data",
    "www-authenticate",
)


def _execute_r3i_worker() -> dict:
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
    "cookie": "echoed=1",
    "cookie2": "rfc2965=1",
    "authentication-info": 'nextnonce="x"',
    "proxy-authentication-info": 'nextnonce="y"',
    "authorization": "Bearer leaked",
    "x-set-cookie": "z=1",
    "x-frame-options": "SAMEORIGIN",
    "access-control-allow-origin": "https://evil.example",
    "access-control-allow-credentials": "true",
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
  previewJs: `/game-asset/draft/_preview_session.js`,
  nestedPreviewJs: `/game-asset/draft/foo/_preview_session.js`,
  backupName: `/game-asset/draft/_preview_session_backup/game.js`,
  encodedPreviewJs: `/game-asset/draft/_preview%5fsession.js`,
  fullwidthUnderscore: `/game-asset/draft/\\uFF3Fpreview_session/${{token}}/game.js`,
  nestedFullwidth: `/game-asset/draft/foo/\\uFF3Fpreview_session/${{token}}/game.js`,
  fullwidthLetters: `/game-asset/draft/_\\uFF30\\uFF32\\uFF25\\uFF36\\uFF29\\uFF25\\uFF37_\\uFF33\\uFF25\\uFF33\\uFF33\\uFF29\\uFF2F\\uFF2E/${{token}}/game.js`,
  zwsp: `/game-asset/draft/_preview_session\\u200b/${{token}}/game.js`,
  cgj: `/game-asset/draft/_preview_session\\u034f/${{token}}/game.js`,
  encodedFullwidth: `/game-asset/draft/%ef%bc%bfpreview_session/${{token}}/game.js`,
  encodedZwsp: `/game-asset/draft/_preview_session%e2%80%8b/${{token}}/game.js`,
  mixedPrefix: `/game-asset/draft/_Preview_Session.js`,
  nbspPadded: `/game-asset/draft/_preview_session\\u00a0/${{token}}/game.js`,
  sessionable: `/game-asset/draft/_preview_sessionable/game.js`,
  doubleUnderscore: `/game-asset/draft/__preview_session/${{token}}/game.js`,
}})) {{
  preview[name] = await run(path);
}}
const asset = await run("/game-asset/math-game/game.js", {{
  headers: {{ Origin: "https://evil.example", Cookie: "portal_session=steal-me", Authorization: "Bearer secret" }},
}});
const frame = await run("/play-frame/math-game", {{
  headers: {{ Origin: "https://evil.example", Cookie: "portal_session=steal-me" }},
}});
const svg = await run("/game-asset/math-game/icon.svg");
const ordinary = await run("/game-asset/draft/game.js");
console.log(JSON.stringify({{ preview, asset, frame, svg, ordinary }}));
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


class R3IWorkerDriftGuardTests(unittest.TestCase):
    def test_reviewed_pin_is_lockstep_across_contract_files(self):
        self.assertEqual(REVIEWED_PLAYER_WORKER_SHA256, W2I_REVIEWED_PLAYER_WORKER_SHA256)
        for path in (W2I_TEST, R2I_TEST, V32_TEST, EXISTING_GAUNTLET, Path(__file__)):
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

    def test_deployable_and_fixture_match_pin_as_distinct_regular_files(self):
        assert_reviewed_worker_pair(
            FIXTURE_WORKER, DEPLOYABLE_WORKER, REVIEWED_PLAYER_WORKER_SHA256
        )
        self.assertFalse(FIXTURE_WORKER.is_symlink())
        self.assertFalse(DEPLOYABLE_WORKER.is_symlink())
        self.assertNotEqual(FIXTURE_WORKER.stat().st_ino, DEPLOYABLE_WORKER.stat().st_ino)
        self.assertIn("previewSessionLike", DEPLOYABLE_WORKER.read_text(encoding="utf-8"))
        self.assertIn("is_symlink()", W2I_TEST.read_text(encoding="utf-8"))

    def test_drift_guard_fails_when_copies_are_symlinks_to_distinct_reviewed_bytes(self):
        original = DEPLOYABLE_WORKER.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.js"
            b = Path(tmp) / "b.js"
            fixture = Path(tmp) / "fixture.js"
            deployable = Path(tmp) / "deployable.js"
            a.write_bytes(original)
            b.write_bytes(original)
            os.symlink(a, fixture)
            os.symlink(b, deployable)
            self.assertNotEqual(fixture.resolve(), deployable.resolve())
            self.assertEqual(sha256_file(fixture), REVIEWED_PLAYER_WORKER_SHA256)
            self.assertEqual(sha256_file(deployable), REVIEWED_PLAYER_WORKER_SHA256)
            with self.assertRaises(AssertionError) as raised:
                assert_reviewed_worker_pair(
                    fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256
                )
            self.assertIn("symlink", str(raised.exception).lower())

    def test_drift_guard_fails_when_deployable_is_a_symlink_to_the_fixture(self):
        original = DEPLOYABLE_WORKER.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.js"
            deployable = Path(tmp) / "deployable.js"
            fixture.write_bytes(original)
            os.symlink(fixture, deployable)
            with self.assertRaises(AssertionError) as raised:
                assert_reviewed_worker_pair(
                    fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256
                )
            message = str(raised.exception).lower()
            self.assertTrue("symlink" in message or "same file" in message)

    def test_drift_guard_still_fails_on_hardlinks(self):
        original = DEPLOYABLE_WORKER.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.js"
            deployable = Path(tmp) / "deployable.js"
            fixture.write_bytes(original)
            try:
                os.link(fixture, deployable)
            except OSError as error:
                raise unittest.SkipTest(f"hardlink unavailable: {error}") from error
            with self.assertRaises(AssertionError) as raised:
                assert_reviewed_worker_pair(
                    fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256
                )
            self.assertIn("inode", str(raised.exception).lower())

    def test_pin_is_not_derived_from_hashing_the_file_under_test(self):
        source = Path(__file__).read_text(encoding="utf-8")
        assignment = PINNED_SHA_RE.search(source)
        self.assertIsNotNone(assignment)
        self.assertNotIn("sha256_file(", assignment.group(0))
        self.assertNotEqual(
            REVIEWED_PLAYER_WORKER_SHA256,
            hashlib.sha256(b"").hexdigest(),
        )


class R3IDeployableWorkerBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = _execute_r3i_worker()

    def _assert_denied(self, name: str) -> None:
        row = self.result["preview"][name]
        self.assertIn(row["status"], (400, 404), name)
        self.assertEqual(row["fetches"], 0, name)

    def test_preview_prefix_and_nested_leftovers_are_denied_without_origin_fetch(self):
        for name in (
            "nested",
            "previewJs",
            "nestedPreviewJs",
            "backupName",
            "encodedPreviewJs",
            "mixedPrefix",
        ):
            with self.subTest(name=name):
                self._assert_denied(name)

    def test_nfkc_and_mark_padded_preview_components_are_denied(self):
        for name in (
            "fullwidthUnderscore",
            "nestedFullwidth",
            "fullwidthLetters",
            "zwsp",
            "cgj",
            "encodedFullwidth",
            "encodedZwsp",
            "nbspPadded",
            "sessionable",
        ):
            with self.subTest(name=name):
                self._assert_denied(name)

    def test_double_underscore_preview_lookalike_is_not_a_session_component(self):
        row = self.result["preview"]["doubleUnderscore"]
        self.assertEqual(row["status"], 200)
        self.assertEqual(row["fetches"], 1)

    def test_ordinary_published_assets_still_proxy(self):
        self.assertEqual(self.result["ordinary"]["status"], 200)
        self.assertEqual(self.result["ordinary"]["fetches"], 1)
        self.assertEqual(self.result["asset"]["status"], 200)
        self.assertEqual(self.result["asset"]["fetches"], 1)

    def test_set_cookie2_mutations_are_stripped_from_assets_and_frames(self):
        for label in ("asset", "frame", "svg", "ordinary"):
            headers = self.result[label]["headers"]
            with self.subTest(label=label):
                for name in COOKIE_LEFTOVER_HEADERS:
                    self.assertNotIn(name, headers)
                self.assertEqual(headers["cross-origin-resource-policy"], "cross-origin")
        asset = self.result["asset"]["headers"]
        self.assertEqual(asset["access-control-allow-origin"], "*")
        self.assertNotIn("access-control-allow-credentials", asset)
        self.assertNotIn("access-control-allow-origin", self.result["frame"]["headers"])
        self.assertNotIn("cookie", self.result["asset"]["lastFetch"]["headers"])
        self.assertNotIn("authorization", self.result["asset"]["lastFetch"]["headers"])

    def test_runtime_loads_deployable_bytes(self):
        source = Path(__file__).read_text(encoding="utf-8")
        self.assertIn("base64.b64encode(DEPLOYABLE_WORKER.read_bytes())", source)
        fixture_loader = "base64.b64encode(" + "FIXTURE_WORKER.read_bytes())"
        self.assertNotIn(fixture_loader, source)
        self.assertIn("previewSessionLike", DEPLOYABLE_WORKER.read_text(encoding="utf-8"))
        self.assertIn('lower.includes("cookie")', DEPLOYABLE_WORKER.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
