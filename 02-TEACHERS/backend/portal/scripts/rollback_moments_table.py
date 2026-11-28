#!/usr/bin/env python3
"""Reverse migration 20 (lesson moments) on a database you name.

The default is a dry run that reports, as JSON, how many ticks the table holds.
  --export FILE   first writes every row of game_moments to a new JSON file
                  (mode 0600; an existing file is never overwritten).
  --drop          drops exactly game_moments and deletes ledger row 20.
                  It needs --confirm "drop lesson moments".
  --sqlite PATH   works on that SQLite file; without it the portal's configured
                  database is used (run from the portal folder with its .env).

No other table or row is touched: the games themselves stay exactly as they are.
The rows are creators' own ticks, so run --export before --drop. Older portal code
ignores this table, so a code rollback does not need this script. The current code
reads game_moments on every game page and form: roll the code back first, then
--export, then --drop. With this code still deployed, --drop makes every game page,
the game data APIs, the edit page, publishing, remixing and deleting fail (and
/health/ready answer 503) until a worker starts and recreates an empty table: the
ticks are gone and the quick starts stay hidden.
Take a database backup and follow docs/DATA_PRESERVATION.md before using --drop
on a real database.
"""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORTAL))

CONFIRM = "drop lesson moments"
LEDGER = (20, "game_moments")
# Must equal app.migrations.MOMENT_TABLES (checked by the tests). Kept here so
# --sqlite works without importing the portal package and its configuration.
MOMENT_TABLES = ("game_moments",)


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
    parser.add_argument("--drop", action="store_true", help="drop game_moments and ledger row 20")
    parser.add_argument("--confirm", default="", help=f'must be "{CONFIRM}" together with --drop')
    args = parser.parse_args(argv)
    if args.drop and args.confirm != CONFIRM:
        parser.error(f'--drop needs --confirm "{CONFIRM}"')
    if args.sqlite and not Path(args.sqlite).is_file():
        parser.error("No SQLite file at " + args.sqlite)

    db = _connect(args.sqlite)
    try:
        names = _table_names(db, bool(args.sqlite))
        present = [name for name in MOMENT_TABLES if name in names]
        counts = {name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in present}
        ledger = db.execute("SELECT version FROM schema_migrations WHERE version=? AND name=?", LEDGER).fetchone()
        report = {"tables": counts, "missing": [name for name in MOMENT_TABLES if name not in present],
                  "ledger_row_20": bool(ledger), "dropped": False, "exported": None}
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
