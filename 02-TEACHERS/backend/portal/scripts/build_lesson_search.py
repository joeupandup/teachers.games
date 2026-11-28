#!/usr/bin/env python3
"""Build one local derived Lesson search generation from a migrated database.

Use the default read-only plan to verify the database identity. Run the
reviewed invocation with --build through the approved scheduler once a minute.
The job takes a nonblocking lock so a slow run cannot accumulate cron workers.
It never starts Flask, migrates or processes any original game files.
"""
import argparse
from contextlib import contextmanager
from datetime import date
import fcntl
import json
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from index_game_search import database_identity, existing_db


@contextmanager
def build_slot(store):
    from app import config
    if config.DATABASE_BACKEND == "mysql":
        with existing_db(apply=True) as db:
            lock = "teachers_games_lesson_index"
            admitted = db.execute("SELECT GET_LOCK(?,0)", (lock,)).fetchone()[0] == 1
            try:
                yield admitted
            finally:
                if admitted:
                    db.execute("SELECT RELEASE_LOCK(?)", (lock,))
        return
    store.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (store.directory / ".lesson-index-build.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--expect-database")
    options = parser.parse_args(argv)
    if options.build and not options.expect_database:
        parser.error("--build requires --expect-database from the read-only plan")
    try:
        from app.services.lesson_library import schema, search, zero_results

        store = search.generation_store()
        if not options.build:
            with existing_db() as db:
                report = {"database_identity": database_identity(db), "epoch": search.current_epoch(db),
                          "existing_generation": bool(search._active(db)), "read_only": True}
        else:
            with build_slot(store) as admitted:
                if not admitted:
                    print(json.dumps({"status": "already-building"}))
                    return 0
                started = monotonic()
                with existing_db(apply=True) as db:
                    if database_identity(db) != options.expect_database:
                        raise ValueError("Unexpected database identity.")
                    schema.seed_taxonomy(db)
                    selected = db.execute("""SELECT g.epoch,g.ready_at FROM lesson_search_generations g
                        JOIN lesson_search_epoch e ON e.active_generation=g.sequence WHERE e.id=1""").fetchone()
                    today = date.today().isoformat()
                    unchanged = selected and selected["epoch"] == search.current_epoch(db) and selected["ready_at"][:10] == today
                    captured = None if unchanged else search.capture(db)
                    if captured is not None:
                        epoch, projections = captured
                        sequence = search.reserve(db, epoch, len(projections))
                    zero_results.prune(db)
                published = captured is not None and store.publish(projections, sequence=sequence, epoch=epoch, select=False)
                if published:
                    with existing_db(apply=True) as db:
                        search.activate(db, store, sequence)
                report = {"status": "published" if published else "current" if unchanged else "refresh-again",
                          "build_ms": round((monotonic() - started) * 1000, 1)}
                if published:
                    report["bytes"] = store.info(sequence)[1]
        print(json.dumps(report))
        return 0
    except Exception as error:
        # The scheduler log needs a stable failure class, never raw data or DB credentials.
        print(json.dumps({"status": "failed", "error_type": type(error).__name__}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
