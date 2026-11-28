"""Prepare immutable stand-in packs, reference them, and release unreachable bytes."""
from base64 import b64encode
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

from jsonschema.exceptions import ValidationError

from ...db import fetchall, fetchone, get_db
from ..lesson_records import format, store
from ..security import iso
from . import lines, standin


PACK_MAX = 8 * 1024 * 1024
CAPACITY = 64 * PACK_MAX
RESERVATION = 2 * PACK_MAX
MAX_ATTEMPTS = 3
SUPERSEDED_AGE = timedelta(days=30)


def provider(mode, *, testing=False):
    if mode == "off":
        return None
    if mode == "stand-in":
        return standin.StandIn(testing=testing)
    raise ValueError("Unknown lesson voice setting.")


def _insert_once(db, sql, params):
    db.execute("INSERT OR IGNORE " + sql, params)


def _eligible(db, row, lesson):
    if row["status"] != "active" or lesson.get("taught_in") != "en":
        return False
    review = store.delivery_review(db, row, lesson)
    return not review["name_hold"] and not any(mark["severity"] == "red" for mark in review["problems"])


def enqueue(db, row, lesson, engine=None, priority=0):
    """Use as a save hook. The off path does not touch the queue."""
    if engine is None:
        return
    meta = lesson["meta"]
    db.execute("""UPDATE lesson_voice_grants SET expires=? WHERE cartridge_id=? AND version_number<?
        AND recipe=? AND audience='author' AND expires IS NULL""",
        (iso(datetime.now(timezone.utc) + SUPERSEDED_AGE), row["id"], meta["version"], engine.recipe))
    if not _eligible(db, row, lesson):
        return
    _insert_once(db, """INTO lesson_voice_jobs
        (cartridge_id,version_number,lesson_key,recipe,priority,state,queued_at,attempts,reserved_bytes)
        VALUES (?,?,?,?,?,'waiting',?,0,0)""",
        (row["id"], meta["version"], format.lesson_key(lesson), engine.recipe, priority, iso()))
    db.execute("""UPDATE lesson_voice_jobs SET priority=? WHERE cartridge_id=? AND version_number=?
                  AND recipe=? AND state='waiting' AND priority<?""",
               (priority, row["id"], meta["version"], engine.recipe, priority))


@contextmanager
def runner_lock(path):
    path = Path(path)
    fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def _claim(db, engine, capacity):
    if getattr(db, "dialect_name", "sqlite") == "sqlite":
        db.execute("BEGIN IMMEDIATE")
    now = datetime.now(timezone.utc)
    db.execute("""UPDATE lesson_voice_jobs SET state=CASE WHEN attempts>=? THEN 'failed' ELSE 'waiting' END,
                  lease_until=NULL,reserved_bytes=0 WHERE state='running' AND lease_until<=?""",
               (MAX_ATTEMPTS, iso(now)))
    size = fetchone(db, """SELECT
        (SELECT COALESCE(SUM(size_bytes),0) FROM lesson_voice_clips) +
        (SELECT COALESCE(SUM(size_bytes),0) FROM lesson_voice_packs) +
        (SELECT COALESCE(SUM(reserved_bytes),0) FROM lesson_voice_jobs) AS n""")["n"]
    if size + RESERVATION > capacity:
        return None
    waiting = fetchall(db, """SELECT * FROM lesson_voice_jobs WHERE recipe=? AND state='waiting'
                             ORDER BY priority DESC,queued_at,cartridge_id,version_number LIMIT 20""", (engine.recipe,))
    for job in waiting:
        if _job_lesson(db, job) is None:
            _finish(db, job, "empty")
            continue
        db.execute("""UPDATE lesson_voice_jobs SET state='running', attempts=attempts+1, lease_until=?,reserved_bytes=?
                      WHERE cartridge_id=? AND version_number=? AND recipe=?""",
                   (iso(now + timedelta(minutes=15)), RESERVATION, *_identity(job)))
        return job
    return None


def _identity(job):
    return job["cartridge_id"], job["version_number"], job["recipe"]


def _finish(db, job, state):
    db.execute("""UPDATE lesson_voice_jobs SET state=?,lease_until=NULL,reserved_bytes=0
                  WHERE cartridge_id=? AND version_number=? AND recipe=?""", (state, *_identity(job)))


def _job_lesson(db, job):
    row = fetchone(db, """SELECT c.* FROM game_cartridges c JOIN users u ON u.id=c.owner_id
                         WHERE c.id=? AND c.status='active' AND u.status='active'""", (job["cartridge_id"],))
    if not row:
        return None
    try:
        lesson = store.read_version(db, row, job["version_number"])
    except (store.LessonError, format.LessonFormatError):
        return None
    if (format.lesson_key(lesson) != job["lesson_key"] or not _eligible(db, row, lesson)
            or fetchone(db, "SELECT target_id FROM lesson_revocations WHERE kind='key' AND target_id=?",
                        (job["lesson_key"],))):
        return None
    return lesson


def _voice_pack(db, lesson, engine, standard):
    entries = {}
    pending = []
    blob_length = 0
    for line in lines.extract(lesson, standard=standard):
        row = fetchone(db, "SELECT * FROM lesson_voice_clips WHERE recipe=? AND clip_key=?", (engine.recipe, line.key))
        if row:
            payload, milliseconds, digest = bytes(row["payload"]), row["ms"], row["sha256"]
            if sha256(payload).hexdigest() != digest:
                raise ValueError("A cached voice clip has a different digest.")
        else:
            clip = engine.record(line.say, line.kind)
            payload, milliseconds = clip.payload, clip.ms
            digest = sha256(payload).hexdigest()
        pending.append((engine.recipe, line.key, len(payload), payload, milliseconds, digest))
        if len(payload) > standin.CLIP_MAX:
            raise ValueError("A voice clip exceeds the contract size limit.")
        encoded = b64encode(payload).decode("ascii")
        blob_length += len(encoded)
        if blob_length > PACK_MAX:
            raise ValueError("The voice pack exceeds 8 MiB.")
        entry = {"role": "teach", "kind": line.kind, "say": line.say, "key": line.key, "ms": milliseconds,
                 "sha256": digest, "clip": encoded}
        if line.text != line.say:
            entry["text"] = line.text
        if lines.line_id(line.say) != line.id:
            raise ValueError("The voice line ID differs from its spoken form.")
        entries[line.id] = entry
    if not entries:
        return None, []
    pack = {"format": "cbg-lesson-voice/1", "interface": 1, "lesson": format.lesson_key(lesson), "kbit": 48, "lines": entries}
    format._validator("voicePack").validate(pack)
    payload = format.canonical_bytes(pack)
    if len(payload) > PACK_MAX:
        raise ValueError("The voice pack exceeds 8 MiB.")
    return payload, pending


def _store_result(db, job, payload, clips):
    # Re-read immediately before the commit so an in-flight deletion cannot revive content.
    mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
    lock = " FOR UPDATE" if mysql else ""
    if not mysql:
        db.execute("BEGIN IMMEDIATE")
    current = fetchone(db, """SELECT state FROM lesson_voice_jobs WHERE cartridge_id=?
                              AND version_number=? AND recipe=?""" + lock, _identity(job))
    if not current or current["state"] != "running":
        return
    if not _job_lesson(db, job):
        _finish(db, job, "empty")
        return
    if payload is not None:
        for clip in clips:
            _insert_once(db, """INTO lesson_voice_clips (recipe,clip_key,size_bytes,payload,ms,sha256)
                                VALUES (?,?,?,?,?,?)""", clip)
        digest = sha256(payload).hexdigest()
        recipe, key = job["recipe"], job["lesson_key"]
        _insert_once(db, "INTO lesson_voice_packs (recipe,lesson_key,sha256,size_bytes,payload) VALUES (?,?,?,?,?)",
                     (recipe, key, digest, len(payload), payload))
        pack = json.loads(payload)
        for line in pack["lines"].values():
            _insert_once(db, "INTO lesson_voice_pack_lines (recipe,lesson_key,clip_key) VALUES (?,?,?)",
                         (recipe, key, line["key"]))
    if fetchone(db, "SELECT lesson_key FROM lesson_voice_packs WHERE recipe=? AND lesson_key=?",
                (job["recipe"], job["lesson_key"])):
        owner = fetchone(db, "SELECT current_version FROM game_cartridges WHERE id=?", (job["cartridge_id"],))
        expires = (iso(datetime.now(timezone.utc) + SUPERSEDED_AGE)
                   if owner["current_version"] > job["version_number"] else None)
        _insert_once(db, """INTO lesson_voice_grants (cartridge_id,version_number,recipe,lesson_key,audience,expires)
                            VALUES (?,?,?,?,'author',?)""", (*_identity(job), job["lesson_key"], expires))
        _finish(db, job, "ready")
    else:
        _finish(db, job, "empty")


def prepare_next(engine, *, lock_path, capacity=CAPACITY, standard=None):
    """Run one attempt. A process lock serializes clip reuse across worker invocations."""
    if engine is None:
        return False
    with runner_lock(lock_path) as acquired:
        if not acquired:
            return False
        with get_db() as db:
            job = _claim(db, engine, capacity)
        if not job:
            return False
        try:
            with get_db() as db:
                lesson = _job_lesson(db, job)
                cached = fetchone(db, "SELECT lesson_key FROM lesson_voice_packs WHERE recipe=? AND lesson_key=?",
                                  (job["recipe"], job["lesson_key"]))
                payload, clips = _voice_pack(db, lesson, engine, standard) if lesson and not cached else (None, [])
            with get_db() as db:
                _store_result(db, job, payload, clips)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, ValidationError):
            with get_db() as db:
                _finish(db, job, "failed" if job["attempts"] + 1 >= MAX_ATTEMPTS else "waiting")
        return True


def add_test_grant(db, row_id, version, lesson_key, audience, expires, *, testing=False):
    if testing is not True:
        raise ValueError("Only synthetic grants are available.")
    pack = fetchone(db, "SELECT lesson_key FROM lesson_voice_packs WHERE recipe=? AND lesson_key=?",
                    (standin.RECIPE, lesson_key))
    if not pack:
        return False
    _insert_once(db, """INTO lesson_voice_grants (cartridge_id,version_number,recipe,lesson_key,audience,expires)
                        VALUES (?,?,?,?,?,?)""", (row_id, version, standin.RECIPE, lesson_key, audience, expires))
    return True


def granted_pack(db, row_id, version, audience, *, testing=False):
    if testing is not True:
        return None
    pack = fetchone(db, """SELECT p.* FROM lesson_voice_grants g JOIN lesson_voice_packs p
        ON p.recipe=g.recipe AND p.lesson_key=g.lesson_key WHERE g.cartridge_id=? AND g.version_number=?
        AND g.audience=? AND g.recipe=? AND (g.expires IS NULL OR g.expires>?)
        AND NOT EXISTS (SELECT 1 FROM lesson_revocations r WHERE r.kind='key' AND r.target_id=g.lesson_key)""",
        (row_id, version, audience, standin.RECIPE, iso()))
    if pack and _job_lesson(db, {"cartridge_id": row_id, "version_number": version, "lesson_key": pack["lesson_key"]}):
        return pack
    return None


def prune(db, *, now=None):
    db.execute("DELETE FROM lesson_voice_grants WHERE expires IS NOT NULL AND expires<=?", (iso(now),))
    db.execute("""DELETE FROM lesson_voice_packs WHERE NOT EXISTS (SELECT 1 FROM lesson_voice_grants g
                  WHERE g.recipe=lesson_voice_packs.recipe AND g.lesson_key=lesson_voice_packs.lesson_key)""")
    db.execute("""DELETE FROM lesson_voice_pack_lines WHERE NOT EXISTS (SELECT 1 FROM lesson_voice_packs p
                  WHERE p.recipe=lesson_voice_pack_lines.recipe AND p.lesson_key=lesson_voice_pack_lines.lesson_key)""")
    db.execute("""DELETE FROM lesson_voice_clips WHERE NOT EXISTS (SELECT 1 FROM lesson_voice_pack_lines l
                  WHERE l.recipe=lesson_voice_clips.recipe AND l.clip_key=lesson_voice_clips.clip_key)""")


def revoke_record(db, row_id):
    db.execute("DELETE FROM lesson_voice_jobs WHERE cartridge_id=?", (row_id,))
    db.execute("DELETE FROM lesson_voice_grants WHERE cartridge_id=?", (row_id,))
    prune(db)
