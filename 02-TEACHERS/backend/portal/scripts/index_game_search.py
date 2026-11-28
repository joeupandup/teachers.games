#!/usr/bin/env python3
"""Plan or explicitly backfill derived search text for existing game versions.

Never starts Flask, migrates, seeds, fetches URLs or alters uploaded files.
Production use requires docs/DATA_PRESERVATION.md evidence and owner approval.
Run the default read-only plan first from the verified application's environment.
"""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@contextmanager
def existing_db(apply=False):
    if not apply:
        from diagnose_catalogue import readonly_db
        with readonly_db() as db:
            yield db
        return
    from app import config
    if config.DATABASE_BACKEND == "sqlite":
        path = config.DB_PATH
        if not path.is_file():
            raise ValueError("An existing SQLite database is required.")
        # mode=rw refuses to create a missing database. No startup/schema code.
        db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=30)
        try:
            db.row_factory = sqlite3.Row
            with db:
                yield db
        finally:
            db.close()
    else:
        from app.db import get_engine, SQLAlchemyConnection
        with get_engine().begin() as connection:
            yield SQLAlchemyConnection(connection)


def database_identity(db):
    from app import config
    if config.DATABASE_BACKEND == "sqlite":
        return str(config.DB_PATH)
    row = db.execute("SELECT DATABASE() AS name, @@hostname AS host").fetchone()
    return f"{row['host']}/{row['name']}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-id", type=int, help="Limit the operation to one game and its versions")
    parser.add_argument("--apply", action="store_true", help="Write only missing derived search metadata")
    parser.add_argument("--expect-database", help="Exact database_identity from the reviewed read-only plan")
    options = parser.parse_args()
    if options.apply and not options.expect_database:
        parser.error("--apply requires --expect-database from a reviewed plan")
    try:
        from app.services.game_search_content import backfill
        with existing_db(options.apply) as db:
            identity = database_identity(db)
            if options.expect_database and options.expect_database != identity:
                raise ValueError("Unexpected database identity.")
            report = backfill(db, apply=options.apply, game_id=options.game_id)
        print(json.dumps({"database_identity": identity, "read_only": not options.apply,
                          "serving_worker_identity_verified": False, **report}, indent=2))
        return 0
    except Exception as error:
        # Do not emit driver/query exceptions, credentials or extracted game text.
        print(json.dumps({"error_type": type(error).__name__, "read_only": not options.apply,
                          "message": "Indexing failed; transaction rolled back. Review identity, metadata and storage privately."}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
