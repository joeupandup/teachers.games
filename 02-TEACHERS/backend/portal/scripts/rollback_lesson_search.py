#!/usr/bin/env python3
"""Inspect or export migration 24. Drop its tables only after exporting them.

Roll back the application first. The index generation is derived and lives in
the application's storage directory. This script handles only migration 24's
database tables and ledger; it leaves that generation file alone.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from index_game_search import database_identity, existing_db

_CONFIRM = "drop lesson search tables"


def _export(db, tables, path):
    parent = path.resolve().parent
    if any((folder / ".git").exists() for folder in (parent, *parent.parents)):
        raise ValueError("Choose an export path outside a Git workspace.")
    if shutil.disk_usage(parent).free < 5 * 1024 ** 3:
        raise ValueError("The export disk has less than 5 GiB free.")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as target:
        for table in tables:
            cursor = db.execute(f"SELECT * FROM {table}")
            first = True
            while (row := cursor.fetchone()) is not None:
                target.write(json.dumps({"table": table, "row": dict(row)}, ensure_ascii=False, default=str) + "\n")
                first = False
            if first:
                target.write(json.dumps({"table": table, "row": None}) + "\n")
        target.flush()
        os.fsync(target.fileno())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--drop", action="store_true")
    parser.add_argument("--confirm", default="")
    parser.add_argument("--expect-database")
    args = parser.parse_args(argv)
    if args.drop and (not args.export or args.confirm != _CONFIRM or not args.expect_database):
        parser.error(f'--drop needs --export, --expect-database and --confirm "{_CONFIRM}".')
    try:
        from app import config
        from app.db import get_db
        from app.migrations import _tables
        from app.services.lesson_library import schema

        connection = get_db() if args.drop and config.DATABASE_BACKEND == "mysql" else existing_db(apply=args.drop)
        with connection as db:
            identity = database_identity(db)
            if args.expect_database and args.expect_database != identity:
                raise ValueError("Unexpected database identity.")
            mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
            if args.drop:
                if mysql:
                    locked = db.execute("SELECT GET_LOCK('classboard_games_portal_startup_v32', 30)").fetchone()
                    if not locked or locked[0] != 1:
                        raise RuntimeError("The portal startup lock is occupied.")
                else:
                    db.execute("BEGIN IMMEDIATE")
            try:
                present = _tables(db)
                migration_tables = [*schema.tables(db), "lesson_private_sources", "lesson_pair_confirmations"]
                tables = [table for table in migration_tables if table in present]
                counts = {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}
                if args.export:
                    _export(db, tables, args.export)
                if args.drop:
                    for table in reversed(tables):
                        db.execute(f"DROP TABLE {table}")
                    db.execute("DELETE FROM schema_migrations WHERE version=24")
                    db.commit()
            finally:
                if mysql and args.drop:
                    db.execute("SELECT RELEASE_LOCK('classboard_games_portal_startup_v32')")
        print(json.dumps({"database_identity": identity, "rows": counts, "dropped": args.drop}))
        return 0
    except Exception as error:
        print(json.dumps({"status": "failed", "error_type": type(error).__name__}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
