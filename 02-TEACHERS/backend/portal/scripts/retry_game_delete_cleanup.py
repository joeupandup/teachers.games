#!/usr/bin/env python3
"""Retry one committed creator deletion's private-file cleanup.

Dry-run is the default. Run only against the verified Portal database/storage
and after the operator's required paired backup and recovery checks. This tool
never deletes a game row; the browser confirmation already committed that step.
It refuses a missing/mismatched tombstone or any live game using the identity.
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path


PORTAL = Path(__file__).resolve().parents[1]
if str(PORTAL) not in sys.path:
    sys.path.insert(0, str(PORTAL))

from app import config  # noqa: E402
from app.db import get_db, fetchone  # noqa: E402
from app.routes.dashboard import _finish_pending_game_deletion  # noqa: E402
from app.services.automatic_screenshots import worker_lock  # noqa: E402
from app.storage_paths import safe_public_id  # noqa: E402


def _read_tombstone(game_id, public_id):
    if config.DATABASE_BACKEND == "mysql":
        with get_db() as db:
            tombstone = fetchone(db, "SELECT * FROM game_delete_tombstones WHERE public_id=?", (public_id,))
            live = fetchone(db, "SELECT id FROM games WHERE public_id=?", (public_id,))
    else:
        uri = Path(config.DB_PATH).resolve().as_uri() + "?mode=ro"
        db = sqlite3.connect(uri, uri=True)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            tombstone = db.execute("SELECT * FROM game_delete_tombstones WHERE public_id=?", (public_id,)).fetchone()
            live = db.execute("SELECT id FROM games WHERE public_id=?", (public_id,)).fetchone()
        finally:
            db.close()
    if not tombstone or tombstone["game_id"] != game_id or live:
        raise ValueError("No matching deleted game identity is safe to clean up.")
    return tombstone


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-id", type=int, required=True)
    parser.add_argument("--public-id", required=True)
    parser.add_argument("--apply", action="store_true", help="Purge only this committed deletion's remaining private files")
    args = parser.parse_args(argv)
    try:
        if args.game_id < 1:
            raise ValueError("Game ID must be positive.")
        public_id = safe_public_id(args.public_id)
        tombstone = _read_tombstone(args.game_id, public_id)
        if tombstone["storage_cleanup"] == "complete":
            print(json.dumps({"ok": True, "gameId": args.game_id, "publicId": public_id,
                              "storageCleanup": "complete", "applied": False}))
            return 0
        if tombstone["storage_cleanup"] != "pending":
            raise ValueError("Deletion has an unsupported cleanup state.")
        if not args.apply:
            print(json.dumps({"ok": True, "gameId": args.game_id, "publicId": public_id,
                              "storageCleanup": "pending", "applied": False}))
            return 0
        with worker_lock(), get_db() as db:
            again = fetchone(db, "SELECT * FROM game_delete_tombstones WHERE public_id=?", (public_id,))
            if not again or again["game_id"] != args.game_id:
                raise ValueError("The pending deletion identity changed.")
            _finish_pending_game_deletion(db, public_id)
        print(json.dumps({"ok": True, "gameId": args.game_id, "publicId": public_id,
                          "storageCleanup": "complete", "applied": True}))
        return 0
    except Exception as exc:
        # Never print connection strings, stored paths, SQL, or game contents.
        print(json.dumps({"ok": False, "error": type(exc).__name__,
                          "completed": False, "cleanupMayBePartial": bool(args.apply)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
