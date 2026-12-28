"""Real database/file regressions for retirement of automatic fixture deletion."""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest


PORTAL = Path(__file__).resolve().parents[1]
MARKER = "legacy_demo_fixture_cleanup_v32"
TEST_STARTUP_SECRET = "synthetic-startup-preservation-secret-2026"
PUBLICATION_TABLES = {"publication_outbox", "catalogue_listings", "publication_revisions",
                      "publication_state", "blocked_file_hashes"}
LESSON_DELIVERY_TABLES = {"lesson_codes", "lesson_seal_log", "lesson_pairings", "board_playlists", "lesson_trust"}
LESSON_SEARCH_TABLES = {
    "taxonomy_values", "taxonomy_terms", "search_word_rules", "taxonomy_relations", "lesson_facets",
    "lesson_facet_grades", "lesson_alignments", "unit_focus", "lesson_terms", "lesson_term_deletes",
    "lesson_private_index", "search_zero_seen", "search_zero_weekly", "lesson_search_epoch",
    "lesson_search_eligibility", "lesson_search_generations", "lesson_private_sources", "lesson_pair_confirmations",
}
LESSON_LIBRARY_TABLES = {
    "lesson_library", "lesson_submissions", "lesson_contributors", "lesson_reports", "lesson_moderation_log",
    "lesson_line_holds", "lesson_copy_reviews", "lesson_rights_requests", "lesson_shelf_seals",
}
LESSON_CLASS_TABLES = {"lesson_use_receipts", "lesson_merits", "lesson_saves", "lesson_collections",
                       "lesson_collection_items", "teacher_classes"}
# Migration 28 (D94): owner holds, bans, banned fingerprints and copyright checks, all empty at startup.
COPYRIGHT_TABLES = {"game_owner_holds", "game_bans", "banned_fingerprints", "copyright_checks"}
# Migration 29 (3.4): the home room of each game in the Game Well, empty at startup.
ROOM_TABLES = {"game_rooms"}
# Migration 30 (3.5.4): the tools that teachers connected, empty at startup.
CONNECTOR_TABLES = {"connector_grants", "connector_tokens"}
LESSON_VOICE_TABLES = {"lesson_voice_jobs", "lesson_voice_clips", "lesson_voice_packs",
                       "lesson_voice_pack_lines", "lesson_voice_grants"}
SEEDED_SEARCH_TABLES = {"taxonomy_values", "taxonomy_terms", "lesson_search_epoch"}


class StartupDataPreservationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cbg-startup-preservation-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.database = self.root / "existing.sqlite3"
        self.storage = self.root / "storage"
        self.storage.mkdir()

    def seed(self, *, games=False, marker=None, schema_version=None):
        tree = ast.parse((PORTAL / "app/migrations.py").read_text())
        migrations = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                          and any(isinstance(target, ast.Name) and target.id == "MIGRATIONS" for target in node.targets))
        ledger = [(ast.literal_eval(item.elts[0]), ast.literal_eval(item.elts[1]), "2026-09-01") for item in migrations.elts]
        schema = (PORTAL / "app/schema.sql").read_text()
        if schema_version == 10:
            ledger = [row for row in ledger if row[0] <= 10]
            schema = re.sub(r"^  (?:profile_theme|cover_mode|cover_path|cover_text|creation_type|learning_objective|runtime_type|external_url) .+\n", "", schema, flags=re.M)
        with sqlite3.connect(self.database) as db:
            db.executescript(schema)
            db.executemany("INSERT INTO schema_migrations VALUES (?,?,?)", ledger)
            db.execute("""INSERT INTO users(id,username,email,password_hash,display_name,bio,role,status,
                          email_verified_at,auth_version,terms_accepted_at,terms_version,created_at,updated_at)
                          VALUES (7,'demo_teacher','teacher@example.invalid','existing-private-hash',
                          'Existing teacher','Keep this profile','teacher','active','2026-08-01',3,
                          '2026-08-01','v1','2026-08-01','2026-09-01')""")
            db.execute("INSERT INTO auth_tokens(id,user_id,purpose,token_hash,expires_at,created_at) VALUES (8,7,'password_reset','existing-token-hash','2027-01-01','2026-09-01')")
            db.execute("INSERT INTO sessions(id,user_id,created_at,expires_at) VALUES ('existing-session',7,'2026-09-01','2027-01-01')")
            db.execute("INSERT INTO licences(id,slug,name,summary) VALUES (11,'existing','Existing licence','Preserve')")
            db.execute("INSERT INTO categories(id,slug,name) VALUES (12,'existing','Existing category')")
            db.execute("INSERT INTO site_settings VALUES ('existing-setting','keep-existing-value')")
            if marker is not None:
                db.execute("INSERT INTO site_settings VALUES (?,?)", (MARKER, marker))
            if games:
                db.execute("""INSERT INTO users(id,username,email,password_hash,role,status,created_at,updated_at)
                              VALUES (9,'other_teacher','other@example.invalid','other-private-hash','teacher','active','2026-08-01','2026-09-01')""")
                db.execute("""INSERT INTO games(id,public_id,slug,owner_id,title,status,licence_id,current_version,created_at,updated_at)
                              VALUES (21,'demodemo','colour-rush-demo',7,'Colour Rush (Demo Fixture)','published',11,2,'2026-08-01','2026-09-01')""")
                db.execute("""INSERT INTO games(id,public_id,slug,owner_id,title,status,licence_id,parent_game_id,root_game_id,created_at,updated_at)
                              VALUES (22,'relatedgame','existing-remix',9,'Existing remix','draft',11,21,21,'2026-08-02','2026-09-02')""")
                db.execute("INSERT INTO game_categories(game_id,category_id) VALUES (21,12)")
                for version in (1, 2):
                    html = f"games/demodemo/v{version}/index.html"
                    source = f"sources/demodemo/v{version}/original.zip"
                    db.execute("""INSERT INTO game_versions(id,game_id,version_number,html_path,source_zip_path,created_at,created_by)
                                  VALUES (?,?,?,?,?,'2026-09-01',7)""", (30 + version, 21, version, html, source))
                    for relative, content in ((html, f"<html>existing version {version}</html>".encode()),
                                              (source, b"PK\x03\x04original-package-" + bytes([version])),
                                              (f"games/demodemo/v{version}/assets/sound.wav", b"RIFF-existing-audio-" + bytes([version]))):
                        path = self.storage / relative
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(content)
        if schema_version is None:
            # Recreate the migrated fixture before recording its current inventory.
            self.assertEqual(self.run_isolated(code="""
                from app.db import get_db
                from app.migrations import MIGRATIONS, _m023_delivery
                with get_db() as db:
                    _m023_delivery(db)
                    for version, _name, migrate in MIGRATIONS:
                        if version in {22, 24, 25, 26, 27}:
                            migrate(db)
                print('seeded-current-lessons')
            """), "seeded-current-lessons\n")

    def inventory(self):
        with sqlite3.connect(self.database) as db:
            db.row_factory = sqlite3.Row
            names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            rows = {name: [dict(row) for row in db.execute('SELECT * FROM "' + name + '"')] for name in names}
        rows["site_settings"] = [row for row in rows["site_settings"] if row["key"] != MARKER]
        files = {path.relative_to(self.storage).as_posix(): path.read_bytes() for path in self.storage.rglob("*") if path.is_file()}
        return rows, files

    def run_isolated(self, *, environment="production", dev=False, code=None):
        origin = "https://portal-staging.classboardgames.com" if environment == "staging" else "https://portal.classboardgames.com"
        values = {key: os.environ[key] for key in ("HOME", "PATH", "LANG", "LC_ALL", "TMPDIR") if key in os.environ}
        values.update(CBG_SKIP_DOTENV="1", CBG_ENVIRONMENT=environment, CBG_DEV="1" if dev else "0",
                      SECRET_KEY=TEST_STARTUP_SECRET, BASE_PATH="", PUBLIC_BASE_URL=origin,
                      PORTAL_ORIGIN=origin, PORTAL_RELEASE="startup-preservation-test", SESSION_COOKIE_SECURE="1",
                      TERMINAL_ORIGIN="https://terminal-staging.classboardgames.com" if environment == "staging" else "",
                      TERMINAL_LAUNCH_ENABLED="0", DATABASE_URL="", DATABASE_PATH=str(self.database),
                      STORAGE_ROOT=str(self.storage), MAIL_ENABLED="0", ADMIN_BOOTSTRAP_USERNAME="",
                      ADMIN_BOOTSTRAP_EMAIL="", ADMIN_BOOTSTRAP_PASSWORD="", SQLITE_ENABLE_WAL="0")
        code = code or "from app import create_app; create_app(); create_app(); print('preserved-startup')"
        completed = subprocess.run([sys.executable, "-B", "-c", textwrap.dedent(code)], cwd=PORTAL,
                                   env=values, capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        return completed.stdout

    def assert_lessons_seed(self, rows):
        self.assertEqual(rows["lesson_search_epoch"], [{"id": 1, "epoch": 0, "active_generation": None}])
        self.assertIn({"name": "taxonomy_values", "seq": len(rows["taxonomy_values"])}, rows["sqlite_sequence"])
        self.assertTrue(any(row["code"] == "weather" and row["facet"] == "topic"
                            for row in rows["taxonomy_values"]))
        self.assertTrue(any(row["term_norm"] == "weather" for row in rows["taxonomy_terms"]))
        for table in (LESSON_DELIVERY_TABLES | LESSON_SEARCH_TABLES | LESSON_LIBRARY_TABLES | LESSON_CLASS_TABLES | LESSON_VOICE_TABLES | PUBLICATION_TABLES | COPYRIGHT_TABLES | ROOM_TABLES) - SEEDED_SEARCH_TABLES:
            self.assertEqual(rows[table], [], table)

    def check_every_environment(self):
        expected = self.inventory()
        for environment, dev in (("production", False), ("staging", False), ("production", True)):
            with self.subTest(environment=environment, dev=dev):
                with sqlite3.connect(self.database) as db:
                    db.execute("DELETE FROM site_settings WHERE key=?", (MARKER,))
                self.assertEqual(self.run_isolated(environment=environment, dev=dev), "preserved-startup\n")
                self.assertEqual(self.inventory(), expected)
                with sqlite3.connect(self.database) as db:
                    self.assertEqual(db.execute("SELECT value FROM site_settings WHERE key=?", (MARKER,)).fetchone()[0], "retired_without_cleanup")

    def test_unmarked_zero_game_demo_named_account_and_auth_records_survive_all_modes(self):
        self.seed()
        self.check_every_environment()

    def test_fixture_shaped_game_all_versions_ownership_and_asset_bytes_survive_all_modes(self):
        self.seed(games=True)
        self.check_every_environment()

    def test_existing_marker_and_all_content_survive_repeated_startup_verbatim(self):
        self.seed(games=True, marker="existing-marker-value-2026-08-01")
        expected = self.inventory()
        self.run_isolated()
        self.assertEqual(self.inventory(), expected)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT value FROM site_settings WHERE key=?", (MARKER,)).fetchone()[0], "existing-marker-value-2026-08-01")

    def test_schema10_upgrade_preserves_all_rows_files_then_accepts_existing_synthetic_login(self):
        self.seed(games=True, schema_version=10)
        from werkzeug.security import generate_password_hash
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE users SET password_hash=? WHERE id=7", (generate_password_hash("PreservedSynthetic!42", method="pbkdf2:sha256", salt_length=16),))
        before_rows, before_files = self.inventory()
        self.run_isolated()
        after_rows, after_files = self.inventory()
        self.assertEqual(before_files, after_files)
        self.assertEqual(set(after_rows) - set(before_rows),
                         {"community_recipes", "creator_seals", "recognition_programme",
                          "game_plays", "game_ratings", "game_rating_tags", "game_rating_totals",
                          "curriculum_collections", "curriculum_items",
                          "game_activity_daily", "game_activity_receipts", "game_publish_successes",
                          "game_stars", "game_star_totals", "game_comments", "game_comment_reports",
                          "game_carousel", "game_moments", "game_cartridges", "game_cartridge_versions",
                          "lesson_name_confirmations", "lesson_revocations"} |
                         LESSON_DELIVERY_TABLES | LESSON_SEARCH_TABLES | LESSON_LIBRARY_TABLES | LESSON_CLASS_TABLES | LESSON_VOICE_TABLES | PUBLICATION_TABLES | COPYRIGHT_TABLES | ROOM_TABLES | CONNECTOR_TABLES)
        self.assertEqual(after_rows["community_recipes"], [])
        for table in ("game_stars", "game_star_totals", "game_comments", "game_comment_reports", "game_carousel",
                      "game_moments", "game_cartridges", "game_cartridge_versions"):
            self.assertEqual(after_rows[table], [], table)
        self.assert_lessons_seed(after_rows)
        self.assertEqual(after_rows["game_plays"], [])
        self.assertEqual(after_rows["game_ratings"], [])
        self.assertEqual(after_rows["game_rating_tags"], [])
        self.assertEqual(after_rows["game_rating_totals"], [])
        self.assertEqual({row["user_id"] for row in after_rows["creator_seals"]},
                         {row["id"] for row in before_rows["users"]})
        self.assertTrue(all(row["seal"] == "founding" for row in after_rows["creator_seals"]))
        for table, rows in before_rows.items():
            actual = after_rows[table]
            if table == "schema_migrations":
                actual = [row for row in actual if row["version"] <= 10]
            if table == "sqlite_sequence":
                actual = [row for row in actual if row["name"] != "taxonomy_values"]
            self.assertEqual(len(rows), len(actual), table)
            for before, after in zip(rows, actual):
                self.assertEqual(before, {key: after[key] for key in before}, table)
        expected = self.inventory()
        self.run_isolated()
        self.assertEqual(self.inventory(), expected)
        output = self.run_isolated(code='''
            from app import create_app
            app = create_app()
            client = app.test_client()
            client.get('/login', base_url='https://portal.classboardgames.com')
            with client.session_transaction(base_url="https://portal.classboardgames.com") as state:
                csrf = state['_csrf']
            response = client.post('/login', data={'login':'demo_teacher', 'password':'PreservedSynthetic!42', 'csrf_token':csrf}, base_url='https://portal.classboardgames.com')
            assert response.status_code == 302
            assert client.get('/dashboard', base_url='https://portal.classboardgames.com').status_code == 200
            assert client.get('/games/colour-rush-demo/play', base_url='https://portal.classboardgames.com').status_code == 200
            frame = client.get('/play-frame/colour-rush-demo', base_url='https://portal.classboardgames.com')
            assert frame.status_code == 200 and b'existing version 2' in frame.data
            with client.get('/download/colour-rush-demo.html', base_url='https://portal.classboardgames.com') as download:
                assert download.status_code == 200 and b'existing version 2' in download.data
            print('preserved-synthetic-login-play-download')
        ''')
        self.assertEqual(output, 'preserved-synthetic-login-play-download\n')

    def test_retired_helper_allows_only_marker_insert_and_never_file_removal(self):
        self.seed(games=True)
        expected = self.inventory()
        output = self.run_isolated(code='''
            import json, sqlite3
            from pathlib import Path
            from unittest.mock import patch
            from app import config
            from app.factory import _remove_legacy_demo_fixture_once

            db = sqlite3.connect(config.DB_PATH)
            statements = []
            db.set_trace_callback(statements.append)
            def authorize(action, table, column, database, trigger):
                if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
                    return sqlite3.SQLITE_OK if (action, table) == (sqlite3.SQLITE_INSERT, "site_settings") else sqlite3.SQLITE_DENY
                if action in (sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_ALTER_TABLE):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            db.set_authorizer(authorize)
            class UnusedConfig:
                def __getattr__(self, name):
                    raise AssertionError("Retired cleanup must not consult environment or bypass settings")
            with patch("shutil.rmtree", side_effect=AssertionError("No directory deletion")), \\
                 patch.object(Path, "unlink", side_effect=AssertionError("No file deletion")), \\
                 patch("os.remove", side_effect=AssertionError("No file deletion")), \\
                 patch("os.rmdir", side_effect=AssertionError("No directory deletion")):
                _remove_legacy_demo_fixture_once(db, UnusedConfig())
                _remove_legacy_demo_fixture_once(db, UnusedConfig())
                db.commit()
            db.close()
            print(json.dumps(statements))
        ''')
        statements = json.loads(output)
        self.assertTrue(any(sql.startswith("INSERT OR IGNORE INTO site_settings") for sql in statements))
        self.assertTrue(all(sql.startswith(("BEGIN", "COMMIT", "INSERT OR IGNORE INTO site_settings")) for sql in statements), statements)
        self.assertEqual(self.inventory(), expected)

    def test_schema14_backup_restore_then_startup17_preserves_existing_content(self):
        # Rehearse on synthetic existing data only. This is not evidence of an
        # off-host production backup or a real MariaDB staging acceptance.
        self.seed(games=True, schema_version=10)
        from werkzeug.security import generate_password_hash
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE users SET password_hash=? WHERE id=7", (
                generate_password_hash("PreservedSynthetic!42", method="pbkdf2:sha256", salt_length=16),))
        self.run_isolated(code='''
            from app import create_app, migrations
            migrations.MIGRATIONS = [row for row in migrations.MIGRATIONS if row[0] <= 14]
            create_app()
            print('schema14-baseline')
        ''')
        before_rows, before_files = self.inventory()
        self.assertEqual([row["version"] for row in before_rows["schema_migrations"]], list(range(1, 15)))
        backup = self.root / "paired-backup"
        backup.mkdir()
        with sqlite3.connect(self.database) as source, sqlite3.connect(backup / "portal.sqlite3") as target:
            source.backup(target)
        shutil.copytree(self.storage, backup / "storage")
        with tempfile.TemporaryDirectory(prefix="cbg-independent-restore-") as copy_root:
            independent = Path(copy_root) / "backup"
            shutil.copytree(backup, independent)
            restored = self.root / "restored-candidate"
            shutil.copytree(independent, restored)
            self.database = restored / "portal.sqlite3"
            self.storage = restored / "storage"
            with sqlite3.connect(self.database) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(self.inventory(), (before_rows, before_files))
            self.run_isolated()
            after_rows, after_files = self.inventory()
            rating_tables = {"game_plays", "game_ratings", "game_rating_tags", "game_rating_totals",
                             "curriculum_collections", "curriculum_items",
                          "game_activity_daily", "game_activity_receipts", "game_publish_successes",
                          "game_stars", "game_star_totals", "game_comments", "game_comment_reports",
                          "game_carousel", "game_moments", "game_cartridges", "game_cartridge_versions",
                          "lesson_name_confirmations", "lesson_revocations"} | LESSON_DELIVERY_TABLES
            rating_tables |= LESSON_SEARCH_TABLES | LESSON_LIBRARY_TABLES | LESSON_CLASS_TABLES | LESSON_VOICE_TABLES | PUBLICATION_TABLES | COPYRIGHT_TABLES | ROOM_TABLES | CONNECTOR_TABLES
            self.assertEqual(set(after_rows) - set(before_rows), rating_tables)
            self.assertEqual(after_files, before_files)
            for table, rows in before_rows.items():
                actual = after_rows[table]
                if table == "schema_migrations":
                    actual = [row for row in actual if row["version"] <= 14]
                if table == "sqlite_sequence":
                    actual = [row for row in actual if row["name"] != "taxonomy_values"]
                self.assertEqual([{key: row[key] for key in before} for row, before in zip(actual, rows)], rows, table)
                self.assertEqual(len(actual), len(rows), table)
            for table in rating_tables - SEEDED_SEARCH_TABLES:
                self.assertEqual(after_rows[table], [], table)
            self.assert_lessons_seed(after_rows)
            self.assertEqual([row["version"] for row in after_rows["schema_migrations"]], list(range(1, 31)))
            self.assertEqual([row["name"] for row in after_rows["schema_migrations"][-2:]],
                             ["game_rooms", "connector"])
            expected = self.inventory()
            self.run_isolated()
            self.assertEqual(self.inventory(), expected)
            output = self.run_isolated(code='''
                from app import create_app
                app = create_app()
                client = app.test_client()
                origin = 'https://portal.classboardgames.com'
                client.get('/login', base_url=origin)
                with client.session_transaction(base_url=origin) as state:
                    csrf = state['_csrf']
                response = client.post('/login', data={'login':'demo_teacher', 'password':'PreservedSynthetic!42', 'csrf_token':csrf}, base_url=origin)
                assert response.status_code == 302
                assert client.get('/dashboard/games/21/edit', base_url=origin).status_code == 200
                assert client.get('/games/colour-rush-demo/play', base_url=origin).status_code == 200
                with client.get('/play-frame/colour-rush-demo', base_url=origin) as frame:
                    assert frame.status_code == 200 and b'existing version 2' in frame.data
                with client.get('/download/colour-rush-demo.html', base_url=origin) as download:
                    assert download.status_code == 200 and download.data == b'<html>existing version 2</html>'
                print('schema15-restored-synthetic-login-play-edit-download')
            ''')
            self.assertEqual(output, 'schema15-restored-synthetic-login-play-edit-download\n')


if __name__ == "__main__":
    unittest.main()
