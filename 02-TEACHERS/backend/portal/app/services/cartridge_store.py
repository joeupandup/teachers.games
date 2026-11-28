"""Game cartridges store (the owner's names, 7 Nov 2026): every database read and write for a teacher's cartridges,
and the one rule for which games take them (ready_games).

Cartridges are private in version 1: every function takes the signed-in teacher and serves only her own
cartridges, to everyone else (staff included) "This lesson is unavailable." Support works through
scripts/rollback_cartridge_tables.py --export. Each save inserts a new version row; versions are never changed
or deleted, so a bad paste can never overwrite good work. The pasted reply, the chat tool's chatter, its NOTE
lines and anything it could not read are never stored: only the checked cartridge.
"""
import json
import re
import uuid

from ..db import fetchall, fetchone
from .security import iso
from . import cartridge_ready, cartridges

MAX_ACTIVE = 200
MAX_TOTAL = 1000
# Room is counted twice (_check_room): each cartridge's current version, and every version ever saved.
MAX_TEACHER_BYTES = 20 * 1024 * 1024
MAX_HISTORY_BYTES = 60 * 1024 * 1024
MAX_TEXT = 100_000
MAX_LINES = 3_000
MAX_READY_GAMES = 60
STALE = "This lesson changed in another tab or on another device."
_PUBLIC_ID = re.compile(r"[0-9a-f]{32}")


class CartridgeError(ValueError):
    def __init__(self, message, status=400, problems=None, details=None):
        super().__init__(message)
        self.status = status
        self.problems = problems or []
        # Sent beside the message: a cartridge's current revision and status on a 409, why it doesn't fit a game.
        self.details = details or {}


def unavailable():
    raise CartridgeError("This lesson is unavailable.", 404)


def lock_owner(db, user):
    """The teacher's own lock: one save at a time per teacher, so the caps below hold."""
    if not user:
        raise CartridgeError("Sign in to make lessons.", 401)
    mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
    if not mysql and not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    row = fetchone(db, "SELECT id FROM users WHERE id=? AND status='active'" + (" FOR UPDATE" if mysql else ""), (user["id"],))
    if not row:
        raise CartridgeError("Sign in to make lessons.", 401)


def parse_form(form):
    """The checked cartridge from the form's text, or an error that says what to fix. Nothing else is read."""
    text = form.get("text", "")
    if len(text) > MAX_TEXT or text.count("\n") >= MAX_LINES:
        raise CartridgeError("This text is too long to read.")
    result = cartridges.inspect(text)
    if result["count"] > 1:
        raise CartridgeError("This text holds more than one lesson. Save them one at a time.")
    if not result["cartridge"]:
        raise CartridgeError("No lesson was found in this text. Use the sample or template to see the format.")
    red = cartridges.blocking(result["problems"])
    if red:
        raise CartridgeError("Fix the lines marked in red before saving.", 400, red)
    return result["cartridge"]


def owned(db, public_id, user, statuses=("active", "archived")):
    """The teacher's own cartridge. Ids are 32 lower-case hex characters (MariaDB compares without case)."""
    if not user or not isinstance(public_id, str) or not _PUBLIC_ID.fullmatch(public_id):
        unavailable()
    row = fetchone(db, "SELECT * FROM game_cartridges WHERE public_id=? AND owner_id=?", (public_id, user["id"]))
    if not row or row["status"] not in statuses:
        unavailable()
    return row


def owned_legacy(db, public_id, user, statuses=("active", "archived")):
    row = owned(db, public_id, user, statuses)
    version = fetchone(db, """SELECT format FROM game_cartridge_versions
        WHERE cartridge_id=? AND version_number=?""", (row["id"], row["current_version"]))
    if version and version["format"] != cartridges.FORMAT:
        unavailable()
    return row


def _summary_json(cartridge):
    summary = cartridges.summary(cartridge)
    data = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
    if len(data) > 600:
        data = json.dumps({**summary, "cover": []}, ensure_ascii=False, separators=(",", ":"))
    return data


def _check_room(db, user, adding_bytes, adding_active, replacing_bytes=0):
    """Room for a new cartridge, a new version or a restored one, or the error that names the limit reached.

    MAX_TEACHER_BYTES counts each cartridge's current version, active and archived alike, so a new version adds
    only what it grew by (``replacing_bytes`` is the version it takes over from). MAX_HISTORY_BYTES counts every
    version ever saved. Versions are never deleted (a teacher's history is kept), so nothing ever frees room under
    the second limit: at a few KB a version, it is many thousands of saves."""
    counts = fetchone(db, """SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN status='active' THEN 1 ELSE 0 END), 0) AS active
                             FROM game_cartridges WHERE owner_id=?""", (user["id"],))
    if adding_active and counts["active"] >= MAX_ACTIVE:
        raise CartridgeError("You have 200 lessons. Archive one to make room.")
    current = fetchone(db, """SELECT COALESCE(SUM(v.byte_size), 0) AS used FROM game_cartridges c
                              JOIN game_cartridge_versions v ON v.cartridge_id=c.id AND v.version_number=c.current_version
                              WHERE c.owner_id=?""", (user["id"],))["used"]
    if (current - replacing_bytes + adding_bytes > MAX_TEACHER_BYTES
            or (adding_active == "new" and counts["total"] >= MAX_TOTAL)):
        raise CartridgeError("Your lessons have reached the storage limit.")
    history = fetchone(db, "SELECT COALESCE(SUM(byte_size), 0) AS used FROM game_cartridge_versions WHERE created_by=?",
                       (user["id"],))["used"]
    if history + adding_bytes > MAX_HISTORY_BYTES:
        raise CartridgeError("Your lessons’ saved versions have reached the storage limit.")


def _insert_version(db, cartridge_id, number, cartridge, user, now):
    data, digest = cartridges.canonical_json(cartridge)
    db.execute("""INSERT INTO game_cartridge_versions
        (cartridge_id, version_number, format, content_json, content_sha256, byte_size, created_by, created_at)
        VALUES (?,?,?,?,?,?,?,?)""", (cartridge_id, number, cartridge["format"], data.decode("utf-8"), digest, len(data), user["id"], now))


def create(db, user, cartridge):
    """A new private cartridge (version 1). The answer names what was saved, so the page shows exactly that."""
    lock_owner(db, user)
    _check_room(db, user, len(cartridges.canonical_json(cartridge)[0]), "new")
    public_id, now = uuid.uuid4().hex, iso()
    db.execute("""INSERT INTO game_cartridges (public_id, owner_id, title, summary_json, visibility, status,
        current_version, revision, created_at, updated_at) VALUES (?,?,?,?, 'private', 'active', 1, 1, ?, ?)""",
               (public_id, user["id"], cartridge["title"], _summary_json(cartridge), now, now))
    row = fetchone(db, "SELECT id FROM game_cartridges WHERE public_id=?", (public_id,))
    _insert_version(db, row["id"], 1, cartridge, user, now)
    return {"public_id": public_id, "revision": 1, "version": 1, "title": cartridge["title"],
            "summary": cartridges.summary(cartridge)}


def _fresh(row, form):
    """The page's revision must be the cartridge's own, so a page left open elsewhere never overwrites newer work.
    The 409 carries the current revision and status: the page keeps her text, and saving again is her choice."""
    try:
        revision = int(form.get("revision", ""))
    except (TypeError, ValueError):
        revision = None
    if revision != row["revision"]:
        raise CartridgeError(STALE, 409, details=_standing(row))


def _standing(row):
    """Where the cartridge stands now, sent with a 409 so the page can carry on from there."""
    return {"revision": row["revision"], "status": row["status"]}


def save(db, user, public_id, cartridge, form):
    """A new version, unless nothing changed. A stale page (revision) and an archived cartridge are refused."""
    lock_owner(db, user)
    row = owned_legacy(db, public_id, user)
    _fresh(row, form)
    if row["status"] != "active":
        raise CartridgeError("Restore this lesson before editing it.", 409, details=_standing(row))
    data, digest = cartridges.canonical_json(cartridge)
    current = fetchone(db, """SELECT content_sha256, byte_size FROM game_cartridge_versions
                              WHERE cartridge_id=? AND version_number=?""", (row["id"], row["current_version"]))
    saved = {"public_id": public_id, "title": cartridge["title"], "summary": cartridges.summary(cartridge)}
    if current and current["content_sha256"] == digest:
        return {**saved, "revision": row["revision"], "version": row["current_version"], "changed": False}
    _check_room(db, user, len(data), False, current["byte_size"] if current else 0)
    now, number = iso(), row["current_version"] + 1
    _insert_version(db, row["id"], number, cartridge, user, now)
    db.execute("""UPDATE game_cartridges SET title=?, summary_json=?, current_version=?, revision=revision+1, updated_at=?
                  WHERE id=?""", (cartridge["title"], _summary_json(cartridge), number, now, row["id"]))
    return {**saved, "revision": row["revision"] + 1, "version": number, "changed": True}


def set_status(db, user, public_id, form, archived, *, allow_lessons=False):
    lock_owner(db, user)
    owner_lookup = owned if allow_lessons else owned_legacy
    row = owner_lookup(db, public_id, user)
    _fresh(row, form)
    status = "archived" if archived else "active"
    if row["status"] == status:
        return {"public_id": public_id, "revision": row["revision"], "status": status}
    if not archived:
        _check_room(db, user, 0, True)
    db.execute("UPDATE game_cartridges SET status=?, revision=revision+1, updated_at=? WHERE id=?", (status, iso(), row["id"]))
    return {"public_id": public_id, "revision": row["revision"] + 1, "status": status}


def _card(row):
    try:
        summary = json.loads(row["summary_json"] or "{}")
    except ValueError:
        summary = {}
    return {"public_id": row["public_id"], "title": row["title"], "summary": summary, "status": row["status"],
            "version": row["current_version"], "revision": row["revision"], "updated_at": row["updated_at"]}


def list_owned(db, user, archived=False):
    """One list, newest first, with the size of the other. Up to MAX_ACTIVE can be active, but archived ones can
    be nearly MAX_TOTAL, so each list is cut at its own most."""
    status, other = ("archived", "active") if archived else ("active", "archived")
    legacy_rows = """FROM game_cartridges c LEFT JOIN game_cartridge_versions v
        ON v.cartridge_id=c.id AND v.version_number=c.current_version
        WHERE c.owner_id=? AND c.status=? AND (v.format=? OR v.format IS NULL)"""
    rows = fetchall(db, "SELECT c.* " + legacy_rows + " ORDER BY c.updated_at DESC, c.id DESC LIMIT ?",
                    (user["id"], status, cartridges.FORMAT, MAX_TOTAL if archived else MAX_ACTIVE))
    count = fetchone(db, "SELECT COUNT(*) AS n " + legacy_rows, (user["id"], other, cartridges.FORMAT))["n"]
    return {"cartridges": [_card(row) for row in rows], other: count}


def _stored(db, row):
    version = fetchone(db, "SELECT content_json FROM game_cartridge_versions WHERE cartridge_id=? AND version_number=?",
                       (row["id"], row["current_version"]))
    if not version:
        unavailable()
    # Read again through today's rules: a stored cartridge can never deliver more than they allow.
    return cartridges.normalise(json.loads(version["content_json"]))


def detail(db, user, public_id):
    row = owned_legacy(db, public_id, user)
    cartridge = _stored(db, row)
    return {**_card(row), "text": cartridges.to_text(cartridge)}


def play(db, user, public_id, into=None):
    """What a game receives: an active cartridge only, never its private From note, ages or ids.

    ``into`` is the slug of the game it goes into (Insert into): then only a game that takes cartridges now
    (ready_games), only a cartridge that fits it, and only the cards it can show, with the summary of what is
    sent. Without it (the free starter quiz) the whole cartridge is sent."""
    row = owned_legacy(db, public_id, user, statuses=("active",))
    cartridge = _stored(db, row)
    if into is None:
        return {"version": row["current_version"], "title": row["title"], "summary": _card(row)["summary"],
                "cartridge": cartridges.for_games(cartridge)}
    from .lessons import SLUG
    spec = None
    if isinstance(into, str) and SLUG.fullmatch(into):
        spec = next((needs for game, needs in ready_games(db, {into}) if game["slug"] == into), None)
    if not spec:
        raise CartridgeError("This game can’t take lessons right now.", 409)
    reason, sent = cartridge_ready.for_game(spec, cartridge, cartridges.summary(cartridge))
    if reason:
        raise CartridgeError("This lesson doesn’t fit this game.", 409, details={"reason": reason})
    return {"version": row["current_version"], "title": row["title"], "summary": cartridges.summary(sent),
            "cartridge": cartridges.for_games(sent)}


def _active_admins(db, user_ids):
    """Those of these accounts that are active admins now."""
    ids = sorted({int(user_id) for user_id in user_ids if user_id is not None})
    if not ids:
        return set()
    marks = ",".join("?" for _ in ids)
    return {row["id"] for row in fetchall(db, "SELECT id FROM users WHERE role='admin' AND status='active' AND id IN ("
                                          + marks + ")", ids)}


def admin_upload(db, version_row):
    """True when this game version was uploaded by an account that is an active admin now."""
    return bool(version_row) and version_row["created_by"] in _active_admins(db, [version_row["created_by"]])


def ready_games(db, slugs=None):
    """The games a cartridge can go into, as (game, spec) in title order, game as lessons.resolve gives it.

    In version 1 these are the owner's published Game carousel games whose current version was uploaded by an
    account that is an active admin now, with a readable line and the helper, that play on ClassBoard. A game that
    takes cartridges receives teachers' words, so a new version from anyone else (a carousel game's own author
    included) never starts receiving them unseen. Insert into and the play check use this one rule. Every carousel
    row is checked before the cut, so games that take no cartridges never crowd out ones that do. ``slugs`` keeps
    only those games."""
    from ..routes.public import _current_version
    from . import lessons
    where, args = "", ()
    if slugs is not None:
        args = tuple(sorted({slug for slug in slugs if isinstance(slug, str)}))
        if not args:
            return []
        where = " AND g.slug IN (" + ",".join("?" for _ in args) + ")"
    rows = fetchall(db, """SELECT g.* FROM game_carousel c JOIN games g ON g.id=c.game_id
        WHERE g.creation_type='game' AND g.status='published'""" + where + " ORDER BY g.title, g.id", args)
    versions = [(row["slug"], _current_version(db, row)) for row in rows]
    admins = _active_admins(db, [version["created_by"] for _, version in versions if version])
    specs = {}
    for slug, version in versions:
        spec = cartridge_ready.spec_for(version) if version and version["created_by"] in admins else None
        if spec:
            specs[slug] = spec
    # lessons.resolve keeps only published games of active creators; asked in pieces to keep its IN list short.
    waiting, ready = list(specs), []
    for start in range(0, len(waiting), 100):
        for game in lessons.resolve(db, waiting[start:start + 100]):
            if not game["external"]:
                ready.append((game, specs[game["slug"]]))
                if len(ready) == MAX_READY_GAMES:
                    return ready
    return ready
