"""The faster single-HTML check gives the same answers and stays within budget.

Every shortcut in game_validate.py is compared with the plain rule it replaces:
the fold tables with the per-character rule for every code point, _Scan with
pattern.search/finditer, the group pre-checks with the rules themselves, and the
base64 shortening with a check that reads the whole payload. Then two synthetic
50 MiB pages must be checked within a time and memory budget (the old checker
took 29-127 s and 0.6-1.1 GB on a developer Mac).
"""
import json
import os
import random
import re
import statistics
import subprocess
import sys
import textwrap
import time
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024
ALL_CHARS = "".join(map(chr, range(0x110000)))
B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


def gv():
    from app.services import game_validate
    return game_validate


# Fragments that make each rule match, nearly match, or hide behind spelling.
FRAGMENTS = [
    "fetch(", "FETCH (", "fetch", "new XMLHttpRequest()", "XMLHttpRequest", "new WebSocket(",
    "WebSocket", "EventSource", "webkitRTCPeerConnection", "WebTransport", "navigator.sendBeacon(",
    "axios.get(", "axios (", "$.ajax(", "jQuery . getJSON (", "import('https://x.js')",
    "import(\"//x.js\")", "import x from 'https://y.js'", "import {a}\nfrom \"//y.js\"", "import '/z.js'",
    "location.href = 'http://x'", "location = \"//x\"", "window.open(", "open (", "top.location",
    "parent . location", "target='_top'", "target=_parent", "url(//x)", "url( 'http://x' )", "url(/a.png)",
    "@import '//x.css'", "@import url(https://x.css)", "src=\"//x\"", "SRC = '/x'", "href=http://x",
    "poster=\"https://x\"", "xml:base='/'", "action=//x", "formaction=\"/f\"", "srcset=\"a.png 1x, //b 2x\"",
    "imagesrcset='/a 1x'", "srcset=\"data:image/png;base64,/9j/4A 1x\"", "javascript:", "JaVaScRiPt:",
    "javascript&#58;", "vbscript&colon;", "livescript:", "data:text/html,x", "data: text / html",
    "data:application/javascript,", "data:text/javascript1.5,", "data=x", "to=\"//x\"", "values='/v'",
    "cite=http://x", "ping=\"/p /q\"", "archive='a.jar,//b'", "codebase=//c", "dynsrc=/d", "lowsrc=//l",
    "background=\"/bg.png\"", "xlink:href='javascript:x'", "AKIAABCDEFGHIJKLMNOP", "AKIA12345678",
    "AIza" + "Z" * 35, "sk-" + "a" * 25, "-----BEGIN RSA PRIVATE KEY-----", "<iframe", "<x:iframe",
    "< frameset", "<frameset>", "<object ", "<EMBED>", "<base>", "<frame>", "<fencedframe>", "<svg:portal>",
    "<meta http-equiv=refresh>", "<meta content='0;url=//x'>", "data:image/svg+xml,", "import('/m.js')",
    "srcset='https://x 1x'",
    # re.IGNORECASE also accepts these spellings of i, s and k.
    "\u0131mport x from '//y'", "\u0130MPORT('//x')", "java\u017fcript:", "Xmlhttpreque\u017ft", "webKit\u212aRTC",
    "\u212axios(", "fa\u017ft", "datA:text/html", "\u017frc='/x'", "loca\u0131ion",
]
FILLER = ["planet ", "ocean ", "data ", "to ", "src ", "new ", "image ", "window ", "top ", "\n", "\t",
          "/", "(", ".", "=", ":", "'", "\"", "<p>", "</p>", "&amp;", "&#58;", "\u200b", "\u00ad", "\u017f", "\u0131"]


def mixed_text(rng, size, fragments=6):
    parts = []
    total = 0
    while total < size:
        piece = rng.choice(FILLER) * rng.randint(1, 40)
        parts.append(piece)
        total += len(piece)
    for _ in range(fragments):
        parts.insert(rng.randrange(len(parts) + 1), rng.choice(FRAGMENTS))
    return "".join(parts)


def dense_text(rng, size):
    """Start words followed by what their rules need, more than one per 64 characters."""
    words = ["data:", "src=", "to =", "new ", "values=", "window.", "top.", "parent.", "url(", "import(",
             "fetch(", "href=", "target=", "javascript:", "$."]
    return "".join(rng.choice(words) + " " for _ in range(size // 6)) + rng.choice(FRAGMENTS)


class FoldTableTests(unittest.TestCase):
    def test_fold_tables_match_the_per_character_rule_for_every_code_point(self):
        v = gv()
        for spaces in (False, True):
            with self.subTest(spaces=spaces):
                expected = "".join(ch for ch in ALL_CHARS if not v._fold_rule(ch, spaces=spaces))
                self.assertEqual(v._strip_fold_chars(ALL_CHARS, spaces=spaces), expected)
                ascii_part = ALL_CHARS[:128]
                self.assertEqual(v._strip_fold_chars(ascii_part, spaces=spaces),
                                 "".join(ch for ch in ascii_part if not v._fold_rule(ch, spaces=spaces)))

    def test_fold_rule_is_the_reviewed_rule(self):
        v = gv()
        for ch in ("a", " ", "\t", "\u200b", "\u0301", "\ud800", "\U000e0001", "\u3000", "\u00a0", "國"):
            for spaces in (False, True):
                reviewed = (spaces and ch.isspace()) or unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Mn", "Me"}
                self.assertEqual(v._fold_rule(ch, spaces=spaces), reviewed)

    def test_random_mixed_text_folds_like_the_per_character_rule(self):
        v = gv()
        rng = random.Random(7)
        pool = ALL_CHARS[:0x3000] + "\U0001f600\U000e0020\U000e0100\U0001d167"
        for _ in range(200):
            text = "".join(rng.choice(pool) for _ in range(rng.randint(0, 300)))
            for spaces in (False, True):
                self.assertEqual(v._strip_fold_chars(text, spaces=spaces),
                                 "".join(ch for ch in text if not v._fold_rule(ch, spaces=spaces)))


class PieceTests(unittest.TestCase):
    """Large non-ASCII text is folded, normalised and lowered in pieces with the same result."""

    POOL = ("abc <p>=:/ \n\t&;" + "ẹ́́̈​ 　…–Ａ，"
            "。國語ﬁ각가ΣσİıſK"
            "ẞß\U0001f600\U0001d400\ud800\U000e0041")

    def strings(self, seed, count=400):
        rng = random.Random(seed)
        return ["".join(rng.choice(self.POOL) for _ in range(rng.randint(0, 200))) for _ in range(count)]

    def test_pieces_fold_like_the_whole(self):
        v = gv()
        with mock.patch.object(v, "_PIECE_CHARS", 7):
            for text in self.strings(51):
                for spaces in (False, True):
                    self.assertEqual(v._strip_fold_chars(text, spaces=spaces),
                                     "".join(ch for ch in text if not v._fold_rule(ch, spaces=spaces)))

    def test_pieces_normalise_like_the_whole(self):
        v = gv()
        for size in (3, 8, 64):
            with mock.patch.object(v, "_PIECE_CHARS", size):
                for text in self.strings(52 + size):
                    self.assertEqual(v._nfkc_safe(text), unicodedata.normalize("NFKC", text), repr(text))

    def test_pieces_lower_ascii_letters_like_the_whole(self):
        v = gv()
        with mock.patch.object(v, "_PIECE_CHARS", 5):
            for text in self.strings(53):
                pieces, whole = v._lowered(text), text.lower()
                self.assertEqual(len(pieces), len(whole))
                self.assertEqual(pieces.replace("ς", "σ"), whole.replace("ς", "σ"))


class AnchorCaseTests(unittest.TestCase):
    def test_every_ignorecase_spelling_of_an_ascii_letter_becomes_that_letter(self):
        v = gv()
        self.assertEqual(len(v._anchor_case(ALL_CHARS)), len(ALL_CHARS))
        for letter in "abcdefghijklmnopqrstuvwxyz":
            spellings = re.compile(letter, re.I).findall(ALL_CHARS)
            self.assertGreaterEqual(len(spellings), 2)
            for spelling in spellings:
                self.assertEqual(v._anchor_case(spelling), letter, hex(ord(spelling)))


class ScanEquivalenceTests(unittest.TestCase):
    """_Scan, _search and _finditer equal the plain regex for every listed rule."""

    def rules(self):
        v = gv()
        return sorted(set(v._ANCHORS) | set(v._NEEDS), key=lambda pattern: pattern.pattern)

    def assert_same(self, pattern, text, scan):
        v = gv()
        expected = pattern.search(text) is not None
        self.assertEqual(scan.search(pattern), expected, pattern.pattern)
        self.assertEqual(v._search(pattern, text), expected, pattern.pattern)
        spans = [match.span() for match in pattern.finditer(text)]
        self.assertEqual([match.span() for match in scan.finditer(pattern)], spans, pattern.pattern)
        self.assertEqual([match.span() for match in v._finditer(pattern, text)], spans, pattern.pattern)

    def test_large_texts_with_rare_anchor_words(self):
        v = gv()
        rng = random.Random(11)
        for _ in range(12):
            text = mixed_text(rng, rng.choice([70_000, 100_000]), fragments=rng.randint(0, 12))
            scan = v._Scan(text)
            for pattern in self.rules():
                self.assert_same(pattern, text, scan)

    def test_large_texts_with_dense_anchor_words_use_the_plain_regex(self):
        v = gv()
        rng = random.Random(12)
        for _ in range(4):
            text = dense_text(rng, 80_000)
            scan = v._Scan(text)
            self.assertIsNone(scan._start_lists(v._URL_ATTR_RE))
            for pattern in self.rules():
                self.assert_same(pattern, text, scan)

    def test_small_texts(self):
        v = gv()
        rng = random.Random(13)
        for _ in range(400):
            text = mixed_text(rng, rng.randint(0, 120), fragments=rng.randint(0, 3))
            scan = v._Scan(text)
            for pattern in self.rules():
                self.assert_same(pattern, text, scan)

    def test_every_listed_rule_matches_somewhere_in_the_fragments(self):
        # Guards the tests above: each rule is exercised by at least one fragment.
        text = "\n".join(FRAGMENTS)
        unmatched = [pattern.pattern for pattern in self.rules() if not pattern.search(text)]
        self.assertEqual(unmatched, [])


class GroupShortcutTests(unittest.TestCase):
    def test_short_remote_findings_equal_each_rule(self):
        v = gv()
        rng = random.Random(21)
        texts = [mixed_text(rng, rng.randint(0, 80), fragments=rng.randint(0, 3)) for _ in range(1500)]
        texts += FRAGMENTS
        for text in texts:
            errors = []
            if any(pattern.search(text) for pattern in v.INSECURE_REMOTE_REFERENCE):
                errors.append(v.HTTP_REMOTE_MSG)
            if any(pattern.search(text) for pattern in v.ROOT_ABSOLUTE_REFERENCE):
                errors.append(v.ROOT_ABSOLUTE_MSG)
            if any(pattern.search(text) for pattern in v.REMOTE_NETWORK_CALL):
                errors.append(v.NETWORK_CALL_MSG)
            warns = 1 if any(pattern.search(text) for pattern in v.REMOTE_HTTPS_REFERENCE) else 0
            found, warnings = v._remote_findings_short(text)
            self.assertEqual(found, errors, text)
            self.assertEqual(len(warnings), warns, text)
            self.assertEqual(v._network_possible(text) or not any(
                pattern.search(text) for pattern in v.REMOTE_NETWORK_CALL), True, text)

    def test_plain_attribute_values_equal_the_full_attribute_checks(self):
        v = gv()
        rng = random.Random(23)
        names = ["class", "id", "data-id", "src", "href", "srcset", "ping", "archive", "action",
                 "formaction", "xlink:href", "xml:base", "poster", "to", "values", "onclick", "content"]
        words = ["XMLHttpRequest", "xml http request", "RTCPeerConnection", "rtc peer connection",
                 "WebTransport", "web transport", "webtransports", "card", "12345", "a_b-c", " ", "-"]
        for _ in range(3000):
            value = "".join(rng.choice(words) for _ in range(rng.randint(0, 4)))
            value += "".join(rng.choice("Ab9 _-") for _ in range(rng.randint(0, 6)))
            name = rng.choice(names)
            self.assertTrue(v._PLAIN_VALUE_RE.fullmatch(value), value)
            self.assertEqual(v._attribute_errors(name, value), v._attribute_errors_checked(name, value),
                             (name, value))

    def test_plain_ascii_shortcuts_equal_the_full_url_checks(self):
        v = gv()
        rng = random.Random(22)
        values = ["", "img/a.png", "/abs.png", "//cdn/x.js", "  /x", "#top", "?q=1", "a b\tc",
                  "page.html?x=/y", "\x00/x", "/" * 3, "data", "javascript", "srcset"]
        values += ["".join(rng.choice("ab/ ._-?#=\t\n0") for _ in range(rng.randint(1, 20))) for _ in range(500)]
        for value in values:
            self.assertTrue(v._plain_ascii(value) or not value.isascii() or ":" in value or "&" in value)
            with mock.patch.object(v, "_plain_ascii", lambda text: False):
                full = {navigable: v._decoded_url_errors(value, navigable=navigable) for navigable in (False, True)}
                full_protocol = v._script_protocol_errors(value)
            for navigable in (False, True):
                self.assertEqual(v._decoded_url_errors(value, navigable=navigable), full[navigable], repr(value))
            self.assertEqual(v._script_protocol_errors(value), full_protocol, repr(value))


def base64_page(rng):
    """A page whose payloads hide rule words, "//" and secrets inside long base64 runs."""
    plants = ["XMLHttpRequest", "+XMLHttpRequest/", "//", "+//", "///", "fetch", "/fetch+", "WebSocket",
              "EventSource", "WebTransport", "RTCPeerConnection", "AKIAABCDEFGHIJKLMNOP",
              "+AIza" + "Q" * 34 + "/", "javascript", "onclick"]
    parts = ["<!doctype html><html><body>"]
    for _ in range(rng.randint(1, 4)):
        run = [rng.choice(B64) for _ in range(rng.choice([1023, 1024, 1500, 6000]))]
        run = "".join(run)
        for word in rng.sample(plants, rng.randint(0, 3)):
            at = rng.randrange(0, len(run) - len(word))
            run = run[:at] + word + run[at + len(word):]
        head = rng.choice(["data:image/png;base64,", "data:x;BASE64,", ";base64,"])
        tail = rng.choice(["", "==", ":", "javascript:", "//x", " 1x", ")", "\"", "&lt;", ":iframe>", "("])
        wrap = rng.choice(["<img src=\"{}\">", "<img srcset=\"{} 1x, a.png 2x\">", "{}",
                           "<div style=\"background:image-set('{}' 1x)\">", "<script>var a='{}'</script>",
                           "<meta http-equiv=refresh content=\"{}\">", "<x a{}>", "<a href=\"{}\">", "&lt{}"])
        parts.append(wrap.format(head + run + tail))
        parts.append(rng.choice(["\n", " ", "", "<p>x</p>"]))
    parts.append("<script>go()</script></body></html>")
    return "".join(parts)


class Base64CollapseTests(unittest.TestCase):
    def test_collapsing_payloads_never_changes_a_result(self):
        v = gv()
        rng = random.Random(31)
        for index in range(200):
            page = base64_page(rng)
            fast = v.validate_html_document(page)
            with mock.patch.object(v, "_collapse_base64", lambda text: text):
                full = v.validate_html_document(page)
            self.assertEqual(fast, full, index)

    def test_long_runs_shrink_and_everything_else_stays(self):
        v = gv()
        run = "".join(random.Random(32).choice(B64) for _ in range(50_000))
        page = "<img src=\"data:image/png;base64," + run + "\">" + "<p>;base64,short</p>"
        collapsed = v._collapse_base64(page)
        self.assertLess(len(collapsed), 5_000)
        self.assertTrue(collapsed.startswith("<img src=\"data:image/png;base64," + run[:128]))
        self.assertTrue(collapsed.endswith(run[-128:] + "\"><p>;base64,short</p>"))
        self.assertIs(v._collapse_base64("<p>no payload</p>"), "<p>no payload</p>")
        self.assertEqual(v._collapse_base64(";base64," + "A" * 1023), ";base64," + "A" * 1023)


def inline_page(size):
    """Pictures and sounds inlined as base64, like single-file bundler output."""
    rng = random.Random(41)
    head = "<!doctype html><html><head><meta charset=\"utf-8\"><title>Synthetic</title></head><body>\n<script>\nconst ASSETS = {\n"
    tail = "};\ndocument.title = 'READY';\n</script>\n</body>\n</html>\n"
    chunk = "".join(rng.choice(B64) for _ in range(512 * 1024))
    parts = [head]
    total = len(head) + len(tail)
    index = 0
    while True:
        line = f'"sprite_{index:04d}": "data:image/png;base64,{chunk}",\n'
        if total + len(line) > size - 64:
            break
        parts.append(line)
        total += len(line)
        index += 1
    parts.append("/*" + "x" * (size - total - 5) + "*/\n")
    page = "".join(parts) + tail
    assert len(page) == size
    return page


def text_page(size):
    """A tag-dense question bank: one <p> with two attributes per line."""
    head = "<!doctype html>\n<html><head><meta charset=\"utf-8\"><title>Bank</title></head><body>\n"
    tail = "<script>document.title = 'READY';</script>\n</body>\n</html>\n"
    words = "planet ocean river mountain forest teacher student answer question number".split()
    parts = [head]
    total = len(head) + len(tail)
    index = 0
    while True:
        line = (f'<p class="card" data-id="{index}">Question {index}: '
                f'{words[index % 10]} {words[(index * 7) % 10]} {words[(index * 3) % 10]}? '
                f'Answer: {words[(index * 9) % 10]}.</p>\n')
        if total + len(line) > size - 64:
            break
        parts.append(line)
        total += len(line)
        index += 1
    parts.append("<!--" + "x" * (size - total - 8) + "-->\n")
    page = "".join(parts) + tail
    assert len(page) == size
    return page


class FiftyMebibyteBudgetTests(unittest.TestCase):
    """50 MiB pages are checked within budget, measured against this machine.

    The old checker made about 80-100 whole-page regex passes (29-64 s and up
    to 1.1 GB for these two pages on an Apple M5). The budget is 25 passes of a
    typical rule over the same page, so it holds on slower or busier machines.
    """

    @classmethod
    def setUpClass(cls):
        cls.pages = {"inline": inline_page(50 * MIB), "text": text_page(50 * MIB)}

    def reference_pass(self, page):
        rule = re.compile(r"\bfetch\s*\(", re.I)
        times = []
        for _ in range(3):
            started = time.perf_counter()
            rule.search(page)
            times.append(time.perf_counter() - started)
        return statistics.median(times)

    def test_each_page_is_checked_within_25_regex_passes(self):
        v = gv()
        for name, page in self.pages.items():
            with self.subTest(page=name):
                budget = max(1.0, 25 * self.reference_pass(page))
                started = time.perf_counter()
                result = v.validate_html_document(page)
                seconds = time.perf_counter() - started
                self.assertTrue(result["ok"], result["errors"])
                self.assertEqual(result["bytes"], 50 * MIB)
                self.assertLess(seconds, budget, f"{name}: {seconds:.1f} s, budget {budget:.1f} s")

    def test_a_page_over_the_limit_is_rejected_without_reading_it(self):
        v = gv()
        page = self.pages["inline"] + "x"
        with mock.patch.object(v, "_DocumentCheck", side_effect=AssertionError("checked anyway")):
            started = time.perf_counter()
            result = v.validate_html_document(page)
            upload = v.validate_html_upload(page.encode())
            seconds = time.perf_counter() - started
        message = "The maximum game-package size is 50 MB."
        self.assertEqual(result, {"ok": False, "errors": [message], "warnings": [], "bytes": 50 * MIB + 1})
        self.assertEqual(upload, result)
        self.assertLess(seconds, 2.0)

    def test_memory_stays_within_budget(self):
        # One fresh interpreter per page, so each peak belongs to that check alone.
        for name in ("inline", "text"):
            with self.subTest(page=name):
                script = textwrap.dedent(f"""
                    import json, resource, sys
                    sys.path.insert(0, {str(ROOT)!r})
                    from tests.test_upload_speed import {name}_page
                    from app.services.game_validate import validate_html_upload
                    def peak():
                        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                        return value if sys.platform == "darwin" else value * 1024
                    raw = {name}_page({50 * MIB}).encode()
                    before = peak()
                    result = validate_html_upload(raw)
                    print(json.dumps([peak() - before, result["ok"]]))
                """)
                completed = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True,
                                           text=True, check=True, cwd=ROOT, env=dict(os.environ))
                grew, ok = json.loads(completed.stdout.strip().splitlines()[-1])
                self.assertTrue(ok)
                # Old checker: +0.6 to +1.1 GB. A few derived copies of the page are expected.
                self.assertLess(grew, 450 * MIB, f"{name}: +{grew / MIB:.0f} MiB")


if __name__ == "__main__":
    unittest.main()
