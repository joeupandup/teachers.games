"""Wave-2 LOOP-2 round 3 Lane J: leftover supply-chain detector classes.

Round-1 CBG-SEC-053–057 and round-2 CBG-SEC-113–117 stay MET and are not
re-reported. Git history remains BLOCKED (no .git). These tests pin leftover
mutations r2j still misses:

173  SRI comment-pin leftovers (comment inside the integrity attribute)
174  lockfile range substitution leftovers (comma-range, star, URL, -i)
175  Actions tag creep leftovers (multiline YAML uses:, *.yaml)
176  Google Fonts regression leftovers (concat, webfont, Site UI)
177  comment-strip protocol-relative / import-map loader leftovers
"""
from __future__ import annotations

import html as html_module
import inspect
import json
import re
import unittest
from pathlib import Path
from pip._vendor.packaging.markers import InvalidMarker, Marker

from tests import test_security_gauntlet_r2j as r2j


PORTAL = Path(__file__).resolve().parents[1]
from tests.security_workspace import WORKSPACE
ENGINE = WORKSPACE / "!~Dynamic Engine"
SITE = WORKSPACE / "!~Sandbox Page" / "classboardgames.com"

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
JINJA_COMMENT_RE = re.compile(r"\{#.*?#\}", re.S)
C_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
LOADER_OPEN_RE = re.compile(r"<(?P<name>script|iframe|object|embed|link)\b", re.I)
ATTR_RE = re.compile(
    r"""(?isx)
    (?P<key>[^\s=/>]+)
    (?:\s*=\s*(?:
        "(?P<dval>[^"]*)"
        | '(?P<sval>[^']*)'
        | (?P<uval>[^\s>]+)
    ))?
    """,
)
REMOTE_URL_RE = re.compile(r"^(?:https?:)?//", re.I)
SRI_VALUE_RE = re.compile(r"^sha(?:256|384|512)-[A-Za-z0-9+/=]{16,}$")
JS_IMPORT_RE = re.compile(
    r"""(?isx)
    \bimport\s*(?:\(|[\s\w{},*]*\sfrom\s*)\s*['"]((?:https?:)?//[^'"]+)['"]
    | \bimportScripts\s*\(\s*['"]((?:https?:)?//[^'"]+)['"]
    """,
)
CSS_REMOTE_RE = re.compile(
    r"""(?isx)
    @import\s+(?:url\s*\(\s*)?['"]?\s*((?:https?:)?//[^'")\s]+)
    | url\s*\(\s*['"]?\s*((?:https?:)?//[^'")\s]+)
    """,
)
IMPORTMAP_RE = re.compile(
    r"""<script\b(?=[^>]*\btype\s*=\s*['"]importmap['"])[^>]*>(.*?)</script>""",
    re.I | re.S,
)
GOOGLE_FONT_RE = re.compile(
    r"next/font/google"
    r"|fonts\.googleapis\.com"
    r"|fonts\.gstatic\.com"
    r"|fonts\.google\.com"
    r"|ajax\.googleapis\.com/ajax/libs/webfont"
)
STRING_CONCAT_RE = re.compile(r"""['"`]\s*\+\s*['"`]""")
PIN_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9_.-]+)==(?P<version>[A-Za-z0-9_.+-]+)(?P<rest>.*)$"
)
SHA256_HASH_RE = re.compile(r"--hash=sha256:([0-9a-fA-F]{64})")
WEAK_HASH_RE = re.compile(r"--hash=(?:sha1|md5):", re.I)
ALT_INDEX_RE = re.compile(
    r"--(?:extra-)?index-url|--find-links|--trusted-host|(?<!\S)-i(?!\S)",
    re.I,
)
USES_KEY_RE = re.compile(r"^(\s*)-?\s*uses:\s*(.*)$")
ACTION_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
NPM_INTEGRITY_RE = re.compile(r"^sha(?:256|384|512)-[A-Za-z0-9+/=]+$")
FOLDED_USES = {">", ">-", "|", "|+", "|-"}
TEXT_SUFFIXES = {".html", ".js", ".css", ".svg", ".mjs", ".ts", ".tsx", ".jinja"}
DUMMY_SRI = "sha384-" + ("A" * 64)


def _inactive_ranges(text: str) -> list[tuple[int, int]]:
    ranges = []
    for cre in (HTML_COMMENT_RE, JINJA_COMMENT_RE, C_BLOCK_COMMENT_RE):
        ranges.extend(match.span() for match in cre.finditer(text))
    return ranges


def _in_inactive(index: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start <= index < end for start, end in ranges)


def _prev_non_ws(body: str, index: int) -> str:
    cursor = index - 1
    while cursor >= 0 and body[cursor] in " \t":
        cursor -= 1
    return body[cursor] if cursor >= 0 else ""


def _looks_like_url_slash(body: str, index: int) -> bool:
    prev = _prev_non_ws(body, index)
    if prev in ":(=,":
        return True
    head = body[:index].rstrip()
    if re.search(r"@import$", head, re.I):
        return True
    open_url = head.lower().rfind("url(")
    return open_url != -1 and ")" not in head[open_url:]


def _strip_line_comments(text: str) -> str:
    """Remove // comments; keep protocol-relative and quoted //. Quote state carries."""
    pieces: list[str] = []
    in_single = in_double = False
    for line in text.splitlines(True):
        newline = "\n" if line.endswith("\n") else ""
        body = line[:-1] if newline else line
        if not in_single and not in_double and body.lstrip().startswith("//"):
            pieces.append(newline)
            continue
        kept: list[str] = []
        i = 0
        while i < len(body):
            char = body[i]
            if char == "\\" and (in_single or in_double):
                kept.append(body[i : i + 2])
                i += 2
                continue
            if char == "'" and not in_double:
                in_single = not in_single
            elif char == '"' and not in_single:
                in_double = not in_double
            elif (
                char == "/"
                and i + 1 < len(body)
                and body[i + 1] == "/"
                and not in_single
                and not in_double
                and not _looks_like_url_slash(body, i)
            ):
                break
            kept.append(char)
            i += 1
        pieces.append("".join(kept) + newline)
    return "".join(pieces)


def _strip_block_comments(text: str) -> str:
    stripped = HTML_COMMENT_RE.sub("", text)
    stripped = JINJA_COMMENT_RE.sub("", stripped)
    return C_BLOCK_COMMENT_RE.sub("", stripped)


def strip_inactive_text(text: str) -> str:
    """Block comments first; // comments keep protocol-relative URLs."""
    return _strip_line_comments(_strip_block_comments(html_module.unescape(text)))


def _deconcat_strings(text: str) -> str:
    return STRING_CONCAT_RE.sub("", text)


def _iter_loader_tags(text: str):
    """Yield (name, attr_blob, start) stopping at unquoted `>`; skip intra-tag comments."""
    inactive = _inactive_ranges(text)
    for match in LOADER_OPEN_RE.finditer(text):
        if _in_inactive(match.start(), inactive):
            continue
        i = match.end()
        in_single = in_double = False
        attrs: list[str] = []
        while i < len(text):
            if not in_single and not in_double and text.startswith("<!--", i):
                end = text.find("-->", i + 4)
                if end == -1:
                    break
                i = end + 3
                continue
            char = text[i]
            if char == "\\" and (in_single or in_double):
                attrs.append(text[i : i + 2])
                i += 2
                continue
            if char == "'" and not in_double:
                in_single = not in_single
            elif char == '"' and not in_single:
                in_double = not in_double
            elif char == ">" and not in_single and not in_double:
                yield match.group("name").lower(), "".join(attrs), match.start()
                break
            attrs.append(char)
            i += 1


def parse_attrs(attr_blob: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for match in ATTR_RE.finditer(attr_blob or ""):
        key = match.group("key").lower()
        value = match.group("dval")
        if value is None:
            value = match.group("sval")
        if value is None:
            value = match.group("uval")
        if value is None:
            value = ""
        attrs[key] = html_module.unescape(value).strip()
    return attrs


def is_remote_url(value: str) -> bool:
    compact = re.sub(r"\s+", "", value or "")
    return bool(compact) and bool(REMOTE_URL_RE.match(compact))


def sri_is_valid(value: str) -> bool:
    return bool(value) and bool(SRI_VALUE_RE.fullmatch(value.strip()))


def _importmap_loaders(body: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    urls: list[str] = []
    try:
        parsed = json.loads(body)
    except (json.JSONDecodeError, TypeError, ValueError):
        parsed = None
    if isinstance(parsed, dict):
        imports = parsed.get("imports")
        if isinstance(imports, dict):
            urls.extend(value for value in imports.values() if isinstance(value, str))
        scopes = parsed.get("scopes")
        if isinstance(scopes, dict):
            for nested in scopes.values():
                if isinstance(nested, dict):
                    urls.extend(
                        value for value in nested.values() if isinstance(value, str)
                    )
        integrity = parsed.get("integrity")
        if isinstance(integrity, dict):
            urls.extend(key for key in integrity.keys() if isinstance(key, str))
    else:
        urls.extend(re.findall(r"""['"]((?:https?:)?//[^'"]+)['"]""", body or ""))
    for url in urls:
        if is_remote_url(url):
            found.append(
                {"kind": "importmap", "url": url, "integrity": "", "pinned": "no"}
            )
    return found


def remote_loaders(text: str) -> list[dict[str, str]]:
    """Tag-level loaders from raw markup so comments inside attributes are literal."""
    found: list[dict[str, str]] = []
    for name, attr_blob, _start in _iter_loader_tags(text):
        attrs = parse_attrs(attr_blob)
        if name == "script" and attrs.get("type", "").strip().lower() == "importmap":
            continue
        url = attrs.get("src") or attrs.get("href") or attrs.get("data") or ""
        if not is_remote_url(url):
            continue
        integrity = attrs.get("integrity", "")
        found.append(
            {
                "kind": name,
                "url": url,
                "integrity": integrity,
                "pinned": "yes" if sri_is_valid(integrity) else "no",
            }
        )
    inactive = _inactive_ranges(text)
    for match in IMPORTMAP_RE.finditer(text):
        if _in_inactive(match.start(), inactive):
            continue
        found.extend(_importmap_loaders(match.group(1)))
    active = strip_inactive_text(text)
    for match in JS_IMPORT_RE.finditer(active):
        url = next((group for group in match.groups() if group), "")
        found.append({"kind": "js-import", "url": url, "integrity": "", "pinned": "no"})
    for match in CSS_REMOTE_RE.finditer(active):
        url = next((group for group in match.groups() if group), "")
        found.append({"kind": "css", "url": url, "integrity": "", "pinned": "no"})
    return found


def unpinned_remote_loaders(text: str) -> list[dict[str, str]]:
    return [item for item in remote_loaders(text) if item["pinned"] != "yes"]


def join_requirement_specs(text: str) -> list[str]:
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


def lockfile_problems(text: str) -> list[str]:
    problems: list[str] = []
    specs = join_requirement_specs(text)
    if not specs:
        return ["empty lockfile"]
    for spec in specs:
        if ALT_INDEX_RE.search(spec):
            problems.append(f"alternate index: {spec[:80]}")
        match = PIN_RE.match(spec)
        if not match:
            problems.append(f"not an exact pin: {spec[:80]}")
            continue
        name = match.group("name")
        version = match.group("version")
        rest = match.group("rest") or ""
        if version.endswith(".") or "*" in version or "+" in version:
            problems.append(f"not an exact pin: {spec[:80]}")
        if WEAK_HASH_RE.search(rest):
            problems.append(f"weak hash algorithm: {name}")
        hashes = SHA256_HASH_RE.findall(rest)
        remainder = SHA256_HASH_RE.sub(" ", rest)
        remainder = re.sub(r"\s+", " ", remainder).strip()
        if remainder.startswith(";"):
            try:
                Marker(remainder[1:].strip())
            except InvalidMarker:
                pass  # Malformed markers must still fail the exact-pin gate.
            else:
                remainder = ""
        if remainder:
            problems.append(f"range or extra spec after pin: {name} {remainder[:60]}")
        if not hashes:
            problems.append(f"missing sha256 hash: {name}=={version}")
    return problems


def workflow_unpinned_uses(text: str) -> list[str]:
    """YAML `uses:` keys, including the next indented line after `uses:` / `>` / `|`."""
    bad: list[str] = []
    codes = [raw.split("#", 1)[0].rstrip() for raw in text.splitlines()]
    i = 0
    while i < len(codes):
        match = USES_KEY_RE.match(codes[i])
        if not match:
            i += 1
            continue
        rest = match.group(2).strip().strip("'\"")
        if rest in FOLDED_USES or rest == "":
            j = i + 1
            while j < len(codes) and not codes[j].strip():
                j += 1
            if j < len(codes):
                rest = codes[j].strip().strip("'\"")
        if rest.startswith("./"):
            i += 1
            continue
        version = rest.partition("@")[2]
        if not ACTION_SHA_RE.fullmatch(version):
            bad.append(f"L{i + 1}:{rest or codes[i].strip()}")
        i += 1
    return bad


def font_hits(text: str) -> list[str]:
    active = _deconcat_strings(strip_inactive_text(text))
    hits = GOOGLE_FONT_RE.findall(active)
    if re.search(r"WebFont\.load\s*\(", active) and re.search(
        r"\bgoogle\b", active, re.I
    ):
        hits.append("WebFont.load")
    return hits


def _iter_text_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if "node_modules" in path.parts:
            continue
        yield path


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _workflow_files() -> list[Path]:
    found: list[Path] = []
    for root in (
        PORTAL / ".github" / "workflows",
        ENGINE / ".github" / "workflows",
    ):
        if not root.is_dir():
            continue
        found.extend(sorted(root.glob("*.yml")))
        found.extend(sorted(root.glob("*.yaml")))
    return found


def _shipped_ui_roots() -> tuple[Path, ...]:
    return (
        ENGINE / "app",
        ENGINE / "integrations" / "flask-portal" / "flask_portal_integration" / "templates",
        ENGINE / "integrations" / "flask-portal" / "flask_portal_integration" / "static",
        SITE / "app",
        SITE / "components",
        PORTAL / "app" / "templates",
        PORTAL / "app" / "static",
    )


class CbgSec173SriCommentPinLeftoverTests(unittest.TestCase):
    """Comments inside integrity must not mint a pin. r2j concatenates them."""

    def test_html_comment_inside_integrity_is_not_sri(self):
        snippet = (
            f'<script src="https://unpkg.com/x.js" '
            f'integrity="sha384-AAAAAAAA<!--x-->{"A" * 56}"></script>'
        )
        r2 = r2j.remote_loaders(snippet)
        self.assertTrue(r2, snippet)
        self.assertEqual(r2[0]["pinned"], "yes", r2)
        loaders = remote_loaders(snippet)
        self.assertEqual(len(loaders), 1, loaders)
        self.assertEqual(loaders[0]["pinned"], "no", loaders)
        self.assertIn("<!--", loaders[0]["integrity"])

    def test_jinja_and_css_comments_inside_integrity_are_not_sri(self):
        samples = {
            "jinja": (
                f'<script src="https://unpkg.com/x.js" '
                f'integrity="sha384-{{#pad#}}{"A" * 64}"></script>'
            ),
            "css_block": (
                f'<script src="https://unpkg.com/x.js" '
                f'integrity="sha384-/*pad*/{"A" * 64}"></script>'
            ),
        }
        for label, snippet in samples.items():
            with self.subTest(label=label):
                r2 = r2j.remote_loaders(snippet)
                self.assertEqual(r2[0]["pinned"], "yes", r2)
                loaders = remote_loaders(snippet)
                self.assertEqual(loaders[0]["pinned"], "no", loaders)

    def test_data_integrity_and_comment_sri_do_not_pin(self):
        samples = {
            "data_integrity": (
                f'<script src="https://unpkg.com/x.js" integrity="" '
                f'data-integrity="{DUMMY_SRI}"></script>'
            ),
            "html_comment_sri": (
                f'<!-- integrity="{DUMMY_SRI}" -->\n'
                '<script src="https://unpkg.com/evil.js"></script>'
            ),
            "jinja_comment_sri": (
                f'{{# integrity="{DUMMY_SRI}" #}}\n'
                '<script src="https://unpkg.com/evil.js"></script>'
            ),
            "js_comment_sri": (
                '<script src="https://unpkg.com/evil.js"></script>\n'
                f'// integrity="{DUMMY_SRI}"'
            ),
            "intra_tag_comment": (
                f'<script src="https://unpkg.com/x.js" '
                f'<!-- integrity="{DUMMY_SRI}" --> ></script>'
            ),
        }
        for label, snippet in samples.items():
            with self.subTest(label=label):
                unpinned = unpinned_remote_loaders(snippet)
                self.assertTrue(unpinned, label)
                self.assertTrue(all(item["pinned"] == "no" for item in unpinned), unpinned)

    def test_same_tag_sri_without_comments_still_counts(self):
        snippet = (
            f'<script src="https://example.invalid/app.js" integrity="{DUMMY_SRI}" '
            'crossorigin="anonymous"></script>'
        )
        loaders = remote_loaders(snippet)
        self.assertEqual(len(loaders), 1)
        self.assertEqual(loaders[0]["pinned"], "yes")
        self.assertEqual(unpinned_remote_loaders(snippet), [])

    def test_portal_ui_has_no_remote_loaders(self):
        hits = []
        for root in (PORTAL / "app" / "templates", PORTAL / "app" / "static"):
            for path in _iter_text_files(root):
                loaders = remote_loaders(_read(path))
                if loaders:
                    hits.append(f"{path.relative_to(PORTAL)}:{loaders}")
        self.assertEqual(hits, [], hits)


class CbgSec174LockfileRangeLeftoverTests(unittest.TestCase):
    """Range/URL/-i after name==version still has hashes; r2j treated that as pinned."""

    def test_comma_range_after_exact_pin_is_detected(self):
        lock = _read(PORTAL / "requirements-lock.txt")
        mutated = re.sub(
            r"^Flask==3\.1\.3", "Flask==3.1.3,>=3", lock, count=1, flags=re.M
        )
        self.assertNotEqual(lock, mutated)
        self.assertEqual(r2j.lockfile_problems(mutated), [])
        problems = lockfile_problems(mutated)
        self.assertTrue(any("range or extra spec" in item for item in problems), problems)

    def test_star_version_substitution_is_detected(self):
        lock = _read(PORTAL / "requirements-lock.txt")
        mutated = re.sub(r"^Flask==3\.1\.3", "Flask==3.*", lock, count=1, flags=re.M)
        self.assertEqual(r2j.lockfile_problems(mutated), [])
        problems = lockfile_problems(mutated)
        self.assertTrue(any("not an exact pin" in item for item in problems), problems)

    def test_url_and_short_index_after_pin_are_detected(self):
        hashed = "Flask==3.1.3 --hash=sha256:" + ("a" * 64)
        samples = {
            "direct_url": hashed + " @ https://evil.example/Flask.whl\n",
            "short_i": hashed + " -i https://evil.example/simple\n",
            "cont_range": "Flask==3.1.3 \\\n    >=3.0 --hash=sha256:" + ("a" * 64) + "\n",
            "local_version": "Flask==3.1.3+evil --hash=sha256:" + ("a" * 64) + "\n",
        }
        for label, spec in samples.items():
            with self.subTest(label=label):
                self.assertEqual(r2j.lockfile_problems(spec), [], spec)
                self.assertTrue(lockfile_problems(spec), spec)

    def test_round1_range_and_comment_hash_still_fail(self):
        samples = (
            "flask>=3.0.0,<4\n",
            "Flask==3.1.3  # --hash=sha256:" + ("a" * 64) + "\n",
            "Flask==3.1.3 --hash=sha256:" + ("a" * 64) + " --hash=sha1:" + ("b" * 40) + "\n",
        )
        for spec in samples:
            with self.subTest(spec=spec.strip()[:40]):
                self.assertTrue(lockfile_problems(spec), spec)

    def test_portal_and_engine_lockfiles_have_no_range_leftovers(self):
        paths = (
            PORTAL / "requirements-lock.txt",
            ENGINE / "integrations" / "flask-portal" / "requirements.txt",
        )
        for path in paths:
            with self.subTest(path=path.name):
                text = _read(path)
                self.assertGreaterEqual(len(join_requirement_specs(text)), 5)
                self.assertEqual(lockfile_problems(text), [])

    def test_valid_platform_markers_do_not_hide_unpinned_dependencies(self):
        digest = " --hash=sha256:" + "a" * 64
        marker = '; platform_machine == "x86_64" or python_version < "3.13"'
        self.assertEqual(lockfile_problems("greenlet==3.5.5" + marker + digest), [])
        for requirement in ("greenlet>=3.5.5", "greenlet==3.5.5,>=3", "greenlet==3.*"):
            self.assertTrue(lockfile_problems(requirement + marker + digest))
        self.assertTrue(lockfile_problems('greenlet==3.5.5; not_a_marker' + digest))

    def test_npm_non_bundled_integrity_still_sha512(self):
        for lock_path in (ENGINE / "package-lock.json", SITE / "package-lock.json"):
            with self.subTest(lock=str(lock_path.relative_to(WORKSPACE))):
                packages = json.loads(_read(lock_path)).get("packages")
                self.assertIsInstance(packages, dict)
                bad = []
                for name, meta in packages.items():
                    if name == "" or not isinstance(meta, dict):
                        continue
                    if meta.get("link") or meta.get("inBundle"):
                        continue
                    integrity = str(meta.get("integrity") or "")
                    if not NPM_INTEGRITY_RE.fullmatch(integrity):
                        bad.append(f"{name}:{integrity!r}")
                self.assertEqual(bad, [], bad)


class CbgSec175ActionsTagCreepLeftoverTests(unittest.TestCase):
    """Multiline YAML uses: @vN is unpinned; r2j only saw the empty `uses:` line."""

    def test_multiline_uses_tag_is_unpinned(self):
        r2j_misses = (
            "      - uses:\n          actions/checkout@v5\n",
            "        uses:\n          actions/setup-python@v6\n",
        )
        for snippet in r2j_misses:
            with self.subTest(snippet=snippet.strip()):
                self.assertEqual(r2j.workflow_unpinned_uses(snippet), [], snippet)
                self.assertTrue(workflow_unpinned_uses(snippet), snippet)
        folded = (
            "        uses: >\n          actions/checkout@v4\n",
            "        uses: |\n          docker/setup-buildx-action@v3\n",
        )
        for snippet in folded:
            with self.subTest(snippet=snippet.strip()):
                self.assertTrue(workflow_unpinned_uses(snippet), snippet)

    def test_multiline_sha_stays_pinned_and_comment_v4_is_ignored(self):
        sha = "fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09"
        pinned = (
            f"      - uses:\n          actions/checkout@{sha}\n"
            "      # uses: actions/checkout@v4\n"
        )
        self.assertEqual(workflow_unpinned_uses(pinned), [])
        inline = f"        uses: actions/checkout@{sha}  # v5\n"
        self.assertEqual(workflow_unpinned_uses(inline), [])

    def test_inline_tag_creep_still_unpinned(self):
        samples = (
            "      - uses: actions/checkout@v4\n",
            "        uses: actions/checkout@v4.2.2\n",
            "        uses: actions/setup-node@main\n",
            "        uses: actions/checkout@11d5960\n",
        )
        for snippet in samples:
            with self.subTest(snippet=snippet.strip()):
                self.assertTrue(workflow_unpinned_uses(snippet), snippet)

    def test_v5_creeping_back_as_multiline_uses_in_verify_yml(self):
        text = _read(PORTAL / ".github" / "workflows" / "verify.yml")
        self.assertEqual(workflow_unpinned_uses(text), [])
        mutated = text.replace(
            "      - uses: actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09  # v5",
            "      - uses:\n          actions/checkout@v5",
            1,
        )
        self.assertNotEqual(text, mutated)
        self.assertEqual(r2j.workflow_unpinned_uses(mutated), [])
        self.assertTrue(workflow_unpinned_uses(mutated))

    def test_workflow_glob_includes_yaml_suffix(self):
        src = inspect.getsource(_workflow_files)
        self.assertIn("*.yml", src)
        self.assertIn("*.yaml", src)

    def test_every_product_workflow_uses_is_a_full_sha(self):
        workflows = _workflow_files()
        self.assertGreaterEqual(len(workflows), 2)
        unpinned = []
        for path in workflows:
            for item in workflow_unpinned_uses(_read(path)):
                unpinned.append(f"{path.name}:{item}")
        self.assertEqual(unpinned, [], unpinned)


class CbgSec176GoogleFontsRegressionLeftoverTests(unittest.TestCase):
    """Concat / webfont / Site UI regressions r2j's host regex does not see."""

    def test_concat_next_font_google_is_a_regression(self):
        snippet = 'const m = "next/font/" + "google"; import(m);\n'
        self.assertEqual(r2j.engine_font_hits(snippet), [])
        self.assertTrue(font_hits(snippet), snippet)

    def test_webfont_loader_is_a_google_fonts_regression(self):
        samples = {
            "webfont_load": 'WebFont.load({google:{families:["Inter"]}});\n',
            "ajax_webfont": (
                '<script src="https://ajax.googleapis.com/ajax/libs/webfont/1.6.26/'
                'webfont.js"></script>'
            ),
            "fonts_google_com": (
                '<link rel="stylesheet" href="https://fonts.google.com/specimen/Inter">'
            ),
        }
        for label, snippet in samples.items():
            with self.subTest(label=label):
                self.assertEqual(r2j.engine_font_hits(snippet), [], label)
                self.assertTrue(font_hits(snippet), label)

    def test_comment_only_and_real_import_still_classified(self):
        comment = '// import { Inter } from "next/font/google";\nexport default function Root(){}\n'
        self.assertEqual(font_hits(comment), [])
        real = 'import { Inter } from "next/font/google";\nconst inter = Inter({ subsets: ["latin"] });\n'
        self.assertTrue(font_hits(real))

    def test_shipped_ui_does_not_load_google_fonts(self):
        hits = []
        for root in _shipped_ui_roots():
            if not root.is_dir():
                continue
            for path in _iter_text_files(root):
                found = font_hits(_read(path))
                if found:
                    hits.append(f"{path}:{found}")
        self.assertEqual(hits, [], hits)

    def test_engine_and_site_layouts_stay_on_system_stacks(self):
        engine_layout = _read(ENGINE / "app" / "layout.tsx")
        engine_css = _read(ENGINE / "app" / "globals.css")
        site_layout = _read(SITE / "app" / "layout.tsx")
        site_css = _read(SITE / "app" / "globals.css")
        for blob in (engine_layout, engine_css, site_layout, site_css):
            self.assertFalse(font_hits(blob), blob[:120])
        self.assertIn("ui-sans-serif", engine_css)
        self.assertIn("ui-sans-serif", site_css)

    def test_git_history_still_blocked_without_dot_git(self):
        git_dir = WORKSPACE / ".git"
        if git_dir.exists():
            self.skipTest(".git present; history scan is unblocked and out of this lane")
        self.assertFalse(git_dir.is_dir())


class CbgSec177CommentStripAndImportMapLeftoverTests(unittest.TestCase):
    """r2j // comment strip hid protocol-relative CSS/HTML; import maps had no tags."""

    def test_protocol_relative_css_is_not_a_js_comment(self):
        r2j_misses = {
            "css_url_space": "body{background:url( //cdn.tailwindcss.com/bg.png)}",
            "css_import_space": "@import //fonts.googleapis.com/css;",
            "unquoted_space_script": "<script src= //unpkg.com/x.js></script>",
            "tab_protocol_relative": "<script src=\t//unpkg.com/x.js></script>",
        }
        for label, snippet in r2j_misses.items():
            with self.subTest(label=label):
                self.assertEqual(r2j.unpinned_remote_loaders(snippet), [], label)
                self.assertTrue(unpinned_remote_loaders(snippet), label)
        quoted = '<script src=" //unpkg.com/x.js"></script>'
        self.assertTrue(unpinned_remote_loaders(quoted), quoted)

    def test_importmap_remote_urls_are_unpinned_loaders(self):
        snippet = """<script type="importmap">
        { "imports": { "vue": "https://unpkg.com/vue@3" } }
        </script>"""
        self.assertEqual(r2j.remote_loaders(snippet), [])
        loaders = remote_loaders(snippet)
        self.assertTrue(loaders, loaders)
        self.assertTrue(any("unpkg.com" in item["url"] for item in loaders), loaders)
        self.assertTrue(all(item["pinned"] == "no" for item in loaders), loaders)

    def test_comment_only_https_is_still_not_a_loader(self):
        samples = {
            "html": "<!-- see https://unpkg.com/react historically -->\n",
            "jinja": "{# https://fonts.googleapis.com/css2 #}\n",
            "js": "// https://cdn.jsdelivr.net/npm/x.js\nfunction boot() {}\n",
            "css": "/* background: url(https://cdn.tailwindcss.com/bg.png); */\nbody{color:#fff}\n",
        }
        for label, snippet in samples.items():
            with self.subTest(label=label):
                self.assertEqual(remote_loaders(snippet), [], label)

    def test_real_tag_next_to_comment_still_counts(self):
        snippet = (
            "<!-- https://unpkg.com/ignored.js -->\n"
            '<script src="https://unpkg.com/real.js"></script>'
        )
        loaders = remote_loaders(snippet)
        self.assertEqual(len(loaders), 1)
        self.assertIn("unpkg.com/real.js", loaders[0]["url"])

    def test_portal_ui_has_no_importmap_or_protocol_relative_cdn(self):
        hits = []
        for root in (PORTAL / "app" / "templates", PORTAL / "app" / "static"):
            for path in _iter_text_files(root):
                text = _read(path)
                loaders = remote_loaders(text)
                if loaders:
                    hits.append(f"{path.relative_to(PORTAL)}:{loaders}")
        self.assertEqual(hits, [], hits)


if __name__ == "__main__":
    unittest.main()
