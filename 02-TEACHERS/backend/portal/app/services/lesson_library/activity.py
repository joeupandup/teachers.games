"""Teacher library activity, saved records and trust signals."""
import json
import secrets
from datetime import timedelta

from flask import current_app

from ...db import execute, fetchall, fetchone, is_duplicate_key_error
from ..cartridge_store import CartridgeError, lock_owner
from ..lesson_pairings import SELECTION, valid_playlist
from ..lesson_records import format, store
from ..lesson_seals import STANDARD_REF
from ..lesson_sharing import code_lesson
from ..security import iso, utcnow
from . import moderation


def annotate_owner(db, user, payload):
    if not payload["lessons"]:
        return payload
    rows = fetchall(db, """SELECT c.public_id,l.state,s.state AS submission_state,
        EXISTS(SELECT 1 FROM lesson_codes b WHERE b.lesson_id=c.id AND b.revoked_on IS NULL) AS has_code
        FROM game_cartridges c LEFT JOIN lesson_library l ON l.lesson_id=c.id
        LEFT JOIN lesson_submissions s ON s.id=(SELECT id FROM lesson_submissions
             WHERE lesson_id=c.id ORDER BY version_number DESC LIMIT 1)
        WHERE c.owner_id=? AND c.status='active'""", (user["id"],))
    known = {item["public_id"]: item for item in rows}
    for lesson in payload["lessons"]:
        row = known.get(lesson["public_id"])
        if row is None:
            continue
        state = row["state"]
        if state not in {"quarantined", "removed"} and row["submission_state"] in {"pending", "fix"}:
            state = row["submission_state"]
        label = {"pending": "In review", "fix": "Fix requested", "listed": "Listed",
                 "quarantined": "Hidden", "removed": "Hidden"}.get(state)
        if not label and row["has_code"] and current_app.config.get("LESSON_CODE_SHARE"):
            label = "Code"
        if label:
            lesson["listing_status"] = label
    return payload


def _once(db, sql, params):
    try:
        execute(db, sql, params)
        return True
    except Exception as exc:
        if is_duplicate_key_error(exc):
            return False
        raise


def public_listing(db, public_id):
    row = moderation._row(db, public_id)
    visible = fetchone(db, """SELECT 1 FROM lesson_search_eligibility
        WHERE public_id=? AND version_number=? AND projection_hash=? AND portal_visible=1""",
        (public_id, row["version_number"], row["content_sha256"]))
    if row["state"] != "listed" or not visible:
        moderation._missing()
    moderation._record(db, row["lesson_id"])
    return row


def record_use(db, listing, *, user=None, token=None):
    if user is not None:
        if user["id"] == listing["owner_id"]:
            return False
        scope, subject, user_id = "teacher", moderation._hmac(f"teacher:{user['id']}"), user["id"]
    elif token:
        scope, subject, user_id = "board", moderation._hmac(f"board:{token}"), None
    else:
        return False
    return _once(db, """INSERT INTO lesson_use_receipts(lesson_id,scope,subject_hash,used_on,user_id)
        VALUES(?,?,?,?,?)""", (listing["lesson_id"], scope, subject, utcnow().date().isoformat(), user_id))


def merit(db, listing, user):
    if user["id"] == listing["owner_id"]:
        return False
    return _once(db, """INSERT INTO lesson_merits(lesson_id,user_id,created_at) VALUES(?,?,?)""",
                 (listing["lesson_id"], user["id"], iso()))


def has_board_history(db, listing):
    threshold = iso(utcnow() - timedelta(days=30))
    count = fetchone(db, """SELECT COUNT(DISTINCT r.user_id)
        FROM lesson_use_receipts r JOIN users u ON u.id=r.user_id
        JOIN lesson_contributors c ON c.user_id=r.user_id
        WHERE r.lesson_id=? AND r.scope='teacher' AND r.user_id<>? AND u.status='active'
        AND u.created_at<=? AND c.has_history=1 AND c.cleared_90d<2""",
        (listing["lesson_id"], listing["owner_id"], threshold))[0]
    return count >= 5


def refresh_history(db):
    day_30 = iso(utcnow() - timedelta(days=30))
    day_90 = iso(utcnow() - timedelta(days=90))
    eligible = fetchall(db, """SELECT u.id,c.user_id,c.has_history,c.cleared_90d
        FROM users u LEFT JOIN lesson_contributors c ON c.user_id=u.id
        WHERE u.status='active' AND u.created_at<=?""", (day_30,))
    for user in eligible:
        user_id = user["id"]
        cleared = fetchone(db, """SELECT COUNT(*) FROM lesson_reports
            WHERE reporter_id=? AND state='cleared' AND decided_at>=?""", (user_id, day_90))[0]
        if cleared >= 2:
            history = False
        else:
            editing_history = fetchone(db, """SELECT 1 FROM lesson_library
                WHERE owner_id=? AND state='listed' AND review='editor' LIMIT 1""", (user_id,))
            use_history = fetchone(db, """SELECT COUNT(*) AS n,COUNT(DISTINCT used_on) AS days
                FROM lesson_use_receipts WHERE user_id=? AND scope='teacher'""", (user_id,))
            report_history = fetchone(db, """SELECT COUNT(*) FROM lesson_reports
                WHERE reporter_id=? AND state='upheld'""", (user_id,))[0]
            history = bool(editing_history or (use_history["n"] >= 20 and use_history["days"] >= 3)
                           or report_history >= 3)
        if user["user_id"] and (history != bool(user["has_history"]) or cleared != user["cleared_90d"]):
            execute(db, "UPDATE lesson_contributors SET has_history=?,cleared_90d=? WHERE user_id=?",
                    (int(history), cleared, user_id))
        elif user["user_id"] is None and history:
            execute(db, "INSERT INTO lesson_contributors(user_id,has_history,cleared_90d) VALUES(?,1,?)",
                    (user_id, cleared))


def refresh_board_fit(db):
    changed = 0
    for row in fetchall(db, "SELECT * FROM lesson_library WHERE state='listed'"):
        active = fetchone(db, "SELECT 1 FROM users WHERE id=? AND status='active'", (row["owner_id"],))
        holds = fetchone(db, """SELECT 1 FROM lesson_line_holds WHERE lesson_id=? AND version_number=? LIMIT 1""",
                        (row["lesson_id"], row["version_number"]))
        fit = bool(active and not holds and (row["review"] == "editor" or has_board_history(db, row)))
        if fit != bool(row["board_ok"]):
            execute(db, "UPDATE lesson_library SET board_ok=? WHERE lesson_id=?", (int(fit), row["lesson_id"]))
            moderation._changed(db, row["public_id"])
            changed += 1
    return changed


def refresh_rank_signals(db):
    threshold = (utcnow().date() - timedelta(days=30)).isoformat()
    for row in fetchall(db, """SELECT lesson_id,public_id,use_30d,merits,worked_classes
        FROM lesson_library WHERE state='listed'"""):
        uses = fetchone(db, """SELECT COUNT(*) FROM lesson_use_receipts
            WHERE lesson_id=? AND scope='teacher' AND used_on>?""", (row["lesson_id"], threshold))[0]
        merits = fetchone(db, "SELECT COUNT(*) FROM lesson_merits WHERE lesson_id=?", (row["lesson_id"],))[0]
        worked = fetchone(db, """SELECT COUNT(*) FROM lesson_merits m
            JOIN users u ON u.id=m.user_id AND u.status='active'
            JOIN lesson_contributors c ON c.user_id=m.user_id AND c.has_history=1 AND c.cleared_90d<2
            WHERE m.lesson_id=?""", (row["lesson_id"],))[0]
        if (uses, merits, worked) != (row["use_30d"], row["merits"], row["worked_classes"]):
            execute(db, "UPDATE lesson_library SET use_30d=?,merits=?,worked_classes=? WHERE lesson_id=?",
                    (uses, merits, worked, row["lesson_id"]))
            moderation._changed(db, row["public_id"])


def save_lesson(db, listing, owner_id):
    if getattr(db, "dialect_name", "sqlite") == "mysql":
        upsert = "ON DUPLICATE KEY UPDATE version_number=VALUES(version_number),created_at=VALUES(created_at)"
    else:
        upsert = "ON CONFLICT(owner_id,lesson_id) DO UPDATE SET version_number=excluded.version_number,created_at=excluded.created_at"
    execute(db, f"""INSERT INTO lesson_saves(owner_id,lesson_id,version_number,created_at)
        VALUES(?,?,?,?) {upsert}""",
        (owner_id, listing["lesson_id"], listing["version_number"], iso()))


def delete_saved(db, public_id, owner_id):
    row = moderation._row(db, public_id)
    execute(db, "DELETE FROM lesson_saves WHERE owner_id=? AND lesson_id=?", (owner_id, row["lesson_id"]))


def _title(value, *, maximum=120):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise CartridgeError("Give this a title first.", 400)
    title = format.scrub_text(value)[0].strip()
    if not title:
        raise CartridgeError("Give this a title first.", 400)
    return title


def collection(db, owner_id, title):
    identifier = secrets.token_hex(16)
    title = _title(title)
    execute(db, "INSERT INTO lesson_collections(public_id,owner_id,title,created_at) VALUES(?,?,?,?)",
            (identifier, owner_id, title, iso()))
    return {"id": identifier, "title": title}


def add_to_collection(db, owner_id, collection_id, listing):
    if not isinstance(collection_id, str) or not SELECTION.fullmatch(collection_id):
        moderation._missing()
    row = fetchone(db, "SELECT id FROM lesson_collections WHERE public_id=? AND owner_id=?",
                   (collection_id, owner_id))
    if not row:
        moderation._missing()
    _once(db, """INSERT INTO lesson_collection_items(collection_id,lesson_id,version_number,created_at)
        VALUES(?,?,?,?)""", (row["id"], listing["lesson_id"], listing["version_number"], iso()))


def save_playlist(db, user, playlist):
    if not valid_playlist(playlist):
        raise CartridgeError("This Playlist could not be read.", 400)
    ref = playlist["lesson"]
    lock_owner(db, user)
    if ref == {"ready": STANDARD_REF}:
        title = "Everyday questions"
    elif "own" in ref:
        record = store.owned(db, ref["own"], user, statuses=("active",))
        title = store.read_version(db, record)["title"]
    elif isinstance(ref.get("code"), str) and (available := code_lesson(db, ref["code"])):
        title = available[1]["title"]
    else:
        moderation._missing()
    title = _title(playlist.get("title", title))
    identifier = secrets.token_hex(16)
    execute(db, """INSERT INTO board_playlists(public_id,owner_id,title,payload,created_at)
        VALUES(?,?,?,?,?)""",
        (identifier, user["id"], title, json.dumps(playlist, ensure_ascii=False, separators=(",", ":")), iso()))
    return {"id": identifier, "title": title}


def save_class(db, user, data):
    title = _title(data.get("title"), maximum=100)
    limits = {"grade": 24, "book": 100, "unit": 32, "pace": 60}
    options = []
    for field, limit in limits.items():
        value = data.get(field, "")
        if not isinstance(value, str) or len(value) > limit:
            raise CartridgeError("Check the class details.", 400)
        options.append(format.scrub_text(value)[0].strip())
    lock_owner(db, user)
    identifier = data.get("id")
    if identifier:
        if not isinstance(identifier, str) or not SELECTION.fullmatch(identifier):
            moderation._missing()
        changed = execute(db, """UPDATE teacher_classes SET title=?,grade=?,book=?,unit=?,pace=?,updated_at=?
            WHERE public_id=? AND owner_id=?""", (title, *options, iso(), identifier, user["id"]))
        if not changed.rowcount and not fetchone(db, "SELECT 1 FROM teacher_classes WHERE public_id=? AND owner_id=?",
                                                 (identifier, user["id"])):
            moderation._missing()
    else:
        identifier = secrets.token_hex(16)
        execute(db, """INSERT INTO teacher_classes(public_id,owner_id,title,grade,book,unit,pace,updated_at)
            VALUES(?,?,?,?,?,?,?,?)""", (identifier, user["id"], title, *options, iso()))
    return {"id": identifier, "title": title}
