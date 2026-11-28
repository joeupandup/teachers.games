"""The owner demo boots with isolated settings and exercises the real portal."""
from contextlib import closing
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import signal
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from urllib.parse import urlencode
from urllib.request import Request, HTTPCookieProcessor, build_opener, urlopen

from scripts import demo_content, seed_demo

PORTAL = Path(__file__).resolve().parents[1]


def environment(**extra):
    return {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ} | extra


class SeedDemoTests(unittest.TestCase):
    def run_seed(self, root, *args, **env):
        return subprocess.run([sys.executable, "-B", PORTAL / "scripts/seed_demo.py",
                               "--database", root / "demo.sqlite3", "--storage", root / "storage", *args],
                              env=environment(**env), text=True, capture_output=True, timeout=150)

    def test_owner_demo_refuses_missing_consent_and_inherited_settings(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            missing = self.run_seed(root)
            self.assertEqual(missing.returncode, 2)
            self.assertIn("--this-is-a-demo", missing.stderr)
            for key in ("DATABASE_URL", "DATABASE_PATH", "STORAGE_ROOT", "CBG_ENV_FILE", "CBG_PUBLICATION_SETTINGS"):
                inherited = self.run_seed(root, "--this-is-a-demo", **{key: "unopened-fixture"})
                self.assertEqual(inherited.returncode, 2)
                self.assertIn("existing portal settings", inherited.stderr)
            self.assertEqual(list(root.iterdir()), [])

    def test_owner_demo_refuses_existing_data_and_symlinked_targets(self):
        with TemporaryDirectory() as directory, TemporaryDirectory() as other:
            root = Path(directory)
            database = root / "demo.sqlite3"
            with closing(sqlite3.connect(database)) as db:
                db.execute("CREATE TABLE existing_data (id INTEGER)")
            before = database.read_bytes()
            result = self.run_seed(root, "--this-is-a-demo")
            self.assertEqual(result.returncode, 2)
            self.assertIn("database must be empty", result.stderr)
            self.assertEqual(database.read_bytes(), before)
            storage = root / "storage"
            storage.symlink_to(other)
            result = self.run_seed(root, "--this-is-a-demo")
            self.assertEqual(result.returncode, 2)
            self.assertFalse(list(Path(other).iterdir()))

    def test_d86_seed_has_no_host_or_remote_database_option(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for arguments in (("--hosted", "https://portal.example.test", "https://play.example.test", "https://board.example.test"),
                              ("--mariadb-settings", "/unopened/settings.json"), ("--play-origin", "https://example.test")):
                with self.subTest(arguments=arguments):
                    rejected = self.run_seed(root, "--this-is-a-demo", *arguments)
                    self.assertEqual(rejected.returncode, 2)
                    self.assertIn("unrecognized arguments", rejected.stderr)
                    self.assertEqual(list(root.iterdir()), [])

    def test_d86_seed_and_runner_refuse_any_non_loopback_origin(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for origin in ("https://teachers.games", "http://127.0.0.1.example.test", "http://127.0.0.1:65536",
                           "http://localhost:12345/?path=https://example.test"):
                with self.subTest(origin=origin), self.assertRaisesRegex(seed_demo.Refusal, "only .*loopback"):
                    seed_demo.seed(root / "demo.sqlite3", root / "storage", root, root, True, portal_origin=origin)
            child = subprocess.run([sys.executable, "-B", PORTAL / "scripts/run_demo_locally.py",
                                    "--port", "9876", "--host", "0.0.0.0"],
                                   env=environment(TMPDIR=str(root)), capture_output=True, text=True, timeout=10)
            self.assertEqual(child.returncode, 2)
            self.assertIn("unrecognized arguments", child.stderr)
            self.assertEqual(list(root.iterdir()), [])

    def test_d86_seed_refuses_a_clean_install_before_taking_a_lock(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            database, storage = root / "demo.sqlite3", root / "storage"
            code = """
from pathlib import Path
import sys
from scripts.install_clean import install
root = Path(sys.argv[1])
install(root, root / "demo.sqlite3", origin="http://127.0.0.1:9876",
        contacts=lambda: ("operator@example.test", "creator@example.test", "Local Creator"))
"""
            init = subprocess.run([sys.executable, "-B", "-c", code, root], cwd=PORTAL,
                                  env=environment(), text=True, capture_output=True, timeout=20)
            self.assertEqual(init.returncode, 0, init.stderr)
            for errno, message in enumerate(("storage cannot be seeded", "database cannot be seeded")):
                before = {path.name: path.stat().st_mtime_ns for path in root.iterdir()}
                refused = self.run_seed(root, "--this-is-a-demo")
                self.assertEqual(refused.returncode, 2)
                self.assertIn(message, refused.stderr)
                self.assertEqual({path.name: path.stat().st_mtime_ns for path in root.iterdir()}, before)
                self.assertFalse((root / "demo-seed.lock").exists())
                if errno == 0:
                    storage.rename(root / "separate-storage")
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM games").fetchone()[0], 0)

    def test_owner_demo_serves_real_games_lessons_curriculum_and_signed_catalogue(self):
        workspace = demo_content.SHARED_MAC if demo_content.SHARED_MAC.is_dir() else demo_content.ROOT
        if not demo_content.SMALL_MAC.is_dir() or not (workspace / "01-CLASSBOARDGAMES/game-cartridges/debranded/dice-game/index.html").is_file():
            self.skipTest("The read-only owner-demo source games are unavailable.")
        with TemporaryDirectory() as directory:
            scratch = Path(directory)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            address = f"http://127.0.0.1:{port}"
            with (scratch / "server.log").open("w+") as log:
                child = subprocess.Popen([sys.executable, "-B", PORTAL / "scripts/run_demo_locally.py", "--port", str(port)],
                                         env=environment(TMPDIR=str(scratch)), stdout=log, stderr=log)
                try:
                    deadline = monotonic() + 150
                    while monotonic() < deadline:
                        log.seek(0)
                        output = log.read()
                        if f"Teachers.games demo {address}/" in output or child.poll() is not None:
                            break
                        sleep(.2)
                    self.assertIn(f"Teachers.games demo {address}/", output, output[-3000:])
                    root, = scratch.glob("teachers-games-demo-*")
                    self.check_demo(address, root)
                    database = root / "demo.sqlite3"
                    passwords = root / "demo-passwords.json"
                    before = (database.stat().st_mtime_ns, passwords.stat().st_mtime_ns, passwords.read_bytes())
                    again = self.run_seed(root, "--this-is-a-demo")
                    self.assertEqual(again.returncode, 0, again.stderr)
                    self.assertIn("already seeded", again.stdout)
                    self.assertEqual(before, (database.stat().st_mtime_ns, passwords.stat().st_mtime_ns, passwords.read_bytes()))
                    self.assertTrue(all(secret not in output for secret in json.loads(before[-1]).values()))
                finally:
                    if child.poll() is None:
                        child.send_signal(signal.SIGINT)
                    try:
                        child.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=5)

    def check_demo(self, address, root):
        receipt = json.loads((root / "demo-complete.json").read_bytes())
        self.assertEqual(len(receipt["people"]), 5)
        self.assertEqual(len(receipt["games"]), 12)
        self.assertEqual(len(receipt["lessons"]), 9)
        self.assertEqual(len(receipt["listed_lessons"]), 2)
        self.assertEqual(len(receipt["approved"]), 4)
        self.assertEqual(len(receipt["queued"]), 2)
        self.assertTrue(receipt["playlist"])
        self.assertEqual((root / "demo-passwords.json").stat().st_mode & 0o777, 0o600)

        def read(path):
            with urlopen(address + path, timeout=8) as response:
                self.assertEqual(response.status, 200)
                return response.read()

        for page in ("/", "/games", "/library", "/collections", "/collections/" + receipt["curriculum"]):
            public = read(page)
            self.assertNotIn(b"Browser containment fixture", public)
            self.assertNotIn(b"Publisher demo", public)
        self.assertIn(b"Disallow: /", read("/robots.txt"))
        from urllib.parse import unquote, urlsplit
        from scripts.shelf_sources import catalogue
        records = catalogue(demo_content.SHARED_MAC if demo_content.SHARED_MAC.is_dir() else demo_content.ROOT)
        with closing(sqlite3.connect(root / "demo.sqlite3")) as db:
            for game in receipt["games"]:
                record = records[game["source_slug"]]
                expected = (record["title"], record["summary"], "ClassBoard Games", "classboard")
                actual = db.execute("""SELECT g.title,g.summary,u.display_name,u.username FROM games g
                    JOIN users u ON u.id=g.owner_id WHERE g.id=?""", (game["id"],)).fetchone()
                self.assertEqual(expected, actual)
                categories = db.execute("""SELECT c.slug FROM categories c JOIN game_categories gc ON gc.category_id=c.id
                    WHERE gc.game_id=?""", (game["id"],)).fetchall()
                self.assertEqual({item["slug"] for item in record["classification"]["categories"]},
                                 {row[0] for row in categories})
        self.assertIn(f'data-portal="{address}"'.encode(), read("/"))
        for game in receipt["games"]:
            image = records[game["source_slug"]]["media"]["card_image"]["url"]
            accepted = (demo_content.SHARED_MAC if demo_content.SHARED_MAC.is_dir() else demo_content.ROOT)
            expected = (accepted / unquote(urlsplit(image).path).lstrip("/")).read_bytes()
            self.assertEqual(read("/game-thumb/" + game["slug"]), expected, game["slug"])
            self.assertIn(game["title"].encode(), read("/games/" + game["slug"]))
            player = read("/play-frame/" + game["slug"])
            self.assertGreater(len(player), 512)
            self.assertNotEqual(game["slug"], "sky-sort")
        for listed in receipt["listed_lessons"]:
            self.assertIn(b"Lesson", read("/library/lesson/" + listed))

        passwords = json.loads((root / "demo-passwords.json").read_bytes())
        for owner in {lesson["owner"] for lesson in receipt["lessons"]}:
            client = build_opener(HTTPCookieProcessor(CookieJar()))
            with client.open(address + "/login", timeout=8) as response:
                token = re.search(r'name="csrf_token" value="([^"]+)"', response.read().decode())[1]

            def post(path, data):
                request = Request(address + path, data=urlencode({**data, "csrf_token": token}).encode())
                return client.open(request, timeout=8)

            with post("/login", {"login": owner, "password": passwords[owner]}) as response:
                token = re.search(r'name="csrf_token" value="([^"]+)"', response.read().decode())[1]
            for lesson in (item for item in receipt["lessons"] if item["owner"] == owner):
                with post("/api/community/lesson-records/open", {"id": lesson["id"]}) as response:
                    source = json.load(response)["text"]
                with post("/api/community/lesson-records/check", {"text": source, "source": "teacher-notes"}) as response:
                    checked = json.load(response)
                self.assertEqual(any(mark["severity"] == "red" for mark in checked["problems"]), lesson["red"])
                self.assertEqual(bool(checked["draft"]), lesson["draft"])
        origin = root / "play/catalogue/v4"
        pointer = json.loads((origin / "current.json").read_bytes())
        manifest = json.loads((origin / pointer["manifest"]).read_bytes())
        self.assertEqual(manifest["counts"]["listed"], 4)
        self.assertTrue((origin / pointer["manifest"]).with_suffix(".sig").is_file())
