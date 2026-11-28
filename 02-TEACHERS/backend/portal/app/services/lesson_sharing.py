"""Version-pinned lesson exports and their revocation records."""
import json
import os
import secrets
from collections import defaultdict
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from flask import current_app, g, has_app_context, has_request_context

from ..db import execute, fetchall, fetchone, is_duplicate_key_error
from .cartridge_store import CartridgeError, lock_owner
from .lesson_board import make_code
from .lesson_records import check, format, store
from .lesson_seals import KEY_ID, PureSigningKey, seal_lesson
from .publication_inventory import canonical
from .security import iso, parse_iso, utcnow

PRIVATE_SOURCES = check.BOOK_SOURCES | {"unknown"}
REVOCATION_CAP = 1024 * 1024


@lru_cache(maxsize=2)
def _key_from_file(path):
    with path.open("rb") as source:
        seed = source.read(33)
    return PureSigningKey(seed)


def _configured_signer(pairing_only, *, successor=False):
    prefix = "LESSON_NEXT_SIGN" if successor else "LESSON_PAIR_SIGN" if pairing_only else "LESSON_SIGN"
    configured = current_app.config.get(prefix + "ER") if has_app_context() else None
    if configured:
        kid, key = configured
        if KEY_ID.fullmatch(kid) and kid.startswith("pair-") == pairing_only:
            return kid, key
    path = os.environ.get(prefix + "ING_KEY_FILE")
    kid = os.environ.get(prefix + "ING_KID")
    if path and kid and KEY_ID.fullmatch(kid) and kid.startswith("pair-") == pairing_only:
        path = Path(path).resolve()
        if not path.is_relative_to(Path(__file__).resolve().parents[2]):
            try:
                return kid, _key_from_file(path)
            except (OSError, ValueError):
                pass


def signer(db=None, *, pairing_only=False):
    configured = _configured_signer(pairing_only)
    if db is not None and not pairing_only:
        active = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key='lesson-seal-active'")
        if active and (not configured or configured[0] != json.loads(active["value_bytes"])):
            successor = _configured_signer(False, successor=True)
            configured = successor if successor and successor[0] == json.loads(active["value_bytes"]) else None
    if configured and pairing_only:
        try:
            public = signer(db)
        except CartridgeError:
            public = None
        key = configured[1]
        if public and (key is public[1] or (
            getattr(key, "public_key_bytes", None) is not None
            and key.public_key_bytes == getattr(public[1], "public_key_bytes", None)
        )):
            configured = None
    if configured:
        return configured
    raise CartridgeError("Lesson sharing is resting.", 503)


def public_signer_ready(db):
    try:
        kid, _ = signer(db)
    except CartridgeError:
        return False
    return not revoked(db, ("kid", kid))


def new_share_id():
    return "tg." + secrets.token_urlsafe(16)


def new_public_share(db, owner_id):
    lock_owner(db, {"id": owner_id})
    now = utcnow()
    active = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key='lesson-seal-active'")
    if (active and revoked(db, ("kid", json.loads(active["value_bytes"])))) or revocation_pressure(db, now):
        raise CartridgeError("Public lesson sharing is resting. Try again later.", 503)
    key = f"public-share-quota:{owner_id}"
    lock = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    saved = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?" + lock, (key,))
    times = [value for value in json.loads(saved["value_bytes"]) if parse_iso(value) > now - timedelta(days=90)] if saved else []
    if sum(parse_iso(value) > now - timedelta(days=1) for value in times) >= 20:
        raise CartridgeError("You can create up to 20 public shares a day. Try again later.", 429)
    if len(times) >= 200:
        raise CartridgeError("You can create up to 200 public shares in 90 days. Try again later.", 429)
    execute(db, "DELETE FROM publication_state WHERE state_key=?", (key,))
    execute(db, "INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)", (key, canonical([*times, iso(now)])))
    return new_share_id()


def renew_public_share(db, owner_id):
    try:
        return new_public_share(db, owner_id)
    except CartridgeError as error:
        # Resolving a safety case can finish while issuance is paused.
        if error.status not in (429, 503):
            raise
        return None


def public_source(lesson, *, db=None, row=None):
    meta = lesson["meta"]
    if meta.get("from") or meta["source"]["made_from"] in PRIVATE_SOURCES:
        return False
    return db is None or not store.has_older_book_source(db, row, lesson)


def checked_version(db, row, version=None, *, public=False):
    lesson = store.read_version(db, row, version)
    marks = delivery_reds(db, row, lesson)
    if marks:
        raise CartridgeError("Fix this lesson before sending or sharing it.", 403)
    if public and not public_source(lesson, db=db, row=row):
        raise CartridgeError("This lesson is for your own classes.", 403)
    return lesson


def delivery_reds(db, row, lesson):
    review = store.delivery_review(db, row, lesson)
    if review["name_hold"]:
        raise CartridgeError("Review names and personal details in this lesson first.", 403)
    marks = [mark for mark in review["problems"] if mark["severity"] == "red"]
    if any(mark["scope"] != "teacher" for mark in marks):
        raise CartridgeError("Fix this lesson before sending or sharing it.", 403)
    return marks


def shared_view(lesson, share_id):
    meta = lesson["meta"]
    share = {"id": share_id, "licence": meta["licence"],
             "made_from": meta["source"]["made_from"], "made_with": meta["source"]["made_with"]}
    share.update({key: meta[key] for key in ("subject", "level") if key in meta})
    result = {key: value for key, value in lesson.items() if key not in {"meta", "ready", "seal", "share"}}
    return {**result, "share": share}


def _locked_owner(db, row):
    try:
        lock_owner(db, {"id": row["owner_id"]})
    except CartridgeError as exc:
        raise CartridgeError("This lesson is unavailable.", 404) from exc


def seal_version(db, row, lesson, *, channel, share_id=None, voice=None, reissue=False):
    if channel != "own-board" and not public_source(lesson, db=db, row=row):
        raise CartridgeError("This lesson is for your own classes.", 403)
    now = utcnow()
    _locked_owner(db, row)
    count = fetchone(db, """SELECT COUNT(*) FROM lesson_seal_log
        WHERE owner_id=? AND sealed_at>?""", (row["owner_id"], iso(now - timedelta(hours=1))))[0]
    if count >= 60 and not (channel == "shelf" and reissue):
        raise CartridgeError("Too many lesson exports. Try again later.", 429)
    kid, key = signer(db, pairing_only=channel == "own-board")
    lesson_key = format.lesson_key(lesson)
    if share_id is None:
        share_id = new_share_id() if channel == "own-board" else new_public_share(db, row["owner_id"])
    if revoked(db, ("key", lesson_key), ("share", share_id), ("kid", kid), lock=True):
        raise CartridgeError("This lesson is unavailable.", 404)
    shared = shared_view(lesson, share_id)
    if voice:
        shared["share"]["voice"] = voice
    format.validate(shared, "sharedLesson")
    sealed = seal_lesson(shared, kid=kid, key=key, now=now)
    execute(db, """INSERT INTO lesson_seal_log
        (owner_id, lesson_id, version_number, share_id, lesson_key, kid, channel, sealed_at)
        VALUES(?,?,?,?,?,?,?,?)""",
        (row["owner_id"], row["id"], lesson["meta"]["version"], share_id, lesson_key, kid, channel, iso(now)))
    return sealed


def active_code(db, lesson_id):
    return fetchone(db, """SELECT * FROM lesson_codes
        WHERE lesson_id=? AND revoked_on IS NULL""", (lesson_id,))


def _remember_public_code(db, row, binding):
    paths = current_app.extensions.get("publication_paths") if has_app_context() else None
    if paths:
        from .publication.lesson_paths import register_code

        owner = fetchone(db, "SELECT username FROM users WHERE id=?", (row["owner_id"],))
        if not owner:
            raise CartridgeError("This lesson is unavailable.", 404)
        register_code(paths, owner["username"], binding["code"])
    return binding



def reserve_code(db, row, lesson):
    from .publication import register

    _locked_owner(db, row)
    current = active_code(db, row["id"])
    if current:
        return _remember_public_code(db, row, current)
    share_id = new_public_share(db, row["owner_id"])
    for _ in range(12):
        code = make_code(9, "chip:")
        if revoked(db, ("code", code), lock=True):
            continue
        try:
            register.reserve(register.app_paths(), "lesson-code", None, code)
            execute(db, """INSERT INTO lesson_codes
                (code, share_id, lesson_id, version_number, lesson_key, created_on)
                VALUES(?,?,?,?,?,?)""",
                (code, share_id, row["id"], lesson["meta"]["version"], format.lesson_key(lesson), iso()))
            return _remember_public_code(db, row, active_code(db, row["id"]))
        except register.ReservationConflict:
            continue
        except Exception as exc:
            if not is_duplicate_key_error(exc):
                raise
    raise CartridgeError("The code could not be made. Try again.", 503)


def _share_keys(db, share_id):
    return {row[0] for row in fetchall(db, """SELECT lesson_key FROM lesson_seal_log WHERE share_id=?
        UNION SELECT lesson_key FROM lesson_codes WHERE share_id=?
        UNION SELECT lesson_key FROM lesson_library WHERE public_share_id=?""", (share_id, share_id, share_id)) if row[0]}


def revoke(db, kind, target, *, lesson_key=None):
    if getattr(db, "dialect_name", "sqlite") == "mysql":
        upsert = "ON DUPLICATE KEY UPDATE revoked_on=revoked_on"
    else:
        upsert = "ON CONFLICT(kind,target_id) DO NOTHING"
    execute(db, f"INSERT INTO lesson_revocations(kind,target_id,revoked_on) VALUES(?,?,?) {upsert}",
            (kind, target, iso()))
    if kind == "share":
        keys = _share_keys(db, target)
        if lesson_key:
            keys.add(lesson_key)
        if keys:
            marker = "revoked-share-keys:" + target
            saved = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?", (marker,))
            if saved:
                keys.update(json.loads(saved["value_bytes"]))
            execute(db, "DELETE FROM publication_state WHERE state_key=?", (marker,))
            execute(db, "INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)",
                    (marker, canonical(sorted(keys))))
    if has_request_context():
        g.publication_lesson_changes = True


def revoked(db, *entries, lock=False):
    if has_request_context():
        from .publication.control import control_root, kill_state

        targets = kill_state(control_root()).targets
        if any(kind in {"key", "code"} and ("lesson", value) in targets for kind, value in entries):
            return True
    locking_read = " FOR UPDATE" if lock and getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    return any(fetchone(db, "SELECT 1 FROM lesson_revocations WHERE kind=? AND target_id=?" + locking_read, pair)
               for pair in sorted((entry for entry in entries if entry[1])))


def stop_code(db, code):
    if code:
        execute(db, "UPDATE lesson_codes SET revoked_on=? WHERE code=? AND revoked_on IS NULL",
                (iso(), code["code"]))
        revoke(db, "code", code["code"])
        revoke(db, "share", code["share_id"])


def move_code(db, code, lesson):
    if not code:
        raise CartridgeError("This code is unavailable.", 404)
    if code["version_number"] == lesson["meta"]["version"]:
        return code
    row = fetchone(db, "SELECT owner_id FROM game_cartridges WHERE id=?", (code["lesson_id"],))
    share_id = new_public_share(db, row["owner_id"])
    revoke(db, "share", code["share_id"], lesson_key=code["lesson_key"])
    execute(db, """UPDATE lesson_codes SET share_id=?,version_number=?,lesson_key=?
        WHERE code=? AND revoked_on IS NULL""",
        (share_id, lesson["meta"]["version"], format.lesson_key(lesson), code["code"]))
    return active_code(db, code["lesson_id"])


def code_lesson(db, code):
    if not current_app.config.get("LESSON_CODE_SHARE") or not public_signer_ready(db):
        return None
    binding = fetchone(db, "SELECT * FROM lesson_codes WHERE code=? AND revoked_on IS NULL", (code,))
    if not binding:
        return None
    row = fetchone(db, """SELECT c.* FROM game_cartridges c JOIN users u ON u.id=c.owner_id
        WHERE c.id=? AND c.status IN ('active','archived') AND u.status='active'""", (binding["lesson_id"],))
    if not row or revoked(db, ("code", code), ("share", binding["share_id"]), ("key", binding["lesson_key"])):
        return None
    try:
        lesson = checked_version(db, row, binding["version_number"], public=True)
    except CartridgeError:
        return None
    return row, lesson, binding


def delete_exports(db, row, keys):
    stop_code(db, active_code(db, row["id"]))
    for share in fetchall(db, "SELECT DISTINCT share_id FROM lesson_seal_log WHERE lesson_id=?", (row["id"],)):
        revoke(db, "share", share["share_id"])


def _revocations(rows):
    return {"format": "cbg-lessons-revoked/2", "entries": [
        {"kind": kind, "id": target, "revoked_on": date[:10]} for (kind, target), date in sorted(rows.items())
    ]}


def _recent_revocations(db, now):
    return {(row["kind"], row["target_id"]): row["revoked_on"] for row in fetchall(db, """SELECT kind,target_id,revoked_on
        FROM lesson_revocations WHERE revoked_on>?""", (iso(now - timedelta(days=90)),))}


def revocation_pressure(db, now):
    totals = fetchone(db, """SELECT COUNT(*),COALESCE(SUM(LENGTH(kind)+LENGTH(target_id)),0)
        FROM lesson_revocations WHERE revoked_on>?""", (iso(now - timedelta(days=90)),))
    count, labels = totals[0], totals[1]
    base = len(canonical(_revocations({})))
    item = len(canonical({"kind": "", "id": "", "revoked_on": "0000-00-00"}))
    size = base + count * item + int(labels) + max(count - 1, 0)
    if size * 5 <= REVOCATION_CAP * 4:
        return False
    if db is not None and fetchone(db, "SELECT 1 FROM publication_state WHERE state_key='lesson-seal-active'"):
        from .publication.lesson_key_rotation import covered_by_retired_key

        retained, _ = covered_by_retired_key(db, _recent_revocations(db, now))
        return len(canonical(_revocations(retained))) * 5 > REVOCATION_CAP * 4
    return True


def revocations(db, now=None, conditions=None, *, allow_rotation=True):
    now = now or utcnow()
    conditions = conditions if conditions is not None else set()
    rows = _recent_revocations(db, now)
    from .publication.lesson_key_rotation import (OVERFLOW, SealRotationDeferred, covered_by_retired_key,
                                                   resume_if_staged, retire, trim)

    if allow_rotation:
        resume_if_staged(db, conditions)
    history = None
    if any(kind == "kid" for kind, _ in rows):
        rows, history = covered_by_retired_key(db, rows)
    document = _revocations(rows)
    size = len(canonical(document))
    if size * 5 > REVOCATION_CAP * 4:
        conditions.add("lesson-revocations-pressure")
    if size <= REVOCATION_CAP:
        execute(db, "DELETE FROM publication_state WHERE state_key=?", (OVERFLOW,))
        return document

    prefix = "revoked-share-keys:"
    aliases = {row["state_key"][len(prefix):]: json.loads(row["value_bytes"]) for row in fetchall(
        db, "SELECT state_key,value_bytes FROM publication_state WHERE state_key LIKE 'revoked-share-keys:%'")}
    groups = defaultdict(list)
    for kind, target in rows:
        if kind == "share":
            keys = aliases.get(target) or _share_keys(db, target)
            # Only a complete substitution can cover an id used by multiple versions.
            if len(keys) == 1:
                groups[next(iter(keys))].append((kind, target))
    for lesson_key, covered in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0])):
        key = ("key", lesson_key)
        if len(covered) == 1 and key not in rows:
            continue
        date = max(rows.get(key, ""), *(rows.pop(share) for share in covered))
        rows[key] = date
        revoke(db, *key)
        execute(db, """UPDATE lesson_revocations SET revoked_on=? WHERE kind='key' AND target_id=? AND revoked_on<?""",
                (date, lesson_key, date))
        conditions.add("lesson-revocations-compacted")
        document = _revocations(rows)
        if len(canonical(document)) <= REVOCATION_CAP:
            execute(db, "DELETE FROM publication_state WHERE state_key=?", (OVERFLOW,))
            return document
    if fetchone(db, "SELECT 1 FROM publication_state WHERE state_key=?", (OVERFLOW,)):
        return trim(rows, conditions)
    if not allow_rotation:
        raise SealRotationDeferred()
    return retire(db, rows, history, now, conditions)
