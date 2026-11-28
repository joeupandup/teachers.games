"""Focused v3.2 database/storage portability tests (no live MySQL required)."""

import os
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class _FakeResult:
    def __init__(self, rows=(), keys=(), lastrowid=None, rowcount=0):
        self._rows = list(rows)
        self._keys = list(keys)
        self.lastrowid = lastrowid
        self.rowcount = rowcount

    def keys(self):
        return self._keys

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def close(self):
        return None


class _FakeConnection:
    def __init__(self):
        self.calls = []
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def exec_driver_sql(self, sql, parameters=None):
        self.calls.append((sql, parameters))
        return _FakeResult([(41, "Teacher")], ("id", "display_name"), 73, 1)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


class DatabasePortabilityV32Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        test_env = {
            "CBG_SKIP_DOTENV": "1",
            "CBG_DEV": "1",
            "SECRET_KEY": "database-portability-test-secret-key!!",
            "STORAGE_ROOT": cls.tmp.name,
            "DATABASE_PATH": str(Path(cls.tmp.name) / "portable.sqlite3"),
            "DATABASE_URL": "",
            "SQLITE_ENABLE_WAL": "1",
        }
        cls.original_env = {name: os.environ.get(name) for name in test_env}
        os.environ.update(test_env)
        from app import config
        from app import db
        from app import storage_paths

        cls.config = config
        cls.db = db
        cls.storage_paths = storage_paths
        # Keep the suite in one coherent module graph. Removing ``app`` from
        # sys.modules here left already-imported test modules holding a second
        # config/db instance and made later tests initialise one database while
        # querying another. Patch and restore the live configuration instead.
        cls.original_config = {
            "STORAGE": config.STORAGE,
            "DB_PATH": config.DB_PATH,
            "DATABASE_URL": config.DATABASE_URL,
            "DATABASE_BACKEND": config.DATABASE_BACKEND,
            "LEGACY_STORAGE_ROOTS": config.LEGACY_STORAGE_ROOTS,
            "SQLITE_ENABLE_WAL": config.SQLITE_ENABLE_WAL,
        }
        config.STORAGE = Path(cls.tmp.name)
        config.DB_PATH = config.STORAGE / "portable.sqlite3"
        config.DATABASE_URL = ""
        config.DATABASE_BACKEND = "sqlite"
        config.LEGACY_STORAGE_ROOTS = ()
        config.SQLITE_ENABLE_WAL = True

    @classmethod
    def tearDownClass(cls):
        cls.db.dispose_engine()
        for name, value in cls.original_config.items():
            setattr(cls.config, name, value)
        for name, value in cls.original_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        cls.tmp.cleanup()

    def test_database_url_normalisation_and_redaction(self):
        normalise = self.config._normalise_database_url
        self.assertEqual(
            normalise("mysql://user:pass@localhost:3306/cbg"),
            "mysql+pymysql://user:pass@localhost:3306/cbg",
        )
        self.assertEqual(
            normalise("mariadb://user:pass@db.internal/cbg"),
            "mariadb+pymysql://user:pass@db.internal/cbg",
        )
        redacted = self.config.redacted_database_url(
            "mysql://teacher:never-print-this@db.example:3306/classboard"
        )
        self.assertEqual(
            redacted,
            "mysql+pymysql://db.example:3306/classboard",
        )
        self.assertNotIn("teacher", redacted)
        self.assertNotIn("never-print-this", redacted)

    def test_mysql_translation_covers_current_sql_contract(self):
        translated = self.db.mysql_compatible_sql(
            """INSERT OR IGNORE INTO game_categories(game_id, category_id)
               VALUES (?, ?)"""
        )
        self.assertIn("INSERT INTO", translated)
        self.assertIn("ON DUPLICATE KEY UPDATE", translated)
        self.assertNotIn("INSERT IGNORE", translated)
        self.assertEqual(translated.count("%s"), 2)

        replace = self.db.mysql_compatible_sql(
            "INSERT OR REPLACE INTO site_settings(key,value) VALUES ('publish_mode', ?)"
        )
        self.assertIn("REPLACE INTO site_settings (`key`, `value`)", replace)
        self.assertIn("%s", replace)

        select = self.db.mysql_compatible_sql(
            "SELECT value FROM site_settings WHERE key = ?"
        )
        self.assertIn("WHERE `key` = %s", select)

        with self.assertRaises(ValueError):
            self.db.mysql_compatible_sql(
                "INSERT OR IGNORE INTO unexpected_table(id) VALUES (?)"
            )

        nocase = self.db.mysql_compatible_sql(
            "SELECT * FROM users WHERE email = ? COLLATE NOCASE"
        )
        self.assertNotIn("NOCASE", nocase)

    def test_qmarks_inside_literals_and_comments_are_not_parameters(self):
        sql = "SELECT '?', col FROM games WHERE id = ? -- leave ? here\n/* ? */"
        translated = self.db.mysql_compatible_sql(sql)
        self.assertEqual(translated.count("%s"), 1)
        self.assertIn("SELECT '?'", translated)
        self.assertIn("leave ? here", translated)

    def test_sqlalchemy_adapter_keeps_sqlite_style_rows_and_cursor(self):
        raw = _FakeConnection()
        connection = self.db.SQLAlchemyConnection(raw)
        result = connection.execute(
            "SELECT id, display_name FROM users WHERE id = ?", (41,)
        )
        row = result.fetchone()
        self.assertEqual(raw.calls[0][1], (41,))
        self.assertIn("id = %s", raw.calls[0][0])
        self.assertEqual(row[0], 41)
        self.assertEqual(row["display_name"], "Teacher")
        self.assertEqual(dict(row), {"id": 41, "display_name": "Teacher"})
        self.assertEqual(result.lastrowid, 73)
        connection.commit()
        connection.close()
        self.assertTrue(raw.committed)
        self.assertTrue(raw.closed)

    def test_engine_is_configured_for_bounded_resilient_pooling(self):
        captured = {}

        def fake_create_engine(url, **kwargs):
            captured["url"] = url
            captured.update(kwargs)
            return object()

        fake_module = types.ModuleType("sqlalchemy")
        fake_module.create_engine = fake_create_engine
        with mock.patch.dict(sys.modules, {"sqlalchemy": fake_module}):
            with mock.patch.object(
                self.config,
                "DATABASE_URL",
                "mysql+pymysql://user:password@localhost/cbg",
            ):
                self.db._create_mysql_engine()
        self.assertTrue(captured["pool_pre_ping"])
        self.assertEqual(captured["pool_size"], self.config.DB_POOL_SIZE)
        self.assertEqual(captured["max_overflow"], self.config.DB_MAX_OVERFLOW)
        self.assertEqual(captured["pool_reset_on_return"], "rollback")
        self.assertEqual(captured["connect_args"]["charset"], "utf8mb4")

    def test_fresh_sqlite_schema_and_migration_ledger(self):
        self.db.init_db()
        conn = sqlite3.connect(str(self.config.DB_PATH))
        try:
            user_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()
            }
            game_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(games)").fetchall()
            }
            game_indexes = {
                row[1] for row in conn.execute("PRAGMA index_list(games)").fetchall()
            }
            report_indexes = {
                row[1] for row in conn.execute("PRAGMA index_list(reports)").fetchall()
            }
            versions = {
                row[0] for row in conn.execute(
                    "SELECT version FROM schema_migrations"
                ).fetchall()
            }
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        finally:
            conn.close()
        self.assertTrue({"terms_accepted_at", "terms_version"} <= user_columns)
        self.assertTrue(
            {"rights_attested_at", "rights_attested_by"} <= game_columns
        )
        self.assertIn("idx_games_published_popular", game_indexes)
        self.assertIn("idx_reports_game_reporter_status", report_indexes)
        from app.migrations import MIGRATIONS
        self.assertEqual(versions, {version for version, _, _ in MIGRATIONS})
        self.assertTrue({"game_cartridges", "game_cartridge_versions"} <= tables)
        self.assertTrue({"curriculum_collections", "curriculum_items",
                          "game_activity_daily", "game_activity_receipts", "game_publish_successes"} <= tables)
        self.assertTrue({"cover_mode", "cover_path", "cover_text"} <= user_columns)
        self.assertIn("sandbox_runs", tables)
        self.assertIn("sandbox_snapshots", tables)

    def test_mysql_schema_is_separate_complete_and_parseable(self):
        raw = (ROOT / "app" / "schema_mysql.sql").read_text(encoding="utf-8")
        statements = self.db.split_sql_statements(raw)
        self.assertGreaterEqual(len(statements), 13)
        self.assertTrue(all(s.lstrip().upper().startswith("CREATE TABLE") for s in statements))
        self.assertNotIn("PRAGMA", raw.upper())
        self.assertIn("ENGINE=InnoDB", raw)
        self.assertIn("DEFAULT CHARSET=utf8mb4", raw)
        self.assertIn("rights_attested_by", raw)
        self.assertIn("terms_accepted_at", raw)
        self.assertIn("sandbox_runs", raw)
        self.assertIn("active_owner_id", raw)

    def test_storage_keys_are_relative_and_legacy_paths_still_resolve(self):
        root = Path(self.tmp.name).resolve()
        inside = root / "games" / "abc123" / "v1" / "index.html"
        self.assertEqual(
            self.storage_paths.path_for_database(
                inside, root=root, preserve_legacy_absolute=False
            ),
            "games/abc123/v1/index.html",
        )
        self.assertEqual(
            self.storage_paths.resolve_storage_path(
                "games/abc123/v1/index.html", root=root
            ),
            inside,
        )
        legacy = Path("/old/cpanel/account/storage/games/abc/v1/index.html")
        self.assertEqual(
            self.storage_paths.resolve_storage_path(
                legacy,
                root=root,
                legacy_roots=[Path("/old/cpanel/account/storage")],
            ),
            legacy,
        )
        key = self.storage_paths.build_storage_key(
            "games", "abc123", 2, "index.html"
        )
        self.assertEqual(key, "games/abc123/v2/index.html")

    def test_storage_traversal_and_external_new_writes_fail_closed(self):
        root = Path(self.tmp.name).resolve()
        with self.assertRaises(self.storage_paths.StoragePathError):
            self.storage_paths.resolve_storage_path("../secret", root=root)
        with self.assertRaises(self.storage_paths.StoragePathError):
            self.storage_paths.path_for_database(
                "/outside/storage/index.html",
                root=root,
                preserve_legacy_absolute=False,
            )
        with self.assertRaises(self.storage_paths.StoragePathError):
            self.storage_paths.resolve_storage_path(
                "/etc/passwd", root=root, legacy_roots=[]
            )
        with self.assertRaises(self.storage_paths.StoragePathError):
            self.storage_paths.build_storage_key(
                "games", "../escape", 1, "index.html"
            )


if __name__ == "__main__":
    unittest.main()
