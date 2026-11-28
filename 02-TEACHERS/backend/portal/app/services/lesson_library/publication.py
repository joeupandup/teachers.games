"""Public lesson files for the catalogue publisher's single-read generation."""
from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
import json

from ...db import execute, fetchall, fetchone
from ...vendor.rfc8785 import dumps
from .. import lesson_sharing as shares
from ..cartridge_store import CartridgeError
from ..lesson_pairings import valid_playlist
from ..lesson_records import views
from ..lesson_seals import STANDARD_REF
from ..security import iso, utcnow
from ..publication.schemas import RecordValidationError
from . import eligibility

MAX_FILE_BYTES = 80 * 1024
MAX_GENERATION_BYTES = 32 * 1024 * 1024


def eligible_board_lesson(db, listing):
    return eligibility.resolve(db, listing["public_share_id"]) if listing["public_share_id"] else None


def _sealed_file(db, row, lesson, binding, voice, reissue):
    kid, _ = shares.signer(db)
    if shares.revoked(db, ("kid", kid)):
        raise CartridgeError("This lesson is unavailable.", 404)
    cached = fetchone(db, """SELECT payload FROM lesson_shelf_seals
        WHERE lesson_id=? AND version_number=? AND share_id=? AND kid=? AND sealed_at>?""",
        (row["id"], binding["version_number"], binding["share_id"], kid, iso(utcnow() - timedelta(days=7))))
    if cached and json.loads(cached["payload"])["share"].get("voice") == voice:
        return cached["payload"].encode("utf-8")
    sealed = shares.seal_version(db, row, lesson, channel="shelf", share_id=binding["share_id"], voice=voice, reissue=reissue)
    encoded = dumps(sealed)
    if len(encoded) <= MAX_FILE_BYTES:
        execute(db, "DELETE FROM lesson_shelf_seals WHERE lesson_id=?", (row["id"],))
        execute(db, """INSERT INTO lesson_shelf_seals(lesson_id,version_number,share_id,kid,payload,sealed_at)
            VALUES(?,?,?,?,?,?)""",
            (row["id"], binding["version_number"], binding["share_id"], kid, encoded.decode("utf-8"), iso()))
    return encoded


def lesson_shelves(db, suggestions=(), voice_pack=None, validate_file=None, *, reissue=False):
    """Return the shelves envelope and its content-addressed JSON files."""
    standard = {"ready": STANDARD_REF}
    featured = {"id": "featured", "kind": "featured", "titles": {"en": "Featured lessons", "zh-TW": "精選教案"},
                "entries": [standard]}
    shelves, files, keys = {"featured": featured}, {}, set()
    category_rows = defaultdict(list)
    for category in fetchall(db, """SELECT f.lesson_id,t.id,t.label_en,t.label_hant
        FROM lesson_facets f JOIN taxonomy_values t ON t.id=f.value_id
        WHERE t.status='live' AND t.facet IN ('topic','grammar','phonics')
        AND f.source IN ('declared','editor','confirmed') ORDER BY t.sort_order,t.code"""):
        category_rows[category["lesson_id"]].append(category)
    total = 0
    rows = sorted(eligibility.facts(db), key=lambda row: (
        row["featured_rank"] is None, row["featured_rank"] or 0, row["public_id"],
    ))[:1000]
    for listing in rows:
        destination = [featured] if listing["featured_rank"] is not None and len(featured["entries"]) < 24 else []
        for category in category_rows[listing["lesson_id"]]:
            key = f'category-{category["id"]}'
            if key not in shelves and len(shelves) < 60:
                shelves[key] = {"id": key, "kind": "category",
                                "titles": {"en": category["label_en"], "zh-TW": category["label_hant"]},
                                "entries": []}
            if key in shelves and len(shelves[key]["entries"]) < 24:
                destination.append(shelves[key])
        if not destination:
            continue
        candidate = eligible_board_lesson(db, listing)
        if not candidate:
            continue
        row, lesson, binding = candidate
        try:
            voice = voice_pack(db, row, lesson) if voice_pack else None
            encoded = _sealed_file(db, row, lesson, binding, voice, reissue)
            if validate_file:
                validate_file(json.loads(encoded))
        except (CartridgeError, RecordValidationError):
            continue
        if len(encoded) > MAX_FILE_BYTES or total + len(encoded) > MAX_GENERATION_BYTES:
            continue
        digest = sha256(encoded).hexdigest()
        path = f"/catalogue/v4/lessons/{digest}.json"
        if path not in files:
            total += len(encoded)
            files[path] = encoded
        keys.add(binding["lesson_key"])
        entry = {
            "key": binding["lesson_key"], "title": lesson["title"],
            "taught_in": lesson["taught_in"], "asks": views.summary(lesson)["ask_count"],
            "lesson": {"path": path, "bytes": len(encoded), "sha256": digest},
        }
        for shelf in destination:
            shelf["entries"].append(entry)
    playlists = []
    for playlist in suggestions:
        if len(playlists) >= 20:
            break
        if not valid_playlist(playlist):
            continue
        ref = playlist["lesson"]
        if ref == standard or (isinstance(ref.get("key"), str) and ref["key"] in keys):
            playlists.append(playlist)
    manifest = {
        "format": "cbg-lesson-shelves/3", "built_at": iso(),
        "shelves": [shelf for shelf in shelves.values() if shelf["entries"]],
        "playlists": playlists,
    }
    return manifest, files
