"""Compact revocations only where a retired seal key proves coverage."""
from collections import defaultdict
import json
import os

from ...db import fetchall, fetchone
from .. import lesson_sharing as shares
from ..publication_inventory import canonical
from ..security import iso
from .files import PublicationError


OVERFLOW = "lesson-revocations-overflow"


class SealRotationDeferred(PublicationError):
    """There is no generation slot in which to commit a re-sealed shelf."""


def covered_by_retired_key(db, rows, history=None):
    if history is None:
        history = defaultdict(set)
        for receipt in fetchall(db, "SELECT DISTINCT share_id,lesson_key,kid FROM lesson_seal_log"):
            history["share", receipt["share_id"]].add(receipt["kid"])
            history["key", receipt["lesson_key"]].add(receipt["kid"])
        for code in fetchall(db, "SELECT code,share_id,lesson_key FROM lesson_codes WHERE revoked_on IS NOT NULL"):
            history["code", code["code"]].update(history["share", code["share_id"]])
    retired = {target for kind, target in rows if kind == "kid"}
    return {pair: date for pair, date in rows.items()
            if pair[0] == "kid" or not history[pair] or not history[pair] <= retired}, history


def active_kid(db):
    row = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key='lesson-seal-active'")
    if row:
        return json.loads(row["value_bytes"])
    configured = shares._configured_signer(False)
    if configured:
        return configured[0]
    kid = os.environ.get("LESSON_SIGNING_KID", "")
    return kid if shares.KEY_ID.fullmatch(kid) else None


def successor(db, kid):
    candidate = shares._configured_signer(False, successor=True)
    if not candidate or candidate[0] == kid or shares.revoked(db, ("kid", candidate[0])):
        return None
    configured = shares._configured_signer(False)
    if configured and candidate[1].public_key_bytes == getattr(configured[1], "public_key_bytes", None):
        return None
    return candidate


def _set_active(db, kid):
    db.execute("DELETE FROM publication_state WHERE state_key='lesson-seal-active'")
    db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES ('lesson-seal-active',?)",
               (canonical(kid),))


def resume_if_staged(db, conditions):
    kid = active_kid(db)
    if kid and shares.revoked(db, ("kid", kid)) and (next_key := successor(db, kid)):
        _set_active(db, next_key[0])
        conditions.add("lesson-seal-key-rotated")


def trim(rows, conditions):
    cap = shares.REVOCATION_CAP
    base_size = len(canonical(shares._revocations({})))
    size = base_size
    kept = {}
    ordered = sorted(rows.items(), key=lambda row: (row[1], row[0][0] == "kid", row[0]), reverse=True)
    for pair, date in ordered:
        entry_bytes = len(canonical(shares._revocations({pair: date}))) - base_size
        if size + entry_bytes + bool(kept) > cap:
            break
        size += entry_bytes + bool(kept)
        kept[pair] = date
    if len(kept) < len(rows):
        conditions.add(f"lesson-revocations-trimmed:{len(rows) - len(kept)}")
    return shares._revocations(kept)


def retire(db, rows, history, now, conditions):
    kid = active_kid(db)
    if kid and not shares.revoked(db, ("kid", kid)):
        next_key = successor(db, kid)
        shares.revoke(db, "kid", kid)
        rows["kid", kid] = iso(now)
        _set_active(db, next_key[0] if next_key else kid)
        conditions.add("lesson-seal-key-rotated" if next_key else "lesson-seal-key-withdrawn")
    retained, _ = covered_by_retired_key(db, rows, history)
    document = trim(retained, conditions)
    if len(document["entries"]) < len(retained):
        db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)",
                   (OVERFLOW, canonical(True)))
    return document
