"""Verify and expose prepared synthetic clips to an exact owner page fixture."""
from base64 import b64decode, b64encode
from hashlib import sha256

from flask import current_app
from jsonschema.exceptions import ValidationError

from ...db import fetchone
from ..lesson_records import format
from . import lines, standin, worker


def clips(db, detail, owner_id):
    if (not current_app.testing or current_app.config.get("LESSON_VOICE") != "stand-in"
            or not detail.get("author") or not detail.get("reviewed") or detail["lesson"]["taught_in"] != "en"):
        return {}
    listing = fetchone(db, """SELECT lesson_id,lesson_key,version_number FROM lesson_library
        WHERE public_id=? AND owner_id=? AND version_number=? AND review='editor'""",
        (detail["id"], owner_id, detail["version"]))
    if not listing:
        return {}
    key = format.lesson_key(detail["lesson"])
    if listing["lesson_key"] != key:
        return {}
    pack = worker.granted_pack(db, listing["lesson_id"], listing["version_number"], "library-preview", testing=True)
    if not pack or pack["lesson_key"] != key:
        return {}
    payload = bytes(pack["payload"])
    if len(payload) != pack["size_bytes"] or sha256(payload).hexdigest() != pack["sha256"]:
        return {}
    try:
        content = format.strict_parse(payload, limit=worker.PACK_MAX)
        format._validator("voicePack").validate(content)
        if content["lesson"] != key:
            return {}
        used_keys, result = set(), {}
        for ident, line in content["lines"].items():
            spoken, kind, clip_key = line["say"], line["kind"], line["key"]
            if ident != lines.line_id(spoken) or clip_key != lines.clip_key(spoken, kind) or clip_key in used_keys:
                return {}
            audio = b64decode(line["clip"], validate=True)
            if (len(audio) > standin.CLIP_MAX or b64encode(audio).decode("ascii") != line["clip"]
                    or sha256(audio).hexdigest() != line["sha256"]):
                return {}
            used_keys.add(clip_key)
            result[line.get("text", spoken)] = line["clip"]
        return result
    except (ValueError, ValidationError):
        return {}
