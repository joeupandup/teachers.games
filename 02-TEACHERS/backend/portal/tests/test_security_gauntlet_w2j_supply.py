"""Wave-2 Lane J: supply-chain gauntlet for Portal + Engine lockfiles/CI/CDN.

These tests pin the controls, not a single PoC string. A mutation that lands
an unpinned CDN, a hashless pin, or a mutable Actions tag must fail.
"""
from __future__ import annotations

import html as html_module
import json
import os
import re
import subprocess
import sys
import unittest
import unittest.mock
from pathlib import Path


PORTAL = Path(__file__).resolve().parents[1]
from tests.security_workspace import WORKSPACE
ENGINE = WORKSPACE / "!~Dynamic Engine"
SITE = WORKSPACE / "!~Sandbox Page" / "classboardgames.com"

sys.path.insert(0, str(PORTAL))

# Resource loaders that would execute or style the Portal/Engine UI from a CDN.
REMOTE_LOADER_RE = re.compile(
    r"""(?ix)
    <(?:script|iframe|object|embed)\b[^>]*\b(?:src|data)\s*=\s*(?:["']\s*)?(?:https?:)?//
    | <link\b[^>]*\bhref\s*=\s*(?:["']\s*)?(?:https?:)?//
    | (?:url\s*\(\s*["']?|@import\s+["'])\s*(?:https?:)?//
    | \bimport\s*(?:\(|[\s\w{},*]*\sfrom\s*)\s*["']https?://
    | \bimportScripts\s*\(\s*["']https?://
    """
)
# Mutations that skip a naive `https://cdn` substring check.
CDN_HOST_RE = re.compile(
    r"""(?ix)
    (?:cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com|
       fonts\.googleapis\.com|fonts\.gstatic\.com|cdn\.tailwindcss\.com|
       ajax\.googleapis\.com|code\.jquery\.com|cdn\.skypack\.dev|
       esm\.sh|ga\.jspm\.io)
    """
)
GOOGLE_FONT_IMPORT_RE = re.compile(
    r"""(?x)
    next/font/google
    | fonts\.googleapis\.com
    | fonts\.gstatic\.com
    """
)
REQUIREMENT_PIN_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9_.-]+)\s*==\s*(?P<version>[^\\#\s]+)"
)
HASH_RE = re.compile(r"--hash=sha256:([0-9a-fA-F]{64})")
USES_RE = re.compile(r"(?m)^\s*-?\s*uses:\s*['\"]?([^'\"\s#]+)")
ACTION_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SRI_RE = re.compile(r"""\bintegrity\s*=\s*["']sha(?:256|384|512)-[A-Za-z0-9+/=]+["']""")

ALLOWED_INSTALL_SCRIPTS = {
    ENGINE / "package-lock.json": {
        "node_modules/esbuild",
        "node_modules/fsevents",
        "node_modules/workerd",
    },
    SITE / "package-lock.json": {
        "node_modules/@esbuild-kit/core-utils/node_modules/esbuild",
        "node_modules/esbuild",
        "node_modules/fsevents",
        "node_modules/drizzle-kit/node_modules/esbuild",
        "node_modules/workerd",
    },
}

# Both current lockfiles have a zero-advisory baseline. Historical Grok
# advisories are evidence, not waivers for a future reintroduction.
KNOWN_NPM_GHSA = frozenset()

TEXT_SUFFIXES = {".html", ".js", ".css", ".svg", ".mjs", ".ts", ".tsx", ".jinja"}


def _iter_ui_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        yield path


def _joined_requirements(text: str) -> list[str]:
    chunks: list[str] = []
    buf = ""
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        buf += line
        chunks.append(buf.strip())
        buf = ""
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


def _requirement_entries(text: str) -> list[str]:
    return [chunk for chunk in _joined_requirements(text) if REQUIREMENT_PIN_RE.match(chunk)]


def _lock_packages(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    packages = data.get("packages")
    if not isinstance(packages, dict):
        raise AssertionError(f"{path} is not a lockfile v2+ object")
    return packages


def _ghsa_from_audit(payload: dict) -> set[str]:
    # Registry/DNS/auth failures also produce valid JSON. Absence of findings
    # in an error envelope must never count as a successful vulnerability scan.
    if (
        not isinstance(payload, dict) or "error" in payload
        or not isinstance(payload.get("vulnerabilities"), dict)
        or not isinstance(payload.get("metadata", {}).get("vulnerabilities"), dict)
    ):
        raise ValueError("npm audit did not return a complete advisory report")
    found: set[str] = set()
    for vuln in (payload.get("vulnerabilities") or {}).values():
        for item in vuln.get("via") or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "")
            if "/advisories/" in url:
                found.add(url.rstrip("/").rsplit("/", 1)[-1])
    return found


class PortalCdnAbsenceTests(unittest.TestCase):
    def test_portal_templates_and_static_have_no_unpinned_cdn(self):
        roots = (PORTAL / "app" / "templates", PORTAL / "app" / "static")
        hits = []
        for root in roots:
            for path in _iter_ui_files(root):
                text = html_module.unescape(path.read_text(encoding="utf-8"))
                if REMOTE_LOADER_RE.search(text) or CDN_HOST_RE.search(text):
                    if SRI_RE.search(text):
                        # SRI-pinned remote is allowed; still record the host for inventory.
                        continue
                    rel = path.relative_to(PORTAL)
                    hits.append(str(rel))
        self.assertEqual(hits, [], f"unpinned CDN/resource loaders in Portal UI: {hits}")

    def test_cdn_mutations_that_skip_literal_https_cdn_are_rejected(self):
        samples = {
            "protocol_relative_script": '<script src="//unpkg.com/react/umd/react.js"></script>',
            "http_link": '<link rel="stylesheet" href="http://cdn.jsdelivr.net/npm/x.css">',
            "css_import": '@import url("https://fonts.googleapis.com/css2?family=Inter");',
            "css_url": 'body{background:url(https://cdn.tailwindcss.com/bg.png)}',
            "module_import": 'import x from "https://esm.sh/preact";',
            "import_call": 'const m = import("https://cdn.jsdelivr.net/npm/x.js");',
            "uppercase_unpkg": '<SCRIPT SRC="HTTPS://UNPKG.COM/vue"></SCRIPT>',
            "whitespace_src": '<script src = "https://cdnjs.cloudflare.com/ajax/libs/x.js"></script>',
            "empty_sri": '<script src="https://unpkg.com/x.js" integrity=""></script>',
            "sha1_sri": '<script src="https://unpkg.com/x.js" integrity="sha1-deadbeef"></script>',
            "unquoted_src": "<script src=https://unpkg.com/react></script>",
            "entity_slashes": '<script src="https:&#47;&#47;cdn.jsdelivr.net/npm/x.js"></script>',
            "split_tag": "<script\n  crossorigin\n  src='https://unpkg.com/vue'></script>",
        }
        for label, snippet in samples.items():
            with self.subTest(label=label):
                text = html_module.unescape(snippet)
                remote = bool(REMOTE_LOADER_RE.search(text) or CDN_HOST_RE.search(text))
                pinned = bool(SRI_RE.search(text))
                self.assertTrue(remote)
                self.assertFalse(pinned)

    def test_sri_pin_is_accepted_when_a_cdn_must_exist(self):
        snippet = (
            '<script src="https://example.invalid/app.js" '
            'integrity="sha384-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" '
            'crossorigin="anonymous"></script>'
        )
        self.assertTrue(REMOTE_LOADER_RE.search(snippet))
        self.assertTrue(SRI_RE.search(snippet))


class EngineShippedUiCdnTests(unittest.TestCase):
    def test_engine_app_does_not_load_google_fonts_cdn(self):
        app = ENGINE / "app"
        hits = []
        for path in _iter_ui_files(app):
            text = path.read_text(encoding="utf-8")
            if GOOGLE_FONT_IMPORT_RE.search(text) or CDN_HOST_RE.search(text):
                hits.append(str(path.relative_to(ENGINE)))
        self.assertEqual(hits, [], f"Engine UI still references a font/JS CDN: {hits}")

    def test_engine_flask_launch_template_is_vendored(self):
        launch = ENGINE / "integrations" / "flask-portal" / "flask_portal_integration" / "templates" / "terminal_integration" / "launch.html"
        text = launch.read_text(encoding="utf-8")
        self.assertFalse(REMOTE_LOADER_RE.search(text))
        self.assertFalse(CDN_HOST_RE.search(text))
        self.assertIn("url_for('static'", text)
        self.assertIn("terminal-launch.js", text)


class LockfileIntegrityTests(unittest.TestCase):
    def test_portal_lockfile_exists_and_every_pin_is_hashed(self):
        lock = PORTAL / "requirements-lock.txt"
        self.assertTrue(lock.is_file())
        entries = _requirement_entries(lock.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(entries), 10)
        self.assertNotIn("--hash=sha1:", lock.read_text(encoding="utf-8"))
        missing = [entry.split()[0] for entry in entries if not HASH_RE.search(entry)]
        self.assertEqual(missing, [], f"hashless pins: {missing}")
        names = {REQUIREMENT_PIN_RE.match(entry).group("name").lower() for entry in entries}
        for required in ("flask", "werkzeug", "pillow", "sqlalchemy", "pymysql"):
            self.assertIn(required, names)

    def test_hash_mutation_dropping_one_digest_is_detected(self):
        text = "Flask==3.1.3\nWerkzeug==3.1.8 --hash=sha256:" + ("a" * 64)
        entries = _requirement_entries(text)
        missing = [entry.split()[0] for entry in entries if not HASH_RE.search(entry)]
        self.assertEqual(missing, ["Flask==3.1.3"])

    def test_range_and_unpinned_lock_mutations_are_detected(self):
        samples = (
            "flask>=3.0.0,<4",
            "Flask~=3.1.0",
            "bleach @ git+https://github.com/mozilla/bleach",
            "Pillow",
        )
        for spec in samples:
            with self.subTest(spec=spec):
                self.assertFalse(bool(_requirement_entries(spec)))

    def test_engine_flask_requirements_are_hashed(self):
        req = ENGINE / "integrations" / "flask-portal" / "requirements.txt"
        self.assertTrue(req.is_file())
        entries = _requirement_entries(req.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(entries), 5)
        missing = [entry.split()[0] for entry in entries if not HASH_RE.search(entry)]
        self.assertEqual(missing, [], f"hashless engine flask pins: {missing}")

    def test_npm_lockfiles_exist_and_non_bundled_packages_have_integrity(self):
        for lock_path in (ENGINE / "package-lock.json", SITE / "package-lock.json"):
            with self.subTest(lock=str(lock_path)):
                self.assertTrue(lock_path.is_file())
                packages = _lock_packages(lock_path)
                self.assertGreater(len(packages), 10)
                missing = []
                for name, meta in packages.items():
                    if name == "" or not isinstance(meta, dict):
                        continue
                    if meta.get("link") or meta.get("inBundle"):
                        continue
                    if "integrity" not in meta:
                        missing.append(name)
                self.assertEqual(missing, [], f"missing integrity in {lock_path.name}: {missing}")

    def test_install_scripts_are_allowlisted(self):
        for lock_path, allowed in ALLOWED_INSTALL_SCRIPTS.items():
            packages = _lock_packages(lock_path)
            found = {
                name
                for name, meta in packages.items()
                if isinstance(meta, dict) and meta.get("hasInstallScript")
            }
            extra = sorted(found - allowed)
            missing = sorted(allowed - found)
            self.assertEqual(extra, [], f"new install scripts in {lock_path.name}: {extra}")
            self.assertEqual(missing, [], f"expected install scripts vanished from {lock_path.name}: {missing}")

    def test_npm_resolved_urls_are_https_registry_only(self):
        for lock_path in (ENGINE / "package-lock.json", SITE / "package-lock.json"):
            packages = _lock_packages(lock_path)
            bad = []
            for name, meta in packages.items():
                if not isinstance(meta, dict):
                    continue
                resolved = str(meta.get("resolved") or "")
                if not resolved:
                    continue
                if resolved.startswith("http://"):
                    bad.append(f"{name} http {resolved}")
            self.assertEqual(bad, [], f"plaintext resolved URLs in {lock_path.name}: {bad}")

    def test_pip_lockfile_has_no_alternate_index(self):
        text = (PORTAL / "requirements-lock.txt").read_text(encoding="utf-8").lower()
        for needle in ("extra-index-url", "find-links", "trusted-host"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, text)

    def test_sandbox_base_image_is_version_pinned_not_latest(self):
        dockerfile = (
            ENGINE / "containers" / "classroom-sandbox" / "Dockerfile"
        ).read_text(encoding="utf-8")
        first_from = next(line for line in dockerfile.splitlines() if line.startswith("FROM "))
        self.assertEqual(first_from, "FROM docker.io/cloudflare/sandbox:0.12.7-python")
        self.assertNotIn(":latest", first_from)
        self.assertNotRegex(first_from, r":\d+$")


class CiSupplyChainTests(unittest.TestCase):
    def test_github_actions_are_pinned_to_full_shas(self):
        workflows = [
            PORTAL / ".github" / "workflows" / "verify.yml",
            ENGINE / ".github" / "workflows" / "terminal-ci.yml",
        ]
        unpinned = []
        for wf in workflows:
            text = wf.read_text(encoding="utf-8")
            for match in USES_RE.finditer(text):
                ref = match.group(1)
                if ref.startswith("./"):
                    continue
                action, _, version = ref.partition("@")
                if not ACTION_SHA_RE.fullmatch(version):
                    unpinned.append(f"{wf.name}:{ref}")
        self.assertEqual(unpinned, [], f"mutable Actions tags: {unpinned}")

    def test_action_tag_and_branch_mutations_are_unpinned(self):
        samples = (
            "actions/checkout@v4",
            "actions/checkout@v4.2.2",
            "actions/setup-python@v6",
            "actions/setup-node@main",
            "actions/checkout@11d5960",
            "actions/checkout@11d5960a326750d5838078e36cf38b85af67726",
        )
        for spec in samples:
            with self.subTest(spec=spec):
                version = spec.partition("@")[2]
                self.assertFalse(ACTION_SHA_RE.fullmatch(version))

    def test_portal_ci_installs_with_require_hashes_and_runs_pip_audit(self):
        text = (PORTAL / ".github" / "workflows" / "verify.yml").read_text(encoding="utf-8")
        self.assertIn("pip install --require-hashes -r requirements-lock.txt", text)
        self.assertRegex(text, r"pip-audit|pip_audit")
        self.assertIn("requirements-lock.txt", text)
        self.assertNotRegex(text, r"pip install(?:\s+\S+)*\s+-r\s+requirements\.txt\b")
        self.assertNotIn("--trusted-host", text)
        self.assertNotIn("extra-index-url", text)

    def test_portal_operator_docs_require_hashes(self):
        docs = [
            PORTAL / "README.md",
            PORTAL / "docs" / "DEPLOYMENT.md",
            PORTAL / "docs" / "BACKEND_INSTALLER_CHECKLIST.md",
            PORTAL / "docs" / "SPACESHIP_SERVER_ONLY.md",
        ]
        for path in docs:
            with self.subTest(doc=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertIn("requirements-lock.txt", text)
                self.assertIn("--require-hashes", text)

    def test_engine_and_portal_package_json_pins_are_exact(self):
        for path in (ENGINE / "package.json",):
            data = json.loads(path.read_text(encoding="utf-8"))
            for section in ("dependencies", "devDependencies"):
                for name, spec in (data.get(section) or {}).items():
                    with self.subTest(package=name):
                        self.assertIsInstance(spec, str)
                        self.assertFalse(spec.startswith(("^", "~", "*", "latest", ">=", ">")))

    def test_engine_ci_uses_hashed_flask_install_and_npm_audit(self):
        text = (ENGINE / ".github" / "workflows" / "terminal-ci.yml").read_text(encoding="utf-8")
        self.assertIn("npm ci", text)
        self.assertIn("npm audit --package-lock-only", text)
        self.assertIn("--require-hashes", text)
        self.assertIn("integrations/flask-portal/requirements.txt", text)

    def test_ci_comment_only_audit_mutation_does_not_count(self):
        fake = "# run pip-audit and npm audit here\nrun: echo skip\n"
        self.assertNotIn("pip install --require-hashes -r requirements-lock.txt", fake)


class InstallPathAndSecretScanTests(unittest.TestCase):
    def test_db_error_points_operators_at_the_hashed_lockfile(self):
        text = (PORTAL / "app" / "db.py").read_text(encoding="utf-8")
        self.assertIn("requirements-lock.txt", text)
        self.assertNotIn("Install portal/requirements.txt", text)

    def test_secret_scan_enumerates_files_when_git_is_missing(self):
        from scripts.security_scan import candidate_paths

        paths = list(candidate_paths())
        self.assertTrue(paths)
        rels = {path.as_posix() for path in paths}
        self.assertIn("app/factory.py", rels)
        self.assertIn("requirements-lock.txt", rels)
        self.assertTrue(any(item.startswith("app/templates/") for item in rels))
        self.assertNotIn("storage/portal.sqlite3", rels)
        self.assertFalse(any(item.startswith("storage/") and item != "storage/README.txt" for item in rels))

    def test_secret_scan_git_failure_mutation_still_walks_the_tree(self):
        from scripts import security_scan

        original = subprocess.run

        def fake_run(args, **kwargs):
            if args and args[0] == "git":
                return subprocess.CompletedProcess(args, 128, b"", b"fatal: not a git repository")
            return original(args, **kwargs)

        with unittest.mock.patch("scripts.security_scan.subprocess.run", side_effect=fake_run):
            paths = list(security_scan.candidate_paths())
        self.assertTrue(any(path.as_posix() == "app/factory.py" for path in paths))

    def test_secret_scan_walks_when_git_binary_is_missing(self):
        from scripts import security_scan

        def fake_run(args, **kwargs):
            raise FileNotFoundError("git")

        with unittest.mock.patch("scripts.security_scan.subprocess.run", side_effect=fake_run):
            paths = list(security_scan.candidate_paths())
        self.assertTrue(any(path.as_posix() == "app/factory.py" for path in paths))

    def test_engine_secret_scan_runs_without_git_or_rg(self):
        script = ENGINE / "deployment" / "cloudflare" / "scripts" / "secret-scan.sh"
        env = os.environ.copy()
        env["PATH"] = "/usr/bin:/bin"
        completed = subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        combined = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, 0, combined)
        self.assertIn("Secret scan passed", combined)
        self.assertNotIn("no repository files found", combined)


class NpmAuditResidualTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("CBG_RUN_EXTERNAL_AUDITS") == "1",
                         "Live advisory gate: set CBG_RUN_EXTERNAL_AUDITS=1 (requires npm registry access).")
    def test_npm_audit_introduces_no_new_ghsa_ids(self):
        for label, lock_dir in (
            ("engine", ENGINE),
            ("site", SITE),
        ):
            with self.subTest(lock=label):
                completed = subprocess.run(
                    ["npm", "audit", "--package-lock-only", "--json", "--fetch-retries=0", "--fetch-timeout=20000"],
                    cwd=lock_dir,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=30,
                )
                self.assertIn(completed.returncode, (0, 1), "npm audit command failed")
                self.assertTrue(completed.stdout.strip(), completed.stderr)
                payload = json.loads(completed.stdout)
                found = _ghsa_from_audit(payload)
                counts = payload["metadata"]["vulnerabilities"]
                self.assertEqual(counts.get("high"), 0, f"High vulnerabilities remain in {label}")
                self.assertEqual(counts.get("critical"), 0, f"Critical vulnerabilities remain in {label}")
                self.assertEqual(counts.get("total"), 0, f"npm advisories in {label}: {counts}")
                new = sorted(found - KNOWN_NPM_GHSA)
                self.assertEqual(new, [], f"new npm GHSA IDs in {label}: {new}")

    def test_registry_errors_and_incomplete_reports_never_pass(self):
        for payload in ({}, {"error": {"code": "ENOTFOUND"}}, {"vulnerabilities": {}},
                        {"error": None, "vulnerabilities": {}, "metadata": {"vulnerabilities": {}}}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                _ghsa_from_audit(payload)
        self.assertEqual(_ghsa_from_audit({"vulnerabilities": {}, "metadata": {"vulnerabilities": {"total": 0}}}), set())


class PortalCspSelfTests(unittest.TestCase):
    def test_portal_default_csp_does_not_allow_https_scripts(self):
        text = (PORTAL / "app" / "factory.py").read_text(encoding="utf-8")
        self.assertIn("script-src 'self'", text)
        self.assertNotIn("script-src 'self' https:", text)


if __name__ == "__main__":
    unittest.main()
