#!/usr/bin/env python3
"""Read-only diagnostics for the retired schema-8 SQLite to MariaDB migration.

The historical one-user/zero-game contract cannot establish the authoritative
source of accounts and games. All migration writes are permanently retired;
--apply and --resume-created-empty refuse before any source or target access.
Inspection and in-memory transforms remain available for forensic comparison.
See docs/DATA_PRESERVATION.md before planning any data migration or cutover.
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys


PORTAL = Path(__file__).resolve().parents[1]
STARTUP_LOCK = "classboard_games_portal_startup_v32"
MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_ROWS = 100_000
TARGET_TABLES = (
    "schema_migrations", "users", "auth_tokens", "sessions", "categories", "licences",
    "games", "game_versions", "game_categories", "reports", "audit_events", "site_settings",
    "rate_limits", "rate_limit_buckets", "sandbox_runs", "sandbox_snapshots",
    "game_delete_tombstones",
)
SOURCE_TABLES = TARGET_TABLES[:-3]
EMPTY_SOURCE_TABLES = ("games", "game_versions", "game_categories", "reports")
EXCLUDED_TABLES = ("sessions", "rate_limits", "rate_limit_buckets")
WRITES_RETIRED = (
    "Migration writes are retired: the one-user/zero-game contract does not "
    "establish the authoritative source. Preserve all accounts and games; "
    "see docs/DATA_PRESERVATION.md."
)
MIGRATION_NAMES = (
    "users_auth_version", "licence_default_flag", "game_thumbnails", "game_current_version",
    "game_made_with", "v30_indexes", "v32_accountability_and_query_indexes",
    "v32_atomic_rate_limit_buckets", "terminal_runs_and_snapshots", "profile_avatars",
    "creation_ecosystem", "creator_covers",
    "game_delete_tombstones",
)


class MigrationError(ValueError):
    """Only non-sensitive, operator-safe explanations belong in this exception."""


@dataclass(repr=False)
class Snapshot:
    source_sha256: str
    rows: dict = field(repr=False)
    sequences: dict = field(repr=False)
    columns: dict = field(repr=False)

    def summary(self):
        return {
            "writeCapabilityRetired": True,
            "authoritativeSourceVerified": False,
            "sourceSha256": self.source_sha256,
            "sourceSchemaVersions": list(range(1, 9)),
            "targetSchemaVersions": list(range(1, 14)),
            "counts": {table: len(self.rows[table]) for table in SOURCE_TABLES},
            "excludedRows": {table: len(self.rows[table]) for table in EXCLUDED_TABLES},
            "unusedTokensToRevoke": sum(row["used_at"] is None for row in self.rows["auth_tokens"]),
            "avatarFieldsToInitialize": 2,
            "sequenceHighWaterMarks": self.sequences,
            "sourceReadOnly": True,
        }


def sha256_file(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(data)
    return checksum.hexdigest()


def checked_file(raw, *, private=False, max_bytes=MAX_SOURCE_BYTES):
    path = Path(raw)
    details = path.lstat()
    if not stat.S_ISREG(details.st_mode) or path.is_symlink():
        raise MigrationError("Input must be a regular file, not a symlink or special file.")
    if details.st_size > max_bytes:
        raise MigrationError("Input exceeds the bounded migration size limit.")
    if private and stat.S_IMODE(details.st_mode) & 0o077:
        raise MigrationError("Credentials file must grant no group/other permissions (mode 600).")
    return path.resolve()


def quoted(identifier):
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", identifier):
        raise MigrationError("Unexpected schema identifier.")
    return "`" + identifier + "`"


def split_top_level(text, delimiter=","):
    """Split only the code-owned DDL, respecting quoted strings/parentheses."""
    result, part, depth, quote = [], [], 0, None
    for char in text:
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == delimiter and quote is None and depth == 0:
            result.append("".join(part).strip()); part = []
        else:
            part.append(char)
    if quote or depth:
        raise MigrationError("Code-owned schema DDL could not be parsed safely.")
    if "".join(part).strip():
        result.append("".join(part).strip())
    return result


def expression_tokens(value):
    """Normalize only SQL syntax, preserving the contents/case of literals."""
    tokens, position = [], 0
    pattern = re.compile(r"\s+|'(?:''|\\.|[^'\\])*'|`[a-z_][a-z0-9_]*`|[A-Za-z_][A-Za-z0-9_]*|[0-9]+|>=|<=|<>|!=|[(),=<>+*-]")
    for match in pattern.finditer(value):
        if match.start() != position:
            raise MigrationError("Unsupported syntax in a schema expression.")
        token = match[0]; position = match.end()
        if not token.isspace():
            tokens.append(token if token.startswith("'") else token.strip("`").lower())
    if position != len(value):
        raise MigrationError("Unsupported syntax in a schema expression.")
    while len(tokens) > 1 and tokens[0] == "(" and tokens[-1] == ")":
        depth = 0
        for index, token in enumerate(tokens):
            depth += token == "("; depth -= token == ")"
            if depth == 0:
                break
        if index != len(tokens) - 1:
            break
        tokens = tokens[1:-1]
    return tuple(tokens)


def identifier_list(value):
    names = tuple(item.strip().strip("`") for item in value.split(","))
    for name in names:
        quoted(name)
    return names


def schema_contract(*, include_structure=False):
    """Read checked-in schemas; never import app/config/migration execution."""
    migration_ast = ast.parse((PORTAL / "app/migrations.py").read_text())
    declarations = [node for node in migration_ast.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "MIGRATIONS" for target in node.targets)]
    if len(declarations) != 1:
        raise MigrationError("The reviewed migration ledger declaration changed.")
    actual = [(ast.literal_eval(item.elts[0]), ast.literal_eval(item.elts[1])) for item in declarations[0].value.elts]
    # Historical read-only inspection stays on its frozen schema-13 contract.
    # Migration 14 adds separate community tables at application startup; this
    # retired tool must never apply it or manufacture founding awards.
    # Migration 15 adds separate rating tables at application startup; this
    # retired tool must never apply it or manufacture ratings.
    # Migration 16 adds empty organisation tables; it is also outside this
    # frozen read-only schema-13 contract and must never be applied by this tool.
    # Migration 17 adds empty activity tables; this tool never applies them or
    # infers historical use. The permanent write refusal remains unchanged.
    # Migration 18 adds empty star-vote and comment tables; this tool never
    # applies them or manufactures feedback.
    # Migration 19 adds the empty Game carousel selection table; this tool
    # never applies it or chooses games.
    if actual != list(enumerate(MIGRATION_NAMES, 1)) + [
        (14, "community_recipes_and_founders"),
        (15, "teacher_ratings"),
        (16, "curriculum_collections"),
        (17, "game_activity"),
        (18, "stars_and_comments"),
        (19, "game_carousel"),
        (20, "game_moments"),
        # Migration 21 adds the empty Game cartridge tables; this tool never applies them or makes cartridges.
        (21, "game_cartridges"),
    ]:
        raise MigrationError("This tool supports only the reviewed schema through migration 13.")
    ddl = re.sub(r"--[^\n]*", "", (PORTAL / "app/schema_mysql.sql").read_text())
    statements, specs, foreign_keys, structure = [], {}, set(), {}
    for statement in split_top_level(ddl, ";"):
        match = re.fullmatch(r"CREATE TABLE IF NOT EXISTS ([a-z_][a-z0-9_]*)\s*\((.*)\)\s*ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci", statement, re.S)
        if not match or match[1] not in TARGET_TABLES or match[1] in specs:
            raise MigrationError("MariaDB schema contains an unsupported statement or table.")
        table, body = match.groups(); specs[table] = {}
        indexes, references, checks = {}, {}, {}
        for declaration in split_top_level(body):
            fk = re.fullmatch(r"CONSTRAINT ([a-z_][a-z0-9_]*)\s+FOREIGN KEY\s*\(([^)]+)\)\s*REFERENCES\s+([a-z_][a-z0-9_]*)\s*\(([^)]+)\)(?:\s+ON DELETE (CASCADE|SET NULL|RESTRICT))?", declaration, re.S)
            if fk:
                name, left, parent, right, delete = fk.groups()
                left, right = identifier_list(left), identifier_list(right)
                if len(left) != len(right) or name in references:
                    raise MigrationError("Invalid or duplicate code-owned foreign key.")
                references[name] = {"columns": left, "parent": parent, "parent_columns": right,
                                    "delete": delete or "RESTRICT", "update": "RESTRICT"}
                foreign_keys.update((table, a, parent, b) for a, b in zip(left, right))
                continue
            check = re.fullmatch(r"CONSTRAINT ([a-z_][a-z0-9_]*)\s+CHECK\s*\((.*)\)", declaration, re.S)
            if check:
                if check[1] in checks:
                    raise MigrationError("Duplicate code-owned CHECK constraint.")
                checks[check[1]] = expression_tokens(check[2]); continue
            index = re.fullmatch(r"(?:(PRIMARY KEY)|(?:(UNIQUE KEY|INDEX) ([a-z_][a-z0-9_]*)))\s*\(([^)]+)\)", declaration, re.S)
            if index:
                name = "PRIMARY" if index[1] else index[3]
                if name in indexes:
                    raise MigrationError("Duplicate code-owned index.")
                indexes[name] = {"columns": identifier_list(index[4]), "unique": bool(index[1] or index[2] == "UNIQUE KEY")}
                continue
            column = re.fullmatch(r"`?([a-z_][a-z0-9_]*)`?\s+(BIGINT|INTEGER|TINYINT|VARCHAR|CHAR|TEXT|MEDIUMTEXT|LONGTEXT|ENUM)(?:\(([^)]*)\))?(.*)", declaration, re.S)
            if not column:
                raise MigrationError("Unrecognized code-owned schema declaration; nothing is silently omitted.")
            name, kind, parameter, tail = column.groups()
            if name in specs[table]:
                raise MigrationError("Duplicate code-owned column.")
            generated = re.fullmatch(r"\s*(UNSIGNED\s+)?GENERATED ALWAYS AS\s*\((.*)\)\s+STORED\s*", tail, re.S)
            normal = re.fullmatch(r"\s*(UNSIGNED\s+)?(NOT NULL|NULL)?\s*(AUTO_INCREMENT\s*)?(PRIMARY KEY|UNIQUE)?\s*(?:DEFAULT\s+('(?:''|[^'])*'|[0-9]+|NULL))?\s*", tail, re.S)
            if not generated and not normal:
                raise MigrationError("Unrecognized code-owned column attributes.")
            nullable = bool(generated or (normal[2] != "NOT NULL" and normal[4] != "PRIMARY KEY"))
            default = normal[5] if normal else None
            specs[table][name] = {"kind": kind, "parameter": parameter,
                                  "unsigned": bool(generated[1] if generated else normal[1]),
                                  "nullable": nullable, "generated": bool(generated),
                                  "generation_expression": expression_tokens(generated[2]) if generated else (),
                                  "auto_increment": bool(normal and normal[3]), "default": default,
                                  "ordinal": len(specs[table]) + 1}
            if normal and normal[4]:
                indexes["PRIMARY" if normal[4] == "PRIMARY KEY" else name] = {"columns": (name,), "unique": True}
        if not specs[table]:
            raise MigrationError("A target table has no recognized columns.")
        # MariaDB creates a named FK helper only if no existing index has the
        # foreign-key columns as its leftmost prefix. Preserve composite order.
        for name, reference in references.items():
            columns = reference["columns"]
            if not any(index["columns"][:len(columns)] == columns for index in indexes.values()):
                indexes[name] = {"columns": columns, "unique": False}
        if "PRIMARY" in indexes:
            for name in indexes["PRIMARY"]["columns"]:
                specs[table][name]["nullable"] = False
        structure[table] = {"indexes": indexes, "references": references, "checks": checks}
        statements.append(statement)
    if set(specs) != set(TARGET_TABLES):
        raise MigrationError("The target table set differs from the reviewed schema.")
    return (statements, specs, foreign_keys, structure) if include_structure else (statements, specs, foreign_keys)


def validate_value(value, spec):
    if value is None:
        if not spec["nullable"]:
            raise MigrationError("A required source value is NULL.")
        return
    kind, parameter = spec["kind"], spec["parameter"]
    if kind in ("BIGINT", "INTEGER", "TINYINT"):
        bits = {"BIGINT": 64, "INTEGER": 32, "TINYINT": 8}[kind]
        minimum = 0 if spec["unsigned"] else -(2 ** (bits - 1))
        maximum = 2 ** (bits if spec["unsigned"] else bits - 1) - 1
        if type(value) is not int or not minimum <= value <= maximum:
            raise MigrationError("A source numeric value is incompatible with the target column type.")
        return
    if not isinstance(value, str):
        raise MigrationError("A source text value has an incompatible SQLite storage class.")
    try:
        encoded_length = len(value.encode("utf-8"))
    except UnicodeError:
        raise MigrationError("Source text cannot be represented as valid UTF-8.") from None
    if kind in ("VARCHAR", "CHAR") and len(value) > int(parameter):
        raise MigrationError("A source value exceeds the target character limit; truncation is forbidden.")
    if kind == "CHAR" and value.endswith(" "):
        raise MigrationError("Fixed-width target storage would strip source trailing spaces.")
    if kind in ("TEXT", "MEDIUMTEXT", "LONGTEXT") and encoded_length > {"TEXT": 65535, "MEDIUMTEXT": 16777215, "LONGTEXT": 4294967295}[kind]:
        raise MigrationError("A source value exceeds the target byte limit.")
    if kind == "ENUM" and value not in re.findall(r"'([^']*)'", parameter):
        raise MigrationError("A source value is outside the target enumeration.")


def inspect_source(raw):
    source = checked_file(raw)
    def reject_active_journal():
        for suffix in ("-wal", "-journal"):
            sidecar = Path(str(source) + suffix)
            if sidecar.exists() and sidecar.stat().st_size:
                raise MigrationError("Use a consistent SQLite backup without an active WAL/journal.")
    reject_active_journal()
    before = sha256_file(source)
    _, specs, expected_fks = schema_contract()
    expected = sqlite3.connect(":memory:")
    try:
        expected.executescript((PORTAL / "app/schema.sql").read_text())
        expected_columns = {table: {row[1]: row[2].upper() for row in expected.execute(f"PRAGMA table_info({quoted(table)})")} for table in SOURCE_TABLES}
    finally:
        expected.close()
    # The inspected historical source is still strictly schema 8. Exclude
    # known later additive columns without relaxing its exact column contract.
    for table, names in {"users": ("avatar_key", "avatar_path", "profile_theme", "cover_mode", "cover_path", "cover_text"),
                         "games": ("creation_type", "learning_objective"),
                         "game_versions": ("runtime_type", "external_url"),
                         "reports": ("deleted_game_id",)}.items():
        for name in names:
            expected_columns[table].pop(name)
    rows, columns, sequences = {}, {}, {}
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        connection.execute("BEGIN")
        if [row[0] for row in connection.execute("PRAGMA integrity_check")] != ["ok"]:
            raise MigrationError("SQLite integrity check failed.")
        objects = connection.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if any(row["type"] not in ("table", "index") for row in objects):
            raise MigrationError("Source views, triggers or other unexpected schema objects are unsupported.")
        tables = {row["name"] for row in objects if row["type"] == "table"}
        if tables != set(SOURCE_TABLES):
            raise MigrationError("Source must have exactly the reviewed migration-8 table set.")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise MigrationError("Source has foreign-key violations.")
        total = 0
        for table in SOURCE_TABLES:
            columns[table] = {row[1]: row[2].upper() for row in connection.execute(f"PRAGMA table_info({quoted(table)})")}
            if columns[table] != expected_columns[table]:
                raise MigrationError("Source columns or declared types differ from schema 8: " + table)
            count = connection.execute(f"SELECT COUNT(*) FROM {quoted(table)}").fetchone()[0]
            total += count
            if total > MAX_TOTAL_ROWS:
                raise MigrationError("Source exceeds the bounded row limit.")
            rows[table] = [dict(row) for row in connection.execute(f"SELECT * FROM {quoted(table)}")]
            for row in rows[table]:
                for name, value in row.items():
                    validate_value(value, specs[table][name])
        versions = sorted((row["version"], row["name"]) for row in rows["schema_migrations"])
        if versions != list(enumerate(MIGRATION_NAMES[:8], 1)):
            raise MigrationError("Source migration ledger must be exactly versions 1–8 with reviewed names.")
        if len(rows["users"]) != 1 or any(rows[table] for table in EMPTY_SOURCE_TABLES):
            raise MigrationError("This bounded migration requires exactly one user and zero games, versions, categories assigned to games, and reports.")
        # Check the code-owned references even if an older/modified source
        # omitted a constraint that PRAGMA foreign_key_check cannot discover.
        for table, column, parent, parent_column in expected_fks:
            if table not in rows:
                continue
            allowed = {row[parent_column] for row in rows[parent]}
            if any(row[column] is not None and row[column] not in allowed for row in rows[table]):
                raise MigrationError("Source violates a required foreign-key relationship.")
        for row in connection.execute("SELECT name, seq FROM sqlite_sequence"):
            if (row["name"] not in SOURCE_TABLES
                    or columns[row["name"]].get("id") != "INTEGER"
                    or type(row["seq"]) is not int or not 0 <= row["seq"] < 2**63):
                raise MigrationError("Source has an unsupported auto-increment sequence.")
            sequences[row["name"]] = row["seq"]
        connection.rollback()
    reject_active_journal()
    if sha256_file(source) != before:
        raise MigrationError("The source changed during inspection; take a fresh consistent backup.")
    return Snapshot(before, rows, sequences, columns)


def transfer_rows(snapshot, timestamp):
    """Project historical rows into the reviewed shape in memory; never apply."""
    copied = {table: [dict(row) for row in snapshot.rows.get(table, [])] for table in TARGET_TABLES}
    for table in EXCLUDED_TABLES:
        copied[table] = []
    for row in copied["users"]:
        row.update(avatar_key="", avatar_path="", profile_theme="{}", cover_mode="board", cover_path="", cover_text="")
    for row in copied["auth_tokens"]:
        if row["used_at"] is None:
            row["used_at"] = timestamp
    copied["schema_migrations"].extend({"version": version, "name": MIGRATION_NAMES[version - 1], "applied_at": timestamp} for version in (9, 10, 11, 12, 13))
    return copied


def row_fingerprint(rows, columns):
    # Values stay in memory; no account/token digest is printed or persisted.
    encoded = sorted(json.dumps([row[name] for name in columns], ensure_ascii=False, separators=(",", ":")) for row in rows)
    return hashlib.sha256(json.dumps(encoded, ensure_ascii=False).encode()).digest()


def connect_target(credentials_file, expected_database):
    credentials = json.loads(checked_file(credentials_file, private=True, max_bytes=16384).read_text())
    if not isinstance(credentials, dict):
        raise MigrationError("Credentials must be a private JSON object.")
    username = credentials.get("user", credentials.get("username"))
    host, port = credentials.get("host", "localhost"), credentials.get("port", 3306)
    database, password = credentials.get("database"), credentials.get("password")
    if host not in ("localhost", "127.0.0.1", "::1") or type(port) is not int or not 1 <= port <= 65535:
        raise MigrationError("This tool connects only to the hosting account's local MariaDB server.")
    if not isinstance(database, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,64}", database) or database != expected_database:
        raise MigrationError("The private configuration does not match the explicitly selected destination database.")
    if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
        raise MigrationError("Private credentials are incomplete.")
    import pymysql
    return pymysql.connect(host=host, port=port, user=username, password=password, database=database,
                           charset="utf8mb4", autocommit=False, connect_timeout=10, read_timeout=30,
                           write_timeout=30, local_infile=False, cursorclass=pymysql.cursors.DictCursor)


def query(connection, sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def target_empty_check(connection, expected_database, *, allow_created_schema=False):
    status = query(connection, "SELECT DATABASE() AS db, VERSION() AS version, @@foreign_key_checks AS fk_checks, @@check_constraint_checks AS check_checks")[0]
    if status["db"] != expected_database or "MariaDB" not in status["version"]:
        raise MigrationError("Destination identity or MariaDB server type does not match.")
    if status["fk_checks"] != 1 or status["check_checks"] != 1:
        raise MigrationError("Destination foreign-key and CHECK enforcement must already be enabled.")
    for kind, sql in (
        ("tables/views", "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"),
        ("routines", "SELECT ROUTINE_NAME FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA = DATABASE()"),
        ("triggers", "SELECT TRIGGER_NAME FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA = DATABASE()"),
        ("events", "SELECT EVENT_NAME FROM information_schema.EVENTS WHERE EVENT_SCHEMA = DATABASE()"),
    ):
        if kind == "tables/views" and allow_created_schema:
            continue  # Exact tables, engines and absence of views checked below.
        if query(connection, sql):
            raise MigrationError("Destination must be completely empty; found existing " + kind + ". No data was replaced.")
    return {"empty": True, "foreignKeysEnforced": True, "checksEnforced": True, "serverVersion": status["version"]}


def validate_created_schema(connection, specs, expected_fks):
    structure = schema_contract(include_structure=True)[3]
    tables = query(connection, "SELECT TABLE_NAME AS name, ENGINE AS engine, TABLE_TYPE AS table_type, TABLE_COLLATION AS collation FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()")
    if (len(tables) != len(TARGET_TABLES) or {row["name"] for row in tables} != set(TARGET_TABLES)
            or any(row["engine"] != "InnoDB" or row["table_type"] != "BASE TABLE" or row["collation"] != "utf8mb4_unicode_ci" for row in tables)):
        raise MigrationError("Created table set, type, InnoDB engine or collation differs from the reviewed contract.")
    records = query(connection, "SELECT TABLE_NAME AS table_name, COLUMN_NAME AS name, DATA_TYPE AS kind, COLUMN_TYPE AS column_type, CHARACTER_MAXIMUM_LENGTH AS maximum, IS_NULLABLE AS nullable, EXTRA AS extra, ORDINAL_POSITION AS ordinal, COLUMN_DEFAULT AS default_value, GENERATION_EXPRESSION AS generation_expression, COLLATION_NAME AS collation FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()")
    expected_columns = {(table, name) for table in specs for name in specs[table]}
    if len(records) != len(expected_columns) or {(row["table_name"], row["name"]) for row in records} != expected_columns:
        raise MigrationError("Created schema column set differs from the reviewed contract.")
    for row in records:
        spec = specs[row["table_name"]][row["name"]]
        kind = "int" if spec["kind"] == "INTEGER" else spec["kind"].lower()
        if row["kind"] != kind or (row["nullable"] == "YES") != spec["nullable"]:
            raise MigrationError("Created schema column types/nullability differ from the reviewed contract.")
        if ("unsigned" in row["column_type"]) != spec["unsigned"] or ("GENERATED" in row["extra"]) != spec["generated"]:
            raise MigrationError("Created schema numeric/generated attributes differ from the reviewed contract.")
        enum_values = re.findall(r"'([^']*)'", spec["parameter"] or "")
        if kind == "enum" and row["column_type"] != "enum(" + ",".join("'" + value + "'" for value in enum_values) + ")":
            raise MigrationError("Created schema enumeration differs from the reviewed contract.")
        if kind in ("varchar", "char") and int(row["maximum"]) != int(spec["parameter"]):
            raise MigrationError("Created schema string limits differ from the reviewed contract.")
        # Integer display widths are formatting; every other type attribute is
        # exact. Reject e.g. ZEROFILL, changed enum order or text byte capacity.
        actual_type = re.sub(r"^(bigint|int|tinyint)\([0-9]+\)", r"\1", row["column_type"])
        expected_type = kind
        if spec["parameter"] is not None:
            expected_type += "(" + (",".join("'" + value + "'" for value in enum_values) if kind == "enum" else spec["parameter"]) + ")"
        expected_type += " unsigned" if spec["unsigned"] else ""
        if actual_type != expected_type or int(row["ordinal"]) != spec["ordinal"]:
            raise MigrationError("Created column type attributes or ordering differ: " + row["table_name"] + "." + row["name"])
        expected_extra = "STORED GENERATED" if spec["generated"] else ("auto_increment" if spec["auto_increment"] else "")
        if row["extra"] != expected_extra or expression_tokens(row["generation_expression"] or "") != spec["generation_expression"]:
            raise MigrationError("Created generated/auto-increment behavior differs from the reviewed contract.")
        expected_collation = None if kind in ("bigint", "int", "tinyint") else "utf8mb4_unicode_ci"
        if row["collation"] != expected_collation:
            raise MigrationError("Created column collation differs from the reviewed contract.")
        default = row["default_value"]
        if spec["default"] is None:
            default_ok = default is None or (spec["nullable"] and default == "NULL")
        else:
            default_ok = default == spec["default"]
        if not default_ok:
            raise MigrationError("Created column default differs: " + row["table_name"] + "." + row["name"])

    indexes = query(connection, "SELECT TABLE_NAME AS table_name, INDEX_NAME AS name, NON_UNIQUE AS non_unique, SEQ_IN_INDEX AS ordinal, COLUMN_NAME AS column_name, SUB_PART AS prefix, INDEX_TYPE AS kind, COLLATION AS ordering, IGNORED AS ignored FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE()")
    expected_indexes = {(table, name, position, column, int(not index["unique"]))
                        for table, contract in structure.items() for name, index in contract["indexes"].items()
                        for position, column in enumerate(index["columns"], 1)}
    actual_indexes = {(row["table_name"], row["name"], int(row["ordinal"]), row["column_name"], int(row["non_unique"])) for row in indexes}
    if (len(indexes) != len(expected_indexes) or actual_indexes != expected_indexes
            or any(row["prefix"] is not None or row["kind"] != "BTREE" or row["ordering"] != "A" or row["ignored"] != "NO" for row in indexes)):
        raise MigrationError("Created primary/unique/helper indexes differ from the reviewed contract.")

    keys = query(connection, "SELECT TABLE_NAME AS table_name, CONSTRAINT_NAME AS constraint_name, ORDINAL_POSITION AS ordinal, COLUMN_NAME AS name, REFERENCED_TABLE_NAME AS parent, REFERENCED_COLUMN_NAME AS parent_column, (REFERENCED_TABLE_SCHEMA = DATABASE()) AS same_schema FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = DATABASE() AND REFERENCED_TABLE_NAME IS NOT NULL")
    expected_keys = {(table, name, position, left, ref["parent"], right)
                     for table, contract in structure.items() for name, ref in contract["references"].items()
                     for position, (left, right) in enumerate(zip(ref["columns"], ref["parent_columns"]), 1)}
    actual_keys = {(row["table_name"], row["constraint_name"], int(row["ordinal"]), row["name"], row["parent"], row["parent_column"]) for row in keys}
    if len(keys) != len(expected_keys) or actual_keys != expected_keys or any(row["same_schema"] != 1 for row in keys):
        raise MigrationError("Created foreign-key grouping, order or ownership differs from the reviewed contract.")
    references = query(connection, "SELECT TABLE_NAME AS table_name, CONSTRAINT_NAME AS name, REFERENCED_TABLE_NAME AS parent, UPDATE_RULE AS update_rule, DELETE_RULE AS delete_rule, MATCH_OPTION AS match_option FROM information_schema.REFERENTIAL_CONSTRAINTS WHERE CONSTRAINT_SCHEMA = DATABASE()")
    expected_references = {(table, name, ref["parent"], ref["update"], ref["delete"], "NONE")
                           for table, contract in structure.items() for name, ref in contract["references"].items()}
    actual_references = {(row["table_name"], row["name"], row["parent"], row["update_rule"], row["delete_rule"], row["match_option"]) for row in references}
    if len(references) != len(expected_references) or actual_references != expected_references:
        raise MigrationError("Created foreign-key actions differ from the reviewed contract.")

    checks = query(connection, "SELECT TABLE_NAME AS table_name, CONSTRAINT_NAME AS name, CHECK_CLAUSE AS clause FROM information_schema.CHECK_CONSTRAINTS WHERE CONSTRAINT_SCHEMA = DATABASE()")
    expected_checks = {(table, name, expression) for table, contract in structure.items() for name, expression in contract["checks"].items()}
    if len(checks) != len(expected_checks) or {(row["table_name"], row["name"], expression_tokens(row["clause"])) for row in checks} != expected_checks:
        raise MigrationError("Created CHECK constraints differ from the reviewed contract.")
    constraints = query(connection, "SELECT TABLE_NAME AS table_name, CONSTRAINT_NAME AS name, CONSTRAINT_TYPE AS kind FROM information_schema.TABLE_CONSTRAINTS WHERE CONSTRAINT_SCHEMA = DATABASE()")
    expected_constraints = {(table, name, "PRIMARY KEY" if name == "PRIMARY" else "UNIQUE")
                            for table, contract in structure.items() for name, index in contract["indexes"].items() if index["unique"]}
    expected_constraints.update((table, name, "FOREIGN KEY") for table, contract in structure.items() for name in contract["references"])
    expected_constraints.update((table, name, "CHECK") for table, contract in structure.items() for name in contract["checks"])
    if len(constraints) != len(expected_constraints) or {(row["table_name"], row["name"], row["kind"]) for row in constraints} != expected_constraints:
        raise MigrationError("Created constraint set differs from the reviewed contract.")


def require_empty_rows(connection):
    """Exact counts, never information_schema's approximate TABLE_ROWS."""
    for table in TARGET_TABLES:
        if query(connection, f"SELECT COUNT(*) AS row_count FROM {quoted(table)}")[0]["row_count"] != 0:
            raise MigrationError("Created-schema recovery requires every table to be empty; found rows in " + table)


def migrate(connection, snapshot, expected_database, *, apply=False, resume_created_empty=False, check_created_empty=False):
    """Inspect a target only; retained write arguments always refuse immediately."""
    if apply or resume_created_empty:
        raise MigrationError(WRITES_RETIRED)
    _, specs, expected_fks = schema_contract()
    lock = query(connection, "SELECT GET_LOCK(%s, %s) AS acquired", (STARTUP_LOCK, 30))[0]["acquired"]
    if lock != 1:
        raise MigrationError("Could not acquire the Portal startup advisory lock.")
    try:
        created = check_created_empty
        target = target_empty_check(connection, expected_database, allow_created_schema=created)
        if created:
            validate_created_schema(connection, specs, expected_fks)
            require_empty_rows(connection)
            target.update(createdSchemaVerified=True, allTablesEmpty=True)
        return {**snapshot.summary(), "target": target, "applied": False}
    finally:
        try:
            query(connection, "SELECT RELEASE_LOCK(%s)", (STARTUP_LOCK,))
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Consistent private schema-8 SQLite backup")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check-target", action="store_true", help="Inspect empty MariaDB only; no schema/data writes")
    action.add_argument("--check-created-empty", action="store_true", help="Read-only inspection of exact initialized schema with zero rows")
    action.add_argument("--apply", action="store_true", help="RETIRED: always refuses before source or database access")
    parser.add_argument("--resume-created-empty", action="store_true", help="RETIRED: always refuses before source or database access")
    parser.add_argument("--credentials-file", type=Path, help="Private mode-600 JSON; never put credentials in arguments")
    parser.add_argument("--expect-database", help="Exact nonsecret destination database name")
    parser.add_argument("--expect-source-sha256", help="Source hash recorded by the prior offline inspection")
    args = parser.parse_args()
    connection = None
    try:
        if args.apply or args.resume_created_empty:
            raise MigrationError(WRITES_RETIRED)
        snapshot = inspect_source(args.source)
        if args.check_target or args.check_created_empty:
            if not args.credentials_file or not args.expect_database:
                raise MigrationError("Target operations require a private credentials file and explicit database name.")
            if args.check_created_empty and args.expect_source_sha256 != snapshot.source_sha256:
                raise MigrationError("Created-schema inspection requires the exact source SHA-256 recorded by the prior inspection.")
            connection = connect_target(args.credentials_file, args.expect_database)
            result = migrate(connection, snapshot, args.expect_database, check_created_empty=args.check_created_empty)
        else:
            result = {**snapshot.summary(), "applied": False, "targetContacted": False}
        print(json.dumps({"ok": True, **result}, indent=2))
        return 0
    except Exception as error:
        # Driver exceptions contain SQL and bound parameters. Never print them,
        # their repr, chained tracebacks, or raw credentials/source rows.
        message = str(error) if isinstance(error, MigrationError) else "Inspection or database operation failed; private details suppressed."
        print(json.dumps({"ok": False, "error": message,
                          "recovery": "Read-only diagnostics only. Preserve every source and candidate; see docs/DATA_PRESERVATION.md."}), file=sys.stderr)
        return 1
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
