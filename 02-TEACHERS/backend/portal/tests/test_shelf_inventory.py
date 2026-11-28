"""E22 distinguishes passive request targets from addresses named in source."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


class ShelfInventoryTests(unittest.TestCase):
    def inspect(self, source):
        from app.services.publication_inventory import inspect

        with TemporaryDirectory() as temp:
            entry = Path(temp) / "index.html"
            entry.write_text("<!doctype html>\n" + source)
            with patch("app.services.publication_inventory.resolve_under_game_version", return_value=entry):
                return inspect({"id": 1, "public_id": "fixture"}, {"version_number": 1,
                               "html_path": str(entry), "source_zip_path": None}, set(), {".html"})

    def test_static_targets_prevent_listing(self):
        for markup in (
            '<script src="https://shelf.example.test/g.js"></script>',
            '<img src="//shelf.example.test/g.png">',
            '<style>@import "https://shelf.example.test/g.css";</style>',
            '<div style="background:url(https://shelf.example.test/g.png)"></div>',
            '<script type="module">import a from "https://shelf.example.test/g.js"</script>',
            '<script type="importmap">{"imports":{"a":"https://shelf.example.test/g.js"}}</script>',
            '<a href="https://shelf.example.test/">a</a>',
            '<meta http-equiv="refresh" content="0; url=https://shelf.example.test/">',
        ):
            with self.subTest(markup=markup):
                _, _, _, origins, flags = self.inspect(markup)
                self.assertIn("Remote references", flags)
                self.assertEqual(origins, ["https://shelf.example.test"])

    def test_browser_web_scheme_normalization_and_svg_image_sets(self):
        for address, scheme in (("h&#10;ttps://shelf.example.test/x", "https"),
                                (r"https:\\shelf.example.test\x", "https"),
                                (r"\\shelf.example.test\x", "https"),
                                ("https:/shelf.example.test/x", "https"),
                                ("wss:shelf.example.test/x", "wss"), ("ftp://shelf.example.test/x", "ftp")):
            with self.subTest(address=address):
                *_, origins, flags = self.inspect(f'<a href="{address}">x</a>')
                self.assertEqual(origins, [scheme + "://shelf.example.test"])
                self.assertIn("Remote references", flags)
        markup = """<svg fill="url(https://fill.example.test/x)">
             <rect data-sample="https://named.example.test/x"/></svg>
             <style>p{background:image-set("https://density.example.test/x" 1x);content:"https://text.example.test/x"}</style>"""
        _, files, _, origins, _ = self.inspect(markup)
        self.assertEqual(origins, ["https://density.example.test", "https://fill.example.test"])
        self.assertIn("https://named.example.test/x", {item["address"] for item in files[0]["named_addresses"]})

    def test_namespaces_embedded_data_and_comments_are_not_request_targets(self):
        markup = """<img src="data:image/png;base64,AB//falsename///notes">
        <script type="module">
        const ns = ['http://www.w3.org/1999/xhtml','http://www.w3.org/1998/Math/MathML','http://www.w3.org/2000/svg'];
        const bytes = 'data:image/png;base64,xxx//emBEDded//xx';
        /*! License https://licence.example.test/terms */
        const note = "https://named.example.test/file";
        // import "https://comment.example.test/never.js";
        </script>
        <style>/* @import "https://example.test/comment.css"; */</style>"""
        _, files, _, origins, flags = self.inspect(markup)
        self.assertNotIn("Remote references", flags)
        self.assertEqual(origins, [])
        self.assertEqual({row["address"] for row in files[0]["named_addresses"]},
                         {"https://licence.example.test/terms", "https://named.example.test/file",
                          "https://comment.example.test/never.js", "https://example.test/comment.css"})
        self.assertTrue(all(item["line"] > 1 for item in files[0]["named_addresses"]))
