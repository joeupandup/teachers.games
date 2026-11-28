"""Unicode names and content survive real upload/player routes on disposable data."""
import base64
import io
import json
import unittest
import zipfile
from urllib.parse import quote

from werkzeug.datastructures import MultiDict
from tests import test_security_remediation as fixtures


# Script samples exercise Unicode support, not a language allowlist.
SAMPLES = (
    "遊戲圖片", "游戏图片", "日本語ゲーム", "한국어게임", "เกมภาษาไทย",
    "Русскаяигра", "משחקעברית", "لعبةعربية", "हिन्दीखेल", "বাংলাখেলা",
    "தமிழ்விளையாட்டு", "Ελληνικόπαιχνίδι", "ქართული", "አማርኛ",
    "café", "cafe\u0301", "遊戲-العربية-हिन्दी-🎲",
)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aOZkAAAAASUVORK5CYII="
)


def package_files(label):
    html = (
        '<!doctype html><html><head><meta charset="utf-8"></head><body>'
        f'<h1>{label}</h1><img src="{label}/一.png"><img src="{label}/二.png">'
        '<button onclick="this.textContent=\'✓\'">▶</button></body></html>'
    ).encode("utf-8")
    return {
        f"{label}/index.html": html,
        f"{label}/{label}.html": html,
        f"{label}/{label}/一.png": PNG,
        f"{label}/{label}/二.png": PNG,
    }


class UnicodeUploadTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def check_package(self, label, mode):
        files = package_files(label)
        data = MultiDict({
            "title": label, "ingest_path": mode, "action": "publish",
            "licence_id": str(self.fx.licence), "ownership_attested": "1",
            "csrf_token": self.fx.csrf(self.fx.owner),
        })
        if mode == "folder":
            data["folder_paths"] = json.dumps(list(files), ensure_ascii=False)
            for name, contents in files.items():
                data.add("project_files", (io.BytesIO(contents), name.rsplit("/", 1)[-1]))
        else:
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w") as zf:
                for name, contents in files.items():
                    zf.writestr(name, contents)
            data["package"] = (io.BytesIO(archive.getvalue()), label + ".zip")
        with self.fx.owner.post("/dashboard/games/new", data=data) as response:
            self.assertEqual(response.status_code, 302, response.data.decode("utf-8"))
        with self.fx.db() as db:
            game = dict(self.fx.fetchone(db, "SELECT * FROM games ORDER BY id DESC LIMIT 1"))
        self.assertEqual(game["title"], label)
        root = self.fx.config.STORAGE / "games" / game["public_id"] / "v1"
        for name, contents in files.items():
            self.assertEqual((root / name).read_bytes(), contents)
        with self.fx.anon.get("/play-frame/" + game["slug"]) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(label.encode("utf-8"), response.data)
            self.assertIn("charset=utf-8", response.content_type)
        for name in (f"{label}/一.png", f"{label}/二.png"):
            with self.fx.anon.get("/game-asset/" + game["slug"] + "/" + quote(name)) as response:
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, PNG)
        with self.fx.anon.get("/download/" + game["slug"] + ".zip") as response:
            self.assertEqual(response.status_code, 302, "downloading needs a free account")
        with self.fx.owner.get("/download/" + game["slug"] + ".zip") as response:
            self.assertEqual(response.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
                self.assertEqual({name: archive.read(name) for name in archive.namelist()}, files)

    def test_folder_upload_storage_player_assets_and_download(self):
        for label in SAMPLES:
            with self.subTest(label=label):
                self.check_package(label, "folder")

    def test_zip_upload_storage_player_assets_and_download(self):
        for label in SAMPLES:
            with self.subTest(label=label):
                self.check_package(label, "static_zip")


if __name__ == "__main__":
    unittest.main()
