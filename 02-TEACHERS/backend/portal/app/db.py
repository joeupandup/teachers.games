"""Small database portability layer for SQLite and MariaDB/MySQL.

The application historically used sqlite3 connections directly.  Rewriting
every route during an emergency release would be risky, so this module keeps
that familiar ``db.execute(sql, args)`` contract.  On MariaDB/MySQL it uses a
pooled SQLAlchemy connection and translates the limited SQLite syntax used by
the current application:

* qmark parameters (``?``) to the PyMySQL ``%s`` paramstyle;
* known ``INSERT OR IGNORE`` calls to duplicate-key-targeted no-op upserts;
* ``INSERT OR REPLACE`` to ``REPLACE``; and
* SQLite's ``COLLATE NOCASE`` marker (the production schema already uses a
  case-insensitive utf8mb4 collation).

This is deliberately not a general SQL transpiler.  New queries should remain
within the portable subset documented in docs/DATABASE_V32.md.
"""

import os
import sqlite3
import threading
from collections.abc import Mapping
from contextlib import closing, contextmanager
from pathlib import Path

from . import config


_ENGINE = None
_ENGINE_PID = None
_ENGINE_LOCK = threading.Lock()


class DatabaseDependencyError(RuntimeError):
    """Raised when the configured production database driver is unavailable."""


def is_duplicate_key_error(exc) -> bool:
    """Recognise only duplicate/unique-key failures across supported drivers."""
    if isinstance(exc, sqlite3.IntegrityError):
        return "unique constraint failed" in str(exc).lower()
    original = getattr(exc, "orig", None)
    args = getattr(original, "args", ()) if original is not None else ()
    # MySQL/MariaDB ER_DUP_ENTRY.
    return bool(args and args[0] == 1062)


def is_deadlock_error(exc) -> bool:
    """MariaDB/MySQL ER_LOCK_DEADLOCK (1213): the transaction was rolled back and may be retried."""
    original = getattr(exc, "orig", exc)
    args = getattr(original, "args", ())
    return bool(args and args[0] == 1213)


class PortableRow(Mapping):
    """Row supporting sqlite3-style name and numeric access.

    Existing code relies on all of ``row[0]``, ``row["id"]``, ``row.keys()``,
    and ``dict(row)``.  SQLAlchemy 2 rows do not expose exactly the same public
    contract, so production results are normalized here.
    """

    __slots__ = ("_keys", "_values", "_mapping")

    def __init__(self, keys, values):
        self._keys = tuple(keys)
        self._values = tuple(values)
        self._mapping = dict(zip(self._keys, self._values))

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._mapping[key]

    def __iter__(self):
        return iter(self._mapping)

    def __len__(self):
        return len(self._mapping)

    def keys(self):
        return self._mapping.keys()

    def __repr__(self):  # pragma: no cover - diagnostics only
        return f"PortableRow({self._mapping!r})"


class PortableResult:
    """Cursor-like wrapper around a SQLAlchemy CursorResult."""

    def __init__(self, result):
        self._result = result
        try:
            self._keys = tuple(result.keys())
        except Exception:
            self._keys = ()
        self.lastrowid = getattr(result, "lastrowid", None)
        self.rowcount = getattr(result, "rowcount", -1)

    def _row(self, row):
        if row is None:
            return None
        return PortableRow(self._keys, tuple(row))

    def fetchone(self):
        return self._row(self._result.fetchone())

    def fetchall(self):
        return [self._row(row) for row in self._result.fetchall()]

    def close(self):
        self._result.close()


def _replace_qmarks(sql: str, replacement: str = "%s") -> str:
    """Replace parameter qmarks outside SQL strings/comments.

    The state machine is intentionally small but protects literals, quoted
    identifiers, line comments, and block comments.  It prevents a question
    mark in content such as ``SELECT '?'`` from becoming a parameter marker.
    """
    out = []
    i = 0
    state = "code"
    while i < len(sql):
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < len(sql) else ""

        if state == "code":
            if ch == "'":
                state = "single"
            elif ch == '"':
                state = "double"
            elif ch == "`":
                state = "backtick"
            elif ch == "-" and nxt == "-":
                out.extend((ch, nxt))
                i += 2
                state = "line_comment"
                continue
            elif ch == "#":
                state = "line_comment"
            elif ch == "/" and nxt == "*":
                out.extend((ch, nxt))
                i += 2
                state = "block_comment"
                continue
            elif ch == "?":
                out.append(replacement)
                i += 1
                continue
        elif state in ("single", "double", "backtick"):
            quote = {"single": "'", "double": '"', "backtick": "`"}[state]
            if ch == "\\" and state != "backtick" and nxt:
                out.extend((ch, nxt))
                i += 2
                continue
            if ch == quote:
                # SQL escapes a quote by doubling it.
                if nxt == quote:
                    out.extend((ch, nxt))
                    i += 2
                    continue
                state = "code"
        elif state == "line_comment":
            if ch in "\r\n":
                state = "code"
        elif state == "block_comment" and ch == "*" and nxt == "/":
            out.extend((ch, nxt))
            i += 2
            state = "code"
            continue

        out.append(ch)
        i += 1
    return "".join(out)


def mysql_compatible_sql(sql: str) -> str:
    """Translate the SQLite-specific fragments used by the current routes."""
    import re

    translated = sql
    ignore = re.search(
        r"\bINSERT\s+OR\s+IGNORE\s+INTO\s+`?([A-Za-z_][A-Za-z0-9_]*)`?",
        translated,
        flags=re.IGNORECASE,
    )
    if ignore:
        table = ignore.group(1).lower()
        # MariaDB INSERT IGNORE suppresses truncation, enum, and FK errors as
        # well as duplicate keys. Use an explicit duplicate-key no-op for the
        # known idempotent inserts so unrelated integrity errors fail.
        duplicate_noop = {
            "game_categories": "game_id = game_id",
            "categories": "slug = slug",
            "site_settings": "`key` = `key`",
            "blocked_file_hashes": "sha256 = sha256",
            "banned_fingerprints": "value = value",
            "lesson_search_epoch": "id = id",
            "search_zero_seen": "query_hash = query_hash",
            "lesson_voice_clips": "clip_key = clip_key",
            "lesson_voice_grants": "cartridge_id = cartridge_id",
            "lesson_voice_jobs": "cartridge_id = cartridge_id",
            "lesson_voice_pack_lines": "clip_key = clip_key",
            "lesson_voice_packs": "lesson_key = lesson_key",
        }.get(table)
        if duplicate_noop is None:
            raise ValueError(f"Unsupported INSERT OR IGNORE table: {table}")
        translated = re.sub(
            r"\bINSERT\s+OR\s+IGNORE\s+INTO\b",
            "INSERT INTO",
            translated,
            count=1,
            flags=re.IGNORECASE,
        ).rstrip().rstrip(";")
        translated += f" ON DUPLICATE KEY UPDATE {duplicate_noop}"
    translated = re.sub(
        r"\bINSERT\s+OR\s+REPLACE\s+INTO\b",
        "REPLACE INTO",
        translated,
        flags=re.IGNORECASE,
    )
    translated = re.sub(
        r"\s+COLLATE\s+NOCASE\b",
        "",
        translated,
        flags=re.IGNORECASE,
    )
    # KEY is accepted unquoted by SQLite but is a keyword in MySQL-family SQL.
    translated = re.sub(
        r"\bsite_settings\s*\(\s*key\s*,\s*value\s*\)",
        "site_settings (`key`, `value`)",
        translated,
        flags=re.IGNORECASE,
    )
    translated = re.sub(
        r"(\bFROM\s+site_settings\s+WHERE\s+)key\b",
        r"\1`key`",
        translated,
        flags=re.IGNORECASE,
    )
    # PyMySQL formats the whole string even when SQLAlchemy passes an empty
    # parameter tuple. Escape literal percentages before adding driver bindings.
    return _replace_qmarks(translated.replace("%", "%%"))


def split_sql_statements(script: str):
    """Split the project's simple schema files without splitting literals."""
    statements = []
    current = []
    i = 0
    state = "code"
    while i < len(script):
        ch = script[i]
        nxt = script[i + 1] if i + 1 < len(script) else ""
        if state == "code":
            if ch == "'":
                state = "single"
            elif ch == '"':
                state = "double"
            elif ch == "`":
                state = "backtick"
            elif ch == "-" and nxt == "-":
                state = "line_comment"
                i += 2
                continue
            elif ch == "#":
                state = "line_comment"
                i += 1
                continue
            elif ch == "/" and nxt == "*":
                state = "block_comment"
                i += 2
                continue
            elif ch == ";":
                statement = "".join(current).strip()
                if statement:
                    statements.append(statement)
                current = []
                i += 1
                continue
        elif state in ("single", "double", "backtick"):
            quote = {"single": "'", "double": '"', "backtick": "`"}[state]
            if ch == "\\" and state != "backtick" and nxt:
                current.extend((ch, nxt))
                i += 2
                continue
            if ch == quote:
                if nxt == quote:
                    current.extend((ch, nxt))
                    i += 2
                    continue
                state = "code"
        elif state == "line_comment":
            if ch in "\r\n":
                state = "code"
                current.append("\n")
            i += 1
            continue
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
                continue
            i += 1
            continue
        current.append(ch)
        i += 1
    statement = "".join(current).strip()
    if statement:
        statements.append(statement)
    return statements


class SQLAlchemyConnection:
    """sqlite3-shaped transaction wrapper for a SQLAlchemy connection."""

    dialect_name = "mysql"

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, args=()):
        statement = mysql_compatible_sql(str(sql))
        parameters = tuple(args or ())
        if parameters:
            result = self._connection.exec_driver_sql(statement, parameters)
        else:
            result = self._connection.exec_driver_sql(statement)
        return PortableResult(result)

    def executescript(self, script):
        result = None
        for statement in split_sql_statements(script):
            result = self.execute(statement)
        return result

    def commit(self):
        self._connection.commit()

    def rollback(self):
        self._connection.rollback()

    def close(self):
        self._connection.close()


def _create_mysql_engine():
    try:
        from sqlalchemy import create_engine
    except ImportError as exc:  # pragma: no cover - depends on deployment env
        raise DatabaseDependencyError(
            "DATABASE_URL is configured, but SQLAlchemy/PyMySQL is not installed. "
            "Install portal/requirements-lock.txt with pip --require-hashes in the cPanel Python application."
        ) from exc

    return create_engine(
        config.DATABASE_URL,
        pool_pre_ping=True,
        pool_size=config.DB_POOL_SIZE,
        max_overflow=config.DB_MAX_OVERFLOW,
        pool_timeout=config.DB_POOL_TIMEOUT_SECONDS,
        pool_recycle=config.DB_POOL_RECYCLE_SECONDS,
        pool_use_lifo=True,
        pool_reset_on_return="rollback",
        connect_args={
            "connect_timeout": config.DB_CONNECT_TIMEOUT_SECONDS,
            "charset": "utf8mb4",
        },
    )


def get_engine():
    """Return the process-local production engine, creating it once."""
    global _ENGINE, _ENGINE_PID
    if config.DATABASE_BACKEND != "mysql":
        return None
    current_pid = os.getpid()
    # Passenger may preload the WSGI module before forking. Never let a child
    # borrow DB sockets created by its parent process.
    if _ENGINE is not None and _ENGINE_PID != current_pid:
        with _ENGINE_LOCK:
            if _ENGINE is not None and _ENGINE_PID != current_pid:
                _ENGINE.dispose()
                _ENGINE = None
                _ENGINE_PID = None
    if _ENGINE is None:
        with _ENGINE_LOCK:
            if _ENGINE is None:
                _ENGINE = _create_mysql_engine()
                _ENGINE_PID = current_pid
    return _ENGINE


def dispose_engine():
    """Dispose pooled connections (tests, graceful worker shutdown, or fork)."""
    global _ENGINE, _ENGINE_PID
    with _ENGINE_LOCK:
        if _ENGINE is not None:
            _ENGINE.dispose()
            _ENGINE = None
            _ENGINE_PID = None


def connect():
    if config.DATABASE_BACKEND == "mysql":
        return SQLAlchemyConnection(get_engine().connect())

    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(config.DB_PATH),
        detect_types=sqlite3.PARSE_DECLTYPES,
        timeout=config.SQLITE_BUSY_TIMEOUT_MS / 1000,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {config.SQLITE_BUSY_TIMEOUT_MS}")
    if config.SQLITE_ENABLE_WAL:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


@contextmanager
def get_db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def startup_db():
    """One connection for startup DDL, migrations, and catalogue seeding.

    MariaDB advisory locks are connection-scoped. Holding this lock prevents
    multiple Passenger workers from racing the same migration or initial seed.
    """
    if config.CLEAN_INSTANCE and config.DATABASE_BACKEND == "sqlite":
        with closing(sqlite3.connect(config.DB_PATH.as_uri() + "?mode=ro", uri=True)) as reader:
            config.clean_instance.check_database(reader, config.CLEAN_IDENTITY)
    conn = connect()
    lock_held = False
    lock_name = "classboard_games_portal_startup_v32"
    if config.CLEAN_INSTANCE and config.DATABASE_BACKEND == "mysql":
        lock_name = "clean_startup_" + config.CLEAN_IDENTITY[:32]
    try:
        if config.CLEAN_INSTANCE and config.DATABASE_BACKEND == "mysql":
            config.clean_instance.check_database(conn, config.CLEAN_IDENTITY)
        if config.DATABASE_BACKEND == "mysql":
            row = conn.execute(
                "SELECT GET_LOCK(?, ?)",
                (lock_name, 30),
            ).fetchone()
            lock_held = bool(row and row[0] == 1)
            if not lock_held:
                raise RuntimeError("Could not acquire the database startup lock.")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if lock_held:
            try:
                conn.execute(
                    "SELECT RELEASE_LOCK(?)",
                    (lock_name,),
                )
            except Exception:
                pass
        conn.close()


def init_db(db=None):
    """Create baseline tables, then bring older databases up to date.

    Existing SQLite deployments continue to use schema.sql and their numbered
    migrations.  Fresh MariaDB/MySQL databases use schema_mysql.sql; the same
    migration ledger then records the common logical schema version.
    """
    from .migrations import run_migrations

    schema_name = "schema_mysql.sql" if config.DATABASE_BACKEND == "mysql" else "schema.sql"
    schema = Path(__file__).with_name(schema_name).read_text(encoding="utf-8")
    if db is not None:
        db.executescript(schema)
        return run_migrations(db)
    with startup_db() as connection:
        connection.executescript(schema)
        return run_migrations(connection)


def fetchone(db, sql, args=()):
    return db.execute(sql, args).fetchone()


def fetchall(db, sql, args=()):
    return db.execute(sql, args).fetchall()


def execute(db, sql, args=()):
    return db.execute(sql, args)
