"""Wave-2 Lane B: HTML/JS encoding, nesting, and parser-differential gauntlet.

Playwright/Chromium is BLOCKED (not a project dependency). html5lib is not
installed. Browser parse is a local heuristic: stdlib html.parser with
convert_charrefs=True, plus CSS-escape decoding. The harness fails a payload
if that heuristic sees a claimed-forbidden construct and validate_* accepts it.
"""
from __future__ import annotations

import io
import json
import os
import sys
import unittest
import zipfile
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "w2b-html-gauntlet-secret-key-32ch")

from app.services.game_validate import (  # noqa: E402
    validate_html_document,
    validate_zip_bytes,
)


CHROMIUM_DIFFERENTIAL_STATUS = (
    "BLOCKED: Playwright/Chromium is not a project dependency; html5lib is not "
    "installed. Heuristic = html.parser + html.unescape/CSS-escape decode."
)


def _doc(inner: str) -> str:
    return "<!doctype html><html><body>" + inner + "</body></html>"


def _zip_bytes(files):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files:
            archive.writestr(name, content)
    return payload.getvalue()


LEGITIMATE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Classroom Quiz</title>
  <link rel="stylesheet" href="styles.css">
  <script type="module" src="game.mjs"></script>
</head>
<body>
  <h1>Classroom Quiz</h1>
  <button onclick="this.textContent='Played'">Play</button>
  <img src="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'><rect width='1' height='1'/></svg>" alt="">
  <svg xmlns="http://www.w3.org/2000/svg"><circle cx="5" cy="5" r="4"></circle></svg>
  <script>document.body.dataset.ready='1'</script>
</body>
</html>
"""


def _rejected(result, *needles):
    if result.get("ok"):
        return False, "accepted"
    blob = " ".join(result.get("errors") or []).lower()
    missing = [n for n in needles if n.lower() not in blob]
    return (not missing), blob


# --- browser heuristic (not the production parser) -------------------------

_HEURISTIC_EMBEDS = {
    "iframe", "object", "embed", "base", "frame", "frameset", "fencedframe", "portal",
}
_HEURISTIC_URL_ATTRS = {
    "href", "src", "poster", "action", "formaction", "cite", "data",
    "xlink:href", "srcset", "ping", "to", "values", "codebase", "background",
}
_HEURISTIC_NAVIGABLE = {"href", "action", "formaction", "xlink:href", "cite", "ping", "to", "values"}
_CSS_ESCAPE_RE = __import__("re").compile(
    r"\\([0-9a-fA-F]{1,6})(?:\r\n|[ \t\r\n\f])?|\\([^\n\r\f])"
)


def _css_decode(text: str) -> str:
    def repl(match):
        hexpart = match.group(1)
        if hexpart:
            try:
                cp = int(hexpart, 16)
            except ValueError:
                return ""
            if 0 < cp <= 0x10FFFF:
                return chr(cp)
            return "\ufffd"
        return match.group(2) or ""
    return _CSS_ESCAPE_RE.sub(repl, text)


def _compact(text: str) -> str:
    return "".join(ch for ch in text if not (ch.isspace() or unicodedata_category_cf(ch)))


def unicodedata_category_cf(ch: str) -> bool:
    import unicodedata
    return unicodedata.category(ch) == "Cf"


def _schemeish(value: str) -> str:
    return _compact(value).lower()


def _url_findings(value: str, *, navigable: bool) -> list[str]:
    findings = []
    compact = _schemeish(value)
    if compact.startswith(("javascript:", "vbscript:", "livescript:")):
        findings.append("javascript:")
    if compact.startswith("data:text/html") or "data:text/html" in compact.replace(" ", ""):
        findings.append("data:text/html")
    if navigable and (
        compact.startswith("data:image/svg+xml")
        or compact.startswith("data:application/xhtml+xml")
        or compact.startswith("data:text/xml")
        or compact.startswith("data:application/xml")
        or compact.startswith("data:text/xsl")
    ):
        findings.append("data-scriptable")
    if compact.startswith("https:"):
        pass
    elif compact.startswith("http:") or compact.startswith("//"):
        findings.append("insecure-remote")
    elif compact.startswith("/") and not compact.startswith("//"):
        findings.append("root-absolute")
    return findings


class _HeuristicParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.findings = []
        self._mode = None
        self._buf = []

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_starttag(self, tag, attrs):
        local = (tag or "").lower().rsplit(":", 1)[-1]
        if local in _HEURISTIC_EMBEDS:
            self.findings.append(local)
        attrs_d = {(k or "").lower(): (v or "") for k, v in attrs}
        equiv = "".join(ch for ch in attrs_d.get("http-equiv", "") if not ch.isspace()).lower()
        if local == "meta" and equiv == "refresh":
            self.findings.append("refresh")
        if local == "script" and attrs_d.get("type", "").strip().lower() == "importmap":
            self._mode = "importmap"
            self._buf = []
        elif local == "style":
            self._mode = "style"
            self._buf = []
        else:
            self._mode = None
        for name, value in attrs_d.items():
            lname = name.lower()
            if lname == "style":
                decoded = _css_decode(value)
                self.findings.extend(_url_findings(decoded, navigable=False))
                if "javascript:" in _compact(decoded).lower():
                    self.findings.append("javascript:")
                continue
            if lname == "srcset":
                for part in value.split(","):
                    url = part.strip().split(" ", 1)[0] if part.strip() else ""
                    self.findings.extend(_url_findings(url, navigable=False))
                continue
            if lname in _HEURISTIC_URL_ATTRS or lname.endswith(":href"):
                navigable = lname in _HEURISTIC_NAVIGABLE or lname.endswith(":href")
                self.findings.extend(_url_findings(value, navigable=navigable))

    def handle_data(self, data):
        if self._mode:
            self._buf.append(data)

    def handle_endtag(self, tag):
        payload = "".join(self._buf)
        self._buf = []
        mode, self._mode = self._mode, None
        if mode == "importmap":
            try:
                obj = json.loads(payload)
            except json.JSONDecodeError:
                obj = payload
            strings = []
            _walk_strings(obj, strings)
            for item in strings:
                self.findings.extend(_url_findings(item, navigable=True))
        elif mode == "style":
            decoded = _css_decode(payload)
            if "javascript:" in _compact(decoded).lower():
                self.findings.append("javascript:")
            for token in __import__("re").findall(r"url\s*\(\s*[\"']?([^)\"']+)", decoded, __import__("re").I):
                self.findings.extend(_url_findings(token, navigable=False))


def _walk_strings(obj, out):
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, dict):
        for value in obj.values():
            _walk_strings(value, out)
    elif isinstance(obj, list):
        for value in obj:
            _walk_strings(value, out)


def browser_heuristic_findings(html: str) -> list[str]:
    parser = _HeuristicParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        pass
    # unique, stable
    return list(dict.fromkeys(parser.findings))


POLICY_FINDINGS = {
    "iframe", "object", "embed", "base", "frame", "frameset", "fencedframe",
    "portal", "refresh", "javascript:", "data:text/html", "data-scriptable",
    "insecure-remote", "root-absolute",
}


class ChromiumBlockTests(unittest.TestCase):
    def test_chromium_and_html5lib_are_blocked_with_reason(self):
        self.assertIn("BLOCKED", CHROMIUM_DIFFERENTIAL_STATUS)
        with self.assertRaises(ModuleNotFoundError):
            __import__("html5lib")


class DifferentialHarnessTests(unittest.TestCase):
    """Server validator must reject every construct the browser heuristic sees."""

    CORPUS = {
        "js_plain": _doc('<a href="javascript:alert(1)">x</a>'),
        "js_entity_colon": _doc('<a href="javascript&#58;alert(1)">x</a>'),
        "js_tab_in_scheme": _doc('<a href="java\tscript:alert(1)">x</a>'),
        "js_entity_tab": _doc('<a href="java&#9;script:alert(1)">x</a>'),
        "refresh_plain": _doc('<meta http-equiv="refresh" content="0;url=https://evil.example/">'),
        "refresh_entity": _doc('<meta http-equiv="&#114;efresh" content="0;url=https://evil.example/">'),
        "refresh_entity_all": _doc(
            '<meta http-equiv="&#114;&#101;&#102;&#114;&#101;&#115;&#104;" '
            'content="0;url=https://evil.example/">'
        ),
        "refresh_leading_space": _doc('<meta http-equiv=" refresh" content="0;url=https://evil.example/">'),
        "refresh_entity_eq": _doc('<meta http-equiv&#61;refresh content="0;url=https://evil.example/">'),
        "iframe": _doc('<iframe src="https://evil.example/"></iframe>'),
        "frame": _doc('<frameset><frame src="https://evil.example/"></frameset>'),
        "fencedframe": _doc('<fencedframe src="https://evil.example/"></fencedframe>'),
        "portal": _doc('<portal src="https://evil.example/"></portal>'),
        "http_entity_src": _doc('<script src="&#104;&#116;&#116;&#112;://evil.example/x.js"></script>'),
        "http_entity_slashes": _doc('<script src="http:&#47;&#47;evil.example/x.js"></script>'),
        "proto_rel_entity": _doc('<script src="&#47;&#47;evil.example/x.js"></script>'),
        "root_abs_entity": _doc('<script src="&#47;dashboard"></script>'),
        "importmap_http": _doc('<script type="importmap">{"imports":{"x":"http://evil.example/x.js"}}</script>'),
        "importmap_proto": _doc('<script type="importmap">{"imports":{"x":"//evil.example/x.js"}}</script>'),
        "data_html": _doc('<a href="data:text/html,<script>alert(1)</script>">x</a>'),
        "data_svg_nav": _doc(
            "<a href=\"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'>"
            "<script>alert(1)</script></svg>\">x</a>"
        ),
        "data_xhtml_nav": _doc('<a href="data:application/xhtml+xml,<script>alert(1)</script>">x</a>'),
        "form_http": _doc('<form action="http://evil.example/"><button>go</button></form>'),
        "formaction_entity": _doc('<form><button formaction="&#104;&#116;&#116;&#112;://evil.example/">x</button></form>'),
        "style_attr_http": _doc('<div style="background:url(&#104;&#116;&#116;&#112;://evil.example/x.png)">x</div>'),
        "css_unicode_js": _doc(r'<div style="background:url(\6a\61\76\61\73\63\72\69\70\74:alert(1))">x</div>'),
        "base": _doc('<base href="https://evil.example/">'),
        "svg_use_js": _doc('<svg><use href="javascript:alert(1)"></use></svg>'),
        "legit_xmlns": _doc('<svg xmlns="http://www.w3.org/2000/svg"><circle cx="1" cy="1" r="1"/></svg>'),
        "legit_onclick": _doc('<button onclick="this.textContent=\'Played\'">Play</button>'),
        "legit_svg_img": _doc(
            "<img src=\"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'></svg>\" alt=\"\">"
        ),
        "legit_https": _doc('<script src="https://cdn.example/game.js"></script>'),
    }

    def test_heuristic_hits_are_rejected_by_server(self):
        for label, html in self.CORPUS.items():
            with self.subTest(label=label):
                heuristic = [item for item in browser_heuristic_findings(html) if item in POLICY_FINDINGS]
                result = validate_html_document(html)
                if heuristic:
                    self.assertFalse(
                        result["ok"],
                        f"{label}: heuristic {heuristic} but server accepted {result}",
                    )

    def test_legitimate_samples_are_not_flagged_as_forbidden(self):
        for label in ("legit_xmlns", "legit_onclick", "legit_svg_img", "legit_https"):
            with self.subTest(label=label):
                html = self.CORPUS[label]
                heuristic = [item for item in browser_heuristic_findings(html) if item in POLICY_FINDINGS]
                self.assertEqual(heuristic, [], label)
                result = validate_html_document(html)
                self.assertTrue(result["ok"], result)


class CbgSec013RemoteEncodingTests(unittest.TestCase):
    """Entity/whitespace encodings of http://, //, and / bypass raw-text URL scans."""

    def test_entity_encoded_http_src_is_rejected(self):
        html = _doc('<script src="&#104;&#116;&#116;&#112;://evil.example/x.js"></script>')
        ok, blob = _rejected(validate_html_document(html), "remote")
        self.assertTrue(ok, blob)

    def test_mutations_of_encoded_remote_urls_are_rejected(self):
        samples = {
            "hex_slashes": _doc('<script src="http:&#x2f;&#x2f;evil.example/x.js"></script>'),
            "img_partial": _doc('<img src="&#104;ttp://evil.example/x.png">'),
            "srcset": _doc('<img srcset="&#104;&#116;&#116;&#112;://evil.example/x.png 1x">'),
            "proto_rel": _doc('<link rel="stylesheet" href="&#47;&#47;evil.example/x.css">'),
            "root_abs": _doc('<script src="&#47;dashboard"></script>'),
            "formaction": _doc('<form><button formaction="&#104;&#116;&#116;&#112;://evil.example/">x</button></form>'),
            "style_attr": _doc('<div style="background:url(&#104;&#116;&#116;&#112;://evil.example/x.png)">x</div>'),
            "http_split_ws": _doc('<a href="http:\n//evil.example/">x</a>'),
            "srcset_second": _doc('<img src="ok.png" srcset="ok.png 1x, &#47;&#47;evil.example/x.png 2x">'),
            "style_tag_css_unicode": _doc(
                r'<style>body{background:url(\68\74\74\70\3a\2f\2fevil.example/x.png)}</style>'
            ),
            "ping": _doc('<a ping="&#104;&#116;&#116;&#112;://evil.example/p" href="next.html">x</a>'),
        }
        for label, html in samples.items():
            with self.subTest(label=label):
                result = validate_html_document(html)
                self.assertFalse(result["ok"], (label, result))
                blob = " ".join(result["errors"]).lower()
                self.assertTrue("remote" in blob or "relative" in blob, (label, result["errors"]))

    def test_svg_zip_entity_http_is_rejected(self):
        payload = _zip_bytes([
            ("index.html", _doc("<img src='icon.svg'>")),
            (
                "icon.svg",
                "<svg xmlns='http://www.w3.org/2000/svg'>"
                "<image href='&#104;&#116;&#116;&#112;://evil.example/x.png'></image></svg>",
            ),
        ])
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)

    def test_css_unicode_http_in_zip_is_rejected(self):
        payload = _zip_bytes([
            ("index.html", _doc("<link rel='stylesheet' href='x.css'>")),
            ("x.css", r"body{background:url(\68\74\74\70\3a\2f\2fevil.example/x.png)}"),
        ])
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)

    def test_svg_namespace_http_is_still_accepted(self):
        result = validate_html_document(
            _doc('<svg xmlns="http://www.w3.org/2000/svg"><circle cx="1" cy="1" r="1"/></svg>')
        )
        self.assertTrue(result["ok"], result)


class CbgSec014MetaRefreshEncodingTests(unittest.TestCase):
    def test_entity_encoded_refresh_is_rejected(self):
        html = _doc('<meta http-equiv="&#114;efresh" content="0;url=https://evil.example/">')
        ok, blob = _rejected(validate_html_document(html), "redirect")
        self.assertTrue(ok, blob)

    def test_mutations_of_encoded_refresh_are_rejected(self):
        samples = {
            "all_entities": _doc(
                '<meta http-equiv="&#114;&#101;&#102;&#114;&#101;&#115;&#104;" '
                'content="0;url=https://evil.example/">'
            ),
            "hex": _doc('<meta http-equiv="&#x72;efresh" content="0;url=https://evil.example/">'),
            "mixed": _doc('<meta http-equiv="re&#102;resh" content="0;url=https://evil.example/">'),
            "leading_space": _doc('<meta http-equiv=" refresh" content="0;url=https://evil.example/">'),
            "leading_tab": _doc('<meta http-equiv="\trefresh" content="0;url=https://evil.example/">'),
            "nbsp": _doc('<meta http-equiv="&nbsp;refresh" content="0;url=https://evil.example/">'),
            "entity_equals": _doc('<meta http-equiv&#61;refresh content="0;url=https://evil.example/">'),
            "content_first_entity": _doc(
                '<meta content="0;url=https://evil.example/" http-equiv="&#114;efresh">'
            ),
            "double_entity": _doc(
                '<meta http-equiv="&amp;#114;efresh" content="0;url=https://evil.example/">'
            ),
            "noscript": _doc(
                '<noscript><meta http-equiv="&#114;efresh" content="0;url=https://evil.example/"></noscript>'
            ),
        }
        for label, html in samples.items():
            with self.subTest(label=label):
                result = validate_html_document(html)
                self.assertFalse(result["ok"], (label, result))
                self.assertTrue(
                    any("redirect" in item.lower() for item in result["errors"]),
                    (label, result["errors"]),
                )

    def test_zip_html_entity_refresh_is_rejected(self):
        payload = _zip_bytes([
            (
                "index.html",
                '<!doctype html><html><head><meta http-equiv="&#114;efresh" '
                'content="0;url=https://evil.example/"></head></html>',
            ),
        ])
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)


class CbgSec015NestedBrowsingContextTests(unittest.TestCase):
    def test_frame_is_rejected(self):
        html = _doc('<frameset><frame src="https://evil.example/"></frameset>')
        result = validate_html_document(html)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any("frame" in item.lower() for item in result["errors"]), result["errors"])

    def test_mutations_of_nested_contexts_are_rejected(self):
        samples = {
            "frameset_only": "<!doctype html><frameset cols='*'><frame src='about:blank'></frameset>",
            "fencedframe": _doc('<fencedframe src="https://evil.example/"></fencedframe>'),
            "portal": _doc('<portal src="https://evil.example/"></portal>'),
            "FRAME": _doc("<FRAME src='https://evil.example/'></FRAME>"),
            "prefixed": _doc('<html:iframe xmlns:html="http://www.w3.org/1999/xhtml" src="https://evil.example/"></html:iframe>'),
            "svg_foreign_frame": _doc(
                "<svg><foreignObject><frame src='https://evil.example/'></frame></foreignObject></svg>"
            ),
            "prefixed_object": _doc('<foo:object data="https://evil.example/"></foo:object>'),
            "fenced_entity_src": _doc(
                '<fencedframe src="&#104;&#116;&#116;&#112;://evil.example/"></fencedframe>'
            ),
        }
        for label, html in samples.items():
            with self.subTest(label=label):
                result = validate_html_document(html)
                self.assertFalse(result["ok"], (label, result))


class CbgSec016ImportMapRemoteTests(unittest.TestCase):
    def test_importmap_http_is_rejected(self):
        html = _doc('<script type="importmap">{"imports":{"x":"http://evil.example/x.js"}}</script>')
        ok, blob = _rejected(validate_html_document(html), "remote")
        self.assertTrue(ok, blob)

    def test_mutations_of_import_maps_are_rejected(self):
        samples = {
            "proto_rel": _doc('<script type="importmap">{"imports":{"x":"//evil.example/x.js"}}</script>'),
            "scopes": _doc(
                '<script type="importmap">{"imports":{},"scopes":{"/":{"x":"http://evil.example/x.js"}}}</script>'
            ),
            "type_single_quotes": _doc("<script type='importmap'>{\"imports\":{\"x\":\"http://evil.example/x.js\"}}</script>"),
            "integrity_http": _doc(
                '<script type="importmap">{"imports":{"x":"http://evil.example/x.js"},'
                '"integrity":{"http://evil.example/x.js":"sha256-abc"}}</script>'
            ),
            "type_upper": _doc(
                '<script type="IMPORTMAP">{"imports":{"x":"//evil.example/x.js"}}</script>'
            ),
            "html_comment": _doc(
                '<script type="importmap"><!--{"imports":{"x":"http://evil.example/x.js"}}--></script>'
            ),
            "scopes_http": _doc(
                '<script type="importmap">{"scopes":{"/":{"x":"http://evil.example/x.js"}}}</script>'
            ),
        }
        for label, html in samples.items():
            with self.subTest(label=label):
                result = validate_html_document(html)
                self.assertFalse(result["ok"], (label, result))

    def test_json_importmap_member_http_is_rejected(self):
        payload = _zip_bytes([
            ("index.html", _doc("<script type='importmap' src='importmap.json'></script>")),
            ("importmap.json", '{"imports":{"x":"http://evil.example/x.js"}}'),
        ])
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)

    def test_relative_importmap_is_accepted(self):
        html = _doc('<script type="importmap">{"imports":{"x":"./engine.js"}}</script>')
        result = validate_html_document(html)
        self.assertTrue(result["ok"], result)

    def test_importmap_scope_prefixes_are_not_root_absolute_urls(self):
        samples = {
            "slash": _doc(
                '<script type="importmap">{"imports":{"x":"./e.js"},"scopes":{"/":{"y":"./y.js"}}}</script>'
            ),
            "js_prefix": _doc(
                '<script type="importmap">{"imports":{},"scopes":{"/js/":{"./mod":"./mod.js"}}}</script>'
            ),
        }
        for label, html in samples.items():
            with self.subTest(label=label):
                result = validate_html_document(html)
                self.assertTrue(result["ok"], (label, result))

    def test_non_importmap_json_may_mention_http_in_strings(self):
        payload = _zip_bytes([
            ("index.html", _doc("<script src='game.js'></script>")),
            ("data.json", '{"questions":["see http://example.com/docs"]}'),
            ("game.js", "export function boot(){}"),
        ])
        result = validate_zip_bytes(payload)
        self.assertTrue(result["ok"], result)


class CbgSec017ScriptableDataUrlTests(unittest.TestCase):
    def test_navigable_svg_data_url_is_rejected(self):
        html = _doc(
            "<a href=\"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'>"
            "<script>alert(1)</script></svg>\">x</a>"
        )
        result = validate_html_document(html)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any("data:" in item.lower() for item in result["errors"]), result["errors"])

    def test_mutations_of_scriptable_data_urls_are_rejected(self):
        samples = {
            "xhtml": _doc('<a href="data:application/xhtml+xml,<script>alert(1)</script>">x</a>'),
            "xml": _doc('<area href="data:text/xml,<script>alert(1)</script>">'),
            "svg_charset": _doc('<a href="data:image/svg+xml;charset=utf-8,<svg></svg>">x</a>'),
            "svg_base64": _doc(
                '<a href="data:image/svg+xml;base64,PHN2Zz48c2NyaXB0PmFsZXJ0KDEpPC9zY3JpcHQ+PC9zdmc+">x</a>'
            ),
            "use_xlink": _doc(
                "<svg xmlns:xlink='http://www.w3.org/1999/xlink'>"
                "<use xlink:href='data:image/svg+xml,<svg></svg>'></use></svg>"
            ),
            "form_action_svg": _doc('<form action="data:image/svg+xml,<svg></svg>"><button>x</button></form>'),
            "upper_mime": _doc('<a href="DATA:IMAGE/SVG+XML,<svg></svg>">x</a>'),
            "xsl": _doc('<a href="data:text/xsl,<xsl></xsl>">x</a>'),
            "last_letter_entity": _doc('<a href="javascrip&#116;:alert(1)">x</a>'),
            "svg_set": _doc('<svg><set attributeName="href" to="javascript:alert(1)"></set></svg>'),
        }
        for label, html in samples.items():
            with self.subTest(label=label):
                result = validate_html_document(html)
                self.assertFalse(result["ok"], (label, result))

    def test_img_svg_data_url_is_accepted(self):
        html = _doc(
            "<img src=\"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'></svg>\" alt=\"\">"
        )
        result = validate_html_document(html)
        self.assertTrue(result["ok"], result)

    def test_css_unicode_javascript_is_rejected(self):
        html = _doc(r'<div style="background:url(\6a\61\76\61\73\63\72\69\70\74:alert(1))">x</div>')
        result = validate_html_document(html)
        self.assertFalse(result["ok"], result)
        payload = _zip_bytes([
            ("index.html", _doc("<link rel='stylesheet' href='x.css'>")),
            ("x.css", r"body{background:url(\6a avascript:alert(1))}"),
        ])
        zip_result = validate_zip_bytes(payload)
        self.assertFalse(zip_result["ok"], zip_result)

    def test_css_data_html_url_is_rejected_but_svg_background_is_not(self):
        html = _doc('<div style="background:url(data:text/html,x)">x</div>')
        result = validate_html_document(html)
        self.assertFalse(result["ok"], result)
        svg_bg = _zip_bytes([
            ("index.html", _doc("<link rel='stylesheet' href='x.css'>")),
            (
                "x.css",
                "body{background:url(\"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'></svg>\")}",
            ),
        ])
        self.assertTrue(validate_zip_bytes(svg_bg)["ok"], validate_zip_bytes(svg_bg))


class WhitespaceSchemeAndFetchPinTests(unittest.TestCase):
    def test_whitespace_smuggled_javascript_scheme_is_rejected(self):
        samples = {
            "tab": _doc('<a href="java\tscript:alert(1)">x</a>'),
            "newline": _doc('<a href="java\nscript:alert(1)">x</a>'),
            "entity_tab": _doc('<a href="java&#9;script:alert(1)">x</a>'),
            "named_tab": _doc('<a href="java&Tab;script:alert(1)">x</a>'),
            "nbsp": _doc('<a href="java\xa0script:alert(1)">x</a>'),
            "zwsp": _doc('<a href="java\u200bscript:alert(1)">x</a>'),
        }
        for label, html in samples.items():
            with self.subTest(label=label):
                result = validate_html_document(html)
                self.assertFalse(result["ok"], (label, result))
                self.assertTrue(
                    any("javascript:" in item.lower() for item in result["errors"]),
                    (label, result["errors"]),
                )

    def test_entity_encoded_socket_stays_refused_and_fetch_warns(self):
        socket = validate_html_document(_doc('<button onclick="new &#87;ebSocket(&#39;wss://evil.example&#39;)">x</button>'))
        self.assertFalse(socket["ok"], socket)
        self.assertTrue(any("remote" in item.lower() for item in socket["errors"]))
        fetch = validate_html_document(_doc('<button onclick="&#102;etch(&#39;https://evil.example&#39;)">x</button>'))
        self.assertTrue(fetch["ok"], fetch)
        self.assertTrue(any("network code" in item.lower() for item in fetch["warnings"]))


class LegitimateGameStillAcceptedTests(unittest.TestCase):
    def test_inline_classroom_game_is_accepted(self):
        result = validate_html_document(LEGITIMATE_HTML)
        self.assertTrue(result["ok"], result)

    def test_wave1_encoded_javascript_still_rejected(self):
        html = _doc('<a href="javascript&#58;alert(1)">x</a>')
        result = validate_html_document(html)
        self.assertFalse(result["ok"], result)


if __name__ == "__main__":
    unittest.main()
