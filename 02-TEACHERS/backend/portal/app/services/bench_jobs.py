"""Private, optional Teachers.games checks, separate from publication and moderation.

Only an explicitly attached local worker enables intake. Jobs reference immutable
portal versions, never URLs. One-off files are opaque queue payloads, never a
web asset. Keep one day's owner-only results. A crash cannot retry code forever.
"""
from contextlib import contextmanager
from datetime import timedelta
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time

from flask import current_app, g, has_request_context, request

from ..db import fetchall, get_db
from . import game_revisions
from .security import iso, utcnow
from ..storage_paths import resolve_under_game_version
from .bench_checks import Invalid, MAX_BYTES, MAX_FILES, make_brief, report, validate_html

LIFETIME = 86400
WORKER_SECONDS = 160
MAX_JOBS = 12
MAX_PER_OWNER = 3

# The queue has no public endpoints that serve files or reveal other users.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    token TEXT PRIMARY KEY, owner INTEGER NOT NULL, created INTEGER NOT NULL,
    game_id INTEGER, public_id TEXT, version INTEGER, label TEXT NOT NULL,
    mode TEXT NOT NULL, goal TEXT, standard TEXT, automatic INTEGER NOT NULL,
    state TEXT NOT NULL, started INTEGER, brief TEXT, reuse_until INTEGER,
    payload BLOB, result TEXT
);
CREATE TABLE IF NOT EXISTS job_edits (
    token TEXT PRIMARY KEY, revision TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS by_teacher ON jobs(owner, created);
CREATE TABLE IF NOT EXISTS limits (owner INTEGER, at INTEGER);
CREATE INDEX IF NOT EXISTS by_time ON limits(at);
"""


class Queue:
    def __init__(self, directory):
        self.path = Path(directory) / "private.sqlite3"
        self.last_ready = 0
        self.next_recovery = time.monotonic() + 30
        if self.path.is_symlink() or self.path.resolve() != self.path:
            raise ValueError("Expected a private directory")
        self.path.parent.mkdir(exist_ok=True, mode=0o700)
        if self.path.parent.stat().st_mode & 0o077:
            raise ValueError("Expected owner-only access")
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        with self.db() as db:
            db.executescript(_SCHEMA)
        self.maintain()

    @contextmanager
    def db(self):
        db = sqlite3.connect(str(self.path), timeout=2)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db
        finally:
            db.close()

    def maintain(self):
        now = int(time.time())
        with self.db() as db:
            db.execute("DELETE FROM jobs WHERE created <= ?", (now - LIFETIME,))
            db.execute("DELETE FROM job_edits WHERE token NOT IN (SELECT token FROM jobs)")
            db.execute("DELETE FROM limits WHERE at <= ?", (now - 3600,))
            db.execute("""UPDATE jobs SET state='failed',payload=NULL,brief=NULL,reuse_until=NULL
                       WHERE (state='running' AND started <= ?) OR (state='queued' AND created <= ?)""",
                       (now - WORKER_SECONDS, now - 3600))
            db.execute("""UPDATE jobs SET brief=NULL,reuse_until=NULL WHERE reuse_until<=?
                          AND state NOT IN ('queued','running')""", (now,))

    def ready(self):
        return self.last_ready > 0 and time.monotonic() - self.last_ready < WORKER_SECONDS

    def add(self, owner, *, source=None, payload=None, brief=None, automatic=False, reuse=False):
        if not self.ready():
            raise Invalid("unavailable")
        if (payload is None) == (source is None):
            raise Invalid("fileError")
        if payload is not None:
            validate_html(payload)
        elif source.get("requested_by") != owner or (source["owner_id"] != owner and (reuse or automatic)):
            raise Invalid("unavailableGame")
        now = int(time.time())
        token = secrets.token_urlsafe(24)
        saved = source or {}
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            revision = saved.get("game_revision") if automatic else None
            if revision:
                previous = db.execute("SELECT token FROM job_edits WHERE revision=?", (revision,)).fetchone()
                if previous:
                    return previous[0]
            running = db.execute("SELECT owner FROM jobs WHERE state IN ('running','queued')").fetchall()
            if (len(running) >= MAX_JOBS or sum(r[0] == owner for r in running) >= MAX_PER_OWNER
                    or db.execute("SELECT COUNT(*) FROM limits WHERE owner=? AND at>?",
                                  (owner, now - 3600)).fetchone()[0] >= 20):
                raise Invalid("busy")
            until = now + LIFETIME if source and brief and reuse else None
            if automatic and not brief:
                last = db.execute("""SELECT brief,reuse_until FROM jobs WHERE owner=? AND game_id=?
                    AND public_id=? AND reuse_until>? AND brief IS NOT NULL AND created>?
                    ORDER BY created DESC,rowid DESC LIMIT 1""",
                    (owner, saved["id"], saved["public_id"], now, now - LIFETIME)).fetchone()
                if last:
                    brief = json.loads(last["brief"])
            elif source and brief:
                # Only the most recent explicit request can authorise reuse.
                db.execute("""UPDATE jobs SET reuse_until=NULL,
                    brief=CASE WHEN state IN ('running','queued') THEN brief ELSE NULL END
                    WHERE owner=? AND game_id=? AND public_id=? AND reuse_until IS NOT NULL""",
                    (owner, saved["id"], saved["public_id"]))
            info = brief or {}
            standard = (info.get("curriculum") or [{}])[0].get("item")
            db.execute("""INSERT INTO jobs
                (token,owner,created,game_id,public_id,version,label,mode,goal,standard,
                 automatic,state,brief,reuse_until,payload)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,'queued',?,?,?)""",
                (token, owner, now, saved.get("id"), saved.get("public_id"), saved.get("current_version"),
                 saved.get("title", ""), "brief" if brief else "play", info.get("objective"), standard,
                 int(automatic), json.dumps(brief) if brief else None, until, payload))
            if revision:
                db.execute("INSERT INTO job_edits VALUES(?,?)", (token, revision))
            db.execute("INSERT INTO limits VALUES(?,?)", (owner,now))
        return token

    def list(self, owner, token=None):
        query = """SELECT token,created,game_id,public_id,version,label,mode,goal,standard,automatic,
                   state,started,reuse_until,result,
                   (SELECT revision FROM job_edits e WHERE e.token=jobs.token) AS edit
                   FROM jobs WHERE owner=? AND created>?"""
        args = (owner, int(time.time()) - LIFETIME)
        if token is not None:
            query += " AND token=?"
            args += (token,)
        with self.db() as db:
            rows = db.execute(query + " ORDER BY created DESC,rowid DESC LIMIT 30", args).fetchall()
        requested = {r["game_id"] for r in rows if r["game_id"]}
        games = {s["public_id"]: s for s in sources(owner, shared_ids=requested)} if requested else {}
        items = []
        for row in rows:
            game = games.get(row["public_id"])
            if row["game_id"] and (not game or game["id"] != row["game_id"]):
                continue
            data = dict(row)
            data["mine"] = bool(game and game["owner_id"] == owner)
            revision = data.pop("edit")
            data["outdated"] = bool(game and (game["current_version"] != row["version"] or
                                     (row["automatic"] and game["game_revision"] != (revision or ""))))
            if row["result"]:
                data["result"] = json.loads(row["result"])
            items.append(data)
        return items

    def forget(self, owner, token):
        with self.db() as db:
            return db.execute("DELETE FROM jobs WHERE token=? AND owner=?", (token, owner)).rowcount

    def process_one(self, runner):
        self.last_ready = time.monotonic()
        if self.last_ready >= self.next_recovery:
            self.next_recovery = self.last_ready + 30
            try:
                _recover_saves(self)
            except Exception:
                # Portal maintenance must not stop private one-off jobs.
                pass
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT jobs.*, (SELECT revision FROM job_edits e
                                WHERE e.token=jobs.token) AS edit FROM jobs WHERE state='queued' AND created>?
                                ORDER BY created,rowid LIMIT 1""", (int(time.time())-3600,)).fetchone()
            if not row:
                return False
            db.execute("UPDATE jobs SET state='running',started=?,payload=NULL WHERE token=?",
                       (int(time.time()), row["token"]))
        output = None
        # No keys, game responses, submitted content, paths or stderr in web logs.
        try:
            if row["game_id"]:
                game = lookup(row["owner"], row["game_id"], row["version"], row["public_id"])
                if row["automatic"] and game["game_revision"] != (row["edit"] or ""):
                    raise Invalid("unavailableGame")
                entry = playable(game)
            else:
                entry = row["payload"]
                validate_html(entry)
            data, code = runner(entry, json.loads(row["brief"]) if row["brief"] else None)
            if row["game_id"]:
                game = lookup(row["owner"], row["game_id"], row["version"], row["public_id"])
                if row["automatic"] and game["game_revision"] != (row["edit"] or ""):
                    raise Invalid("unavailableGame")
            result = report(data, code, row["mode"] == "brief")
            output = json.dumps(result)
            state = "done"
        except Invalid:
            state = "skipped"
        except Exception:
            state = "failed"
        with self.db() as db:
            db.execute("""UPDATE jobs SET result=?,state=?,
                brief=CASE WHEN reuse_until>? AND ?='done' THEN brief ELSE NULL END,
                reuse_until=CASE WHEN ?='done' THEN reuse_until ELSE NULL END
                WHERE token=? AND state='running'""",
                (output, state, int(time.time()), state, state, row["token"]))
        return True


def sources(owner, game_id=None, *, shared_ids=None, slug=None, db=None):
    """Resolve the current immutable version. Lists and id selectors are owner
    only. A named library link can also reference a published, copyable game.
    Check availability again at execution time and before showing any result.
    """
    from .publication.control import control_root, kill_state
    if db is None:
        with get_db() as connection:
            return sources(owner, game_id, shared_ids=shared_ids, slug=slug, db=connection)
    sql = """SELECT g.id,g.public_id,g.current_version,g.owner_id,g.title,g.status,g.learning_objective,
             v.html_path,v.file_count,v.byte_size,u.username
             FROM games g JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
             JOIN users u ON g.owner_id=u.id JOIN licences l ON g.licence_id=l.id
             WHERE u.status='active' AND g.status IN ('draft','published','unpublished','pending_review')
             AND g.creation_type IN ('game','quiz') AND v.runtime_type='hosted'
             AND v.html_path IS NOT NULL AND v.external_url=''
             AND EXISTS(SELECT 1 FROM users viewer WHERE viewer.id=? AND viewer.status='active')"""
    args = (owner, owner)
    if shared_ids is not None or slug is not None:
        sql += """ AND (g.owner_id=? OR (g.status='published' AND l.allows_copy=1 AND NOT EXISTS
                    (SELECT 1 FROM game_carousel c WHERE c.game_id=g.id)))"""
    else:
        sql += " AND g.owner_id=?"
    if shared_ids is not None:
        if not shared_ids:
            return []
        sql += " AND g.id IN (" + ",".join("?" for _ in shared_ids) + ")"
        args += tuple(shared_ids)
    if slug is not None:
        sql += " AND g.slug=?"
        args += (slug,)
    if game_id is not None:
        sql += " AND g.id=?"
        args += (game_id,)
    kills = kill_state(control_root())
    rows = fetchall(db, sql + " ORDER BY g.updated_at DESC,g.id DESC", args)
    return [dict(r, requested_by=owner) for r in game_revisions.attach(db, rows)
            if not kills.denies(r["id"],r["username"])]


def lookup(owner, game_id, version, public_id=None):
    if not game_id or not 0 < game_id < 2**63:
        raise Invalid("unavailableGame")
    rows = sources(owner, game_id, shared_ids=[game_id] if public_id else None)
    if (not rows or version != rows[0]["current_version"]
            or (public_id and rows[0]["public_id"] != public_id)):
        raise Invalid("unavailableGame")
    return rows[0]


def site_link(owner, address):
    """Resolve a Teachers.games URL against our own tables. Never fetch a URL."""
    from urllib.parse import unquote, urlsplit
    from .. import config
    if len(address) > 1000 or "\\" in address or any(ord(c) < 32 for c in address):
        raise Invalid("linkError")
    try:
        parsed = urlsplit(address.strip())
        path = unquote(parsed.path, errors="strict")
    except ValueError:
        raise Invalid("linkError") from None
    origin = (parsed.scheme + "://" + parsed.netloc).lower()
    allowed = {config.PORTAL_ORIGIN.lower(), "https://teachersgames.org", "https://teachers.games"}
    parts = path.rstrip("/").split("/")
    if (origin not in allowed or len(parts) not in (3,4) or parts[:2] != ["","games"]
            or not parts[2] or (len(parts)==4 and parts[3]!="play")):
        raise Invalid("linkError")
    rows = sources(owner, slug=parts[2])
    if not rows:
        raise Invalid("linkError")
    return rows[0]


def playable(game):
    """Bound an immutable local version without staging or serving it."""
    if game["byte_size"] > MAX_BYTES or game["file_count"] > MAX_FILES:
        raise Invalid("tooLarge")
    try:
        path = resolve_under_game_version(game["html_path"], game["public_id"], game["current_version"])
        if not path.is_file() or path.suffix.lower() not in {".html", ".htm"}:
            raise Invalid("unavailableGame")
        if path.stat().st_size > MAX_BYTES:
            raise Invalid("tooLarge")
        if game["file_count"] <= 1:
            return path
        folder = path.parent
        count = size = 0
        # Mirror the engine's folder limits, including files nested below the
        # entry. Skip hidden entries, reject links and ambiguous entry pages.
        pages = []
        for root, dirs, files in os.walk(folder, followlinks=False, onerror=_inaccessible):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            if len(Path(root).relative_to(folder).parts) > 12 or len(dirs) > MAX_FILES:
                raise Invalid("tooLarge")
            for name in dirs + files:
                if name.startswith("."):
                    continue
                item = Path(root) / name
                if item.is_symlink():
                    raise Invalid("unavailableGame")
                if item.is_dir():
                    continue
                if not item.is_file():
                    raise Invalid("unavailableGame")
                count += 1
                size += item.stat().st_size
                if count > MAX_FILES or size > MAX_BYTES:
                    raise Invalid("tooLarge")
                if item.parent == folder and item.suffix.lower() in {".html", ".htm"}:
                    pages.append(item)
        index = [p for p in pages if p.stem.lower() == "index"]
        if (index or pages) != [path]:
            raise Invalid("unavailableGame")
        return folder
    except Invalid:
        raise
    except (OSError, ValueError):
        raise Invalid("unavailableGame") from None


def _inaccessible(error):
    raise error


def queue():
    return current_app.extensions.get("ludusbench_queue")


def note_version(owner, game_id, version, revision="", *, db=None):
    """Record the latest committed save, with no game data or teacher key."""
    if has_request_context() and queue() is not None and g.user and g.user["id"] == owner:
        g.bench_version = (owner, game_id, version, revision)
        if db is not None and revision:
            key = "bench-save:" + str(game_id)
            db.execute("DELETE FROM publication_state WHERE state_key=?", (key,))
            db.execute("""INSERT INTO publication_state(state_key,value_bytes,issued_at)
                          SELECT ?,?,? FROM games g JOIN game_versions v ON g.id=v.game_id
                          WHERE g.id=? AND g.owner_id=? AND v.version_number=? AND v.runtime_type='hosted'
                            AND g.creation_type IN ('game','quiz') AND v.html_path IS NOT NULL""",
                       (key, bytes.fromhex(revision), iso(), game_id, owner, version))


def _scheduled(game_id, revision):
    if revision:
        with get_db() as db:
            db.execute("DELETE FROM publication_state WHERE state_key=? AND value_bytes=?",
                       ("bench-save:" + str(game_id), bytes.fromhex(revision)))


def _recover_saves(worker):
    """Catch up after a restart, burst or busy queue. Always respect intake limits."""
    with get_db() as db:
        pending = fetchall(db, """SELECT state_key,value_bytes FROM publication_state
                    WHERE state_key LIKE ? AND issued_at < ?
                    ORDER BY issued_at LIMIT 24""", ("bench-save:%", iso(utcnow()-timedelta(seconds=30))))
    for row in pending:
        game_id = int(row["state_key"].split(":")[1])
        revision = bytes(row["value_bytes"]).hex()
        with get_db() as db:
            game = db.execute("SELECT owner_id,current_version FROM games WHERE id=?", (game_id,)).fetchone()
        if game:
            try:
                source = lookup(game["owner_id"], game_id, game["current_version"])
                if source["game_revision"] == revision:
                    worker.add(game["owner_id"], source=source, automatic=True)
            except Invalid as error:
                if error.args and error.args[0] in ("unavailable", "busy"):
                    continue
        _scheduled(game_id, revision)


def after_save(response):
    intent = getattr(g, "bench_version", None)
    if intent and 200 <= response.status_code < 400:
        owner, game_id, version, revision = intent
        try:
            source = lookup(owner, game_id, version)
            if source["game_revision"] != revision:
                return response
            fields = {k[6:]: value for k, value in request.form.items() if k.startswith("bench_")}
            # Private optional key on a game upload. Never derive the right
            # answers from the game being tested or publish a teacher's key.
            if fields.get("key", "").strip():
                try:
                    if not fields.get("goal", "").strip():
                        fields["goal"] = source.get("learning_objective") or ""
                    brief = make_brief(dict(fields, mode="brief"))
                except Invalid:
                    queue().add(owner, source=source, automatic=True)
                else:
                    queue().add(owner, source=source, brief=brief, automatic=True,
                                reuse=fields.get("reuse") == "1")
            else:
                queue().add(owner, source=source, automatic=True)
            _scheduled(game_id, revision)
        except Invalid:
            # The broker retries the latest save when capacity returns.
            pass
        except Exception:
            current_app.logger.warning("LudusBench could not schedule an optional play check.")
    return response
