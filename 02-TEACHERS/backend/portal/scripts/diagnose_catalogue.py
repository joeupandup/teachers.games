#!/usr/bin/env python3
"""Read-only upload diagnosis. Never starts Flask, migrates, seeds or repairs data.

Run from the verified live application's environment. A CLI configuration match
alone DOES NOT prove that this is the database used by serving Passenger workers.
Output contains private draft metadata: save it outside the public web root.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@contextmanager
def readonly_db():
    from app import config
    if config.DATABASE_BACKEND == "sqlite":
        path = config.DB_PATH
        if not path.is_file() or path.is_symlink():
            raise ValueError("An existing regular SQLite file is required")
        # mode=ro refuses a missing database; no journal-mode change or startup.
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            yield db
        finally:
            db.rollback()
            db.close()
    else:
        from app.db import get_engine, SQLAlchemyConnection
        with get_engine().connect() as connection:
            try:
                connection.exec_driver_sql("START TRANSACTION READ ONLY")
                yield SQLAlchemyConnection(connection)
            finally:
                connection.rollback()


def file_evidence(key, game, version=None):
    from app.storage_paths import resolve_under_game, resolve_under_game_version
    if not key:
        return {"configured": False}
    try:
        path = (resolve_under_game_version(key, game["public_id"], version)
                if version is not None else resolve_under_game(key, game["public_id"]))
        info = {"configured": True, "exists": path.is_file()}
        if info["exists"]:
            info["bytes"] = path.stat().st_size
            # Bound work on anomalous legacy files; never render or execute one.
            if info["bytes"] <= 55 * 1024 * 1024:
                digest = hashlib.sha256()
                with path.open("rb") as source:
                    for chunk in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(chunk)
                info["sha256"] = digest.hexdigest()
            else:
                info["hash_skipped"] = "Over diagnostic size limit"
        return info
    except (OSError, ValueError, TypeError):
        return {"configured": True, "accessible": False, "reason": "Missing, unsafe or unavailable storage path"}


def inspect(db, *, creator="", title="", game_id=None):
    from app import config
    from app.services.catalogue import literal_like
    where, args = [], []
    if creator:
        where.append("(u.username = ? COLLATE NOCASE OR u.display_name LIKE ? ESCAPE '!')")
        args.extend([creator, literal_like(creator)])
    if title:
        where.append("g.title LIKE ? ESCAPE '!'")
        args.append(literal_like(title))
    if game_id is not None:
        where.append("g.id = ?")
        args.append(game_id)
    if not where:
        raise ValueError("At least one game or creator selector is required")
    rows = db.execute("""SELECT g.id,g.public_id,g.slug,g.title,g.status,g.owner_id,g.ingest_path,
        g.current_version,g.created_at,g.updated_at,g.published_at,g.age_band,g.language_focus,
        g.classroom_mode,g.creation_type,g.learning_objective,g.thumbnail_path,
        u.username,u.display_name,u.status AS owner_status,
        (u.email_verified_at IS NOT NULL) AS owner_verified
        FROM games g JOIN users u ON u.id=g.owner_id WHERE """ + " AND ".join(where) +
        " ORDER BY g.created_at DESC,g.id DESC LIMIT 51", args).fetchall()
    result = {"database_target": config.redacted_database_url(), "storage_root": str(config.STORAGE),
              "legacy_storage_roots": [str(p) for p in config.LEGACY_STORAGE_ROOTS],
              "publish_mode": config.PUBLISH_MODE, "authoritative_live_source_verified": False,
              "read_only": True, "truncated": len(rows) > 50, "games": [],
              "limitations": ["Reconcile this target with effective serving-worker configuration and independently known uploads.",
                              "A missing result does not prove that an upload failed or never existed elsewhere.",
                              "File checks cover current entry, source archive and thumbnail, not a complete storage backup."]}
    if config.DATABASE_BACKEND == "mysql":
        identity = db.execute("SELECT DATABASE() AS database_name, @@hostname AS server_name").fetchone()
        result["connected_database"] = dict(identity)
    if creator:
        result["matching_creators"] = [dict(r) for r in db.execute("""SELECT id,username,display_name,status,
            (email_verified_at IS NOT NULL) AS verified FROM users
            WHERE username=? COLLATE NOCASE OR display_name LIKE ? ESCAPE '!' ORDER BY id LIMIT 50""",
            (creator, literal_like(creator))).fetchall()]
    for row in rows[:50]:
        game = dict(row)
        game["publicly_listed_by_status"] = game["status"] == "published"
        game["categories"] = [dict(r) for r in db.execute("""SELECT c.id,c.name,c.slug,c.is_active
            FROM game_categories gc JOIN categories c ON c.id=gc.category_id WHERE gc.game_id=? ORDER BY c.id""",
            (game["id"],)).fetchall()]
        game["version_count"] = db.execute("SELECT COUNT(*) AS n FROM game_versions WHERE game_id=?", (game["id"],)).fetchone()["n"]
        version = db.execute("""SELECT id,version_number,runtime_type,html_path,source_zip_path,
            file_count,byte_size,created_at FROM game_versions WHERE game_id=? AND version_number=?""",
            (game["id"], game["current_version"])).fetchone()
        game["current_version_record_exists"] = version is not None
        if version:
            version = dict(version)
            version["entry_file"] = file_evidence(version.pop("html_path"), game, version["version_number"])
            version["source_archive"] = file_evidence(version.pop("source_zip_path"), game, version["version_number"])
            game["version"] = version
        game["thumbnail"] = file_evidence(game.pop("thumbnail_path"), game)
        # Do not emit arbitrary audit meta_json, emails, hashes or credentials.
        game["recent_events"] = [dict(r) for r in db.execute("""SELECT action,actor_id,created_at
            FROM audit_events WHERE entity_type='game' AND entity_id=? ORDER BY id DESC LIMIT 12""",
            (str(game["id"]),)).fetchall()]
        result["games"].append(game)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--creator", default="", help="Username or part of display name")
    parser.add_argument("--title", default="", help="Literal title fragment")
    parser.add_argument("--game-id", type=int)
    options = parser.parse_args()
    if not (options.creator or options.title or options.game_id):
        parser.error("Provide --creator, --title or --game-id")
    try:
        with readonly_db() as db:
            report = inspect(db, creator=options.creator.strip()[:100], title=options.title.strip()[:200], game_id=options.game_id)
        print(json.dumps(report, indent=2, default=str))
        return 0
    except Exception as error:
        # Driver exception strings may contain connection secrets or query data.
        print(json.dumps({"error_type": type(error).__name__, "read_only": True,
                          "message": "Diagnosis failed; no repair was attempted. Verify the selected environment and schema privately."}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
