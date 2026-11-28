"""Game cartridges (the owner's names, 7 Nov 2026): the two tables (migration 21) and their rollback script.

Synthetic accounts and data only. The format itself is tested in test_cartridge_format.py and the Make a cartridge
page in test_make_cartridge.py.
"""
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures

PORTAL = Path(__file__).resolve().parents[1]


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_migration_21_adds_two_empty_tables_and_runs_twice_safely(self):
        from app.migrations import CARTRIDGE_TABLES, MIGRATIONS, _m021_game_cartridges
        self.assertIn((21, "game_cartridges"), [migration[:2] for migration in MIGRATIONS])
        with self.fx.db() as db:
            _m021_game_cartridges(db)
            _m021_game_cartridges(db)
            for table in CARTRIDGE_TABLES:
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)
            self.assertEqual(db.execute("SELECT name FROM schema_migrations WHERE version=21").fetchone()[0], "game_cartridges")
            self.assertIn("idx_cartridge_owner", {row[1] for row in db.execute("PRAGMA index_list(game_cartridges)")})
            self.assertIn("idx_cartridge_version_author", {row[1] for row in db.execute("PRAGMA index_list(game_cartridge_versions)")})
            db.execute("""INSERT INTO game_cartridges (public_id, owner_id, title, created_at, updated_at)
                          VALUES ('a' || hex(randomblob(15)), 1, 'T', 'x', 'x')""")
            self.assertEqual(db.execute("SELECT visibility, status, summary_json FROM game_cartridges").fetchone()[:],
                             ("private", "active", "{}"), "private and active unless the code says otherwise")
            for column, value in (("visibility", "everyone"), ("status", "deleted")):
                with self.assertRaises(sqlite3.IntegrityError, msg=column):
                    db.execute(f"UPDATE game_cartridges SET {column}=?", (value,))
            for reserved in ("link", "public"):
                db.execute("UPDATE game_cartridges SET visibility=?", (reserved,))
            db.execute("""INSERT INTO game_cartridge_versions (cartridge_id, version_number, format, content_json,
                          content_sha256, byte_size, created_by, created_at) VALUES (1, 1, 'cbg-cartridge/1', '{}', ?, 2, 1, 'x')""", ("0" * 64,))
            with self.assertRaises(sqlite3.IntegrityError, msg="one row per cartridge and version"):
                db.execute("""INSERT INTO game_cartridge_versions (cartridge_id, version_number, format, content_json,
                              content_sha256, byte_size, created_by, created_at) VALUES (1, 1, 'cbg-cartridge/1', '{}', ?, 2, 1, 'x')""", ("0" * 64,))
            db.rollback()
        self.assertEqual(CARTRIDGE_TABLES, ("game_cartridge_versions", "game_cartridges"))
        script = (PORTAL / "scripts/rollback_cartridge_tables.py").read_text(encoding="utf-8")
        self.assertIn('CARTRIDGE_TABLES = ("game_cartridge_versions", "game_cartridges")', script)
        for frozen in ("app/schema.sql", "app/schema_mysql.sql"):
            self.assertNotIn("game_cartridges", (PORTAL / frozen).read_text(encoding="utf-8"), "the v3.2 baseline stays as it is")


class RollbackTests(unittest.TestCase):
    def test_the_ledger_row_and_the_tables_go_together_under_the_startup_lock(self):
        script = (PORTAL / "scripts/rollback_cartridge_tables.py").read_text(encoding="utf-8")
        drop = script[script.index("def _drop("):script.index("def main(")]
        self.assertIn('STARTUP_LOCK = "classboard_games_portal_startup_v32"', script)
        self.assertIn('db.execute("SELECT GET_LOCK(?, ?)", (STARTUP_LOCK, 30))', drop)
        self.assertEqual(drop.count("db.commit()"), 1, "one commit for the ledger row and the tables")
        self.assertLess(drop.index("DELETE FROM schema_migrations"), drop.index("DROP TABLE"))
        self.assertIn("db.rollback()", drop)
        self.assertIn("roll the code back first", script)
        self.assertIn("os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600", script)

    def test_dry_run_export_and_drop_touch_only_the_cartridges(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        database = folder / "portal.sqlite3"
        db = sqlite3.connect(database)
        db.executescript("""CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT);
            INSERT INTO schema_migrations VALUES (20,'game_moments','x'),(21,'game_cartridges','x');
            CREATE TABLE games (id INTEGER PRIMARY KEY, title TEXT); INSERT INTO games VALUES (7,'Kept');
            CREATE TABLE game_moments (game_id INTEGER NOT NULL, moment TEXT NOT NULL); INSERT INTO game_moments VALUES (7,'team');
            CREATE TABLE game_cartridges (id INTEGER PRIMARY KEY, public_id TEXT, owner_id INTEGER, title TEXT);
            INSERT INTO game_cartridges VALUES (1, 'abc', 3, 'My body');
            CREATE TABLE game_cartridge_versions (id INTEGER PRIMARY KEY, cartridge_id INTEGER, version_number INTEGER, content_json TEXT);
            INSERT INTO game_cartridge_versions VALUES (1, 1, 1, '{"title":"My body"}'), (2, 1, 2, '{"title":"My body 2"}');""")
        db.commit()
        db.close()
        script = [sys.executable, str(PORTAL / "scripts/rollback_cartridge_tables.py"), "--sqlite", str(database)]
        dry = json.loads(subprocess.run(script, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(dry, {"tables": {"game_cartridge_versions": 2, "game_cartridges": 1}, "missing": [],
                               "ledger_row_21": True, "dropped": False, "exported": None})
        for refused in (script + ["--drop"], script + ["--drop", "--confirm", "drop lesson moments"]):
            self.assertNotEqual(subprocess.run(refused, capture_output=True, text=True).returncode, 0)
        export = folder / "cartridges.json"
        export.write_text("kept", encoding="utf-8")
        self.assertNotEqual(subprocess.run(script + ["--export", str(export)], capture_output=True, text=True).returncode, 0,
                            "an existing file is never overwritten")
        self.assertEqual(export.read_text(encoding="utf-8"), "kept")
        export = folder / "cartridges-new.json"
        done = json.loads(subprocess.run(script + ["--export", str(export), "--drop", "--confirm", "drop game cartridges"],
                                         capture_output=True, text=True, check=True).stdout)
        self.assertTrue(done["dropped"])
        saved = json.loads(export.read_text(encoding="utf-8"))
        self.assertEqual([row["content_json"] for row in saved["game_cartridge_versions"]],
                         ['{"title":"My body"}', '{"title":"My body 2"}'], "the teachers' work is in the export, every version")
        self.assertEqual(export.stat().st_mode & 0o777, 0o600)
        db = sqlite3.connect(database)
        self.assertEqual(db.execute("SELECT title FROM games").fetchall(), [("Kept",)])
        self.assertEqual(db.execute("SELECT moment FROM game_moments").fetchall(), [("team",)])
        self.assertEqual(db.execute("SELECT version FROM schema_migrations").fetchall(), [(20,)])
        for table in ("game_cartridges", "game_cartridge_versions"):
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name=?", (table,)).fetchone(), table)
        db.close()


SAMPLE = json.loads((PORTAL / "app/services/data/cartridge_prompts.json").read_text(encoding="utf-8"))["sample"]


class StoreTests(unittest.TestCase):
    """Saving, editing, archiving and reading cartridges: only ever the teacher's own."""

    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        from app.services.auth_service import hash_password
        from app.services.security import iso
        with self.fx.db() as db:
            self.fx.execute(db, """INSERT INTO users (username,email,password_hash,display_name,role,status,email_verified_at,
                auth_version,created_at,updated_at) VALUES ('teacher2','teacher2@example.invalid',?,'Teacher Two','teacher','active',?,1,?,?)""",
                (hash_password(fixtures.PASSWORD), iso(), iso(), iso()))
        self.other = self.fx.login("teacher2")

    def post(self, client, path, data):
        with self.fx.post(client, "/api/community/cartridges" + path, data) as response:
            return response.status_code, response.get_json(silent=True)

    def get(self, client, path):
        with client.get(path) as response:
            return response.status_code, response.get_json(silent=True)

    def rows(self, table):
        with self.fx.db() as db:
            return [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()]

    def test_save_keeps_only_the_checked_cartridge_and_every_version(self):
        status, saved = self.post(self.fx.owner, "", {"text": SAMPLE})
        self.assertEqual((status, saved["revision"], saved["version"]), (201, 1, 1))
        self.assertRegex(saved["public_id"], r"^[0-9a-f]{32}$")
        [row] = self.rows("game_cartridges")
        self.assertEqual((row["title"], row["visibility"], row["status"], row["current_version"]), ("My body", "private", "active", 1))
        self.assertEqual(json.loads(row["summary_json"])["cards"], 19)
        [version] = self.rows("game_cartridge_versions")
        stored = json.loads(version["content_json"])
        self.assertEqual((stored["format"], stored["title"], len(stored["cards"])), ("cbg-cartridge/1", "My body", 19))
        self.assertNotIn("NOTE", version["content_json"], "the chat tool's notes are never stored")
        self.assertEqual(version["byte_size"], len(version["content_json"].encode("utf-8")))
        status, again = self.post(self.fx.owner, "/" + saved["public_id"] + "/save", {"text": SAMPLE, "revision": 1})
        self.assertEqual((status, again["changed"], again["version"]), (200, False, 1), "the same cartridge writes nothing")
        changed = SAMPLE.replace("Title: My body", "Title: My body and me")
        status, again = self.post(self.fx.owner, "/" + saved["public_id"] + "/save", {"text": changed, "revision": 1})
        self.assertEqual((status, again["changed"], again["version"], again["revision"]), (200, True, 2, 2))
        self.assertEqual([v["version_number"] for v in self.rows("game_cartridge_versions")], [1, 2], "versions are only added")
        self.assertEqual(json.loads(self.rows("game_cartridge_versions")[0]["content_json"])["title"], "My body", "version 1 never changes")
        status, stale = self.post(self.fx.owner, "/" + saved["public_id"] + "/save", {"text": SAMPLE, "revision": 1})
        self.assertEqual(status, 409, "a page left open in another tab cannot overwrite newer work")
        with self.fx.db() as db:
            actions = [r["action"] for r in db.execute("SELECT action FROM audit_events WHERE entity_type='cartridge' ORDER BY id").fetchall()]
            self.assertEqual(actions, ["cartridge.create", "cartridge.save"])
            self.assertNotIn("My body", "".join(r["meta_json"] or "" for r in db.execute("SELECT meta_json FROM audit_events WHERE entity_type='cartridge'").fetchall()))

    def test_red_problems_several_cartridges_and_signed_out_never_save(self):
        self.assertEqual(self.post(self.fx.anon, "", {"text": SAMPLE})[0], 401)
        status, refused = self.post(self.fx.owner, "", {"text": "GAME CARTRIDGE\nTitle: Bad\nWORDS\ncat | see www.example.com\nEND CARTRIDGE"})
        self.assertEqual((status, refused["error"]), (400, "Fix the lines marked in red before saving."))
        self.assertEqual([p["kind"] for p in refused["problems"]], ["link_or_contact"])
        two = "GAME CARTRIDGE\nTitle: A\nWORDS\ncat\nEND CARTRIDGE\nGAME CARTRIDGE\nTitle: B\nWORDS\ndog\nEND CARTRIDGE"
        self.assertEqual(self.post(self.fx.owner, "", {"text": two})[0], 400)
        self.assertEqual(self.post(self.fx.owner, "", {"text": "Hello"})[0], 400)
        self.assertEqual(self.rows("game_cartridges"), [])

    def test_only_the_teacher_ever_reaches_her_cartridge(self):
        _, saved = self.post(self.fx.owner, "", {"text": SAMPLE})
        key = saved["public_id"]
        status, mine = self.get(self.fx.owner, "/api/studio/cartridges/" + key)
        self.assertEqual((status, mine["title"], mine["version"]), (200, "My body", 1))
        self.assertTrue(mine["text"].startswith("GAME CARTRIDGE\nTitle: My body"))
        self.assertIn("Meanings in: 繁體中文", mine["text"])
        staff = [self.other, self.fx.login("moderator"), self.fx.login("operator")]
        for client in staff:
            self.assertEqual(self.get(client, "/api/studio/cartridges/" + key)[0], 404, "other teachers and staff alike")
            self.assertEqual(self.get(client, "/api/studio/cartridges/" + key + "/play")[0], 404)
            self.assertEqual(self.post(client, "/" + key + "/save", {"text": SAMPLE, "revision": 1})[0], 404)
            self.assertEqual(self.post(client, "/" + key + "/archive", {"revision": 1})[0], 404)
            self.assertEqual(self.get(client, "/api/studio/my-cartridges")[1]["cartridges"], [])
            with client.get("/dashboard/lessons/" + key) as response:
                self.assertEqual(response.status_code, 404)
        self.assertEqual(self.get(self.fx.owner, "/api/studio/cartridges/" + key.upper())[0], 404, "ids are lower case only")
        for path in ("/api/library/my-cartridges", "/api/library/cartridges/" + key, "/api/library/cartridges/" + key + "/play"):
            self.assertEqual(self.get(self.fx.anon, path)[0], 404, "never on the public library")
        self.assertEqual(self.get(self.fx.anon, "/api/studio/my-cartridges")[0], 401)
        with self.fx.anon.get("/dashboard/lessons") as response:
            self.assertEqual(response.status_code, 302, "visitors are asked to sign in")
        with self.fx.owner.get("/dashboard/lessons/" + key) as response:
            page = response.get_data(as_text=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn('data-view="make-lesson"', page)
            self.assertIn(f'data-id="{key}"', page)
            self.assertIn('content="noindex,nofollow"', page)

    def test_ids_are_lower_case_hex_before_any_lookup(self):
        """MariaDB compares public ids without case (utf8mb4_unicode_ci), so the id is checked before the database."""
        from app.services import cartridge_store
        row = {"id": 1, "owner_id": 7, "status": "active"}
        real = cartridge_store.fetchone
        cartridge_store.fetchone = lambda *args, **kwargs: row
        try:
            self.assertIs(cartridge_store.owned(None, "a" * 32, {"id": 7}), row)
            for bad in ("A" * 32, "a" * 31, "a" * 33, "g" * 32, "a" * 31 + "\n", None, 32):
                with self.assertRaises(cartridge_store.CartridgeError, msg=repr(bad)) as raised:
                    cartridge_store.owned(None, bad, {"id": 7})
                self.assertEqual(raised.exception.status, 404)
        finally:
            cartridge_store.fetchone = real

    def test_archive_restore_and_the_game_form(self):
        _, saved = self.post(self.fx.owner, "", {"text": SAMPLE})
        key = saved["public_id"]
        status, play = self.get(self.fx.owner, "/api/studio/cartridges/" + key + "/play")
        self.assertEqual(status, 200)
        self.assertEqual(set(play["cartridge"]), {"format", "title", "taught_in", "meanings_in", "groups", "cards", "sentences", "questions"})
        self.assertIn("From: Unit 3", SAMPLE)
        self.assertNotIn("Unit 3", json.dumps(play, ensure_ascii=False), "never the private From note")
        status, archived = self.post(self.fx.owner, "/" + key + "/archive", {"revision": 1})
        self.assertEqual((status, archived["status"], archived["revision"]), (200, "archived", 2))
        self.assertEqual(self.get(self.fx.owner, "/api/studio/my-cartridges")[1], {"cartridges": [], "archived": 1})
        self.assertEqual([c["title"] for c in self.get(self.fx.owner, "/api/studio/my-cartridges?archived=1")[1]["cartridges"]], ["My body"])
        self.assertEqual(self.get(self.fx.owner, "/api/studio/cartridges/" + key + "/play")[0], 404, "an archived cartridge plays nowhere")
        self.assertEqual(self.post(self.fx.owner, "/" + key + "/save", {"text": SAMPLE, "revision": 2})[0], 409, "restore before editing")
        self.assertEqual(self.post(self.fx.owner, "/" + key + "/restore", {"revision": 2})[1]["status"], "active")
        self.assertEqual(self.post(self.fx.owner, "/" + key + "/delete", {"revision": 3})[0], 404, "nothing else, and nothing is ever deleted")

    def test_the_limits_per_teacher(self):
        from app.services import cartridge_store
        _, saved = self.post(self.fx.owner, "", {"text": SAMPLE})
        with self.fx.db() as db:
            for n in range(cartridge_store.MAX_ACTIVE - 1):
                self.fx.execute(db, """INSERT INTO game_cartridges (public_id, owner_id, title, created_at, updated_at)
                    VALUES (?, ?, 'Filler', 'x', 'x')""", (f"{n:032x}", self.fx.ids["creator"]))
        status, refused = self.post(self.fx.owner, "", {"text": SAMPLE})
        self.assertEqual((status, refused["error"]), (400, "You have 200 lessons. Archive one to make room."))
        self.assertEqual(self.post(self.other, "", {"text": SAMPLE})[0], 201, "each teacher has her own room")
        self.post(self.fx.owner, "/" + saved["public_id"] + "/archive", {"revision": 1})
        self.assertEqual(self.post(self.fx.owner, "", {"text": SAMPLE})[0], 201)
        self.assertEqual(self.post(self.fx.owner, "/" + saved["public_id"] + "/restore", {"revision": 2})[0], 400,
                         "restoring checks the room again")
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE game_cartridge_versions SET byte_size=? WHERE created_by=?",
                            (cartridge_store.MAX_TEACHER_BYTES, self.fx.ids["creator"]))
        self.post(self.fx.owner, "/" + saved["public_id"] + "/restore", {"revision": 2})
        status, refused = self.post(self.other, "", {"text": SAMPLE})
        self.assertEqual(status, 201, "another teacher's storage is her own")

    def sized(self, public_id, version_number, byte_size):
        """Pretend a stored version is this big (the bytes themselves stay as they are)."""
        with self.fx.db() as db:
            self.fx.execute(db, """UPDATE game_cartridge_versions SET byte_size=? WHERE version_number=?
                AND cartridge_id=(SELECT id FROM game_cartridges WHERE public_id=?)""", (byte_size, version_number, public_id))

    def test_the_room_counts_current_versions_and_saved_versions_have_their_own_limit(self):
        """Old versions are kept for good: they never use up the room for current work, and have a limit of their own."""
        from app.services import cartridge_store
        full, history = "Your lessons have reached the storage limit.", "Your lessons’ saved versions have reached the storage limit."
        _, first = self.post(self.fx.owner, "", {"text": SAMPLE})
        a = first["public_id"]
        self.assertEqual(self.post(self.fx.owner, "/" + a + "/save", {"text": SAMPLE.replace("Title: My body", "Title: My body and me"),
                                                                       "revision": 1})[0], 200)
        self.sized(a, 1, cartridge_store.MAX_TEACHER_BYTES)
        status, second = self.post(self.fx.owner, "", {"text": SAMPLE})
        self.assertEqual(status, 201, "an old version never counts against current work")
        b = second["public_id"]
        self.assertEqual(self.post(self.fx.owner, "/" + b + "/archive", {"revision": 1})[0], 200)
        self.sized(b, 1, cartridge_store.MAX_TEACHER_BYTES - 3000)
        self.assertEqual(self.post(self.fx.owner, "", {"text": SAMPLE}), (400, {"error": full}),
                         "an archived cartridge's current version still counts")
        status, grown = self.post(self.fx.owner, "/" + a + "/save", {"text": SAMPLE.replace("Title: My body", "Title: My body and me again"),
                                                                     "revision": 2})
        self.assertEqual((status, grown["version"]), (200, 3), "a new version adds only what it grew by")
        self.sized(b, 1, 100)
        self.sized(a, 1, cartridge_store.MAX_HISTORY_BYTES)
        self.assertEqual(self.post(self.fx.owner, "", {"text": SAMPLE}), (400, {"error": history}))
        self.assertEqual(self.post(self.fx.owner, "/" + a + "/save", {"text": SAMPLE, "revision": 3}), (400, {"error": history}))
        self.assertEqual(len(self.rows("game_cartridge_versions")), 4, "nothing was deleted to make room")
        self.assertEqual(self.post(self.other, "", {"text": SAMPLE})[0], 201, "another teacher's history is her own")

    def size(self, text):
        """The bytes this text's cartridge is stored as."""
        from app.services import cartridge_store, cartridges
        return len(cartridges.canonical_json(cartridge_store.parse_form({"text": text}))[0])

    def current_bytes(self):
        """What the room counts: each cartridge's current version."""
        with self.fx.db() as db:
            return self.fx.fetchone(db, """SELECT SUM(v.byte_size) AS used FROM game_cartridges c JOIN game_cartridge_versions v
                ON v.cartridge_id=c.id AND v.version_number=c.current_version WHERE c.owner_id=?""", (self.fx.ids["creator"],))["used"]

    def test_a_new_version_grows_only_into_the_room_that_is_left(self):
        """A second cartridge holds the bulk, so the current versions sit 10 bytes under the limit: a save may grow a
        cartridge by those 10 bytes and never by more, and a save that makes it smaller is always kept."""
        from app.services import cartridge_store
        full = "Your lessons have reached the storage limit."
        _, first = self.post(self.fx.owner, "", {"text": SAMPLE})
        _, bulk = self.post(self.fx.owner, "", {"text": SAMPLE})
        a, size = first["public_id"], self.size(SAMPLE)
        self.sized(bulk["public_id"], 1, cartridge_store.MAX_TEACHER_BYTES - size - 10)
        self.assertEqual(self.current_bytes(), cartridge_store.MAX_TEACHER_BYTES - 10)
        grown, filled = (SAMPLE.replace("Title: My body", "Title: My body and " + more) for more in ("my hands", "hands"))
        smaller = SAMPLE.replace("ten | 十 | 🔟\n", "")
        self.assertEqual((self.size(grown) - size, self.size(filled) - size), (13, 10))
        self.assertLess(self.size(smaller), size)
        self.assertEqual(self.post(self.fx.owner, "/" + a + "/save", {"text": grown, "revision": 1}), (400, {"error": full}),
                         "13 bytes bigger, with 10 bytes of room")
        status, saved = self.post(self.fx.owner, "/" + a + "/save", {"text": filled, "revision": 1})
        self.assertEqual((status, saved.get("version")), (200, 2), "exactly the room that was left")
        self.assertEqual(self.current_bytes(), cartridge_store.MAX_TEACHER_BYTES)
        status, saved = self.post(self.fx.owner, "/" + a + "/save", {"text": smaller, "revision": 2})
        self.assertEqual((status, saved.get("version")), (200, 3), "at the limit, a smaller version is still kept")

    def test_a_teacher_keeps_at_most_1000_cartridges_in_all(self):
        """Archived cartridges count too: with 999 in all, one more is made and the next is refused."""
        from app.services import cartridge_store
        with self.fx.db() as db:
            for n in range(cartridge_store.MAX_TOTAL - 1):
                self.fx.execute(db, """INSERT INTO game_cartridges (public_id, owner_id, title, status, created_at, updated_at)
                    VALUES (?, ?, 'Filler', 'archived', 'x', 'x')""", (f"{n:032x}", self.fx.ids["creator"]))
        self.assertEqual(self.post(self.fx.owner, "", {"text": SAMPLE})[0], 201, "the thousandth")
        self.assertEqual(self.post(self.fx.owner, "", {"text": SAMPLE}), (400, {"error": "Your lessons have reached the storage limit."}))
        self.assertEqual(len(self.rows("game_cartridges")), cartridge_store.MAX_TOTAL)
        self.assertEqual(self.post(self.other, "", {"text": SAMPLE})[0], 201, "another teacher's thousand are her own")

    def test_restoring_never_counts_a_cartridge_twice(self):
        """An archived cartridge's current version already counts against the room, so with the current versions
        exactly at the limit (and fewer than 200 active) it is restored, while a new cartridge is refused."""
        from app.services import cartridge_store
        _, first = self.post(self.fx.owner, "", {"text": SAMPLE})
        _, bulk = self.post(self.fx.owner, "", {"text": SAMPLE})
        a = first["public_id"]
        self.assertEqual(self.post(self.fx.owner, "/" + a + "/archive", {"revision": 1})[0], 200)
        self.sized(bulk["public_id"], 1, cartridge_store.MAX_TEACHER_BYTES - self.size(SAMPLE))
        self.assertEqual(self.current_bytes(), cartridge_store.MAX_TEACHER_BYTES, "the archived one counts already")
        self.assertEqual(self.post(self.fx.owner, "", {"text": SAMPLE}), (400, {"error": "Your lessons have reached the storage limit."}))
        status, restored = self.post(self.fx.owner, "/" + a + "/restore", {"revision": 2})
        self.assertEqual((status, restored.get("status"), restored.get("revision")), (200, "active", 3), "its bytes already count")
        self.assertEqual(self.current_bytes(), cartridge_store.MAX_TEACHER_BYTES, "restoring adds nothing")

    def test_every_archived_cartridge_is_listed(self):
        """Up to 200 can be active, but nearly 1000 archived: that list is cut at 1000, not 200."""
        from app.services import cartridge_store
        _, saved = self.post(self.fx.owner, "", {"text": SAMPLE})
        with self.fx.db() as db:
            for n in range(cartridge_store.MAX_ACTIVE + 5):
                self.fx.execute(db, """INSERT INTO game_cartridges (public_id, owner_id, title, status, created_at, updated_at)
                    VALUES (?, ?, 'Filler', 'archived', 'x', 'x')""", (f"{n:032x}", self.fx.ids["creator"]))
        status, archived = self.get(self.fx.owner, "/api/studio/my-cartridges?archived=1")
        self.assertEqual((status, len(archived["cartridges"]), archived["active"]), (200, 205, 1))
        status, active = self.get(self.fx.owner, "/api/studio/my-cartridges")
        self.assertEqual(([c["public_id"] for c in active["cartridges"]], active["archived"]), ([saved["public_id"]], 205))

    def test_a_page_left_open_elsewhere_learns_the_current_revision(self):
        """The 409 carries the cartridge's revision and status, so the page keeps her text and she saves knowingly."""
        stale = "This lesson changed in another tab or on another device."
        _, saved = self.post(self.fx.owner, "", {"text": SAMPLE})
        key = saved["public_id"]
        changed = SAMPLE.replace("Title: My body", "Title: My body and me")
        self.assertEqual(self.post(self.fx.owner, "/" + key + "/save", {"text": changed, "revision": 1})[0], 200)
        self.assertEqual(self.post(self.fx.owner, "/" + key + "/save", {"text": SAMPLE, "revision": 1}),
                         (409, {"error": stale, "revision": 2, "status": "active"}))
        status, again = self.post(self.fx.owner, "/" + key + "/save", {"text": SAMPLE, "revision": 2})
        self.assertEqual((status, again["changed"], again["version"], again["revision"]), (200, True, 3, 3), "her version, saved knowingly")
        for action, form in (("archive", {"revision": 1}), ("restore", {"revision": 2}), ("save", {"text": SAMPLE}),
                             ("save", {"text": SAMPLE, "revision": "three"})):
            self.assertEqual(self.post(self.fx.owner, "/" + key + "/" + action, form), (409, {"error": stale, "revision": 3, "status": "active"}),
                             (action, form))
        self.assertEqual(self.post(self.fx.owner, "/" + key + "/archive", {"revision": 3})[0], 200)
        self.assertEqual(self.post(self.fx.owner, "/" + key + "/save", {"text": changed, "revision": 3}),
                         (409, {"error": stale, "revision": 4, "status": "archived"}), "archived in another tab")
        self.assertEqual(self.post(self.fx.owner, "/" + key + "/save", {"text": changed, "revision": 4}),
                         (409, {"error": "Restore this lesson before editing it.", "revision": 4, "status": "archived"}))
        self.assertEqual(self.post(self.other, "/" + key + "/save", {"text": SAMPLE, "revision": 4}),
                         (404, {"error": "This lesson is unavailable."}), "nothing about another teacher's cartridge")

    def test_the_answers_name_what_was_saved(self):
        status, saved = self.post(self.fx.owner, "", {"text": SAMPLE})
        self.assertEqual((status, saved["title"], saved["summary"]["cards"], saved["summary"]["questions"]), (201, "My body", 19, 8))
        self.assertEqual(saved["summary"], json.loads(self.rows("game_cartridges")[0]["summary_json"]), "the summary My cartridges lists")
        changed = SAMPLE.replace("Title: My body", "Title: My body and me").replace("ten | 十 | 🔟\n", "")
        status, again = self.post(self.fx.owner, "/" + saved["public_id"] + "/save", {"text": changed, "revision": 1})
        self.assertEqual((status, again["changed"], again["title"], again["summary"]["cards"]), (200, True, "My body and me", 18))
        status, same = self.post(self.fx.owner, "/" + saved["public_id"] + "/save", {"text": changed, "revision": 2})
        self.assertEqual((status, same["changed"], same["title"], same["summary"]), (200, False, "My body and me", again["summary"]))
        with self.fx.db() as db:
            metas = "".join(r["meta_json"] or "" for r in db.execute("SELECT meta_json FROM audit_events WHERE entity_type='cartridge'").fetchall())
        self.assertNotIn("My body", metas, "the audit rows still hold no cartridge text")
        self.assertNotIn("head", metas)


if __name__ == "__main__":
    unittest.main()
