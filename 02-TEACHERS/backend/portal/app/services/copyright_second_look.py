"""Finish one copyright check before the picture worker opens a browser.

Only an explicit clock note can enter the queue. Time spent on files holds
neither a database transaction nor a web request. A stopped worker leaves
the original check in place and the attempt already counted.
"""
from .. import config
from ..db import execute, fetchall, fetchone, get_db
from ..storage_paths import safe_public_id
from . import automatic_screenshots as pictures, copyright_check as checks, publication_queue
from .auth_service import audit
from .security import iso

MAX_ATTEMPTS = 3
TIME_BUDGET = 90.0

# The row id gives insertion order, even for checks made in the same second.
# Keep the queue small. Verify the JSON and all the conditions again below.
QUEUE = """SELECT c.id, c.game_id, c.version_number, g.public_id
    FROM copyright_checks c JOIN games g ON g.id=c.game_id
    WHERE c.state='open' AND c.version_number=g.current_version AND c.findings LIKE ?
    AND g.status IN ('published','pending_review')
    AND NOT EXISTS (SELECT 1 FROM copyright_checks newer WHERE newer.game_id=c.game_id AND newer.id>c.id)
    ORDER BY c.id"""


def _inputs(db, job, lock=""):
    """Read the same inputs twice. At commit, lock in the order the editor uses.

    Leave withdrawn games alone. In particular, a suspended teacher's games
    wait until the account is restored. They must never be published here.
    """
    game = fetchone(db, """SELECT g.id, g.public_id, g.owner_id, g.current_version, g.status,
            g.status_serial, u.status_serial AS owner_serial,
            v.file_count, g.title, g.summary, g.description, g.learning_objective, g.language_focus,
            u.username, u.display_name FROM games g JOIN users u ON u.id=g.owner_id
            JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
            WHERE g.id=? AND g.public_id=? AND g.current_version=?
              AND g.status IN ('published','pending_review') AND u.status='active'""" + lock,
            (job["game_id"], job["public_id"], job["version_number"]))
    if not game:
        return None
    row = fetchone(db, "SELECT * FROM copyright_checks WHERE game_id=? ORDER BY id DESC LIMIT 1" + lock,
                   (game["id"],))
    if (not row or row["id"] != job["id"] or row["state"] != "open"
            or row["version_number"] != game["current_version"]
            or not checks.clock_note(checks.read_findings(row["findings"]))):
        return None
    return dict(game), row, checks.ban_snapshot(db, game["id"])


def _finish(job, original, result, started):
    with get_db() as db:
        current = _inputs(db, job, publication_queue.write_lock(db))
        if not current:
            return "superseded"
        game, row, bans = current
        if game != original[0] or row["findings"] != original[1]["findings"] or bans != original[2]:
            return "superseded"
        level = checks.record_check(db, game, game["current_version"], result, started,
                                    wanted_status=row["wanted_status"])
        saved = checks.latest_check(db, game["id"])
        # A teacher may have answered while the files were being read.
        if row["teacher_note"] and row["id"] != saved["id"]:
            execute(db, "UPDATE copyright_checks SET teacher_note=?, teacher_note_at=? WHERE id=?",
                    (row["teacher_note"], row["teacher_note_at"], saved["id"]))
        if checks.holds(level):
            checks.hold(db, game["id"])
        elif (checks.holds(row["level"]) and row["wanted_status"] == "published"
              and game["status"] == "pending_review" and config.PUBLISH_MODE != "review"):
            checks.release(db, game["id"], game["owner_id"])
        retry = saved["state"] == "open" and checks.clock_note(checks.read_findings(saved["findings"]))
        audit(db, None, "game.copyright.recheck", "game", str(game["id"]),
              {"version": game["current_version"], "level": level, "timeout": retry})
        return "timeout" if retry else level


def run_one(*, seconds=TIME_BUDGET):
    """Caller holds the picture worker's lock. Count tries per immutable
    version, so a partial read that adds a finding cannot reset the limit."""
    with pictures._read_only_db() as db:
        jobs = fetchall(db, QUEUE, ('%"timeout":true%',))
    for job in jobs:
        try:
            name = f"{safe_public_id(job['public_id'])}-v{int(job['version_number'])}.copyright.json"
            path = pictures._state_dir() / name
            attempts = pictures._read(path).get("attempts", 0)
        except (AttributeError, OSError, ValueError):
            continue  # A damaged counter cannot grant extra tries or starve other games.
        if type(attempts) is not int or not 0 <= attempts < MAX_ATTEMPTS:
            continue
        started = iso()
        with pictures._read_only_db() as db:
            original = _inputs(db, job)
        if not original:
            continue
        game, _, bans = original
        try:
            pictures._write(path, {"attempts": attempts + 1})
        except (OSError, ValueError):
            # Never read a game without recording the attempt first. The next game still gets its turn.
            continue
        # A clock note means there were files. Missing storage cannot make
        # this a link-only game with nothing left to check.
        if checks.version_root(game["public_id"], game["current_version"]) is None:
            return "failed"
        result = checks.scan(None, game, game["current_version"], bans=bans, time_budget=seconds,
                             owner_names=(game["username"], game["display_name"]))
        # A failed directory walk, or files gone between the first check and this one, must not clear a game.
        if not game["file_count"] or game["file_count"] <= 0 or result["files_seen"] < game["file_count"]:
            return "failed"
        outcome = _finish(job, original, result, started)
        if outcome not in ("timeout", "superseded"):
            path.unlink(missing_ok=True)
        return outcome
