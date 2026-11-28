import os
import unittest


os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("SECRET_KEY", "v32-validation-test-secret-long-enough")

from app.services.game_validate import validate_html_document


class HtmlValidationTests(unittest.TestCase):
    def test_inline_self_contained_game_is_accepted(self):
        result = validate_html_document(
            "<!doctype html><html><style>button{color:navy}</style>"
            "<button onclick=\"this.textContent='Played'\">Play</button>"
            "<script>document.body.dataset.ready='1'</script></html>"
        )
        self.assertTrue(result["ok"], result)

    def test_standard_svg_namespace_is_not_mistaken_for_remote_http(self):
        result = validate_html_document(
            '<!doctype html><html><svg xmlns="http://www.w3.org/2000/svg">'
            '<circle cx="5" cy="5" r="4"></circle></svg></html>'
        )
        self.assertTrue(result["ok"], result)

    def test_encoded_javascript_and_data_html_protocols_are_rejected(self):
        samples = (
            '<!doctype html><a href="javascript:alert(1)">x</a>',
            '<!doctype html><a href="javascript&#58;alert(1)">x</a>',
            '<!doctype html><a href="javascript&#x3a;alert(1)">x</a>',
            '<!doctype html><a href="javascript&colon;alert(1)">x</a>',
            '<!doctype html><a href="'
            "&#106;&#97;&#118;&#97;&#115;&#99;&#114;&#105;&#112;&#116;&#58;alert(1)"
            '">x</a>',
            '<!doctype html><a href="javascript&amp;#58;alert(1)">x</a>',
            '<!doctype html><a href="java&#115;cript:alert(1)">x</a>',
            '<!doctype html><a href="vbscript:msgbox(1)">x</a>',
            '<!doctype html><a href="data:text/html,<script>alert(1)</script>">x</a>',
        )
        for html in samples:
            with self.subTest(html=html):
                result = validate_html_document(html)
                self.assertFalse(result["ok"])
                self.assertTrue(
                    any("javascript:" in item or "data:text/html" in item for item in result["errors"])
                )

    def test_embeds_and_redirects_are_rejected(self):
        samples = (
            "<!doctype html><iframe src='https://example.com'></iframe>",
            "<!doctype html><meta http-equiv='refresh' content='0;url=https://example.com'>",
            "<!doctype html><base href='https://example.com/'>",
            "<button>fragment only</button>",
        )
        for html in samples:
            with self.subTest(html=html):
                self.assertFalse(validate_html_document(html)["ok"])

    def test_obvious_private_key_is_rejected(self):
        html = "<!doctype html><pre>-----BEGIN " + "PRIVATE KEY----- secret</pre>"
        self.assertFalse(validate_html_document(html)["ok"])

    def test_https_scripts_styles_and_visual_assets_are_accepted_with_warning(self):
        html = (
            '<!doctype html><html><head>'
            '<link rel="stylesheet" href="https://cdn.example/game.css">'
            '<style>@font-face{font-family:Game;src:url("https://cdn.example/game.woff2")}</style>'
            '<script src="https://cdn.example/game.js"></script>'
            '<script type="module">import "https://cdn.example/module.js";</script></head>'
            '<body><img src="https://images.example/game.png">'
            '<video poster="https://media.example/poster.jpg" '
            'src="https://media.example/game.mp4"></video></body></html>'
        )
        result = validate_html_document(html)
        self.assertTrue(result["ok"], result)
        self.assertTrue(any("remote https" in item.lower() for item in result["warnings"]))

    def test_insecure_remote_urls_and_live_data_requests_are_rejected(self):
        samples = (
            '<!doctype html><html><script src="http://cdn.example/game.js"></script></html>',
            "<!doctype html><html><style>@import url('//fonts.example/game.css')</style></html>",
            "<!doctype html><html><script>new WebSocket(socketUrl)</script></html>",
            "<!doctype html><html><script>new EventSource(streamUrl)</script></html>",
            "<!doctype html><html><script>navigator.sendBeacon(url, data)</script></html>",
            "<!doctype html><html><script>new RTCPeerConnection()</script></html>",
            "<!doctype html><html><script>new WebTransport(endpoint)</script></html>",
            "<!doctype html><html><script type='module'>import x from 'http://cdn.example/x.js'</script></html>",
            "<!doctype html><html><img src='//images.example/game.png'></html>",
        )
        for html in samples:
            with self.subTest(html=html):
                result = validate_html_document(html)
                self.assertFalse(result["ok"])
                self.assertTrue(any("remote" in item.lower() for item in result["errors"]))

    def test_only_image_link_rel_exempts_svg_data(self):
        svg = 'data:image/svg+xml,%3Csvg%3E%3C/svg%3E'
        for element in (f'<a href="{svg}">x</a>', f'<area href="{svg}">',
                        f'<form action="{svg}">', f'<iframe src="{svg}">',
                        f'<object data="{svg}">', f'<embed src="{svg}">',
                        f'<meta http-equiv="refresh" content="0; URL={svg}">',
                        f'<link rel="icon stylesheet" href="{svg}">'):
            with self.subTest(element=element):
                self.assertFalse(validate_html_document('<!doctype html>' + element)['ok'])
        for rel in ('icon', 'apple-touch-icon', 'shortcut icon'):
            with self.subTest(rel=rel):
                self.assertTrue(validate_html_document(f'<!doctype html><link href="{svg}" rel="{rel}">')['ok'])

    def test_forbidden_tags_and_script_comparisons(self):
        for name in ('iframe', 'object', 'embed', 'base', 'frame', 'frameset', 'fencedframe', 'portal'):
            for body in (f'<{name}>', f'<script>document.write("<{name} src=x>")</script>'):
                with self.subTest(body=body):
                    self.assertFalse(validate_html_document('<!doctype html>' + body)['ok'])
        self.assertIn("line 3", " ".join(validate_html_document("<!doctype html>\n\n<script>a<embed &&b</script>")["errors"]))
        for comparison in ('a<frame.x', 'i < object.length', 'n < embed', 'fc < frame.instanceMatrix.count'):
            with self.subTest(comparison=comparison):
                self.assertTrue(validate_html_document(f'<!doctype html><script>if ({comparison}) {{}}</script>')['ok'])

    def test_fetch_and_xhr_are_warnings_for_html_and_zip_scripts(self):
        from io import BytesIO
        from zipfile import ZipFile
        from app.services.game_validate import validate_zip_bytes

        script = "fetch('questions.json'); new XMLHttpRequest(); $.get('data.json'); axios.get('data.json');"
        html = validate_html_document(f'<!doctype html><script>{script}</script>')
        archive = BytesIO()
        with ZipFile(archive, 'w') as package:
            package.writestr('index.html', '<!doctype html><script src="game.js"></script>')
            package.writestr('game.js', script)
        for result in (html, validate_zip_bytes(archive.getvalue())):
            self.assertTrue(result['ok'], result)
            self.assertTrue(any('network' in warning.lower() for warning in result['warnings']), result)


if __name__ == "__main__":
    unittest.main()
