"""Append-only release B reservation and publication journal."""
import json
import os
import re
import sqlite3
from contextlib import contextmanager

from flask import current_app, has_app_context

from ...db import fetchall
from ..publication_inventory import DIGEST, canonical, digest
from ..security import iso, parse_iso
from .files import PublicationError, bounded, immutable
from .locks import file_lock

KINDS = {"game": ("games", "slug"), "user": ("users", "username")}
EPOCH = re.compile(r"[0-9a-f]{32}\Z")
REVOCATIONS = {"key": r"l[0-9a-f]{20}", "code": r"[2-9a-hjkmnp-z]{9}",
               "share": r"tg\.[A-Za-z0-9_-]{22}", "kid": r"[a-z0-9-]{1,32}"}


class ReservationConflict(PublicationError):
    pass


def name_hash(kind, name):
    return digest((name.lower() if kind == "user" else name).encode())


def app_paths():
    return current_app.extensions.get("publication_paths") if has_app_context() else None


def path(paths):
    target = bounded(paths.private, "register/events.jsonl")
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    return target


def _number(value, minimum=1):
    return type(value) is int and value >= minimum


def _matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _time(value):
    return isinstance(value, str) and value.endswith("Z") and parse_iso(value) is not None


def _event(line):
    if not line.endswith(b"\n"):
        raise PublicationError("Export register has an incomplete entry.")
    try:
        row = json.loads(line)
        if not isinstance(row, dict) or canonical(row) + b"\n" != line or not _time(row.get("time")):
            raise ValueError()
        event = row.get("event")
        if event == "reserve":
            valid = (row.get("kind") in {*KINDS, "lesson-code"} and _matches(DIGEST, row.get("name"))
                     and "id" in row and (row["id"] is None or _number(row["id"])))
        else:
            valid = _matches(EPOCH, row.get("epoch")) and _number(row.get("generation"))
            if event == "checkpoint":
                prev = row.get("previous_epoch")
                valid = (valid and _matches(DIGEST, row.get("manifest_sha256")) and _time(row.get("issued_at"))
                         and _number(row.get("max_game_id"), 0) and (prev is None or _matches(EPOCH, prev)))
            elif event in {"listed", "withdrawn"}:
                valid = valid and _number(row.get("game_id")) and (
                    event == "withdrawn" or _matches(DIGEST, row.get("release_digest")))
            elif event == "revoked":
                valid = valid and _matches(REVOCATIONS.get(row.get("kind"), r"(?!)"), row.get("id"))
            else:
                valid = False
        if valid:
            return row
    except (ValueError, TypeError):
        pass
    raise PublicationError("Invalid event in the export register.")


def read(source):
    if not source.exists():
        return []
    with source.open("rb") as stream:
        return [_event(line) for line in stream]


def entries(paths):
    target = path(paths)
    with file_lock(bounded(target.parent, "register.lock"), 5):
        _repair_tail(target)
        return read(target)


def _repair_tail(target):
    if not target.exists() or not target.stat().st_size:
        return
    with target.open("r+b") as stream:
        end = stream.seek(0, os.SEEK_END)
        start = max(0, end - 65536)
        stream.seek(start)
        final = stream.read()
        if final.endswith(b"\n"):
            return
        newline = final.rfind(b"\n")
        if newline == -1 and start:
            raise PublicationError("Export register has no recoverable tail boundary.")
        tail = final[newline + 1:]
        immutable(bounded(target.parent, "events.torn-" + digest(tail)), tail, private=True)
        stream.truncate(start + newline + 1)
        stream.flush()
        os.fsync(stream.fileno())


@contextmanager
def _index(target):
    """Rebuildable lookup of the valid journal prefix, under the journal lock."""
    _repair_tail(target)
    cached = bounded(target.parent, "reservations.sqlite3")
    fd = os.open(cached, os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    db = sqlite3.connect(cached, factory=sqlite3.Connection)
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS cursor(inode INTEGER, offset INTEGER, anchor BLOB);
            CREATE TABLE IF NOT EXISTS reservations(kind TEXT, name TEXT, id INTEGER, UNIQUE(kind,name,id));
            CREATE INDEX IF NOT EXISTS reservation_id ON reservations(kind,id);
            CREATE TABLE IF NOT EXISTS checkpoints(generation INTEGER PRIMARY KEY, payload BLOB, link TEXT);
        """)
        saved = db.execute("SELECT inode,offset,anchor FROM cursor").fetchone()
        with target.open("rb") if target.exists() else open(os.devnull, "rb") as stream:
            info = os.fstat(stream.fileno())
            start = saved[1] if saved and saved[0] == info.st_ino and saved[1] <= info.st_size else 0
            if start:
                stream.seek(start - len(saved[2]))
                if stream.read(len(saved[2])) != saved[2]:
                    start = 0
            if not start:
                db.execute("DELETE FROM reservations")
                db.execute("DELETE FROM checkpoints")
            stream.seek(start)
            while line := stream.readline():
                row = _event(line)
                if row["event"] == "reserve":
                    db.execute("INSERT OR IGNORE INTO reservations VALUES (?,?,?)",
                               (row["kind"], row["name"], row["id"] or 0))
                elif row["event"] == "checkpoint":
                    db.execute("INSERT OR REPLACE INTO checkpoints VALUES (?,?,?)",
                               (row["generation"], line, row.get("previous_epoch")))
            end = stream.tell()
            stream.seek(max(0, end - 512))
            db.execute("DELETE FROM cursor")
            db.execute("INSERT INTO cursor VALUES (?,?,?)", (info.st_ino, end, stream.read()))
        db.commit()
        yield db
    finally:
        db.close()


def receipts(paths):
    target = path(paths)
    with file_lock(bounded(target.parent, "register.lock"), 5), _index(target) as index:
        checkpoints = [json.loads(row[0]) for row in index.execute(
            """SELECT payload FROM checkpoints WHERE link IS NOT NULL OR generation=(SELECT MAX(generation)
               FROM checkpoints) ORDER BY generation DESC""")]
        allocations = dict(index.execute("SELECT kind,MAX(id) FROM reservations GROUP BY kind"))
    return checkpoints, allocations


def _append(target, rows):
    if not rows:
        return
    new = not target.exists()
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600), "ab") as stream:
        for row in rows:
            stream.write(canonical(row) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    if new:
        directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def note(paths, rows):
    target = path(paths)
    with file_lock(bounded(target.parent, "register.lock"), 5):
        _repair_tail(target)
        _append(target, rows)


def reserved(paths, kind, name):
    target = path(paths)
    with file_lock(bounded(target.parent, "register.lock"), 5), _index(target) as index:
        return index.execute("SELECT 1 FROM reservations WHERE kind=? AND name=?",
                             (kind, name_hash(kind, name))).fetchone() is not None


def reserve(paths, kind, identifier, name):
    if paths is None:
        return
    target = path(paths)
    hashed = name_hash(kind, name)
    with file_lock(bounded(target.parent, "register.lock"), 5), _index(target) as index:
        if index.execute("SELECT 1 FROM reservations WHERE kind=? AND (name=? OR (id<>0 AND id=?))",
                         (kind, hashed, identifier)).fetchone():
            raise ReservationConflict("This identifier has already been reserved.")
        _append(target, [{"event": "reserve", "kind": kind, "id": identifier, "name": hashed, "time": iso()}])


def seed(paths, db):
    target = path(paths)
    with file_lock(bounded(target.parent, "register.lock"), 5), _index(target) as index:
        known = set(index.execute("SELECT kind,id,name FROM reservations"))
        delta = []
        for kind, (table, label) in KINDS.items():
            for row in fetchall(db, f"SELECT id,{label} AS name FROM {table} ORDER BY id"):
                hashed = name_hash(kind, row["name"])
                key = (kind, row["id"], hashed)
                if key not in known:
                    delta.append({"event": "reserve", "kind": kind, "id": row["id"], "name": hashed, "time": iso()})
        for row in fetchall(db, "SELECT game_id,slug_sha256 FROM game_delete_tombstones ORDER BY game_id"):
            if ("game", row["game_id"], row["slug_sha256"]) not in known:
                delta.append({"event": "reserve", "kind": "game", "id": row["game_id"],
                              "name": row["slug_sha256"], "time": iso()})
        for row in fetchall(db, "SELECT code FROM lesson_codes ORDER BY code"):
            hashed = name_hash("lesson-code", row["code"])
            if ("lesson-code", 0, hashed) not in known:
                delta.append({"event": "reserve", "kind": "lesson-code", "id": None, "name": hashed, "time": iso()})
        _append(target, delta)


def merge(paths, source):
    target = path(paths)
    if not source.is_file():
        raise PublicationError("Backup register does not exist.")
    incoming = read(source)
    with file_lock(bounded(target.parent, "register.lock"), 5):
        _repair_tail(target)
        known = {canonical(row) for row in read(target)}
        delta = []
        for row in incoming:
            encoded = canonical(row)
            if encoded not in known:
                known.add(encoded)
                delta.append(row)
        if delta and target.exists():
            contents = target.read_bytes()
            immutable(bounded(target.parent, "pre-merge/" + digest(contents) + ".jsonl"), contents, private=True)
        _append(target, delta)
    return len(delta)


def latest(rows):
    return max((row for row in rows if row["event"] == "checkpoint"),
               default=None, key=lambda row: row["generation"])


def high(rows, kind):
    return max((row.get("id") or 0 for row in rows if row["event"] == "reserve" and row["kind"] == kind), default=0)
