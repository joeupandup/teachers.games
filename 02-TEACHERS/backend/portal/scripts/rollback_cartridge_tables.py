#!/usr/bin/env python3
"""Reverse migration 21 (Game cartridges) on a database you name.

The default is a dry run that reports, as JSON, how many rows the two tables hold.
  --export FILE   first writes every row of game_cartridges and game_cartridge_versions (the cartridges'
                  full text included) to a new JSON file (mode 0600; an existing file is never overwritten).
  --drop          drops exactly those two tables and deletes ledger row 21.
                  It needs --confirm "drop game cartridges".
  --sqlite PATH   works on that SQLite file; without it the portal's configured
                  database is used (run from the portal folder with its .env).

No other table or row is touched: games, folders and accounts stay exactly as they are.
The rows are teachers' own private work, so run --export before --drop, and keep the export file
with the database backups (it holds that private work). Older portal code ignores these tables, so a
code rollback alone is enough. With this code still deployed, --drop makes saving, My cartridges and
Insert into fail (and /health/ready answer 503) until a worker starts and recreates empty tables.
So roll the code back first, then --export, then --drop. There is no --restore yet: the export file
and a database backup made per docs/DATA_PRESERVATION.md are the way back.
Take a database backup and follow docs/DATA_PRESERVATION.md before using --drop on a real database.
"""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORTAL))

CONFIRM = "drop game cartridges"
LEDGER = (21, "game_cartridges")
# Must equal app.migrations.CARTRIDGE_TABLES (checked by the tests). Kept here so
# --sqlite works without importing the portal package and its configuration.
CARTRIDGE_TABLES = ("game_cartridge_versions", "game_cartridges")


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


STARTUP_LOCK = "classboard_games_portal_startup_v32"


def _drop(db, present, sqlite_mode):
    """Ledger row and tables together: a worker that starts meanwhile never sees the ledger row without its
    table. SQLite does both in one transaction. MariaDB commits DDL on its own, so there the portal's
    startup lock (the one workers hold while migrating) keeps them out until both are done."""
    locked = not sqlite_mode and getattr(db, "dialect_name", "sqlite") == "mysql"
    if locked:
        row = db.execute("SELECT GET_LOCK(?, ?)", (STARTUP_LOCK, 30)).fetchone()
        if not row or row[0] != 1:
            raise SystemExit("Could not take the portal's startup lock; nothing was dropped.")
    try:
        db.execute("DELETE FROM schema_migrations WHERE version=? AND name=?", LEDGER)
        for name in present:
            db.execute(f"DROP TABLE {name}")
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        if locked:
            db.execute("SELECT RELEASE_LOCK(?)", (STARTUP_LOCK,))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sqlite", help="SQLite database file to work on")
    parser.add_argument("--export", help="new JSON file for every row, written before anything else")
    parser.add_argument("--drop", action="store_true", help="drop the two cartridge tables and ledger row 21")
    parser.add_argument("--confirm", default="", help=f'must be "{CONFIRM}" together with --drop')
    args = parser.parse_args(argv)
    if args.drop and args.confirm != CONFIRM:
        parser.error(f'--drop needs --confirm "{CONFIRM}"')
    if args.sqlite and not Path(args.sqlite).is_file():
        parser.error("No SQLite file at " + args.sqlite)

    db = _connect(args.sqlite)
    try:
        names = _table_names(db, bool(args.sqlite))
        present = [name for name in CARTRIDGE_TABLES if name in names]
        counts = {name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in present}
        ledger = db.execute("SELECT version FROM schema_migrations WHERE version=? AND name=?", LEDGER).fetchone()
        report = {"tables": counts, "missing": [name for name in CARTRIDGE_TABLES if name not in present],
                  "ledger_row_21": bool(ledger), "dropped": False, "exported": None}
        if args.export:
            target = Path(args.export)
            data = {name: [dict(row) for row in db.execute(f"SELECT * FROM {name}").fetchall()] for name in present}
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=1, default=str)
            report["exported"] = str(target)
        if args.drop:
            _drop(db, present, bool(args.sqlite))
            report["dropped"] = True
    finally:
        db.close()
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
