"""Public starter delivery and a real source-download → quiz-upload → folder flow."""
import base64
import hashlib
import io
from pathlib import Path
import re
import sys
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class StarterQuizTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_anonymous_play_preserves_html_and_authorizes_only_its_exact_script(self):
        from app.services.starter_quizzes import ROOT
        original = (ROOT / "index.html").read_bytes()
        with self.fx.anon.get("/starter-quizzes/cbg-quiz/") as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, original)
            csp = response.headers["Content-Security-Policy"]
            directive = next(part.strip() for part in csp.split(";") if part.strip().startswith("script-src "))
            scripts = re.findall(rb"<script>([\s\S]*?)</script>", original)
            self.assertEqual(len(scripts), 1)
            digest = base64.b64encode(hashlib.sha256(scripts[0]).digest()).decode("ascii")
            self.assertEqual(directive, "script-src 'sha256-" + digest + "'")
            self.assertIn("connect-src 'none'", csp)
            self.assertIn("frame-src 'none'", csp)
        with self.fx.anon.get("/collections") as response:
            self.assertEqual(response.status_code, 200)
            csp = response.headers["Content-Security-Policy"]
            directive = next(part.strip() for part in csp.split(";") if part.strip().startswith("script-src "))
            self.assertNotIn("sha256-", directive)
            self.assertNotIn("unsafe-inline", directive)

    def test_only_supplied_images_are_public_assets(self):
        from app.services.starter_quizzes import ASSETS, ROOT
        for filename in ASSETS:
            with self.subTest(filename=filename), self.fx.anon.get("/starter-quizzes/cbg-quiz/assets/" + filename) as response:
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, (ROOT / "assets" / filename).read_bytes())
                self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        for path in ("assets/index.html", "assets/README.txt", "assets/..%2Findex.html", "unknown.zip"):
            with self.subTest(path=path), self.fx.anon.get("/starter-quizzes/cbg-quiz/" + path) as response:
                self.assertEqual(response.status_code, 404)

    def test_complete_download_preserves_accounts_games_and_every_original_file(self):
        from app.db import fetchall
        from app.services.starter_quizzes import ROOT, SOURCE_FILES
        self.fx.create_game("Preserved original synthetic game")

        def records():
            with self.fx.db() as db:
                return {table: [dict(row) for row in fetchall(db, "SELECT * FROM " + table + " ORDER BY id")]
                        for table in ("users", "games", "game_versions", "curriculum_collections", "curriculum_items")}

        def storage():
            root = Path(self.fx.tmp.name) / "storage"
            return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in root.rglob("*") if path.is_file()}

        before, before_files = records(), storage()
        downloads = []
        for client in (self.fx.anon, self.fx.owner):
            with client.get("/starter-quizzes/cbg-quiz/source.zip") as response:
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.mimetype, "application/zip")
                self.assertIn("attachment;", response.headers["Content-Disposition"])
                downloads.append(response.data)
                with zipfile.ZipFile(io.BytesIO(response.data)) as package:
                    self.assertEqual(set(package.namelist()), set(SOURCE_FILES))
                    for filename in SOURCE_FILES:
                        self.assertEqual(package.read(filename), (ROOT / filename).read_bytes())
        self.assertEqual(downloads[0], downloads[1])
        self.assertEqual(records(), before)
        self.assertEqual(storage(), before_files)

    def test_download_can_be_uploaded_as_quiz_and_added_to_ordered_folder(self):
        with self.fx.anon.get("/starter-quizzes/cbg-quiz/source.zip") as response:
            source = response.data
        with self.fx.post(self.fx.owner, "/dashboard/games/new", {
            "title": "Teacher-owned starter quiz", "creation_type": "quiz", "ingest_path": "static_zip",
            "package": (io.BytesIO(source), "my-quiz.zip"), "licence_id": str(self.fx.licence),
            "action": "publish", "ownership_attested": "1",
        }) as response:
            self.assertEqual(response.status_code, 302, response.data[:500])
        from app.db import fetchone
        with self.fx.db() as db:
            game = dict(fetchone(db, "SELECT * FROM games WHERE title='Teacher-owned starter quiz'"))
        self.assertEqual(game["creation_type"], "quiz")
        self.assertEqual(game["status"], "published")
        with self.fx.post(self.fx.owner, "/api/community/collections", {
            "title": "My teaching sequence", "kind": "curriculum",
        }) as response:
            self.assertEqual(response.status_code, 201)
            folder_id = response.json["public_id"]
        with self.fx.post(self.fx.owner, "/api/community/collections/" + folder_id + "/items", {
            "kind": "game", "target_id": game["id"], "revision": 1,
        }) as response:
            self.assertEqual(response.status_code, 200, response.data[:300])
        with self.fx.owner.get("/api/studio/collections/" + folder_id) as response:
            self.assertEqual(response.json["sequence"][0]["game"]["id"], game["id"])
            self.assertEqual(response.json["sequence"][0]["game"]["creation_type"], "quiz")
        with self.fx.anon.get("/play-frame/" + game["slug"]) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"CBG Quiz", response.data)
            csp = response.headers["Content-Security-Policy"]
            self.assertEqual(csp.split(";", 1)[0], "sandbox allow-scripts allow-pointer-lock allow-forms")
            self.assertIn("form-action 'none';", csp)


if __name__ == "__main__":
    unittest.main()
