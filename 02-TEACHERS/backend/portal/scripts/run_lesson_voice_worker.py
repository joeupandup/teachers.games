#!/usr/bin/env python3
"""Run the local lesson voice queue with its off or synthetic stand-in mode."""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    mode = os.environ.get("LESSON_VOICE", "off")
    if mode == "off":
        print(json.dumps({"mode": "off", "processed": 0}))
        return 0
    if not 1 <= args.limit <= 100:
        parser.error("Choose a limit from 1 to 100.")
    if mode != "stand-in" or not args.synthetic or os.environ.get("CBG_DEV") != "1":
        parser.error("The stand-in is available only for synthetic development records.")
    database = os.environ.get("DATABASE_PATH", "")
    storage = os.environ.get("STORAGE_ROOT", "")
    scratch = Path(tempfile.gettempdir()).resolve()
    if (
        os.environ.get("DATABASE_URL") or not database or not storage
        or not Path(database).resolve().is_relative_to(scratch)
        or not Path(storage).resolve().is_relative_to(scratch)
        or not Path(database).is_file()
        or not Path(storage).is_dir()
    ):
        parser.error("Name the existing synthetic database and storage in the temporary directory.")
    os.environ["CBG_SKIP_DOTENV"] = "1"
    from app.db import get_db
    from app.factory import create_app
    from app.services.lesson_voice import worker

    engine = worker.provider(mode, testing=True)
    lock_path = Path(storage) / "lesson-voice-worker.lock"
    processed = 0
    with create_app().app_context():
        with get_db() as db:
            worker.prune(db)
        for _ in range(args.limit):
            if not worker.prepare_next(engine, lock_path=lock_path):
                break
            processed += 1
    print(json.dumps({"mode": mode, "processed": processed}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
