#!/usr/bin/env python3
"""Export migration 22's state and optionally reverse it on an isolated SQLite or configured MariaDB rehearsal."""

import argparse
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.publication_schema import COLUMNS, LEDGER, TABLES, TRIGGERS
from scripts.rollback_lesson_public_tables import _export


def reverse(db, target, *, drop=False):
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version=? AND name=?", LEDGER).fetchone():
        raise ValueError("Migration 22 is absent.")
    if drop and target is None:
        raise ValueError("Export the ledger before reversing it.")
    if target:
        projections = {f"pub_export_{table}": f"SELECT id,{','.join(columns)} FROM {table}"
                       for table, columns in COLUMNS.items()}
        _export(db, [*TABLES, *projections], target, LEDGER[0], projections=projections)
    if drop:
        for trigger in TRIGGERS.values():
            db.execute(f"DROP TRIGGER {trigger}")
        for table, columns in COLUMNS.items():
            for column in columns:
                db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        for table in TABLES:
            db.execute(f"DROP TABLE {table}")
        db.execute("DELETE FROM schema_migrations WHERE version=? AND name=?", LEDGER)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    backend = parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--sqlite", type=Path)
    backend.add_argument("--configured-mariadb", action="store_true")
    parser.add_argument("--export", type=Path)
    parser.add_argument("--drop", action="store_true")
    parser.add_argument("--confirm")
    args = parser.parse_args()
    if args.drop and (not args.export or args.confirm != "reverse publication migration 22"):
        parser.error("Reversal requires an export and the exact migration confirmation.")

    try:
        if args.configured_mariadb:
            from app import config
            from app.db import startup_db
            from app.services.publication.settings import paths, settings

            cfg = settings()
            if config.DATABASE_BACKEND != "mysql":
                parser.error("Select an isolated MariaDB with the portal database settings.")
            if args.drop and (not cfg or not (paths(cfg).control / "writer-freeze").is_file()):
                parser.error("Keep portal writers frozen and cron stopped during the reversal.")
            with startup_db() as db:
                reverse(db, args.export, drop=args.drop)
        else:
            uri = args.sqlite.resolve().as_uri() + ("?mode=rw" if args.drop else "?mode=ro")
            with sqlite3.connect(uri, uri=True) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("BEGIN IMMEDIATE" if args.drop else "BEGIN")
                reverse(db, args.export, drop=args.drop)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("Migration 22 reversed." if args.drop else "Migration 22 present.")


if __name__ == "__main__":
    main()
