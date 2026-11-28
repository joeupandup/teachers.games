"""Voice hooks for the off mode and explicitly synthetic delivery fixtures."""
import json
import os
from base64 import b64decode
from hashlib import sha256

from flask import current_app

from ...db import fetchone
from ...vendor.pure25519 import eddsa
from .. import lesson_sharing
from ..cartridge_store import CartridgeError
from ..lesson_records import format
from ..lesson_seals import SEAL_LIFE, seal_message
from ..security import parse_iso, utcnow
from . import library_preview, worker


def _testing():
    return current_app.testing and current_app.config.get("LESSON_VOICE") == "stand-in"


def _pack_for(db, pairing, delivery, lesson):
    if lesson["seal"]["kid"].startswith("pair-"):
        return None
    key = format.lesson_key(lesson)
    version = delivery.get("versions", {}).get(key)
    if not version:
        return None
    row = fetchone(db, """SELECT * FROM game_cartridges WHERE id=? AND status='active'""",
                   (version["row_id"],))
    if not row:
        return None
    ref = delivery["sources"].get(key)
    if row["owner_id"] != pairing["owner_id"]:
        code = ref and ref.get("code")
        found = lesson_sharing.code_lesson(db, code) if code else None
        if not found or found[0]["id"] != row["id"] or format.lesson_key(found[1]) != key:
            return None
    pack = worker.granted_pack(db, row["id"], version["number"], "author", testing=True)
    if not pack or pack["lesson_key"] != key:
        return None
    return row, version["number"], pack


def replace_delivery(db, row, delivery):
    if not _testing():
        silent = delivery.get("silent_lessons", {})
        lessons = []
        for item in delivery["lessons"]:
            lesson = item["lesson"]
            if item["pack"] or lesson["share"].get("voice"):
                fallback = silent.get(format.lesson_key(lesson))
                if fallback:
                    lessons.append(fallback)
            else:
                lessons.append(item)
        return {**delivery, "lessons": lessons}
    updated = []
    silent = dict(delivery.get("silent_lessons", {}))
    changed = False
    for item in delivery["lessons"]:
        lesson = item["lesson"]
        key = format.lesson_key(lesson)
        if lesson_sharing.revoked(db, ("key", key), ("share", lesson["share"]["id"]), ("kid", lesson["seal"]["kid"])):
            updated.append(item)
            continue
        found = _pack_for(db, row, delivery, lesson)
        if item["pack"]:
            hint = item["pack"]
            if (found and _signed_binding(db, lesson, hint["sha256"], hint["bytes"])
                    and _checked_bytes(found[2], hint["sha256"], hint["bytes"]) is not None):
                updated.append(item)
            else:
                if key in silent:
                    updated.append(silent[key])
                changed = True
            continue
        if not found:
            updated.append(item)
            continue
        owner, version, pack = found
        if _checked_bytes(pack, pack["sha256"], pack["size_bytes"]) is None:
            updated.append(item)
            continue
        share_voice = {"pack": pack["sha256"], "bytes": pack["size_bytes"]}
        try:
            record = lesson_sharing.checked_version(db, owner, version)
            sealed = lesson_sharing.seal_version(db, owner, record, channel="pair-pack",
                                                 share_id=lesson["share"]["id"], voice=share_voice)
        except CartridgeError:
            updated.append(item)
            continue
        silent[key] = item
        updated.append({"lesson": sealed, "pack": {"sha256": pack["sha256"], "bytes": pack["size_bytes"]}})
        changed = True
    if changed:
        replacement = {**delivery, "lessons": updated, "silent_lessons": silent}
        changed = db.execute("UPDATE lesson_pairings SET delivery=? WHERE pair_hash=? AND delivery=?",
                             (json.dumps(replacement, ensure_ascii=False, separators=(",", ":")),
                              row["pair_hash"], row["delivery"])).rowcount
        if changed:
            delivery = replacement
        else:
            live = fetchone(db, "SELECT delivery FROM lesson_pairings WHERE pair_hash=?", (row["pair_hash"],))
            if not live:
                raise CartridgeError("This pairing is unavailable.", 404)
            delivery = json.loads(live["delivery"]) if live["delivery"] else {"lessons": [], "playlists": []}
    return delivery


def _checked_bytes(pack, digest, size):
    raw = bytes(pack["payload"])
    if pack["size_bytes"] == size == len(raw) and pack["sha256"] == digest == sha256(raw).hexdigest():
        return raw
    return None


def _signed_binding(db, lesson, digest, size):
    if type(size) is not int or lesson.get("share", {}).get("voice") != {"pack": digest, "bytes": size}:
        return False
    try:
        kid, signer = lesson_sharing.signer(db)
        proof = lesson["seal"]
        issued, expires = parse_iso(proof["sealed_at"]), parse_iso(proof["expires"])
        if (proof["kid"] != kid or proof["alg"] != "Ed25519" or not issued <= utcnow() < expires
                or expires - issued != SEAL_LIFE):
            return False
        signature = b64decode(proof["sig"] + "==", altchars=b"-_", validate=True)
        if len(signature) != 64:
            return False
        message = seal_message(lesson)
        if hasattr(signer, "public_key"):
            signer.public_key().verify(signature, message)
            return True
        return eddsa.checkvalid(signature, message, signer.public_key_bytes)
    except Exception:
        # Vendored Ed25519 can raise plain Exception for invalid point encodings.
        return False


def pull_pack(db, row, digest):
    if not _testing() or not row["delivery"]:
        return None
    delivery = json.loads(row["delivery"])
    for item in delivery["lessons"]:
        if not item["pack"] or item["pack"]["sha256"] != digest:
            continue
        lesson = item["lesson"]
        if not _signed_binding(db, lesson, digest, item["pack"]["bytes"]):
            return None
        key = format.lesson_key(lesson)
        if lesson_sharing.revoked(db, ("key", key), ("share", lesson["share"]["id"]), ("kid", lesson["seal"]["kid"])):
            return None
        found = _pack_for(db, row, delivery, lesson)
        if not found:
            return None
        return _checked_bytes(found[2], digest, item["pack"]["bytes"])
    return None


def register(app):
    app.config.setdefault("LESSON_VOICE", os.environ.get("LESSON_VOICE", "off"))
    if app.config["LESSON_VOICE"] not in {"off", "stand-in"}:
        raise ValueError("LESSON_VOICE must be off or stand-in.")
    on_delete = app.extensions.get("lesson_delete_cleanup")

    def saved(db, row, lesson):
        if _testing():
            engine = current_app.extensions.get("lesson_voice_stand_in")
            worker.enqueue(db, row, lesson, engine=engine)

    def deleted(db, row, keys):
        if on_delete:
            on_delete(db, row, keys)
        worker.revoke_record(db, row["id"])

    app.extensions.update({
        "lesson_saved": saved,
        "lesson_delete_cleanup": deleted,
        "lesson_library_remove_pack": lambda db, listing: worker.revoke_record(db, listing["lesson_id"]),
        "lesson_pair_pack": pull_pack,
        "lesson_replace_delivery": replace_delivery,
        "lesson_library_voice": library_preview.clips,
    })
