"""A chosen HTML file is checked and stored as the exact bytes the teacher chose.

Browsers turn every line break in a text field into CRLF, so the upload page
now sends the file itself. The 50 MiB rule counts these bytes, the stored copy
and the download are identical to the original, and a rejected page is never
sent back inside the error page. Synthetic files only.
"""
import hashlib
import io
import json
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from werkzeug.datastructures import FileStorage
from tests import test_security_remediation as fixtures

MIB = 1024 * 1024
ROOT = Path(__file__).resolve().parents[1]
# LF, CRLF and a lone CR, a UTF-8 BOM, Mandarin text and one invalid byte.
ORIGINAL = (b"\xef\xbb\xbf<!doctype html>\n<html lang=\"zh-Hant\">\r\n<head><meta charset=\"utf-8\">"
            b"<title>\xe5\x9c\x8b\xe8\xaa\x9e</title></head>\r<body>\n<!-- \xff marker-7f3a -->\n"
            b"<script>document.title = 'READY';</script>\r\n</body>\n</html>\n")


class ByteExactHtmlUploadTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def post_new(self, raw=None, filename="game.html", title="Byte exact game", **extra):
        data = {
            "title": title, "ingest_path": "paste", "action": "publish",
            "licence_id": str(self.fx.licence), "ownership_attested": "1", **extra,
        }
        if raw is not None:
            data["html_upload"] = (io.BytesIO(raw), filename)
        return self.fx.post(self.fx.owner, "/dashboard/games/new", data)

    def latest(self):
        with self.fx.db() as db:
            game = dict(self.fx.fetchone(db, "SELECT * FROM games ORDER BY id DESC LIMIT 1"))
            version = dict(self.fx.fetchone(
                db, "SELECT * FROM game_versions WHERE game_id = ? ORDER BY version_number DESC LIMIT 1",
                (game["id"],)))
        return game, version

    def stored(self, game, version):
        return (self.fx.config.STORAGE / "games" / game["public_id"] / f"v{version['version_number']}"
                / "index.html").read_bytes()

    def count_games(self):
        with self.fx.db() as db:
            return self.fx.fetchone(db, "SELECT COUNT(*) AS n FROM games")["n"]

    def test_file_bytes_are_stored_downloaded_and_fingerprinted_unchanged(self):
        with self.post_new(ORIGINAL) as response:
            self.assertEqual(response.status_code, 302, response.data[:600])
        game, version = self.latest()
        self.assertEqual(self.stored(game, version), ORIGINAL)
        self.assertEqual(version["byte_size"], len(ORIGINAL))
        recorded = json.loads(version["validation_json"])
        self.assertEqual(recorded["content_mode"], "paste")
        self.assertEqual(recorded["content_sha256"], hashlib.sha256(ORIGINAL).hexdigest())
        download = f"/download/{game['slug']}.html"
        with self.fx.anon.get(download) as response:
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.location.startswith("/login?"))
        with self.fx.owner.get(download) as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, ORIGINAL)
        with self.fx.anon.get("/play-frame/" + game["slug"]) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("國語".encode(), response.data)

    def test_new_version_from_a_file_is_byte_exact_too(self):
        with self.post_new(ORIGINAL) as response:
            self.assertEqual(response.status_code, 302)
        game, _version = self.latest()
        replacement = ORIGINAL.replace(b"marker-7f3a", b"second-version")
        with self.fx.post(self.fx.owner, f"/dashboard/games/{game['id']}/edit", {
            "action": "replace_code", "ingest_path": "paste", "ownership_attested": "1",
            "html_upload": (io.BytesIO(replacement), "game.html"),
        }) as response:
            self.assertEqual(response.status_code, 302, response.data[:600])
        game, version = self.latest()
        self.assertEqual(version["version_number"], 2)
        self.assertEqual(self.stored(game, version), replacement)

    def test_pasted_code_still_works(self):
        html = "<!doctype html>\n<html><body><script>go()</script></body></html>\n"
        with self.post_new(html=html) as response:
            self.assertEqual(response.status_code, 302)
        game, version = self.latest()
        self.assertEqual(self.stored(game, version), html.encode("utf-8"))

    def test_the_limit_counts_the_original_bytes(self):
        # 200,000 LF line breaks: as a browser text field this page would grow
        # by 200,000 bytes (CRLF) and be refused; as the file itself it fits.
        line = b"<p>q</p>\n"
        head = b"<!doctype html><html><body>\n" + line * 200_000 + b"<script>var a=\"data:image/png;base64,"
        tail = b"\";go()</script></body></html>"
        exact = head + b"A" * (50 * MIB - len(head) - len(tail)) + tail
        self.assertEqual(len(exact), 50 * MIB)
        with self.post_new(exact) as response:
            self.assertEqual(response.status_code, 302, response.data[:600])
        game, version = self.latest()
        self.assertEqual(self.stored(game, version), exact)
        started = time.perf_counter()
        with self.post_new(exact + b"\n") as response:
            self.assertEqual(response.status_code, 200)
            body = response.get_data(as_text=True)
        self.assertLess(time.perf_counter() - started, 20)
        self.assertIn("The maximum game-package size is 50 MB.", body)
        self.assertEqual(self.count_games(), 1)

    def test_a_rejected_page_is_not_sent_back(self):
        for kind in ("file", "paste"):
            with self.subTest(kind=kind):
                extra = {"html": ORIGINAL.decode("utf-8", "replace")} if kind == "paste" else {}
                with self.post_new(ORIGINAL if kind == "file" else None, title="ab", **extra) as response:
                    self.assertEqual(response.status_code, 200)
                    body = response.get_data(as_text=True)
                self.assertIn('class="error-list"', body)
                self.assertNotIn("marker-7f3a", body)
                self.assertIn("data-html-not-kept", body)
        self.assertEqual(self.count_games(), 0)

    def test_a_rejected_new_version_is_not_sent_back(self):
        with self.post_new(ORIGINAL) as response:
            self.assertEqual(response.status_code, 302)
        game, _version = self.latest()
        with self.fx.post(self.fx.owner, f"/dashboard/games/{game['id']}/edit", {
            "action": "replace_code", "ingest_path": "paste",
            "html_upload": (io.BytesIO(ORIGINAL.replace(b"<html", b"<iframe src=x></iframe><html")), "g.html"),
        }) as response:
            self.assertEqual(response.status_code, 200)
            body = response.get_data(as_text=True)
        self.assertIn("Embedded &lt;iframe&gt; elements are not allowed.", body)
        self.assertNotIn("marker-7f3a", body)
        self.assertIn("data-html-not-kept", body)

    def test_a_file_and_pasted_code_together_are_refused(self):
        with self.post_new(ORIGINAL, html="<!doctype html><html></html>") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("Choose either an .html file or pasted code, not both.", response.get_data(as_text=True))
        self.assertEqual(self.count_games(), 0)

    def test_an_html_file_with_another_upload_option_is_refused(self):
        with self.post_new(ORIGINAL, ingest_path="static_zip",
                           package=(io.BytesIO(b"PK\x05\x06" + b"\x00" * 18), "g.zip")) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("Choose either Single HTML or ZIP package, not both.", response.get_data(as_text=True))
        self.assertEqual(self.count_games(), 0)

    def test_a_remix_copies_the_parents_exact_bytes(self):
        with self.post_new(ORIGINAL) as response:
            self.assertEqual(response.status_code, 302)
        parent, _version = self.latest()
        with self.fx.post(self.fx.owner, f"/dashboard/games/{parent['id']}/remix-from") as response:
            self.assertEqual(response.status_code, 302, response.data[:600])
        remix, version = self.latest()
        self.assertNotEqual(remix["id"], parent["id"])
        self.assertEqual(self.stored(remix, version), ORIGINAL)
        self.assertEqual(json.loads(version["validation_json"])["content_sha256"],
                         hashlib.sha256(ORIGINAL).hexdigest())


class FolderPackageSizeTests(unittest.TestCase):
    """Server and upload pages count the same bytes for a chosen folder."""

    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def pack(self, items):
        from app.services.folder_upload import package_folder
        uploads = [FileStorage(io.BytesIO(raw), filename=name.rsplit("/", 1)[-1]) for name, raw in items]
        return package_folder(uploads, json.dumps([name for name, _ in items]))

    def test_generated_zip_size_is_files_plus_76_and_twice_each_path_plus_22(self):
        items = [("Garden/index.html", b"<!doctype html><html><script>go()</script></html>"),
                 ("Garden/音效/點擊.ogg", b"\x00" * 3000), ("Garden/img/a b.png", b"\x89PNG" + b"\x01" * 900)]
        _validation, data = self.pack(items)
        expected = sum(len(raw) for _, raw in items) + 22 + sum(76 + 2 * len(name.encode()) for name, _ in items)
        self.assertEqual(len(data), expected)

    def test_names_that_push_a_folder_over_the_limit_get_the_folder_message(self):
        items = [("Garden/index.html", b"<!doctype html><html><script>go()</script></html>"),
                 ("Garden/assets/" + "n" * 200 + ".png", b"\x01" * 4000)]
        files = sum(len(raw) for _, raw in items)
        local_headers = sum(30 + len(name.encode()) for name, _ in items)
        # The files and their local headers fit; the ZIP directory written at
        # the end (46 bytes plus the path per file, and 22) does not.
        with mock.patch.object(self.fx.config, "MAX_GAME_PACKAGE_BYTES", files + local_headers + 5):
            with self.assertRaises(ValueError) as caught:
                self.pack(items)
        self.assertEqual(str(caught.exception),
                         "This folder exceeds 50 MB including its file names. Use a smaller folder or a browser-ready ZIP.")


class UploadPageContractTests(unittest.TestCase):
    """Both upload pages send the chosen file itself and count folders like the server."""

    def test_default_page_sends_the_html_file_as_a_file_part(self):
        source = (ROOT / "app/static/revival/app.js").read_text(encoding="utf-8")
        self.assertNotIn("file.text()", source)
        self.assertIn("data.set('html_upload',file,file.name)", source)
        self.assertIn("CBGUpload.precheck(packageFiles,{individualFiles,folder:individualFiles})", source)

    def test_classic_pages_attach_the_chosen_file(self):
        for template in ("game_new.html", "game_edit.html"):
            with self.subTest(template=template):
                page = (ROOT / "app/templates/dashboard" / template).read_text(encoding="utf-8")
                self.assertRegex(page, r'<input type="file" name="html_upload" accept="[^"]+" data-load-into=')
        portal = (ROOT / "app/static/js/portal.js").read_text(encoding="utf-8")
        self.assertIn("fileInput.files = transfer.files", portal)
        folder = (ROOT / "app/static/js/project-upload.js").read_text(encoding="utf-8")
        self.assertIn("new TextEncoder().encode(path).length * 2 + 76, 22)", folder)

    def test_upload_page_folder_sum_equals_the_server_zip(self):
        from app.services.folder_upload import package_folder
        items = [("Garden/index.html", b"<!doctype html><html><script>go()</script></html>"),
                 ("Garden/音效/點擊.ogg", b"\x00" * 3000), ("Garden/img/a b.png", b"\x01" * 900),
                 ("Garden/" + "長" * 40 + ".txt", b"text")]
        uploads = [FileStorage(io.BytesIO(raw), filename=name.rsplit("/", 1)[-1]) for name, raw in items]
        _validation, data = package_folder(uploads, json.dumps([name for name, _ in items]))
        script = (
            "require('node:vm').runInThisContext(require('node:fs').readFileSync(process.argv[1],'utf8'));"
            "const items=JSON.parse(process.argv[2]);"
            "console.log(globalThis.CBGUpload.folderZipBytes(items.reduce((s,i)=>s+i[1],0),items.map(i=>i[0])));"
        )
        sizes = json.dumps([[name, len(raw)] for name, raw in items])
        result = subprocess.run(["node", "-e", script, str(ROOT / "app/static/revival/upload-progress.js"), sizes],
                                capture_output=True, text=True, check=True)
        self.assertEqual(int(result.stdout.strip()), len(data))


if __name__ == "__main__":
    unittest.main()
