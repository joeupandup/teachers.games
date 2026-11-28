"""Wave-2 Lane I: player-worker drift, origin/CORS/CORP, and preview deny."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


PORTAL_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_WORKER = PORTAL_ROOT / "tests" / "fixtures" / "cloudflare-player" / "player-worker.js"
DEPLOYABLE_WORKER = PORTAL_ROOT.parent / "cloudflare" / "player-worker.js"
V32_TEST = PORTAL_ROOT / "tests" / "test_cloudflare_player_worker_v32.py"
EXISTING_GAUNTLET = PORTAL_ROOT / "tests" / "test_security_gauntlet.py"
# Updated when the reviewed Worker bytes change. Both copies must match it.
REVIEWED_PLAYER_WORKER_SHA256 = (
    "f428fe7a022327ebfb1b7fc1df14cb87fdb7f2d1ba2c0b26866f30d5e2853d02"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assert_reviewed_worker_pair(fixture_path: Path, deployable_path: Path, expected: str) -> None:
    """Fail when copies diverge, share an inode, or do not match the pin."""
    if not fixture_path.is_file() or not deployable_path.is_file():
        raise AssertionError("player-worker fixture or deployable is missing")
    if fixture_path.is_symlink() or deployable_path.is_symlink():
        raise AssertionError(
            "fixture and deployable must be regular files, not symlinks; hash is vacuously equal"
        )
    if fixture_path.resolve() == deployable_path.resolve():
        raise AssertionError("fixture and deployable resolve to the same file; hash is vacuously equal")
    fixture_stat = fixture_path.stat()
    deployable_stat = deployable_path.stat()
    if (fixture_stat.st_dev, fixture_stat.st_ino) == (deployable_stat.st_dev, deployable_stat.st_ino):
        raise AssertionError("fixture and deployable share an inode; hash is vacuously equal")
    fixture_digest = sha256_file(fixture_path)
    deployable_digest = sha256_file(deployable_path)
    if fixture_digest != expected:
        raise AssertionError(
            f"fixture digest {fixture_digest} != reviewed pin {expected}"
        )
    if deployable_digest != expected:
        raise AssertionError(
            f"deployable digest {deployable_digest} != reviewed pin {expected}"
        )
    if fixture_digest != deployable_digest:
        raise AssertionError("deployable player-worker.js drifted from the reviewed fixture")


def _execute_deployable_worker() -> dict:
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
  calls.push({{ url: target, method: init.method || "GET" }});
  const isFrame = target.includes("/play-frame/");
  const headers = {{
    "set-cookie": "portal_session=must-not-cross",
    "x-frame-options": "SAMEORIGIN",
    "access-control-allow-credentials": "true",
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
  const response = await worker.fetch(new Request(`https://play.classboardgames.com${{path}}`, init), customEnv);
  return {{
    status: response.status,
    headers: Object.fromEntries(response.headers.entries()),
    body: await response.text(),
  }};
}}
const previewToken = "a".repeat(40);
const previewCases = {{}};
const previewFetches = {{}};
for (const [name, path] of Object.entries({{
  lower: `/game-asset/draft/_preview_session/${{previewToken}}/game.js`,
  upper: `/game-asset/draft/_PREVIEW_SESSION/${{previewToken}}/game.js`,
  mixed: `/game-asset/draft/_Preview_Session/${{previewToken}}/game.js`,
  encoded: `/game-asset/draft/%5fpreview_session/${{previewToken}}/game.js`,
  encodedUpper: `/game-asset/draft/%5FPREVIEW_SESSION/${{previewToken}}/game.js`,
  exact: `/game-asset/draft/_preview_session`,
  exactUpper: `/game-asset/draft/_PREVIEW_SESSION`,
  wavy: `/game-asset/draft/_PrEvIeW_sEsSiOn/${{previewToken}}/game.js`,
}})) {{
  const before = calls.length;
  previewCases[name] = (await run(path)).status;
  previewFetches[name] = calls.length - before;
}}
const frame = await run("/play-frame/math-game");
const asset = await run("/game-asset/math-game/game.js");
const svg = await run("/game-asset/math-game/icon.svg");
const emptyOrigins = await run("/play-frame/math-game", {{}}, {{ ...env, PORTAL_ORIGINS: "" }});
const invalidOrigins = await run(
  "/play-frame/math-game",
  {{}},
  {{ ...env, PORTAL_ORIGINS: "https://ignored.example/path, https://*.wild.example" }},
);
console.log(JSON.stringify({{
  previewCases,
  previewFetches,
  frame,
  asset,
  svg,
  emptyOrigins,
  invalidOrigins,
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
    if completed.returncode != 0:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout)


class WorkerDriftGuardTests(unittest.TestCase):
    def test_deployable_and_fixture_match_pinned_digest_and_are_distinct_files(self):
        assert_reviewed_worker_pair(
            FIXTURE_WORKER, DEPLOYABLE_WORKER, REVIEWED_PLAYER_WORKER_SHA256
        )

    def test_drift_guard_fails_when_deployable_diverges_from_the_pin(self):
        original = DEPLOYABLE_WORKER.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.js"
            deployable = Path(tmp) / "deployable.js"
            fixture.write_bytes(original)
            deployable.write_bytes(original + b"\n// drifted-copy\n")
            with self.assertRaises(AssertionError) as raised:
                assert_reviewed_worker_pair(fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256)
            self.assertIn("deployable digest", str(raised.exception))

    def test_drift_guard_fails_when_both_copies_drift_together_off_the_pin(self):
        drifted = DEPLOYABLE_WORKER.read_bytes() + b"\n// both-drifted\n"
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.js"
            deployable = Path(tmp) / "deployable.js"
            fixture.write_bytes(drifted)
            deployable.write_bytes(drifted)
            with self.assertRaises(AssertionError) as raised:
                assert_reviewed_worker_pair(fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256)
            self.assertIn("fixture digest", str(raised.exception))

    def test_drift_guard_fails_if_tests_only_hash_the_fixture_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.js"
            fixture.write_bytes(FIXTURE_WORKER.read_bytes())
            with self.assertRaises(AssertionError) as raised:
                assert_reviewed_worker_pair(fixture, fixture, REVIEWED_PLAYER_WORKER_SHA256)
            self.assertIn("same file", str(raised.exception))

    def test_this_module_and_v32_hash_the_deployable_bytes(self):
        self_source = Path(__file__).read_text(encoding="utf-8")
        v32_source = V32_TEST.read_text(encoding="utf-8")
        gauntlet_source = EXISTING_GAUNTLET.read_text(encoding="utf-8")
        self.assertIn("DEPLOYABLE_WORKER", self_source)
        self.assertIn("REVIEWED_PLAYER_WORKER_SHA256", self_source)
        self.assertIn("cloudflare/player-worker.js", self_source)
        self.assertIn("data:text/javascript;base64", self_source)
        self.assertIn("DEPLOYABLE", v32_source)
        self.assertIn("cloudflare", v32_source)
        self.assertIn("player-worker.js", v32_source)
        self.assertIn("deployable.read_bytes()", gauntlet_source)
        self.assertIn("REVIEWED_PLAYER_WORKER_SHA256", gauntlet_source)


class DeployableWorkerBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = _execute_deployable_worker()

    def test_runtime_loads_the_deployable_bytes_not_the_fixture_path_as_source_of_truth(self):
        source = Path(__file__).read_text(encoding="utf-8")
        self.assertIn("base64.b64encode(DEPLOYABLE_WORKER.read_bytes())", source)
        fixture_loader = "base64.b64encode(" + "FIXTURE_WORKER.read_bytes())"
        self.assertNotIn(fixture_loader, source)

    def test_preview_session_paths_are_denied_case_insensitively_without_origin_fetch(self):
        for name in ("lower", "upper", "mixed", "encoded", "encodedUpper", "exact", "exactUpper", "wavy"):
            with self.subTest(name=name):
                self.assertEqual(self.result["previewCases"][name], 404)
                self.assertEqual(self.result["previewFetches"][name], 0)

    def test_player_csp_keeps_child_src_none_and_opaque_sandbox(self):
        csp = self.result["frame"]["headers"]["content-security-policy"]
        self.assertIn("child-src 'none'", csp)
        self.assertIn("sandbox allow-scripts allow-pointer-lock", csp)
        self.assertNotIn("allow-same-origin", csp)
        self.assertNotIn("allow-forms", csp)  # the reviewed worker keeps the stricter box (D101 is the site's player)
        self.assertIn("connect-src 'none'", csp)
        self.assertIn("frame-src 'none'", csp)

    def test_empty_or_invalid_portal_origins_fail_closed(self):
        self.assertEqual(self.result["emptyOrigins"]["status"], 500)
        self.assertIn(
            "frame-ancestors 'none'",
            self.result["emptyOrigins"]["headers"]["content-security-policy"],
        )
        self.assertEqual(self.result["invalidOrigins"]["status"], 500)

    def test_assets_use_credential_free_cors_and_cross_origin_corp(self):
        asset = self.result["asset"]["headers"]
        svg = self.result["svg"]["headers"]
        frame = self.result["frame"]["headers"]
        self.assertEqual(asset["access-control-allow-origin"], "*")
        self.assertNotIn("access-control-allow-credentials", asset)
        self.assertEqual(asset["cross-origin-resource-policy"], "cross-origin")
        self.assertEqual(svg["cross-origin-resource-policy"], "cross-origin")
        self.assertEqual(svg["access-control-allow-origin"], "*")
        self.assertIn("script-src 'none'", svg["content-security-policy"])
        self.assertEqual(frame["cross-origin-resource-policy"], "cross-origin")
        self.assertNotIn("set-cookie", frame)
        self.assertNotIn("set-cookie", asset)


if __name__ == "__main__":
    unittest.main()
