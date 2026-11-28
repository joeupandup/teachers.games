"""Wave-2 LOOP-2 round 2 Lane J: supply-chain mutation classes.

Round-1 (CBG-SEC-053–057) is MET; git history remains BLOCKED (no .git).
These tests pin detector classes round 1 did not bind at tag/spec granularity:

113  encoding in CDN URLs; empty / sha1 integrity is not SRI
114  substring https:// in comments is not a loader; real tags are
115  lockfile hash omission, comment-only hashes, range substitution
116  CI @v4 creeping back vs SHA + trailing # vN comment
117  Engine Google Fonts regression; game-package HTTPS is policy
"""
from __future__ import annotations

import html as html_module
import json
import re
import unittest
from pathlib import Path


PORTAL = Path(__file__).resolve().parents[1]
from tests.security_workspace import WORKSPACE
ENGINE = WORKSPACE / "!~Dynamic Engine"
SITE = WORKSPACE / "!~Sandbox Page" / "classboardgames.com"

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
JINJA_COMMENT_RE = re.compile(r"\{#.*?#\}", re.S)
C_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
CSS_ESCAPE_RE = re.compile(r"\\([0-9a-fA-F]{1,6})(?:\s|(?=[^0-9a-fA-F]))|\\(.)")
LOADER_TAG_RE = re.compile(
    r"<(?P<name>script|iframe|object|embed|link)\b(?P<attrs>[^>]*)>",
    re.I | re.S,
)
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
GOOGLE_FONT_RE = re.compile(r"next/font/google|fonts\.googleapis\.com|fonts\.gstatic\.com")
PIN_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9_.-]+)==(?P<version>[A-Za-z0-9_.+-]+)(?P<rest>.*)$"
)
SHA256_HASH_RE = re.compile(r"--hash=sha256:([0-9a-fA-F]{64})")
WEAK_HASH_RE = re.compile(r"--hash=(?:sha1|md5):", re.I)
USES_RE = re.compile(r"\buses:\s*['\"]?([^'\"\s]+)")
ACTION_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
NPM_INTEGRITY_RE = re.compile(r"^sha(?:256|384|512)-[A-Za-z0-9+/=]+$")
ALT_INDEX_RE = re.compile(r"--(?:extra-)?index-url|--find-links|--trusted-host", re.I)
TEXT_SUFFIXES = {".html", ".js", ".css", ".svg", ".mjs", ".ts", ".tsx", ".jinja"}


def _decode_css_escapes(text: str) -> str:
    def _repl(match: re.Match) -> str:
        hexpart = match.group(1)
        if hexpart:
            try:
                codepoint = int(hexpart, 16)
            except ValueError:
                return ""
            if codepoint == 0 or codepoint > 0x10FFFF:
                return "\ufffd"
            return chr(codepoint)
        return match.group(2) or ""

    return CSS_ESCAPE_RE.sub(_repl, text)


def _cut_trailing_slash_comment(body: str) -> str:
    in_single = in_double = False
    i = 0
    while i < len(body) - 1:
        char = body[i]
        if char == "\\" and (in_single or in_double):
            i += 2
            continue
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif char == "/" and body[i + 1] == "/" and not in_single and not in_double:
            prev = body[i - 1] if i else ""
            if prev in ":(=,":
                i += 1
                continue
            return body[:i]
        i += 1
    return body


def _strip_line_comments(text: str) -> str:
    """Remove // comments without treating https:// or url(//host) as comments."""
    pieces: list[str] = []
    for line in text.splitlines(True):
        newline = "\n" if line.endswith("\n") else ""
        body = line[:-1] if newline else line
        if body.lstrip().startswith("//"):
            pieces.append(newline)
            continue
        pieces.append(_cut_trailing_slash_comment(body) + newline)
    return "".join(pieces)


def strip_inactive_text(text: str) -> str:
    """Drop comments after decoding so https\\3a// is not treated as // comment."""
    stripped = HTML_COMMENT_RE.sub("", text)
    stripped = JINJA_COMMENT_RE.sub("", stripped)
    stripped = C_BLOCK_COMMENT_RE.sub("", stripped)
    stripped = _decode_css_escapes(html_module.unescape(stripped))
    return _strip_line_comments(stripped)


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
    return bool(value) and bool(REMOTE_URL_RE.match(value.strip()))


def sri_is_valid(value: str) -> bool:
    return bool(value) and bool(SRI_VALUE_RE.fullmatch(value.strip()))


def remote_loaders(text: str) -> list[dict[str, str]]:
    """Tag-level remote loaders in active (non-comment) markup/code."""
    active = strip_inactive_text(text)
    found: list[dict[str, str]] = []
    for match in LOADER_TAG_RE.finditer(active):
        name = match.group("name").lower()
        attrs = parse_attrs(match.group("attrs"))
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
        rest = match.group("rest") or ""
        name = match.group("name")
        if not SHA256_HASH_RE.search(rest):
            problems.append(f"missing sha256 hash: {name}=={match.group('version')}")
        if WEAK_HASH_RE.search(rest):
            problems.append(f"weak hash algorithm: {name}")
    return problems


def workflow_unpinned_uses(text: str) -> list[str]:
    bad: list[str] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        code = raw.split("#", 1)[0]
        if not code.strip():
            continue
        match = USES_RE.search(code)
        if not match:
            continue
        ref = match.group(1)
        if ref.startswith("./"):
            continue
        version = ref.partition("@")[2]
        if not ACTION_SHA_RE.fullmatch(version):
            bad.append(f"L{lineno}:{ref}")
    return bad


def engine_font_hits(text: str) -> list[str]:
    return GOOGLE_FONT_RE.findall(strip_inactive_text(text))


def _iter_text_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if "node_modules" in path.parts:
            continue
        yield path


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class CbgSec113SriAndEncodingTests(unittest.TestCase):
    """Empty / sha1 integrity and entity-encoded CDN URLs."""

    def test_empty_and_sha1_integrity_are_not_sri(self):
        samples = {
            "empty_quoted": '<script src="https://unpkg.com/x.js" integrity=""></script>',
            "sha1": '<script src="https://unpkg.com/x.js" integrity="sha1-deadbeef"></script>',
            "md5": '<script src="https://unpkg.com/x.js" integrity="md5-deadbeef"></script>',
            "unquoted_empty": "<script src=https://unpkg.com/x.js integrity=></script>",
            "sha256_empty_digest": '<script src="https://unpkg.com/x.js" integrity="sha256-"></script>',
        }
        for label, snippet in samples.items():
            with self.subTest(label=label):
                loaders = remote_loaders(snippet)
                self.assertTrue(loaders, label)
                self.assertTrue(all(item["pinned"] == "no" for item in loaders), loaders)

    def test_same_tag_sri_is_required_file_level_sri_does_not_count(self):
        comment_sri = (
            '<!-- integrity="sha384-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" -->\n'
            '<script src="https://unpkg.com/evil.js"></script>'
        )
        second_tag = (
            '<script src="https://unpkg.com/evil.js"></script>\n'
            '<script src="https://example.invalid/ok.js" '
            'integrity="sha384-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"></script>'
        )
        for label, snippet in (("comment_sri", comment_sri), ("second_tag", second_tag)):
            with self.subTest(label=label):
                unpinned = unpinned_remote_loaders(snippet)
                self.assertTrue(unpinned, label)
                self.assertTrue(any("unpkg.com" in item["url"] for item in unpinned), unpinned)

    def test_encoded_cdn_urls_are_still_remote_loaders(self):
        samples = {
            "entity_slash": '<script src="https:&#47;&#47;unpkg.com/x.js"></script>',
            "hex_slash": '<script src="https:&#x2F;&#x2F;unpkg.com/x.js"></script>',
            "protocol_relative": '<script src="//unpkg.com/x.js"></script>',
            "http": '<link rel="stylesheet" href="http://cdn.jsdelivr.net/npm/x.css">',
            "uppercase": '<SCRIPT SRC="HTTPS://UNPKG.COM/vue"></SCRIPT>',
            "whitespace_attr": '<script src = "https://cdnjs.cloudflare.com/ajax/libs/x.js"></script>',
            "split_tag": "<script\n  crossorigin\n  src='https://unpkg.com/vue'></script>",
            "css_escape": r"body{background:url(\68 ttp://cdn.tailwindcss.com/bg.png)}",
            "css_colon_escape": r'@import url("https\3a//fonts.googleapis.com/css2?family=Inter");',
            "js_import": 'import x from "https://esm.sh/preact";',
        }
        for label, snippet in samples.items():
            with self.subTest(label=label):
                self.assertTrue(unpinned_remote_loaders(snippet), label)

    def test_valid_same_tag_sri_is_recognised(self):
        snippet = (
            '<script src="https://example.invalid/app.js" '
            'integrity="sha384-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" '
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
                    rel = path.relative_to(PORTAL)
                    hits.append(f"{rel}:{loaders}")
        self.assertEqual(hits, [], hits)


class CbgSec114CommentVsTagTests(unittest.TestCase):
    """Substring https:// in comments is not a CDN loader."""

    def test_comment_only_https_is_not_a_loader(self):
        samples = {
            "html_comment": "<!-- see https://unpkg.com/react historically -->\n<script src=\"{{ url_for('static', filename='js/portal.js') }}\"></script>",
            "jinja_comment": "{# https://fonts.googleapis.com/css2 #}\n<link rel=\"stylesheet\" href=\"{{ url_for('static', filename='css/portal.css') }}\">",
            "js_line_comment": "// https://cdn.jsdelivr.net/npm/x.js\nfunction boot() {}",
            "css_block_comment": "/* background: url(https://cdn.tailwindcss.com/bg.png); */\nbody { color: #fff; }",
            "mixed": "<!-- https://unpkg.com/vue -->\n{# https://cdn.jsdelivr.net #}\n",
        }
        for label, snippet in samples.items():
            with self.subTest(label=label):
                self.assertEqual(remote_loaders(snippet), [], label)

    def test_real_tag_still_counts_when_comments_also_mention_https(self):
        snippet = (
            "<!-- https://unpkg.com/ignored.js -->\n"
            '<script src="https://unpkg.com/real.js"></script>'
        )
        loaders = remote_loaders(snippet)
        self.assertEqual(len(loaders), 1)
        self.assertIn("unpkg.com/real.js", loaders[0]["url"])
        self.assertNotIn("ignored.js", loaders[0]["url"])

    def test_naive_substring_https_is_not_the_oracle(self):
        comment = "<!-- https://unpkg.com/x.js -->"
        self.assertIn("https://", comment)
        self.assertEqual(remote_loaders(comment), [])

    def test_portal_ui_comments_do_not_hide_a_real_cdn_tag(self):
        hits = []
        for root in (PORTAL / "app" / "templates", PORTAL / "app" / "static"):
            for path in _iter_text_files(root):
                text = _read(path)
                if "https://" not in text.lower() and "http://" not in text.lower():
                    # Still parse tags: protocol-relative would not include the substring.
                    pass
                loaders = remote_loaders(text)
                if loaders:
                    hits.append(str(path.relative_to(PORTAL)))
        self.assertEqual(hits, [], hits)


class CbgSec115LockfileHashOmissionTests(unittest.TestCase):
    """Hash omission, comment-only hashes, and range substitution."""

    def test_comment_only_hash_does_not_pin_a_requirement(self):
        text = "Flask==3.1.3  # --hash=sha256:" + ("a" * 64) + "\n"
        problems = lockfile_problems(text)
        self.assertTrue(any("missing sha256 hash" in item for item in problems), problems)

    def test_dropping_all_hashes_from_a_pin_is_detected(self):
        text = "bleach==6.4.0\nFlask==3.1.3 --hash=sha256:" + ("a" * 64) + "\n"
        problems = lockfile_problems(text)
        self.assertTrue(any("bleach" in item for item in problems), problems)

    def test_range_substitution_is_detected(self):
        samples = (
            "flask>=3.0.0,<4",
            "Flask~=3.1.0",
            "bleach @ git+https://github.com/mozilla/bleach",
            "Pillow",
        )
        for spec in samples:
            with self.subTest(spec=spec):
                problems = lockfile_problems(spec + "\n")
                self.assertTrue(problems, spec)

    def test_weak_hash_algorithm_is_detected_even_beside_sha256(self):
        text = (
            "Flask==3.1.3 --hash=sha256:" + ("a" * 64) + " --hash=sha1:" + ("b" * 40) + "\n"
        )
        problems = lockfile_problems(text)
        self.assertTrue(any("weak hash" in item for item in problems), problems)

    def test_w2j_pin_regex_would_miss_range_substitution_r2j_does_not(self):
        """Round-1 helper only inspected `name==version` rows; a range left ≥10 hashed pins green."""
        lock = _read(PORTAL / "requirements-lock.txt")
        mutated = re.sub(r"^Flask==3\.1\.3", "flask>=3.0.0,<4", lock, count=1, flags=re.M)
        self.assertEqual(lockfile_problems(lock), [])
        problems = lockfile_problems(mutated)
        self.assertTrue(any("not an exact pin" in item for item in problems), problems)

    def test_portal_lockfile_every_spec_is_an_exact_hashed_pin(self):
        text = _read(PORTAL / "requirements-lock.txt")
        specs = join_requirement_specs(text)
        self.assertGreaterEqual(len(specs), 10)
        self.assertEqual(lockfile_problems(text), [])
        names = {PIN_RE.match(spec).group("name").lower() for spec in specs}
        for required in ("flask", "werkzeug", "pillow", "sqlalchemy", "pymysql"):
            self.assertIn(required, names)

    def test_engine_flask_requirements_every_spec_is_hashed(self):
        path = ENGINE / "integrations" / "flask-portal" / "requirements.txt"
        self.assertEqual(lockfile_problems(_read(path)), [])

    def test_npm_integrity_empty_and_sha1_are_rejected(self):
        samples = ("", "sha1-deadbeef", "md5-deadbeef")
        for value in samples:
            with self.subTest(value=value):
                self.assertFalse(bool(NPM_INTEGRITY_RE.fullmatch(value)))

    def test_npm_lockfiles_use_sha512_integrity_on_every_non_bundled_package(self):
        for lock_path in (ENGINE / "package-lock.json", SITE / "package-lock.json"):
            with self.subTest(lock=lock_path.name):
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


class CbgSec116CiPinMutationTests(unittest.TestCase):
    """Mutable Actions tags must not creep back; comments are not pins."""

    def test_real_v4_tag_is_unpinned(self):
        samples = (
            "      - uses: actions/checkout@v4\n",
            "      - uses: actions/checkout@v4.2.2\n",
            "        uses: actions/setup-python@v6\n",
            "        uses: actions/setup-node@main\n",
            "        uses: actions/checkout@11d5960\n",
            '        uses: "actions/checkout@v5"\n',
        )
        for snippet in samples:
            with self.subTest(snippet=snippet.strip()):
                self.assertTrue(workflow_unpinned_uses(snippet), snippet)

    def test_comment_only_v4_is_not_a_uses_pin(self):
        snippet = (
            "      # uses: actions/checkout@v4\n"
            "      - uses: actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09  # v5\n"
        )
        self.assertEqual(workflow_unpinned_uses(snippet), [])

    def test_sha_with_trailing_version_comment_stays_pinned(self):
        snippet = "        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262  # v4\n"
        self.assertEqual(workflow_unpinned_uses(snippet), [])

    def test_every_workflow_uses_is_a_full_sha(self):
        workflows = list((PORTAL / ".github" / "workflows").glob("*.yml"))
        workflows += list((ENGINE / ".github" / "workflows").glob("*.yml"))
        self.assertGreaterEqual(len(workflows), 2)
        unpinned = []
        for path in workflows:
            for item in workflow_unpinned_uses(_read(path)):
                unpinned.append(f"{path.name}:{item}")
        self.assertEqual(unpinned, [], unpinned)

    def test_v4_creeping_back_into_verify_yml_would_fail(self):
        text = _read(PORTAL / ".github" / "workflows" / "verify.yml")
        self.assertEqual(workflow_unpinned_uses(text), [])
        mutated = text.replace(
            "actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09  # v5",
            "actions/checkout@v5",
            1,
        )
        self.assertNotEqual(text, mutated)
        self.assertTrue(workflow_unpinned_uses(mutated))


class CbgSec117EngineFontsAndGameHttpsPolicyTests(unittest.TestCase):
    """Engine UI must not regress to Google Fonts. Game HTTPS is policy."""

    def test_comment_only_next_font_google_is_not_a_regression(self):
        snippet = '// import { Inter } from "next/font/google";\nexport default function Root() { return null }\n'
        self.assertEqual(engine_font_hits(snippet), [])

    def test_real_next_font_google_import_is_a_regression(self):
        snippet = 'import { Inter } from "next/font/google";\nconst inter = Inter({ subsets: ["latin"] });\n'
        self.assertTrue(engine_font_hits(snippet))

    def test_engine_shipped_ui_does_not_load_google_fonts(self):
        roots = (
            ENGINE / "app",
            ENGINE / "integrations" / "flask-portal" / "flask_portal_integration" / "templates",
            ENGINE / "integrations" / "flask-portal" / "flask_portal_integration" / "static",
        )
        hits = []
        for root in roots:
            if not root.is_dir():
                continue
            for path in _iter_text_files(root):
                found = engine_font_hits(_read(path))
                if found:
                    hits.append(f"{path.relative_to(ENGINE)}:{found}")
        self.assertEqual(hits, [], hits)

    def test_engine_layout_uses_system_ui_stack(self):
        layout = _read(ENGINE / "app" / "layout.tsx")
        css = _read(ENGINE / "app" / "globals.css")
        self.assertNotIn("next/font/google", layout)
        self.assertNotIn("fonts.googleapis.com", css)
        self.assertIn("ui-sans-serif", css)

    def test_portal_ui_did_not_grow_game_style_https_scripts(self):
        hits = []
        for root in (PORTAL / "app" / "templates", PORTAL / "app" / "static"):
            for path in _iter_text_files(root):
                for item in remote_loaders(_read(path)):
                    hits.append(f"{path.relative_to(PORTAL)}:{item['url']}")
        self.assertEqual(hits, [], hits)

    def test_player_https_script_policy_is_not_copied_onto_portal_csp(self):
        factory = _read(PORTAL / "app" / "factory.py")
        play = _read(PORTAL / "app" / "routes" / "api_play.py")
        self.assertIn("script-src 'self'", factory)
        self.assertNotIn("script-src 'self' https:", factory)
        self.assertIn("allow_remote_https=True", play)
        self.assertIn("script-src 'unsafe-inline' 'self'{remote} 'unsafe-eval'", play)

    def test_git_history_still_blocked_without_dot_git(self):
        git_dir = WORKSPACE / ".git"
        if git_dir.exists():
            self.skipTest(".git present; history scan is unblocked and out of this lane")
        self.assertFalse(git_dir.is_dir())


if __name__ == "__main__":
    unittest.main()
