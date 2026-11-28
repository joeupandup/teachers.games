"""Synthetic regressions for the shared player/screenshot HTML transformation."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

from scripts.player_html import _scan_html, force_base


BASE = '<base href="/game-asset/synthetic/">'


class PlayerHTMLTests(unittest.TestCase):
    def test_unicode_expansion_cannot_shift_original_offsets(self):
        prefix = "İ" * 5000 + "\nKſß中文\n"
        source = prefix + '<html><head><base href="/"></head><body>game</body></html>'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         BASE + "\n" + prefix + "<html><head></head><body>game</body></html>")

    def test_long_quoted_tag_and_quoted_head_boundary(self):
        head = '<head data-description="a > b">'
        tag = '<BaSe title="' + "x>" * 20000 + '" href="/">'
        source = '<!doctype html><html>' + head + tag + '<script src="game.js"></script></head></html>'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         '<!doctype html><html>' + head + "\n" + BASE
                         + '<script src="game.js"></script></head></html>')

    def test_quotes_inside_unquoted_values_do_not_open_quote_states(self):
        source = '<head><base data-note=a"b href=/><script>const ok = "yes";</script></head>'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         '<head>\n' + BASE + '<script>const ok = "yes";</script></head>')

    def test_actual_tag_names_and_ascii_delimiters(self):
        inert = '<baseball><base-thing><base_thing><base\u00a0href="/">'
        source = '<head>' + inert + '<BASE\nHREF="/"><base/><base target=_top></BASE></head>'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         '<head>\n' + BASE + inert + '</head>')

    def test_comments_keep_literal_base_and_head_source(self):
        comments = ('<!-- <head><base href="/comment"></head> -->'
                    '<!-- nested <!-- <base href="/nested"> --!>')
        source = comments + '<head><base href="/"></head>'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         comments + '<head>\n' + BASE + '</head>')

    def test_abrupt_and_bogus_comment_boundaries(self):
        for comment in ('<!-->', '<!--->', '<? <base href="/">', '<!unexpected <base href="/">'):
            with self.subTest(comment=comment):
                source = '<head>' + comment + '<base href="/active"></head>'
                self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                                 '<head>\n' + BASE + comment + '</head>')

    def test_raw_text_elements_preserve_authored_content(self):
        for name in ('script', 'style', 'title', 'textarea', 'xmp', 'iframe', 'noembed', 'noframes', 'noscript'):
            with self.subTest(name=name):
                element = '<' + name + '>literal <base href="/raw"> <head>fake</head></' + name + '>'
                source = '<head>' + element + '<base href="/active"></head>'
                self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                                 '<head>\n' + BASE + element + '</head>')

    def test_script_double_escape_does_not_end_at_inner_script_close(self):
        script = ('<script><!--<script></script>const source = \'<base href="/raw">\';'
                  '--></script>')
        source = '<head>' + script + '<base href="/active"></head>'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         '<head>\n' + BASE + script + '</head>')

    def test_template_markup_is_preserved_and_does_not_choose_insertion(self):
        template = '<template><head><base href="/inert"></head></template>'
        source = template + '<head><base href="/active"></head>'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         BASE + '\n' + template + '<head></head>')

    def test_foreign_head_and_base_lookalikes_retain_source_and_use_early_base(self):
        for markup in ('<svg><head><base href="/svg"></head></svg>',
                       '<math><head><base href="/math"></head></math>',
                       '<svg><foreignObject><base href="/html"></foreignObject></svg>',
                       '<svg><template><head><base href="/foreign"></head></template></svg>',
                       '<svg><![CDATA[</svg><base href="/literal"><head>]]></svg>'):
            with self.subTest(markup=markup):
                source = '<!doctype html>' + markup + '<head><base href="/active"></head>'
                self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                                 '<!doctype html>\n' + BASE + markup + '<head></head>')

    def test_head_after_pre_head_content_uses_early_insertion(self):
        for prefix in ('<select><head></select>', '<frameset><head></frameset>',
                       '<table><head></table>', '<body><head>', 'pre-head text<head>'):
            with self.subTest(prefix=prefix):
                source = '<!doctype html>' + prefix + '<base href="/rogue">'
                self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                                 '<!doctype html>\n' + BASE + prefix)

    def test_plaintext_and_unterminated_raw_text_are_preserved(self):
        for tail in ('<plaintext><base href="/text">', '<script>const literal = \'<base href="/text">\';'):
            with self.subTest(tail=tail):
                source = '<head></head>' + tail
                self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                                 '<head>\n' + BASE + '</head>' + tail)

    def test_incomplete_tag_at_eof_cannot_override_forced_base(self):
        for tail in ('<base href="/incomplete', '<base title="' + '>' * 20000, '<base'):
            with self.subTest(tail=tail[:30]):
                self.assertEqual(force_base('<head></head>' + tail, "/game-asset/synthetic/"),
                                 '<head>\n' + BASE + '</head>' + tail)

    def test_doctype_survives_no_head_insertion_and_href_is_escaped(self):
        source = '<!-- leading --><!DOCTYPE html><html><body>game</body></html>'
        self.assertEqual(force_base(source, '/asset/?q="<&'),
                         '<!-- leading --><!DOCTYPE html>\n<base href="/asset/?q=&quot;&lt;&amp;">'
                         '<html><body>game</body></html>')

    def test_initial_utf8_bom_stays_before_doctype_and_forced_base(self):
        source = '\ufeff<!doctype html><html><head><base href="/"></head></html>'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         '\ufeff<!doctype html><html><head>\n' + BASE + '</head></html>')
        self.assertEqual(force_base('\ufeff<body>game</body>', "/game-asset/synthetic/"),
                         '\ufeff\n' + BASE + '<body>game</body>')
        self.assertEqual(force_base('\ufeff<!doctype html><html><body>game</body></html>', "/game-asset/synthetic/"),
                         '\ufeff<!doctype html>\n' + BASE + '<html><body>game</body></html>')

    def test_leading_nul_keeps_the_doctype_before_the_forced_base(self):
        source = '\0<!doctype html><html><head><base href="/"></head><body>x</body></html>'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         '\0<!doctype html>\n' + BASE + '<html><head></head><body>x</body></html>')
        self.assertEqual(force_base('<!--c-->\0<!doctype html><base href="/rogue">', "/game-asset/synthetic/"),
                         '<!--c-->\0<!doctype html>\n' + BASE)
        self.assertEqual(force_base(' \t\0<!doctype html><head><base href="/rogue"></head>', "/game-asset/synthetic/"),
                         ' \t\0<!doctype html>\n' + BASE + '<head></head>')
        self.assertEqual(force_base('<!doctype html>\0<head><base href="/rogue"></head>', "/game-asset/synthetic/"),
                         '<!doctype html>\n' + BASE + '\0<head></head>')
        self.assertTrue(force_base('x\0<!doctype html>', "/game-asset/synthetic/").startswith(BASE + '\n'))
        self.assertTrue(force_base('\ufffd<!doctype html>', "/game-asset/synthetic/").startswith(BASE + '\n'))
        scan = _scan_html(source)
        self.assertLessEqual(scan.work_units, 4 * len(source) + 64)

    def test_doctype_quotes_are_not_treated_as_attribute_quotes(self):
        source = '<!doctype "x><base href="/rogue">">'
        self.assertEqual(force_base(source, "/game-asset/synthetic/"),
                         '<!doctype "x>\n' + BASE + '">')
        public = '<!doctype html PUBLIC "identifier <base href=\'/inert\'>" "system">'
        self.assertEqual(force_base(public + '<head><base href="/"></head>', "/game-asset/synthetic/"),
                         public + '<head>\n' + BASE + '</head>')
        incomplete = '<!doctype html PUBLIC "unfinished'
        self.assertEqual(force_base(incomplete, "/game-asset/synthetic/"), BASE + '\n' + incomplete)

    def test_adversarial_scan_work_is_bounded_by_input_length(self):
        documents = (
            '<base>' * 20000,
            '<base title="' + 'x>' * 100000,
            '<!--' + '<base>' * 20000,
            '<script><!--' + '<script></script><base>' * 10000 + '--></script>',
            '<head ' + 'attr=value ' * 20000 + '></head>',
            '<' * 100000,
            '<svg>' * 10000 + '</math>' * 10000 + '</svg>' * 10000,
        )
        for source in documents:
            with self.subTest(length=len(source), prefix=source[:20]):
                # The counter includes scanner transitions and name folding;
                # lookaheads inspect only fixed-size literals. No wall-clock
                # threshold hides a quadratic scan on a faster machine.
                scan = _scan_html(source)
                self.assertLessEqual(scan.work_units, 4 * len(source) + 64)
                result = force_base(source, "/game-asset/synthetic/")
                self.assertLessEqual(len(result), len(source) + len(BASE) + 1)

    def test_screenshot_uses_shared_helper_without_modifying_fixture_file(self):
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        sys.path.insert(0, str(scripts))
        try:
            spec = importlib.util.spec_from_file_location("cbg_player_html_screenshot", scripts / "screenshot_browser.py")
            browser = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(browser)
        finally:
            sys.path.remove(str(scripts))
        authored = ('İ' * 2000 + '<html><head><base title="' + 'x>' * 1000
                    + '" href="/"><script>const literal = \'<base href="/raw">\';</script></head></html>')
        original_bytes = authored.encode("utf-8")
        with tempfile.TemporaryDirectory(prefix="cbg-synthetic-base-") as directory:
            entry = Path(directory) / "index.html"
            entry.write_bytes(original_bytes)
            status, headers, payload = browser.local_resource(
                {"root": directory, "entry": "index.html"}, browser.ORIGIN + "/index.html")
            self.assertEqual(status, 200)
            self.assertIn("base-uri 'self'", headers["content-security-policy"])
            self.assertEqual(payload.decode(), force_base(authored, browser.ORIGIN + "/"))
            self.assertEqual(entry.read_bytes(), original_bytes)


if __name__ == "__main__":
    unittest.main()
