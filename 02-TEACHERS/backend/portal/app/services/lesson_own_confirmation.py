"""One-use confirmation for server-only red marks in a private board send."""
import hashlib
import re
import secrets
from datetime import timedelta

from ..db import execute, fetchone
from ..vendor.rfc8785 import dumps
from .cartridge_store import CartridgeError
from .lesson_board import digest
from .security import iso, utcnow

TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def fingerprint(value):
    return hashlib.sha256(dumps(value)).hexdigest()


def create_table(db):
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if (
        getattr(db, "dialect_name", "sqlite") == "mysql"
    ) else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_pair_confirmations(
        token_hash CHAR(64) PRIMARY KEY,
        pair_hash CHAR(64) NOT NULL,
        selection_hash CHAR(64) NOT NULL,
        snapshot_hash CHAR(64) NOT NULL,
        expires_at VARCHAR(40) NOT NULL,
        consumed INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY(pair_hash) REFERENCES lesson_pairings(pair_hash) ON DELETE CASCADE
    ){tail}""")
    from ..migrations import _ensure_index
    _ensure_index(db, "lesson_pair_confirmations", "idx_pair_confirmations_expiry", "expires_at")
    _ensure_index(db, "lesson_pair_confirmations", "idx_pair_confirmations_pair", "pair_hash")


def challenge(db, pairing, selection, snapshot, marks):
    now = utcnow()
    execute(db, "DELETE FROM lesson_pair_confirmations WHERE expires_at<=?", (iso(now),))
    token = secrets.token_urlsafe(32)
    execute(db, """INSERT INTO lesson_pair_confirmations
        (token_hash,pair_hash,selection_hash,snapshot_hash,expires_at) VALUES(?,?,?,?,?)""",
        (digest(token), pairing["pair_hash"], selection, snapshot, iso(now + timedelta(minutes=10))))
    return {"confirm_own": token, "marks": marks}


def read(db, pairing, token, selection):
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        stale()
    receipt = fetchone(db, """SELECT token_hash, snapshot_hash, consumed FROM lesson_pair_confirmations
        WHERE token_hash=? AND pair_hash=? AND selection_hash=? AND expires_at>?""",
        (digest(token), pairing["pair_hash"], selection, iso()))
    if not receipt:
        stale()
    return receipt


def consume(db, receipt, snapshot):
    if receipt["snapshot_hash"] != snapshot:
        stale()
    execute(db, "UPDATE lesson_pair_confirmations SET consumed=1 WHERE token_hash=? AND consumed=0",
            (receipt["token_hash"],))


def stale():
    raise CartridgeError("This board confirmation has expired. Review the lesson again.", 409)
