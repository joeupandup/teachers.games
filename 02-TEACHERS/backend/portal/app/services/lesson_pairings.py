"""Private delivery and phone-confirmed Playlist saves."""
import json
import re
import secrets
import unicodedata
from datetime import timedelta

from flask import current_app

from ..db import execute, fetchone, is_duplicate_key_error
from . import lesson_own_confirmation as confirmation
from .cartridge_store import CartridgeError, lock_owner
from .lesson_board import digest, make_code
from .lesson_records import check, consumer_safety, format, store
from .lesson_seals import STANDARD_REF
from .lesson_sharing import checked_version, code_lesson, delivery_reds, public_source, revoked, seal_version
from .security import iso, utcnow

PAIR = re.compile(r"[A-Za-z0-9_-]{43}")
SELECTION = re.compile(r"[a-f0-9]{32}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,119}")


def unavailable():
    raise CartridgeError("This pairing is unavailable.", 404)


def _write_lock(db):
    if getattr(db, "dialect_name", "sqlite") != "mysql" and not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")


def create(db):
    now = utcnow()
    claim_by = now + timedelta(minutes=10)
    pair = secrets.token_urlsafe(32)
    _write_lock(db)
    execute(db, "DELETE FROM lesson_pairings WHERE expires_at<=?", (iso(now),))
    execute(db, """DELETE FROM lesson_pairings
        WHERE claim_hash IS NULL AND claim_by<=?""", (iso(now),))
    for _ in range(12):
        code = make_code(6, "send:")
        try:
            execute(db, """INSERT INTO lesson_pairings(pair_hash,code_hash,claim_by,expires_at)
                VALUES(?,?,?,?)""", (digest(pair), digest(code), iso(claim_by), iso(now + timedelta(hours=12))))
            return {"pair": pair, "code": code, "claim_by": iso(claim_by)}
        except Exception as exc:
            if not is_duplicate_key_error(exc):
                raise
    raise CartridgeError("Pairing is resting.", 503)


def _row(db, field, value, *, lock=False):
    if lock:
        _write_lock(db)
    suffix = " FOR UPDATE" if lock and getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    # Only fixed SQL identifiers are passed by the callers in this module.
    if field not in {"pair_hash", "claim_hash", "code_hash"}:
        raise ValueError("Unknown pairing credential")
    return fetchone(db, f"SELECT * FROM lesson_pairings WHERE {field}=?{suffix}", (digest(value),))


def _live(db, row):
    now = iso()
    if not row or row["expires_at"] <= now:
        unavailable()
    if not row["claim_hash"]:
        if row["claim_by"] <= now:
            unavailable()
        return row
    account = fetchone(db, """SELECT 1 FROM sessions s JOIN users u ON u.id=s.user_id
        WHERE s.id=? AND s.user_id=? AND s.expires_at>? AND u.status='active'
        AND u.auth_version=?""", (row["phone_session"], row["owner_id"], now, row["phone_auth_version"]))
    if not account:
        unavailable()
    return row


def board_row(db, pair, *, lock=False):
    if not isinstance(pair, str) or not PAIR.fullmatch(pair):
        unavailable()
    return _live(db, _row(db, "pair_hash", pair, lock=lock))


def phone_row(db, claim, user, sid, *, lock=False):
    if not isinstance(claim, str) or not PAIR.fullmatch(claim):
        unavailable()
    row = _live(db, _row(db, "claim_hash", claim, lock=lock))
    if row["owner_id"] != user["id"] or row["phone_session"] != sid:
        unavailable()
    return row


def claim(db, code, user, sid):
    if not code:
        unavailable()
    row = _live(db, _row(db, "code_hash", code, lock=True))
    if row["claim_hash"]:
        unavailable()
    credential = secrets.token_urlsafe(32)
    execute(db, """UPDATE lesson_pairings SET claim_hash=?,owner_id=?,phone_session=?,phone_auth_version=?,
        code_hash=NULL WHERE pair_hash=? AND claim_hash IS NULL""",
        (digest(credential), user["id"], sid, user["auth_version"], row["pair_hash"]))
    return {"claim": credential}


def end(db, row):
    execute(db, "DELETE FROM lesson_pairings WHERE pair_hash=?", (row["pair_hash"],))


def poll(db, row):
    if not row["claim_hash"]:
        return {"state": "waiting"}
    answer = {"state": "paired", "until": row["expires_at"]}
    if row["saved"]:
        answer["saved"] = True
    if row["delivery"]:
        delivery = json.loads(row["delivery"])
        replace_delivery = current_app.extensions.get("lesson_replace_delivery")
        if replace_delivery:
            delivery = replace_delivery(db, row, delivery)
        lessons = []
        keys = set()
        for item in delivery["lessons"]:
            lesson = item["lesson"]
            if consumer_safety.lesson_errors(lesson):
                continue
            key = format.lesson_key(lesson)
            if not revoked(db, ("key", key), ("share", lesson["share"]["id"]), ("kid", lesson["seal"]["kid"])):
                lessons.append(item)
                keys.add(key)
        playlists = [
            playlist for playlist in delivery["playlists"]
            if "key" not in playlist["lesson"] or playlist["lesson"]["key"] in keys
        ]
        if playlists:
            playlists = _board_playlists(playlists)
        answer.update(state="sent", lessons=lessons, playlists=playlists)
        if not answer["lessons"] and not answer["playlists"]:
            answer = {"state": "paired", "until": row["expires_at"], **({"saved": True} if row["saved"] else {})}
    return answer


def _board_playlists(playlists):
    from werkzeug.exceptions import NotFound

    from .publication import library

    if not library.approved_only():
        return playlists
    try:
        _, records = library.read()
        approved = {record["slug"] for record in records.values()}
    except NotFound:
        approved = set()
    result = []
    for source in playlists:
        playlist = dict(source)
        if "games" in playlist:
            playlist["games"] = [slug for slug in playlist["games"] if slug in approved]
            if not playlist["games"]:
                continue
        if playlist.get("first") not in approved:
            playlist.pop("first", None)
        result.append(playlist)
    return result


def _selection_list(value):
    return isinstance(value, list) and len(value) <= 10 and all(
        isinstance(item, str) and SELECTION.fullmatch(item) for item in value
    ) and len(set(value)) == len(value)


def _red_field(mark):
    parts = (str(part).replace("~", "~0").replace("/", "~1") for part in mark.get("path", ()))
    return "/" + "/".join(parts)


def send(db, claim_value, user, sid, lesson_ids, playlist_ids, *, confirm_own=None):
    if not (_selection_list(lesson_ids) and _selection_list(playlist_ids)) or not 1 <= len(lesson_ids) + len(playlist_ids) <= 10:
        raise CartridgeError("Choose between one and ten lessons and Playlists.", 400)
    lock_owner(db, user)
    pairing = phone_row(db, claim_value, user, sid, lock=True)
    selection = confirmation.fingerprint([lesson_ids, playlist_ids])
    receipt = None
    if confirm_own is not None:
        receipt = confirmation.read(db, pairing, confirm_own, selection)
        if receipt["consumed"]:
            return None
    candidates, playlists, sources, checks, versions = {}, [], {}, {}, {}

    def add(row, lesson, *, share_id=None, marks=()):
        key = format.lesson_key(lesson)
        version = lesson["meta"]["version"]
        if marks:
            checks[row["public_id"]] = {"lesson": row["public_id"], "red": [
                {"id": mark["id"], "field": _red_field(mark)} for mark in marks
            ]}
        versions[row["public_id"]] = [row["revision"], version, key]
        private = bool(marks) or not public_source(lesson, db=db, row=row)
        prior = candidates.get(key)
        if prior is None or (private and not prior[3]):
            candidates[key] = (row, lesson, None if private else share_id, private)
            sources[key] = {"own": row["public_id"]} if row["owner_id"] == user["id"] else None
        return key

    def own(selector, version=None):
        row = store.owned(db, selector, user, statuses=("active",))
        lesson = store.read_version(db, row, version)
        return add(row, lesson, marks=delivery_reds(db, row, lesson))

    for selector in lesson_ids:
        own(selector)
    for selector in playlist_ids:
        saved = fetchone(db, "SELECT payload FROM board_playlists WHERE public_id=? AND owner_id=?",
                         (selector, user["id"]))
        if not saved:
            unavailable()
        playlist = json.loads(saved["payload"])
        ref = playlist["lesson"]
        if "own" in ref:
            playlist["lesson"] = {"key": own(ref["own"], ref.get("version"))}
        elif "code" in ref:
            found = code_lesson(db, ref["code"])
            if not found:
                unavailable()
            row, lesson, binding = found
            key = add(row, lesson, share_id=binding["share_id"])
            if sources[key] is None:
                sources[key] = {"code": ref["code"]}
            playlist["lesson"] = {"key": key}
        playlists.append(playlist)
    if len(candidates) + len(playlists) > 10:
        raise CartridgeError("Choose fewer lessons and Playlists.", 400)
    marks = list(checks.values())
    snapshot = confirmation.fingerprint({"versions": versions, "marks": marks, "playlists": playlists,
                                         "checkers": check.review_versions()})
    if marks and receipt is None:
        return confirmation.challenge(db, pairing, selection, snapshot, marks)
    if receipt:
        confirmation.consume(db, receipt, snapshot)
    lessons, private_versions = [], {}
    for key, (row, lesson, share_id, private) in candidates.items():
        sealed = seal_version(db, row, lesson, channel="own-board" if private else "pairing", share_id=share_id)
        lessons.append({"lesson": sealed, "pack": None})
        private_versions[key] = {"row_id": row["id"], "number": lesson["meta"]["version"]}
    delivery = {"lessons": lessons, "playlists": playlists, "sources": sources, "versions": private_versions}
    execute(db, "UPDATE lesson_pairings SET delivery=? WHERE pair_hash=?",
            (json.dumps(delivery, ensure_ascii=False, separators=(",", ":")), pairing["pair_hash"]))


def valid_playlist(value):
    if not isinstance(value, dict):
        return False
    required = {"format", "lesson", "party", "length"}
    allowed = required | {"title", "games", "teams", "think", "first", "reads"}
    if not required <= value.keys() <= allowed:
        return False
    if value["format"] != "cbg-playlist/1" or type(value["party"]) is not bool:
        return False
    if value["length"] not in ("short", "normal", "whole"):
        return False
    if "teams" in value and not integer_in(value["teams"], 1, 4):
        return False
    if "think" in value and (type(value["think"]) not in (int, float) or value["think"] not in (3, 5, 8)):
        return False
    if "reads" in value and type(value["reads"]) is not bool:
        return False
    if "title" in value:
        title = value["title"]
        if not isinstance(title, str) or not 1 <= len(title) <= 120 or any(
            unicodedata.category(char).startswith("C") for char in title
        ):
            return False
    if "first" in value and ("games" in value or not _slug(value["first"])):
        return False
    if "games" in value:
        games = value["games"]
        if not isinstance(games, list) or not 1 <= len(games) <= 20 or not all(_slug(game) for game in games):
            return False
    return isinstance(value["lesson"], dict) and len(value["lesson"]) == 1


def _slug(value):
    return isinstance(value, str) and bool(SLUG.fullmatch(value))


def integer_in(value, minimum, maximum):
    return type(value) in (int, float) and minimum <= value <= maximum and value == int(value)


def _binding(db, row, playlist):
    ref = playlist["lesson"]
    if ref == {"ready": STANDARD_REF}:
        return ref, "Everyday questions"
    if "code" in ref and isinstance(ref["code"], str):
        found = code_lesson(db, ref["code"])
        if found:
            return ref, found[1]["title"]
    if "key" in ref and isinstance(ref["key"], str) and row["delivery"]:
        delivery = json.loads(row["delivery"])
        source = delivery["sources"].get(ref["key"])
        if source and "code" in source:
            found = code_lesson(db, source["code"])
            if found and format.lesson_key(found[1]) == ref["key"]:
                return source, found[1]["title"]
        if source and "own" in source:
            user = {"id": row["owner_id"]}
            owner_row = store.owned(db, source["own"], user, statuses=("active",))
            current = checked_version(db, owner_row)
            if format.lesson_key(current) == ref["key"] and not revoked(db, ("key", ref["key"])):
                return source, current["title"]
    unavailable()


def propose(db, pair, playlist):
    if not valid_playlist(playlist):
        raise CartridgeError("This Playlist is unavailable.", 400)
    row = board_row(db, pair, lock=True)
    if not row["claim_hash"]:
        unavailable()
    _, title = _binding(db, row, playlist)
    if playlist.get("title", title) != title:
        raise CartridgeError("This Playlist is unavailable.", 400)
    frozen = json.dumps(playlist, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    now = utcnow()
    if row["pending_until"] and row["pending_until"] > iso(now):
        if row["pending_payload"] == frozen:
            return
        raise CartridgeError("Confirm the pending Playlist on the phone first.", 409)
    count = row["proposal_count"] if row["proposal_day"] == now.date().isoformat() else 0
    if count >= 20:
        raise CartridgeError("Too many Playlist proposals. Try again tomorrow.", 429)
    execute(db, """UPDATE lesson_pairings SET pending_id=?,pending_payload=?,pending_until=?,
        proposal_day=?,proposal_count=? WHERE pair_hash=?""",
        (secrets.token_hex(16), frozen, iso(now + timedelta(minutes=10)),
         now.date().isoformat(), count + 1, row["pair_hash"]))


def pending(db, row):
    if not row["pending_id"] or row["pending_until"] <= iso():
        return None
    playlist = json.loads(row["pending_payload"])
    _, title = _binding(db, row, playlist)
    return {"request_id": row["pending_id"], "title": playlist.get("title", title),
            "game_count": len(playlist["games"]) if "games" in playlist else None}


def confirm(db, row, request_id, accept):
    if row["confirmed_id"] == request_id:
        return
    if not row["pending_id"] or request_id != row["pending_id"] or row["pending_until"] <= iso():
        unavailable()
    if accept:
        playlist = json.loads(row["pending_payload"])
        playlist["lesson"], title = _binding(db, row, playlist)
        execute(db, """INSERT INTO board_playlists(public_id,owner_id,title,payload,created_at)
            VALUES(?,?,?,?,?)""",
            (secrets.token_hex(16), row["owner_id"], playlist.get("title", title),
             json.dumps(playlist, ensure_ascii=False, separators=(",", ":")), iso()))
    execute(db, """UPDATE lesson_pairings SET pending_id=NULL,pending_payload=NULL,pending_until=NULL,
        confirmed_id=?,saved=? WHERE pair_hash=?""",
        (request_id, int(accept), row["pair_hash"]))
