#!/usr/bin/env python3
"""Inspect or reverse migration 23 on an explicitly named SQLite database.

For MariaDB use the same coordinated migration rollback on a restored sandbox
copy and follow docs/DATA_PRESERVATION.md. Migration 23 tables contain
private review receipts and delivery records. Roll back the app before
removing the tables so no worker can write new records during rollback.
"""
import argparse
import json
import os
from pathlib import Path
import sqlite3

TABLES = (
    "lesson_pairings", "lesson_codes", "lesson_seal_log", "board_playlists",
    "lesson_trust", "lesson_name_confirmations", "lesson_revocations",
)
LEDGER = (23, "lesson_records")
CONFIRM = "drop lesson records delivery tables"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", required=True, type=Path)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--drop", action="store_true")
    parser.add_argument("--confirm", default="")
    args = parser.parse_args()
    if not args.sqlite.is_file():
        parser.error("The named SQLite database does not exist.")
    if args.drop and (not args.export or args.confirm != CONFIRM):
        parser.error(f'--drop requires --export and --confirm "{CONFIRM}".')
    uri = args.sqlite.resolve().as_uri() + ("?mode=rw" if args.drop else "?mode=ro")
    db = sqlite3.connect(uri)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("BEGIN IMMEDIATE" if args.drop else "BEGIN")
            tables = {row["name"] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            present = [table for table in TABLES if table in tables]
            counts = {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in present}
            if args.export:
                descriptor = os.open(args.export, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8") as target:
                    json.dump({table: [dict(row) for row in db.execute(f"SELECT * FROM {table}")]
                               for table in present}, target, ensure_ascii=False)
                    target.flush()
                    os.fsync(target.fileno())
            if args.drop:
                db.execute("DELETE FROM schema_migrations WHERE version=? AND name=?", LEDGER)
                for table in present:
                    db.execute(f"DROP TABLE {table}")
        print(json.dumps({"rows": counts, "dropped": args.drop, "exported": str(args.export) if args.export else None}))
    finally:
        db.close()


if __name__ == "__main__":
    main()
