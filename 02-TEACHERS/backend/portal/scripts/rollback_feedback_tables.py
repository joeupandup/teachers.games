#!/usr/bin/env python3
"""Reverse migration 18 (game stars and comments) on a database you name.

The default is a dry run that reports, as JSON, the rows each table holds.
  --export FILE   first writes every row of the four tables to a new JSON file
                  (mode 0600; an existing file is never overwritten).
  --drop          drops exactly game_comment_reports, game_comments,
                  game_star_totals and game_stars, and deletes ledger row
                  18. It needs --confirm "drop stars and comments".
  --sqlite PATH   works on that SQLite file; without it the portal's configured
                  database is used (run from the portal folder with its .env).

No other table or row is touched. Older portal code ignores these tables, so a
code rollback does not need this script. Take a database backup and follow
docs/DATA_PRESERVATION.md before using --drop on a real database.

Order of a full reversal: deploy the previous code (or stop the portal) first,
then --export, then --drop. While 2.2.2.0 code is still serving, missing tables
make its game pages and catalogue fail until it restarts and recreates them.
"""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORTAL))

CONFIRM = "drop stars and comments"
LEDGER = (18, "stars_and_comments")
# Must equal app.migrations.FEEDBACK_TABLES (checked by the tests). Kept here so
# --sqlite works without importing the portal package and its configuration.
FEEDBACK_TABLES = ("game_comment_reports", "game_comments", "game_star_totals", "game_stars")


def _connect(sqlite_path):
    if sqlite_path:
        connection = sqlite3.connect(sqlite_path)
        connection.row_factory = sqlite3.Row
        return connection
    from app.db import connect
    return connect()


def _table_names(db, sqlite_mode):
    if sqlite_mode:
        return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    from app.migrations import _tables
    return _tables(db)


def _rows(db, table):
    # sqlite3.Row and the MariaDB PortableRow are both mappings; no driver
    # cursor attributes are needed.
    return [dict(row) for row in db.execute(f"SELECT * FROM {table}").fetchall()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sqlite", help="SQLite database file to work on")
    parser.add_argument("--export", help="new JSON file for every row, written before anything else")
    parser.add_argument("--drop", action="store_true", help="drop the four tables and ledger row 18")
    parser.add_argument("--confirm", default="", help=f'must be "{CONFIRM}" together with --drop')
    args = parser.parse_args(argv)
    if args.drop and args.confirm != CONFIRM:
        parser.error(f'--drop needs --confirm "{CONFIRM}"')
    if args.sqlite and not Path(args.sqlite).is_file():
        parser.error("No SQLite file at " + args.sqlite)

    db = _connect(args.sqlite)
    try:
        names = _table_names(db, bool(args.sqlite))
        present = [name for name in FEEDBACK_TABLES if name in names]
        counts = {name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in present}
        ledger = db.execute("SELECT version FROM schema_migrations WHERE version=? AND name=?", LEDGER).fetchone()
        report = {"tables": counts, "missing": [name for name in FEEDBACK_TABLES if name not in present],
                  "ledger_row_18": bool(ledger), "dropped": False, "exported": None}
        if args.export:
            target = Path(args.export)
            data = {name: _rows(db, name) for name in present}
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=1, default=str)
            report["exported"] = str(target)
        if args.drop:
            # Ledger row first: if a DROP fails part-way (MariaDB DDL commits one
            # statement at a time), the next portal start re-runs migration 18 and
            # recreates whatever is missing, instead of finding a ledger that
            # claims tables which no longer exist.
            db.execute("DELETE FROM schema_migrations WHERE version=? AND name=?", LEDGER)
            db.commit()
            for name in present:
                db.execute(f"DROP TABLE {name}")
                db.commit()
            report["dropped"] = True
    finally:
        db.close()
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
