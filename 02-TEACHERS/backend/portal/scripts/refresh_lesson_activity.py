#!/usr/bin/env python3
"""Refresh the existing lesson activity receipts and board eligibility."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from index_game_search import database_identity, existing_db


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--expect-database")
    options = parser.parse_args()
    if options.apply and not options.expect_database:
        parser.error("--apply requires the database identity from the read-only plan")
    try:
        from flask import Flask
        from app.services.lesson_library import activity, search

        app = Flask(__name__)
        app.extensions["lesson_library_changed"] = search.mark_changed
        with existing_db(apply=options.apply) as db, app.app_context():
            identity = database_identity(db)
            if options.expect_database and options.expect_database != identity:
                raise ValueError("Unexpected database identity.")
            result = {"database_identity": identity, "read_only": not options.apply}
            if options.apply:
                activity.refresh_history(db)
                result["board_eligibility_changes"] = activity.refresh_board_fit(db)
                activity.refresh_rank_signals(db)
        print(json.dumps(result))
        return 0
    except Exception as error:
        print(json.dumps({"status": "failed", "error_type": type(error).__name__}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
