from __future__ import annotations

import ast
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import bootstrap_staging_admin_once as bootstrap  # noqa: E402


TEST_USERNAME = "stage_operator"
TEST_EMAIL = "stage-operator@test.invalid"
TEST_PASSWORD = "TestOnly!42Password"


class _SQLiteAdapter:
    """SQLite test adapter for portable SQL below the MariaDB-only gate."""

    def __init__(self, connection, statements):
        self.connection = connection
        self.statements = statements

    def execute(self, sql, args=()):
        statement = str(sql)
        self.statements.append(statement)
        if statement.rstrip().endswith(" FOR UPDATE"):
            statement = statement.rsplit(" FOR UPDATE", 1)[0]
        return self.connection.execute(statement, tuple(args or ()))


class _DatabaseHarness:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "bootstrap.sqlite3"
        self.server_version = "11.4.12-MariaDB"
        self.entries = 0
        self.commits = 0
        self.rollbacks = 0
        self.statements = []
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                );
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    bio TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL,
                    status TEXT NOT NULL,
                    email_verified_at TEXT,
                    auth_version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor_id INTEGER,
                    action TEXT NOT NULL,
                    entity_type TEXT NOT NULL DEFAULT '',
                    entity_id TEXT NOT NULL DEFAULT '',
                    meta_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (actor_id) REFERENCES users(id)
                );
                CREATE TABLE site_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            db.executemany(
                "INSERT INTO schema_migrations(version,name,applied_at) VALUES (?,?,?)",
                [
                    (version, f"migration_{version}", "2026-08-28T00:00:00Z")
                    for version in bootstrap.REQUIRED_MIGRATION_VERSIONS
                ],
            )
            db.execute(
                "INSERT INTO site_settings(key,value) VALUES (?,?)",
                (bootstrap.REQUIRED_CLEANUP_MARKER, "2026-08-28T00:00:00Z"),
            )

    def _connect(self):
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.create_function("VERSION", 0, lambda: self.server_version)
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def startup_db(self):
        self.entries += 1
        connection = self._connect()
        connection.execute("BEGIN IMMEDIATE")
        adapter = _SQLiteAdapter(connection, self.statements)
        try:
            yield adapter
        except BaseException:
            connection.rollback()
            self.rollbacks += 1
            raise
        else:
            connection.commit()
            self.commits += 1
        finally:
            connection.close()

    def execute(self, sql, args=()):
        with self._connect() as db:
            return db.execute(sql, tuple(args or ())).rowcount

    def one(self, sql, args=()):
        with self._connect() as db:
            return db.execute(sql, tuple(args or ())).fetchone()

    def all(self, sql, args=()):
        with self._connect() as db:
            return db.execute(sql, tuple(args or ())).fetchall()

    def close(self):
        self.temp.cleanup()


class StagingAdminBootstrapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime_temp = tempfile.TemporaryDirectory()
        staging_portal = "https://portal-staging.classboardgames.com"
        staging_terminal = (
            "https://classboard-terminal-worker-staging.joeupandup.workers.dev"
        )
        runtime_environment = {
            "CBG_SKIP_DOTENV": "1",
            "CBG_DEV": "0",
            "CBG_ENVIRONMENT": "staging",
            "SECRET_KEY": "test-only-bootstrap-runtime-secret-long-enough",
            "PUBLIC_BASE_URL": staging_portal,
            "PORTAL_ORIGIN": staging_portal,
            "PORTAL_RELEASE": "65073ff-bootstrap-test",
            "TERMINAL_ORIGIN": staging_terminal,
            "TERMINAL_LAUNCH_ENABLED": "0",
            "SESSION_COOKIE_SECURE": "1",
            "BASE_PATH": "",
            "STORAGE_ROOT": str(Path(cls.runtime_temp.name) / "storage"),
            "DATABASE_URL": "mysql+pymysql://test_user:test_pass@localhost/test_portal",
            "MAX_GAME_PACKAGE_BYTES": "52428800",
            "MAIL_ENABLED": "0",
        }
        original_app_modules = {
            name: module
            for name, module in sys.modules.items()
            if name == "app" or name.startswith("app.")
        }
        try:
            for module_name in original_app_modules:
                del sys.modules[module_name]
            with mock.patch.dict(os.environ, runtime_environment, clear=True):
                cls.real_runtime = bootstrap._load_runtime()
                from app.services.security import verify_password

                cls.verify_password = staticmethod(verify_password)
        finally:
            for module_name in list(sys.modules):
                if module_name == "app" or module_name.startswith("app."):
                    del sys.modules[module_name]
            sys.modules.update(original_app_modules)

    @classmethod
    def tearDownClass(cls):
        cls.runtime_temp.cleanup()

    def setUp(self):
        self.database = _DatabaseHarness()
        self.runtime = replace(
            self.real_runtime,
            startup_db=self.database.startup_db,
        )
        self.credentials = {
            "ADMIN_BOOTSTRAP_USERNAME": TEST_USERNAME,
            "ADMIN_BOOTSTRAP_EMAIL": TEST_EMAIL,
            "ADMIN_BOOTSTRAP_PASSWORD": TEST_PASSWORD,
        }

    def tearDown(self):
        self.database.close()

    def invoke(self, runtime=None, credentials=None):
        output = io.StringIO()
        errors = io.StringIO()
        selected_runtime = self.runtime if runtime is None else runtime
        selected_credentials = (
            self.credentials if credentials is None else credentials
        )
        with redirect_stdout(output), redirect_stderr(errors):
            exit_code = bootstrap.main(
                runtime_loader=lambda: selected_runtime,
                environment=selected_credentials,
            )
        stdout = output.getvalue()
        stderr = errors.getvalue()
        return exit_code, json.loads(stdout), stdout, stderr

    def assert_empty_database(self):
        self.assertEqual(self.database.one("SELECT COUNT(*) FROM users")[0], 0)
        self.assertEqual(
            self.database.one("SELECT COUNT(*) FROM audit_events")[0], 0
        )

    def test_each_missing_empty_and_whitespace_credential_fails_before_database(self):
        for name in bootstrap.CREDENTIAL_NAMES:
            for replacement in (None, "", "   "):
                with self.subTest(name=name, replacement=replacement):
                    values = dict(self.credentials)
                    if replacement is None:
                        values.pop(name)
                    else:
                        values[name] = replacement
                    exit_code, payload, _stdout, stderr = self.invoke(
                        credentials=values
                    )
                    self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
                    self.assertEqual(
                        payload, {"status": bootstrap.STATUS_REFUSED_CREDENTIALS}
                    )
                    self.assertEqual(stderr, "")
        self.assertEqual(self.database.entries, 0)
        self.assert_empty_database()

    def test_invalid_username_email_and_password_fail_closed(self):
        cases = (
            {"ADMIN_BOOTSTRAP_USERNAME": "1invalid"},
            {"ADMIN_BOOTSTRAP_EMAIL": "not-an-email"},
            {"ADMIN_BOOTSTRAP_PASSWORD": "short"},
            {"ADMIN_BOOTSTRAP_PASSWORD": "NoSymbol12345"},
            {"ADMIN_BOOTSTRAP_PASSWORD": " onlywhitespacesymbol123A "},
        )
        for changes in cases:
            with self.subTest(changes=tuple(changes)):
                values = {**self.credentials, **changes}
                exit_code, payload, _stdout, stderr = self.invoke(
                    credentials=values
                )
                self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
                self.assertEqual(
                    payload, {"status": bootstrap.STATUS_REFUSED_CREDENTIALS}
                )
                self.assertEqual(stderr, "")
        self.assertEqual(self.database.entries, 0)
        self.assert_empty_database()

    def test_username_and_email_are_normalised_but_password_is_not_changed(self):
        values = {
            "ADMIN_BOOTSTRAP_USERNAME": f"  {TEST_USERNAME}  ",
            "ADMIN_BOOTSTRAP_EMAIL": f"  {TEST_EMAIL.upper()}  ",
            "ADMIN_BOOTSTRAP_PASSWORD": TEST_PASSWORD,
        }
        exit_code, payload, _stdout, stderr = self.invoke(credentials=values)
        self.assertEqual(exit_code, bootstrap.EXIT_CREATED)
        self.assertEqual(payload["status"], bootstrap.STATUS_CREATED)
        self.assertEqual(stderr, "")
        row = self.database.one("SELECT username,email FROM users")
        self.assertEqual(row["username"], TEST_USERNAME)
        self.assertEqual(row["email"], TEST_EMAIL)

    def test_password_with_surrounding_whitespace_is_rejected_not_transformed(self):
        values = {
            **self.credentials,
            "ADMIN_BOOTSTRAP_PASSWORD": f" {TEST_PASSWORD} ",
        }
        exit_code, payload, _stdout, stderr = self.invoke(credentials=values)
        self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(
            payload, {"status": bootstrap.STATUS_REFUSED_CREDENTIALS}
        )
        self.assertEqual(stderr, "")
        self.assertEqual(self.database.entries, 0)
        self.assert_empty_database()

    def test_reserved_legacy_username_and_case_variants_are_rejected(self):
        for username in ("demo_teacher", "DEMO_TEACHER", "Demo_Teacher"):
            with self.subTest(username=username):
                values = {
                    **self.credentials,
                    "ADMIN_BOOTSTRAP_USERNAME": username,
                }
                exit_code, payload, _stdout, stderr = self.invoke(
                    credentials=values
                )
                self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
                self.assertEqual(
                    payload,
                    {"status": bootstrap.STATUS_REFUSED_RESERVED_USERNAME},
                )
                self.assertEqual(stderr, "")
        self.assertEqual(self.database.entries, 0)
        self.assert_empty_database()

    def test_wrong_environment_and_backend_fail_before_database(self):
        cases = (
            replace(self.runtime, environment="production"),
            replace(self.runtime, environment="Staging"),
            replace(self.runtime, environment=""),
            replace(self.runtime, database_backend="sqlite"),
            replace(self.runtime, database_backend="mariadb"),
            replace(self.runtime, database_backend=""),
        )
        for runtime in cases:
            with self.subTest(
                environment=runtime.environment,
                backend=runtime.database_backend,
            ):
                exit_code, payload, _stdout, stderr = self.invoke(runtime=runtime)
                self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
                expected = (
                    bootstrap.STATUS_REFUSED_ENVIRONMENT
                    if runtime.environment != "staging"
                    else bootstrap.STATUS_REFUSED_BACKEND
                )
                self.assertEqual(payload, {"status": expected})
                self.assertEqual(stderr, "")
        self.assertEqual(self.database.entries, 0)
        self.assert_empty_database()

    def test_mysql_family_server_that_is_not_mariadb_is_rejected(self):
        self.database.server_version = "8.0.39 MySQL Community Server"
        exit_code, payload, _stdout, stderr = self.invoke()
        self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(
            payload, {"status": bootstrap.STATUS_REFUSED_DATABASE_VENDOR}
        )
        self.assertEqual(stderr, "")
        self.assert_empty_database()

    def test_database_vendor_query_failure_is_redacted_and_rolls_back(self):
        hidden_error = "private vendor query failure with hidden parameters"
        real_fetchone = self.runtime.fetchone

        def failing_fetchone(db, sql, args=()):
            if "VERSION()" in sql:
                raise RuntimeError(hidden_error)
            return real_fetchone(db, sql, args)

        runtime = replace(self.runtime, fetchone=failing_fetchone)
        exit_code, payload, stdout, stderr = self.invoke(runtime=runtime)
        self.assertEqual(exit_code, bootstrap.EXIT_FAILED)
        self.assertEqual(payload, {"status": bootstrap.STATUS_FAILED})
        self.assertEqual(stderr, "")
        self.assertNotIn(hidden_error, stdout)
        self.assertEqual(self.database.rollbacks, 1)
        self.assert_empty_database()

    def test_runtime_and_database_migration_ledgers_must_match_current_schema(self):
        wrong_runtime = replace(self.runtime, migration_versions=tuple(range(1, 9)))
        exit_code, payload, _stdout, _stderr = self.invoke(runtime=wrong_runtime)
        self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(payload, {"status": bootstrap.STATUS_REFUSED_MIGRATIONS})
        self.assertEqual(self.database.entries, 0)

        self.database.execute("DELETE FROM schema_migrations WHERE version = 5")
        exit_code, payload, _stdout, _stderr = self.invoke()
        self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(payload, {"status": bootstrap.STATUS_REFUSED_MIGRATIONS})
        self.assert_empty_database()

        self.database.execute(
            "INSERT INTO schema_migrations(version,name,applied_at) VALUES (?,?,?)",
            (5, "migration_5", "2026-08-28T00:00:00Z"),
        )
        self.database.execute(
            "INSERT INTO schema_migrations(version,name,applied_at) VALUES (?,?,?)",
            (max(bootstrap.REQUIRED_MIGRATION_VERSIONS) + 1, "unexpected", "2026-08-28T00:00:00Z"),
        )
        exit_code, payload, _stdout, _stderr = self.invoke()
        self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(payload, {"status": bootstrap.STATUS_REFUSED_MIGRATIONS})
        self.assert_empty_database()

    def test_missing_cleanup_marker_fails_without_writes(self):
        self.database.execute(
            "DELETE FROM site_settings WHERE key = ?",
            (bootstrap.REQUIRED_CLEANUP_MARKER,),
        )
        exit_code, payload, _stdout, stderr = self.invoke()
        self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(
            payload, {"status": bootstrap.STATUS_REFUSED_CLEANUP_MARKER}
        )
        self.assertEqual(stderr, "")
        self.assert_empty_database()

    def test_any_existing_user_fails_closed_before_hashing_or_audit(self):
        for role, ready in (("teacher", False), ("admin", True)):
            with self.subTest(role=role):
                database = _DatabaseHarness()
                try:
                    runtime = replace(
                        self.runtime,
                        startup_db=database.startup_db,
                        hash_password=mock.Mock(
                            side_effect=AssertionError("hash must not run")
                        ),
                        audit=mock.Mock(
                            side_effect=AssertionError("audit must not run")
                        ),
                    )
                    database.execute(
                        """INSERT INTO users(
                               username,email,password_hash,display_name,bio,role,
                               status,email_verified_at,auth_version,created_at,updated_at
                           ) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            f"existing_{role}",
                            f"existing-{role}@test.invalid",
                            "existing-hash",
                            "Existing",
                            "",
                            role,
                            "active",
                            "2026-08-28T00:00:00Z" if ready else None,
                            1,
                            "2026-08-28T00:00:00Z",
                            "2026-08-28T00:00:00Z",
                        ),
                    )
                    exit_code, payload, _stdout, stderr = self.invoke(
                        runtime=runtime
                    )
                    self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
                    self.assertEqual(
                        payload["status"],
                        bootstrap.STATUS_REFUSED_USERS_NOT_EMPTY,
                    )
                    self.assertEqual(payload["total_users"], 1)
                    self.assertEqual(payload["admin_count"], int(role == "admin"))
                    self.assertEqual(
                        payload["ready_admin_count"], int(role == "admin" and ready)
                    )
                    self.assertEqual(stderr, "")
                    self.assertEqual(database.one("SELECT COUNT(*) FROM users")[0], 1)
                    self.assertEqual(
                        database.one("SELECT COUNT(*) FROM audit_events")[0], 0
                    )
                finally:
                    database.close()

    def test_success_creates_exactly_one_ready_admin_and_credential_free_audit(self):
        exit_code, payload, stdout, stderr = self.invoke()
        self.assertEqual(exit_code, bootstrap.EXIT_CREATED)
        self.assertEqual(
            payload,
            {
                "status": bootstrap.STATUS_CREATED,
                "total_users": 1,
                "admin_count": 1,
                "ready_admin_count": 1,
            },
        )
        self.assertEqual(stderr, "")
        self.assertEqual(self.database.commits, 1)
        self.assertEqual(self.database.rollbacks, 0)

        users = self.database.all("SELECT * FROM users")
        self.assertEqual(len(users), 1)
        user = users[0]
        self.assertEqual(user["username"], TEST_USERNAME)
        self.assertEqual(user["email"], TEST_EMAIL)
        self.assertEqual(user["role"], "admin")
        self.assertEqual(user["status"], "active")
        self.assertTrue(user["email_verified_at"])
        self.assertEqual(user["auth_version"], 1)
        self.assertTrue(self.verify_password(user["password_hash"], TEST_PASSWORD))

        audits = self.database.all("SELECT * FROM audit_events")
        self.assertEqual(len(audits), 1)
        audit = audits[0]
        self.assertEqual(audit["action"], bootstrap.AUDIT_ACTION)
        self.assertEqual(audit["actor_id"], user["id"])
        self.assertEqual(audit["entity_type"], "user")
        self.assertEqual(audit["entity_id"], str(user["id"]))
        self.assertEqual(
            json.loads(audit["meta_json"]),
            {"environment": "staging", "method": "one_time_cli"},
        )
        for secret in (TEST_USERNAME, TEST_EMAIL, TEST_PASSWORD, user["password_hash"]):
            self.assertNotIn(secret, stdout)

        statements = "\n".join(self.database.statements).upper()
        self.assertNotIn("CREATE ", statements)
        self.assertNotIn("ALTER ", statements)
        self.assertNotIn("UPDATE ", statements)
        self.assertNotIn("DELETE ", statements)
        self.assertEqual(statements.count("INSERT INTO USERS"), 1)
        self.assertEqual(statements.count("INSERT INTO AUDIT_EVENTS"), 1)

    def test_audit_failure_rolls_back_user_and_audit(self):
        secret_exception = "private failure with hidden SQL parameters"

        def audit_then_fail(db, *args, **kwargs):
            self.real_runtime.audit(db, *args, **kwargs)
            raise RuntimeError(secret_exception)

        runtime = replace(self.runtime, audit=audit_then_fail)
        exit_code, payload, stdout, stderr = self.invoke(runtime=runtime)
        self.assertEqual(exit_code, bootstrap.EXIT_FAILED)
        self.assertEqual(payload, {"status": bootstrap.STATUS_FAILED})
        self.assertEqual(stderr, "")
        self.assertNotIn(secret_exception, stdout)
        self.assertEqual(self.database.rollbacks, 1)
        self.assert_empty_database()

    def test_post_insert_aggregate_mismatch_rolls_back(self):
        real_fetchone = self.runtime.fetchone

        def mismatched_counts(db, sql, args=()):
            row = real_fetchone(db, sql, args)
            if "AS total_users" in sql and row and int(row["total_users"]) == 1:
                return {
                    "total_users": 1,
                    "admin_count": 1,
                    "ready_admin_count": 0,
                }
            return row

        runtime = replace(self.runtime, fetchone=mismatched_counts)
        exit_code, payload, _stdout, stderr = self.invoke(runtime=runtime)
        self.assertEqual(exit_code, bootstrap.EXIT_FAILED)
        self.assertEqual(payload, {"status": bootstrap.STATUS_FAILED})
        self.assertEqual(stderr, "")
        self.assertEqual(self.database.rollbacks, 1)
        self.assert_empty_database()

    def test_retry_after_commit_is_a_read_only_refusal(self):
        first_code, first_payload, _stdout, _stderr = self.invoke()
        self.assertEqual(first_code, bootstrap.EXIT_CREATED)
        self.assertEqual(first_payload["status"], bootstrap.STATUS_CREATED)
        original_user = dict(self.database.one("SELECT * FROM users"))
        original_audit = dict(self.database.one("SELECT * FROM audit_events"))

        no_hash = mock.Mock(side_effect=AssertionError("retry must not hash"))
        no_audit = mock.Mock(side_effect=AssertionError("retry must not audit"))
        retry_runtime = replace(
            self.runtime,
            hash_password=no_hash,
            audit=no_audit,
        )
        retry_code, retry_payload, _stdout, stderr = self.invoke(
            runtime=retry_runtime
        )
        self.assertEqual(retry_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(
            retry_payload,
            {
                "status": bootstrap.STATUS_REFUSED_USERS_NOT_EMPTY,
                "total_users": 1,
                "admin_count": 1,
                "ready_admin_count": 1,
            },
        )
        self.assertEqual(stderr, "")
        no_hash.assert_not_called()
        no_audit.assert_not_called()
        self.assertEqual(dict(self.database.one("SELECT * FROM users")), original_user)
        self.assertEqual(
            dict(self.database.one("SELECT * FROM audit_events")), original_audit
        )

    def test_output_redacts_credentials_hash_url_sql_and_exception(self):
        hidden_hash = "test-only-generated-hash-must-not-be-output"
        hidden_url = "mysql+pymysql://hidden:credential@localhost/private"
        hidden_sql = "INSERT INTO users(secret_parameter)"
        hidden_error = "driver failure containing private parameters"

        def fail_after_insert(_db, *_args, **_kwargs):
            raise RuntimeError(f"{hidden_error} {hidden_url} {hidden_sql}")

        runtime = replace(
            self.runtime,
            hash_password=mock.Mock(return_value=hidden_hash),
            audit=fail_after_insert,
        )
        exit_code, payload, stdout, stderr = self.invoke(runtime=runtime)
        self.assertEqual(exit_code, bootstrap.EXIT_FAILED)
        self.assertEqual(payload, {"status": bootstrap.STATUS_FAILED})
        combined = stdout + stderr
        for forbidden in (
            TEST_USERNAME,
            TEST_EMAIL,
            TEST_PASSWORD,
            hidden_hash,
            hidden_url,
            hidden_sql,
            hidden_error,
            "Traceback",
        ):
            self.assertNotIn(forbidden, combined)
        self.assert_empty_database()

    def test_environment_is_the_only_credential_source(self):
        exit_code, payload, _stdout, _stderr = self.invoke(credentials={})
        self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(payload, {"status": bootstrap.STATUS_REFUSED_CREDENTIALS})
        self.assertEqual(self.database.entries, 0)

    def test_arguments_fail_before_environment_runtime_or_database(self):
        hidden_argument = "credential-must-never-appear"
        loader = mock.Mock(side_effect=AssertionError("runtime must not load"))
        output = io.StringIO()
        errors = io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            exit_code = bootstrap.main(
                runtime_loader=loader,
                environment=self.credentials,
                arguments=(hidden_argument,),
            )
        self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(
            json.loads(output.getvalue()),
            {"status": bootstrap.STATUS_REFUSED_ARGUMENTS},
        )
        self.assertEqual(errors.getvalue(), "")
        self.assertNotIn(hidden_argument, output.getvalue())
        loader.assert_not_called()
        self.assertEqual(self.database.entries, 0)
        self.assert_empty_database()

    def test_success_output_occurs_only_after_transaction_commit(self):
        database = self.database

        class CommitCheckingOutput(io.StringIO):
            def write(self, value):
                if value.strip():
                    if database.commits != 1:
                        raise AssertionError("output occurred before commit")
                return super().write(value)

        output = CommitCheckingOutput()
        errors = io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            exit_code = bootstrap.main(
                runtime_loader=lambda: self.runtime,
                environment=self.credentials,
            )
        self.assertEqual(exit_code, bootstrap.EXIT_CREATED)
        self.assertEqual(errors.getvalue(), "")
        self.assertEqual(json.loads(output.getvalue())["status"], "created")

    def test_script_is_cli_only_and_runs_from_an_unrelated_directory(self):
        source_path = ROOT / "scripts" / "bootstrap_staging_admin_once.py"
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported_names = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        }
        self.assertNotIn("create_app", imported_names)
        self.assertNotIn("flask", imported_names)
        self.assertNotIn("socket", imported_names)
        self.assertNotIn("app.run", source)

        staging_portal = "https://portal-staging.classboardgames.com"
        clean_environment = {
            name: os.environ[name]
            for name in ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
            if name in os.environ
        }
        clean_environment.update(
            {
                "CBG_SKIP_DOTENV": "1",
                "CBG_DEV": "0",
                "CBG_ENVIRONMENT": "staging",
                "SECRET_KEY": "test-only-subprocess-secret-long-enough",
                "PUBLIC_BASE_URL": staging_portal,
                "PORTAL_ORIGIN": staging_portal,
                "PORTAL_RELEASE": "65073ff-subprocess-test",
                "TERMINAL_ORIGIN": "https://classboard-terminal-worker-staging.joeupandup.workers.dev",
                "TERMINAL_LAUNCH_ENABLED": "0",
                "SESSION_COOKIE_SECURE": "1",
                "BASE_PATH": "",
                "STORAGE_ROOT": str(Path(self.database.temp.name) / "subprocess-storage"),
                "DATABASE_URL": "mysql+pymysql://test_user:test_pass@localhost/test_portal",
                "MAX_GAME_PACKAGE_BYTES": "52428800",
                "MAIL_ENABLED": "0",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
        )
        with tempfile.TemporaryDirectory() as unrelated:
            completed = subprocess.run(
                [sys.executable, "-B", str(source_path)],
                cwd=unrelated,
                env=clean_environment,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
        self.assertEqual(completed.returncode, bootstrap.EXIT_REFUSED)
        self.assertEqual(completed.stderr, "")
        self.assertEqual(
            json.loads(completed.stdout),
            {"status": bootstrap.STATUS_REFUSED_CREDENTIALS},
        )

        hidden_argument = "credential-must-never-appear"
        with tempfile.TemporaryDirectory() as unrelated:
            refused = subprocess.run(
                [sys.executable, "-B", str(source_path), hidden_argument],
                cwd=unrelated,
                env=clean_environment,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
        self.assertEqual(refused.returncode, bootstrap.EXIT_REFUSED)
        self.assertEqual(refused.stderr, "")
        self.assertEqual(
            json.loads(refused.stdout),
            {"status": bootstrap.STATUS_REFUSED_ARGUMENTS},
        )
        self.assertNotIn(hidden_argument, refused.stdout + refused.stderr)


if __name__ == "__main__":
    unittest.main()
