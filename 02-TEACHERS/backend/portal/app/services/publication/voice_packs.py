"""Public voice bytes and private receipts for the publisher's single-writer origin."""
import json
from time import monotonic

from ...db import fetchone
from .. import lesson_sharing as shares
from ..lesson_library import eligibility
from ..lesson_records.format import lesson_key
from ..publication_inventory import canonical, digest
from ..security import iso
from . import lesson_paths, recovery
from .files import PublicationError, atomic, bounded, immutable
from .schemas import RecordValidationError, validate

DIRECTORY = "v/1"
MAX_BYTES = 8 * 1024 * 1024


class ShelfPacks:
    def __init__(self, now):
        self.now = now
        self.payloads = {}

    def binding(self, db, row, lesson):
        if not shares.public_source(lesson, db=db, row=row):
            return None
        key = lesson_key(lesson)
        grant = fetchone(db, """SELECT p.sha256,p.size_bytes,p.payload FROM lesson_voice_grants g
            JOIN lesson_voice_packs p ON p.recipe=g.recipe AND p.lesson_key=g.lesson_key
            WHERE g.cartridge_id=? AND g.version_number=? AND g.lesson_key=? AND g.audience='public'
            AND (g.expires IS NULL OR g.expires>?) ORDER BY g.recipe,p.sha256""",
            (row["id"], lesson["meta"]["version"], key, iso(self.now)))
        if not grant:
            return None
        payload = bytes(grant["payload"])
        if not 0 < len(payload) <= MAX_BYTES or len(payload) != grant["size_bytes"] or digest(payload) != grant["sha256"]:
            return None
        try:
            pack = json.loads(payload)
            validate("voicePack", pack)
            if pack["lesson"] != key or canonical(pack) != payload:
                return None
        except (ValueError, RecordValidationError):
            return None
        self.payloads[grant["sha256"]] = payload
        return {"pack": grant["sha256"], "bytes": len(payload)}

    def exports(self, db, shelf_files):
        """Use only signed lessons accepted into a shelf in this generation."""
        for file, blob in shelf_files.items():
            sealed = json.loads(blob)
            share, seal = sealed["share"], sealed["seal"]
            receipt = fetchone(db, """SELECT lesson_id,version_number,lesson_key FROM lesson_seal_log
                WHERE share_id=? AND kid=? AND channel='shelf' AND sealed_at=?
                ORDER BY sealed_at DESC""", (share["id"], seal["kid"], seal["sealed_at"]))
            if receipt is None:
                raise PublicationError("A shelf seal has no export receipt.")
            reference = {"lesson": receipt["lesson_id"], "version": receipt["version_number"],
                         "key": receipt["lesson_key"], "share": share["id"], "kid": seal["kid"],
                         "expires": seal["expires"], "shelf": file[1:]}
            voice = share.get("voice")
            payload = self.payloads[voice["pack"]] if voice else None
            yield reference, voice, payload


def safety_removed(db, ref):
    owner = fetchone(db, """SELECT u.status AS owner_status,c.status,l.state,l.version_number
        FROM game_cartridges c JOIN users u ON u.id=c.owner_id
        LEFT JOIN lesson_library l ON l.lesson_id=c.id WHERE c.id=?""", (ref["lesson"],))
    return (not owner or owner["owner_status"] != "active" or owner["status"] not in {"active", "archived"}
            or (owner["state"] == "quarantined" and owner["version_number"] == ref["version"])
            or shares.revoked(db, ("key", ref["key"]), lock=True))


def export_allowed(db, ref):
    current = eligibility.resolve(db, ref["share"])
    return bool(current and current[2]["lesson_key"] == ref["key"] and
                not shares.revoked(db, ("kid", ref["kid"]), ("key", ref["key"]),
                                   ("share", ref["share"]), lock=True))


def _live_code(db, ref, code):
    receipt = fetchone(db, """SELECT share_id FROM lesson_codes WHERE code=? AND lesson_id=?
        AND version_number=? AND lesson_key=? AND revoked_on IS NULL""",
        (code, ref["lesson"], ref["version"], ref["key"]))
    return bool(receipt and not shares.revoked(db, ("code", code), ("share", receipt["share_id"]), lock=True))


def _path(paths, sha):
    return bounded(paths.private, f"lessons/{sha}.voice.json")


def install(paths, db, ref, voice, payload):
    sha = voice["pack"]
    name = f"{DIRECTORY}/{sha}.json"
    sidecar = _path(paths, sha)
    receipts = json.loads(sidecar.read_bytes()) if sidecar.exists() else []
    code = shares.active_code(db, ref["lesson"])
    codes = sorted({code["code"]} if code and _live_code(db, ref, code["code"]) else set())
    record = {**ref, "codes": codes}
    identity = ("lesson", "version", "key", "share", "kid", "shelf")
    for old in receipts:
        if all(old[key] == record[key] for key in identity):
            old["expires"] = max(old["expires"], record["expires"])
            old["codes"] = sorted(set(old["codes"]) | set(codes))
            break
    else:
        receipts.append(record)
    atomic(sidecar, canonical(receipts), private=True)
    lesson_paths.register(paths, db, name, payload, ref["share"], codes=codes)
    immutable(bounded(paths.public, name), payload)


def reconcile(paths, db, now, move, *, safety_only=False, keep=(), deadline=None):
    """Rename expired or revoked packs out of both live and paused origins."""
    withdrawn = bounded(paths.private, "withdrawn")
    pending = sorted(withdrawn.glob(f"move-*/{DIRECTORY}/*.json")) if not safety_only else []
    private = bounded(paths.private, "lessons")
    for item in sorted(private.glob("*.voice.json")):
        if deadline and monotonic() > deadline:
            raise TimeoutError("Inline Lesson withdrawal budget exceeded.")
        stem = item.name.removesuffix(".voice.json")
        receipts = json.loads(_path(paths, stem).read_bytes())
        keep_pack = stem in keep
        for ref in receipts:
            if safety_removed(db, ref):
                move(paths, ref["shelf"])
            elif not shares.revoked(db, ("kid", ref["kid"]), lock=True) and (
                (not shares.revoked(db, ("share", ref["share"]), lock=True) and ref["expires"] > iso(now))
                or any(_live_code(db, ref, code) for code in ref["codes"])
            ):
                keep_pack = True
        if not keep_pack:
            move(paths, f"{DIRECTORY}/{stem}.json")
    if safety_only or recovery.active(paths):
        return
    # Kill-tool batches and legal-hold batches have independent retention.
    for item in pending:
        item = bounded(withdrawn, item.relative_to(withdrawn).as_posix())
        batch = item.parents[2]
        held = bounded(paths.control, f"legal-hold/{item.stem}").exists()
        if not held:
            item.unlink(missing_ok=True)
            for directory in (item.parent, item.parent.parent, batch):
                if not any(directory.iterdir()):
                    directory.rmdir()
