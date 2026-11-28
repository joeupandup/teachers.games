#!/usr/bin/env python3
"""Inspect or export and reverse one local library or voice SQLite migration."""
import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import sqlite3

MIGRATIONS = {
    25: (
        "lesson_submissions", "lesson_library", "lesson_contributors", "lesson_reports", "lesson_moderation_log",
        "lesson_line_holds", "lesson_copy_reviews", "lesson_rights_requests", "lesson_shelf_seals",
    ),
    26: (
        "lesson_collection_items", "lesson_collections", "lesson_saves", "lesson_merits",
        "lesson_use_receipts", "teacher_classes",
    ),
    27: (
        "lesson_voice_grants", "lesson_voice_pack_lines", "lesson_voice_packs",
        "lesson_voice_clips", "lesson_voice_jobs",
    ),
}


def _json_value(value):
    if isinstance(value, bytes):
        return {"base64": base64.b64encode(value).decode("ascii")}
    return value


def _export(database, tables, target, version, *, projections=None):
    parent = target.resolve().parent
    if any((folder / ".git").exists() for folder in (parent, *parent.parents)):
        raise ValueError("Choose an export path outside a Git workspace.")
    if shutil.disk_usage(parent).free < 5 * 1024 ** 3:
        raise ValueError("The export disk has less than 5 GiB free.")
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write(json.dumps({"migration": version, "tables": tables}) + "\n")
        for table in tables:
            sql = (projections or {}).get(table, f"SELECT * FROM {table}")
            for row in database.execute(sql):
                values = {key: _json_value(value) for key, value in dict(row).items()}
                output.write(json.dumps({"table": table, "row": values}, ensure_ascii=False) + "\n")
        output.flush()
        os.fsync(output.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", required=True, type=Path)
    parser.add_argument("--version", required=True, type=int, choices=MIGRATIONS)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--drop", action="store_true")
    parser.add_argument("--confirm")
    args = parser.parse_args()
    if args.drop and (not args.export or args.confirm != f"reverse lesson migration {args.version}"):
        parser.error("Dropping tables requires an export path and the exact migration confirmation.")
    uri = args.sqlite.resolve().as_uri() + ("?mode=rw" if args.drop else "?mode=ro")
    with sqlite3.connect(uri, uri=True) as database:
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA foreign_keys = ON")
        database.execute("BEGIN IMMEDIATE" if args.drop else "BEGIN")
        names = {row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        tables = [name for name in MIGRATIONS[args.version] if name in names]
        counts = {name: database.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in tables}
        if args.export:
            _export(database, tables, args.export, args.version)
        if args.drop:
            if args.version == 26:
                database.execute("DROP INDEX IF EXISTS idx_lesson_submission_queue")
                database.execute("DROP INDEX IF EXISTS idx_lesson_library_key")
            for name in tables:
                database.execute(f"DROP TABLE {name}")
            database.execute("DELETE FROM schema_migrations WHERE version=?", (args.version,))
    print(json.dumps({"migration": args.version, "rows": counts, "dropped": args.drop}))


if __name__ == "__main__":
    main()
