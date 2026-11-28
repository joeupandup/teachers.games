"""Retired-write guards and forensic inspection tests; no external DB access."""
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch


PORTAL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("migration_operator", PORTAL / "scripts/migrate_sqlite_mariadb.py")
migration = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = migration
spec.loader.exec_module(migration)

# The retired diagnostic deliberately accepts only its reviewed release
# inventory, with its schema-13 target and schema-8 source unchanged.
REVIEWED_LEDGER = [
    *enumerate(migration.MIGRATION_NAMES, 1),
    (14, "community_recipes_and_founders"),
    (15, "teacher_ratings"),
    (16, "curriculum_collections"),
    (17, "game_activity"),
    (18, "stars_and_comments"),
    (19, "game_carousel"),
    (20, "game_moments"),
    (21, "game_cartridges"),
]


def write_ledger(path, entries):
    rows = [(*entry, None) for entry in entries]
    path.write_text(f"MIGRATIONS = {rows!r}\n", encoding="utf-8")


class FakeTarget:
    """Read-only metadata recorder, not evidence of MariaDB compatibility."""
    def __init__(self, *, nonempty=False, created=False, metadata_fault=None, other_object=None):
        self.tables = {"existing": [{"preserve": "old work"}]} if nonempty else ({name: [] for name in migration.TARGET_TABLES} if created else {})
        self.calls = []
        self.metadata_fault = metadata_fault
        self.other_object = other_object

    def metadata(self, kind, rows):
        if self.metadata_fault:
            self.metadata_fault(kind, rows)
        return rows

    def cursor(self):
        owner = self
        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def execute(self, sql, params=()): self.rows = owner.execute(sql, params)
            def fetchall(self): return self.rows
        return Cursor()

    def close(self): pass

    def execute(self, sql, params):
        if not sql.startswith("SELECT"):
            raise AssertionError("The retired tool attempted a non-SELECT operation")
        self.calls.append(sql)
        if sql.startswith("SELECT GET_LOCK"): return [{"acquired": 1}]
        if sql.startswith("SELECT RELEASE_LOCK"): return [{}]
        if sql.startswith("SELECT DATABASE"):
            return [{"db": "synthetic_target", "version": "10.11.0-MariaDB", "fk_checks": 1, "check_checks": 1}]
        if "information_schema.TABLES" in sql:
            return self.metadata("tables", [{"name": name, "engine": "InnoDB", "table_type": "BASE TABLE", "collation": "utf8mb4_unicode_ci"} if "AS name" in sql else {"TABLE_NAME": name} for name in self.tables])
        if any(name in sql for name in ("information_schema.ROUTINES", "information_schema.TRIGGERS", "information_schema.EVENTS")):
            return [{"name": "unexpected"}] if self.other_object and self.other_object in sql else []
        if "information_schema.COLUMNS" in sql:
            rows = []
            for table, columns in migration.schema_contract()[1].items():
                for name, column in columns.items():
                    kind = "int" if column["kind"] == "INTEGER" else column["kind"].lower()
                    column_type = kind + ("("+column["parameter"]+")" if column["parameter"] else "") + (" unsigned" if column["unsigned"] else "")
                    if kind == "enum": column_type = "enum(" + ",".join("'" + value + "'" for value in re.findall(r"'([^']*)'", column["parameter"])) + ")"
                    rows.append({"table_name": table, "name": name, "kind": kind, "column_type": column_type,
                                 "maximum": column["parameter"] if kind in ("varchar", "char") else None,
                                 "nullable": "YES" if column["nullable"] else "NO", "extra": "STORED GENERATED" if column["generated"] else ("auto_increment" if column["auto_increment"] else ""),
                                 "ordinal": column["ordinal"], "default_value": column["default"] if column["default"] is not None else ("NULL" if column["nullable"] else None),
                                 "generation_expression": " ".join(column["generation_expression"]) or None,
                                 "collation": None if kind in ("bigint", "int", "tinyint") else "utf8mb4_unicode_ci"})
            return self.metadata("columns", rows)
        structure = migration.schema_contract(include_structure=True)[3]
        if "information_schema.STATISTICS" in sql:
            return self.metadata("indexes", [{"table_name": table, "name": name, "ordinal": position, "column_name": column,
                                              "non_unique": int(not index["unique"]), "prefix": None, "kind": "BTREE", "ordering": "A", "ignored": "NO"}
                                             for table, contract in structure.items() for name, index in contract["indexes"].items()
                                             for position, column in enumerate(index["columns"], 1)])
        if "information_schema.KEY_COLUMN_USAGE" in sql:
            return self.metadata("keys", [{"table_name": table, "constraint_name": name, "ordinal": position, "name": left,
                                          "parent": ref["parent"], "parent_column": right, "same_schema": 1}
                                         for table, contract in structure.items() for name, ref in contract["references"].items()
                                         for position, (left, right) in enumerate(zip(ref["columns"], ref["parent_columns"]), 1)])
        if "information_schema.REFERENTIAL_CONSTRAINTS" in sql:
            return self.metadata("references", [{"table_name": table, "name": name, "parent": ref["parent"], "update_rule": ref["update"], "delete_rule": ref["delete"], "match_option": "NONE"}
                                               for table, contract in structure.items() for name, ref in contract["references"].items()])
        if "information_schema.CHECK_CONSTRAINTS" in sql:
            return self.metadata("checks", [{"table_name": table, "name": name, "clause": " ".join(expression)} for table, contract in structure.items() for name, expression in contract["checks"].items()])
        if "information_schema.TABLE_CONSTRAINTS" in sql:
            rows = [{"table_name": table, "name": name, "kind": "PRIMARY KEY" if name == "PRIMARY" else "UNIQUE"} for table, contract in structure.items() for name, index in contract["indexes"].items() if index["unique"]]
            rows.extend({"table_name": table, "name": name, "kind": "FOREIGN KEY"} for table, contract in structure.items() for name in contract["references"])
            rows.extend({"table_name": table, "name": name, "kind": "CHECK"} for table, contract in structure.items() for name in contract["checks"])
            return self.metadata("constraints", rows)
        if sql.startswith("SELECT ") and " FROM `" in sql:
            table = re.search(r"FROM `([a-z_]+)`", sql)[1]
            if sql.startswith("SELECT COUNT(*)"):
                return [{"row_count": len(self.tables[table])}]
            return copy.deepcopy(self.tables[table])
        raise AssertionError("Unexpected SQL operation in metadata recorder")


class SQLiteMariaDBMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cbg-migration-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source.sqlite3"
        self.reviewed = self.root / "reviewed"
        app = self.reviewed / "app"
        app.mkdir(parents=True)
        for schema_name in ("schema.sql", "schema_mysql.sql"):
            (app / schema_name).write_bytes((PORTAL / "app" / schema_name).read_bytes())
        write_ledger(app / "migrations.py", REVIEWED_LEDGER)
        patcher = patch.object(migration, "PORTAL", self.reviewed)
        patcher.start()
        self.addCleanup(patcher.stop)

        schema = (app / "schema.sql").read_text().split("-- Migration 9:", 1)[0]
        schema = re.sub(r"CREATE TABLE IF NOT EXISTS game_delete_tombstones \([\s\S]*?\);\n", "", schema)
        schema = re.sub(r"^  (?:avatar_key|avatar_path|profile_theme|cover_mode|cover_path|cover_text|creation_type|learning_objective|runtime_type|external_url|deleted_game_id) .+\n", "", schema, flags=re.M)
        with sqlite3.connect(self.source) as db:
            db.executescript(schema)
            for version, name in enumerate(migration.MIGRATION_NAMES[:8], 1):
                db.execute("INSERT INTO schema_migrations VALUES (?,?,?)", (version, name, "2026-08-01T00:00:00Z"))
            db.execute("INSERT INTO users(id,username,email,password_hash,display_name,bio,role,status,auth_version,terms_version,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                       (7, "synthetic-owner", "owner@example.invalid", "synthetic-hash-verbatim", "Example 老師", "Synthetic bio", "admin", "active", 3, "2026-08-09", "2026-08-01T00:00:00Z", "2026-08-10T00:00:00Z"))
            db.execute("UPDATE sqlite_sequence SET seq=50 WHERE name='users'")
            db.execute("INSERT INTO categories(id,slug,name) VALUES(11,'synthetic','Synthetic')")
            db.execute("INSERT INTO licences(id,slug,name,summary) VALUES(13,'cc-by-4','Synthetic','Synthetic licence')")
            db.execute("INSERT INTO auth_tokens(id,user_id,purpose,token_hash,expires_at,used_at,created_at) VALUES(1,7,'email_verify','synthetic-used-hash','2026-08-10T00:00:00Z','2026-08-02T00:00:00Z','2026-08-01T00:00:00Z')")
            db.execute("INSERT INTO auth_tokens(id,user_id,purpose,token_hash,expires_at,created_at) VALUES(2,7,'password_reset','synthetic-unused-hash','2026-10-10T00:00:00Z','2026-09-13T00:00:00Z')")
            db.execute("INSERT INTO sessions(id,user_id,created_at,expires_at) VALUES('synthetic-session',7,'2026-09-13T00:00:00Z','2026-10-13T00:00:00Z')")
            db.execute("INSERT INTO audit_events(id,actor_id,action,meta_json,created_at) VALUES(9,7,'synthetic.audit','{\"text\":\"你好\"}','2026-09-13T00:00:00Z')")
            db.execute("INSERT INTO site_settings VALUES('synthetic','preserve me')")
            db.execute("INSERT INTO rate_limits(action,created_at) VALUES('synthetic','2026-09-13T00:00:00Z')")
            db.execute("INSERT INTO rate_limit_buckets VALUES('synthetic',?,0,1,'2026-09-13T00:00:00Z')", ("a"*64,))
        self.before = self.source.read_bytes()

    def inspect(self): return migration.inspect_source(self.source)

    def test_column_contract_matches_independent_sqlite_engine_including_digit_names(self):
        # The old transaction fake derived metadata from the same parser and
        # missed r2_prefix/content_sha256. SQLite independently parses the
        # sibling complete schema, so silently omitted columns cannot pass.
        with sqlite3.connect(":memory:") as db:
            db.executescript((self.reviewed / "app/schema.sql").read_text())
            expected = {table: {row[1] for row in db.execute(f'PRAGMA table_info("{table}")')} for table in migration.TARGET_TABLES}
        expected["sandbox_runs"].add("active_owner_id")  # MariaDB replacement for SQLite's partial unique index.
        actual = {table: set(columns) for table, columns in migration.schema_contract()[1].items()}
        self.assertEqual(actual, expected)
        self.assertEqual(migration.quoted("r2_prefix"), "`r2_prefix`")
        self.assertEqual(migration.quoted("content_sha256"), "`content_sha256`")
        with self.assertRaises(migration.MigrationError): migration.quoted("r2_prefix; DROP TABLE users")

    def test_unrecognized_ddl_column_is_rejected_instead_of_silently_skipped(self):
        schema_path = self.reviewed / "app/schema_mysql.sql"
        ddl = schema_path.read_text().replace("r2_prefix VARCHAR(512)", "r2_prefix UNREVIEWED_TYPE")
        schema_path.write_text(ddl)
        with self.assertRaisesRegex(migration.MigrationError, "Unrecognized"):
            migration.schema_contract()

    def test_unreviewed_portal_ledger_is_refused(self):
        write_ledger(self.reviewed / "app/migrations.py", [*REVIEWED_LEDGER, (23, "lesson_records")])
        with self.assertRaisesRegex(migration.MigrationError, "reviewed schema through migration 13"):
            self.inspect()
        self.assertEqual(self.source.read_bytes(), self.before)

    def test_expression_normalization_preserves_literal_case_and_content(self):
        self.assertEqual(migration.expression_tokens("(`capability_version` = 1)"), migration.expression_tokens("capability_version=1"))
        self.assertNotEqual(migration.expression_tokens("status IN ('created')"), migration.expression_tokens("status in ('Created')"))
        self.assertNotEqual(migration.expression_tokens("status IN ('created')"), migration.expression_tokens("status in ('created ' )"))

    def test_source_is_read_only_and_transform_preserves_account_and_history(self):
        snapshot = self.inspect()
        migrated = migration.transfer_rows(snapshot, "2026-09-13T10:00:00Z")
        original_user = snapshot.rows["users"][0]
        new_user = migrated["users"][0]
        self.assertEqual({key:new_user[key] for key in original_user}, original_user)
        self.assertEqual(new_user["avatar_key"], "")
        self.assertEqual(new_user["avatar_path"], "")
        self.assertEqual(new_user["profile_theme"], "{}")
        self.assertEqual(migrated["audit_events"], snapshot.rows["audit_events"])
        self.assertEqual(migrated["auth_tokens"][0]["used_at"], "2026-08-02T00:00:00Z")
        self.assertEqual(migrated["auth_tokens"][1]["used_at"], "2026-09-13T10:00:00Z")
        self.assertIsNone(snapshot.rows["auth_tokens"][1]["used_at"])
        self.assertEqual(snapshot.sequences["users"], 50)
        self.assertEqual({table:len(migrated[table]) for table in migration.EXCLUDED_TABLES}, {table:0 for table in migration.EXCLUDED_TABLES})
        self.assertEqual(snapshot.summary()["unusedTokensToRevoke"], 1)
        self.assertEqual(self.source.read_bytes(), self.before)
        self.assertEqual(snapshot.source_sha256, hashlib.sha256(self.before).hexdigest())
        with sqlite3.connect(self.source.as_uri()+"?mode=ro", uri=True) as db:
            with self.assertRaises(sqlite3.OperationalError): db.execute("DELETE FROM users")

    def test_unknown_schema_and_noncontiguous_ledger_are_refused(self):
        for statement in ("CREATE TABLE unexpected(value TEXT)", "ALTER TABLE users ADD COLUMN unexpected TEXT", "DELETE FROM schema_migrations WHERE version=4"):
            with self.subTest(statement=statement):
                with sqlite3.connect(self.source) as db: db.execute(statement)
                with self.assertRaises(migration.MigrationError): self.inspect()
                self.source.write_bytes(self.before)

    def test_real_sqlite_type_length_fk_and_nonempty_game_violations_refused(self):
        statements = (
            "UPDATE users SET auth_version='not-an-integer'",
            "UPDATE users SET email='" + "x"*192 + "'",
            "UPDATE auth_tokens SET user_id=999",
            "INSERT INTO games(public_id,slug,owner_id,title,licence_id,created_at,updated_at) VALUES('abc','synthetic-game',7,'Example',13,'2026-09-13','2026-09-13')",
        )
        for statement in statements:
            with self.subTest(case=statements.index(statement)):
                with sqlite3.connect(self.source) as db:
                    db.execute("PRAGMA foreign_keys=OFF"); db.execute(statement)
                with self.assertRaises(migration.MigrationError): self.inspect()
                self.source.write_bytes(self.before)

    def test_symlink_and_active_wal_refused(self):
        linked = self.root / "linked.sqlite3"; linked.symlink_to(self.source)
        with self.assertRaises(migration.MigrationError): migration.inspect_source(linked)
        Path(str(self.source)+"-wal").write_bytes(b"synthetic active journal")
        with self.assertRaises(migration.MigrationError): self.inspect()

    def test_nonempty_target_rejected_before_any_ddl_or_data_copy(self):
        target = FakeTarget(nonempty=True)
        with self.assertRaises(migration.MigrationError): migration.migrate(target, self.inspect(), "synthetic_target")
        self.assertEqual(target.tables, {"existing":[{"preserve":"old work"}]})
        self.assertFalse(any(sql.startswith(("CREATE", "ALTER", "INSERT", "DELETE", "DROP")) for sql in target.calls))

    def test_target_check_is_read_only(self):
        target = FakeTarget()
        result = migration.migrate(target, self.inspect(), "synthetic_target")
        self.assertFalse(result["applied"])
        self.assertTrue(result["writeCapabilityRetired"])
        self.assertFalse(result["authoritativeSourceVerified"])
        self.assertEqual(target.tables, {})
        self.assertTrue(all(sql.startswith("SELECT") for sql in target.calls))

    def test_created_schema_inspection_is_read_only(self):
        target = FakeTarget(created=True)
        result = migration.migrate(target, self.inspect(), "synthetic_target", check_created_empty=True)
        self.assertFalse(result["applied"])
        self.assertTrue(result["target"]["createdSchemaVerified"])
        self.assertTrue(result["target"]["allTablesEmpty"])
        self.assertTrue(all(sql.startswith("SELECT") for sql in target.calls))

    def test_created_schema_inspection_refuses_a_row_in_any_table_without_mutation(self):
        snapshot = self.inspect()
        for table in migration.TARGET_TABLES:
            with self.subTest(table=table):
                target = FakeTarget(created=True)
                target.tables[table].append({"preserve": "existing row"})
                with self.assertRaisesRegex(migration.MigrationError, "every table to be empty"):
                    migration.migrate(target, snapshot, "synthetic_target", check_created_empty=True)
                self.assertEqual(target.tables[table], [{"preserve": "existing row"}])
                self.assertTrue(all(sql.startswith("SELECT") for sql in target.calls))

    def test_created_schema_inspection_refuses_schema_drift_without_mutation(self):
        cases = [
            ("tables", lambda rows: rows.pop()),
            ("tables", lambda rows: rows[0].update(table_type="VIEW")),
            ("tables", lambda rows: rows[0].update(engine="MyISAM")),
            ("tables", lambda rows: rows[0].update(collation="utf8mb4_general_ci")),
            ("columns", lambda rows: rows.pop()),
            ("columns", lambda rows: rows[0].update(ordinal=99)),
            ("columns", lambda rows: next(r for r in rows if r["name"] == "role").update(default_value="'admin'")),
            ("columns", lambda rows: next(r for r in rows if r["name"] == "username").update(collation="utf8mb4_bin")),
            ("columns", lambda rows: next(r for r in rows if r["name"] == "id" and r["table_name"] == "users").update(extra="")),
            ("columns", lambda rows: next(r for r in rows if r["name"] == "active_owner_id").update(generation_expression="owner_id")),
            ("columns", lambda rows: next(r for r in rows if r["name"] == "active_owner_id").update(extra="VIRTUAL GENERATED")),
            ("indexes", lambda rows: rows.pop()),
            ("indexes", lambda rows: rows[0].update(prefix=12)),
            ("indexes", lambda rows: rows[0].update(ignored="YES")),
            ("indexes", lambda rows: next(r for r in rows if r["name"] == "username").update(non_unique=1)),
            ("keys", lambda rows: next(r for r in rows if r["constraint_name"] == "fk_sandbox_runs_game_owner").update(ordinal=3)),
            ("keys", lambda rows: rows[0].update(same_schema=0)),
            ("references", lambda rows: rows[0].update(delete_rule="SET NULL")),
            ("checks", lambda rows: rows[0].update(clause="capability_version >= 1")),
            ("constraints", lambda rows: rows.pop()),
        ]
        snapshot = self.inspect()
        for case, (kind, mutation) in enumerate(cases):
            with self.subTest(case=case, kind=kind):
                def fault(actual, rows):
                    if kind == actual: mutation(rows)
                target = FakeTarget(created=True, metadata_fault=fault)
                with self.assertRaises(migration.MigrationError):
                    migration.migrate(target, snapshot, "synthetic_target", check_created_empty=True)
                self.assertTrue(all(sql.startswith("SELECT") for sql in target.calls))

    def test_created_schema_inspection_refuses_routines_triggers_events(self):
        snapshot = self.inspect()
        for kind in ("ROUTINES", "TRIGGERS", "EVENTS"):
            with self.subTest(kind=kind):
                target = FakeTarget(created=True, other_object=kind)
                with self.assertRaises(migration.MigrationError):
                    migration.migrate(target, snapshot, "synthetic_target", check_created_empty=True)
                self.assertTrue(all(sql.startswith("SELECT") for sql in target.calls))

    def test_created_schema_cli_requires_exact_source_hash_before_connecting(self):
        common = ["migrate", "--source", str(self.source), "--credentials-file", str(self.root/"private.json"), "--expect-database", "synthetic_target"]
        for extra in (["--check-created-empty"], ["--check-created-empty", "--expect-source-sha256", "0"*64]):
            with self.subTest(flags=extra), patch.object(sys, "argv", common + extra), patch.object(migration, "connect_target") as connect, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(migration.main(), 1)
                connect.assert_not_called()

    def test_direct_write_requests_refuse_before_any_source_or_connection_access(self):
        class NoAccess:
            def __getattribute__(self, name):
                raise AssertionError("Retired operation accessed its source or connection")
        for options in ({"apply": True}, {"resume_created_empty": True},
                        {"apply": True, "resume_created_empty": True},
                        {"apply": True, "check_created_empty": True}):
            with self.subTest(options=options), patch.object(migration, "schema_contract") as schema, patch.object(migration, "query") as query:
                with self.assertRaisesRegex(migration.MigrationError, "writes are retired"):
                    migration.migrate(NoAccess(), NoAccess(), "synthetic_target", **options)
                schema.assert_not_called()
                query.assert_not_called()

    def test_cli_write_requests_refuse_before_file_reads_or_target_access(self):
        for source in (self.source, self.root / "nonexistent.sqlite3"):
            for flags in (["--apply"], ["--resume-created-empty"], ["--apply", "--resume-created-empty"],
                          ["--check-target", "--resume-created-empty"]):
                args = ["migrate", "--source", str(source), "--credentials-file", str(self.root / "private.json"),
                        "--expect-database", "synthetic_target", "--expect-source-sha256", hashlib.sha256(self.before).hexdigest(), *flags]
                output, error = io.StringIO(), io.StringIO()
                with self.subTest(source=source.name, flags=flags), contextlib.ExitStack() as stack:
                    stack.enter_context(patch.object(sys, "argv", args))
                    guards = [stack.enter_context(patch.object(migration, name)) for name in
                              ("inspect_source", "checked_file", "schema_contract", "connect_target", "query")]
                    guards.append(stack.enter_context(patch.object(sqlite3, "connect")))
                    guards.extend(stack.enter_context(patch.object(Path, name)) for name in ("open", "read_text", "read_bytes"))
                    guards.append(stack.enter_context(patch("builtins.open")))
                    stack.enter_context(contextlib.redirect_stdout(output))
                    stack.enter_context(contextlib.redirect_stderr(error))
                    self.assertEqual(migration.main(), 1)
                    for guard in guards:
                        guard.assert_not_called()
                self.assertEqual(output.getvalue(), "")
                refusal = json.loads(error.getvalue())
                self.assertFalse(refusal["ok"])
                self.assertIn("writes are retired", refusal["error"])
        self.assertEqual(self.source.read_bytes(), self.before)

    def test_offline_cli_reports_non_authoritative_inspection_without_target_access(self):
        args = ["migrate", "--source", str(self.source)]
        output = io.StringIO()
        with patch.object(sys, "argv", args), patch.object(migration, "connect_target") as connect, contextlib.redirect_stdout(output):
            self.assertEqual(migration.main(), 0)
        connect.assert_not_called()
        report = json.loads(output.getvalue())
        self.assertTrue(report["writeCapabilityRetired"])
        self.assertFalse(report["authoritativeSourceVerified"])
        self.assertFalse(report["applied"])
        self.assertFalse(report["targetContacted"])
        self.assertEqual(self.source.read_bytes(), self.before)

    def test_forensic_row_fingerprint_detects_missing_or_changed_accounts(self):
        rows = self.inspect().rows["users"]
        columns = list(rows[0])
        before = migration.row_fingerprint(rows, columns)
        self.assertEqual(before, migration.row_fingerprint(copy.deepcopy(rows), columns))
        self.assertNotEqual(before, migration.row_fingerprint([], columns))
        changed = copy.deepcopy(rows)
        changed[0]["password_hash"] = "different-synthetic-value"
        self.assertNotEqual(before, migration.row_fingerprint(changed, columns))

    def test_driver_error_output_never_contains_bound_account_or_secret_values(self):
        args = ["migrate", "--source",str(self.source),"--check-target","--credentials-file",str(self.root/"private.json"),"--expect-database","synthetic_target"]
        output, error = io.StringIO(), io.StringIO()
        failure = RuntimeError("driver included synthetic-password synthetic-hash owner@example.invalid")
        with patch.object(sys,"argv",args), patch.object(migration,"connect_target",side_effect=failure), contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            self.assertEqual(migration.main(), 1)
        self.assertNotIn("synthetic-password",error.getvalue())
        self.assertNotIn("synthetic-hash",error.getvalue())
        self.assertNotIn("owner@example",error.getvalue())
        self.assertFalse(json.loads(error.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
