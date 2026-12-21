"""An edit is a new capture request even when the immutable version is unchanged.

Write the request inside the save transaction. The private worker receipts use
the same generation so that a failed save, a rollback or two saves in one
second cannot accidentally validate the wrong picture or play report.
"""
import secrets

from .. import config
from ..db import execute, fetchall, fetchone
from .security import iso

PREFIX = "game-edit:"


def mark(db, game_id, owner, version):
    if not config.CLEAN_INSTANCE:
        return
    key = PREFIX + str(int(game_id))
    revision = secrets.token_bytes(16)
    execute(db, "DELETE FROM publication_state WHERE state_key=?", (key,))
    execute(db, "INSERT INTO publication_state(state_key,value_bytes,issued_at) VALUES (?,?,?)",
            (key, revision, iso()))
    # Record the intention in the request. Resolve supported hosted versions
    # and teacher access only after the surrounding transaction commits.
    from .bench_jobs import note_version
    note_version(owner, game_id, version, revision.hex(), db=db)


def current(db, game_id):
    if not config.CLEAN_INSTANCE:
        return ""
    item = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?",
                    (PREFIX + str(int(game_id)),))
    return bytes(item["value_bytes"]).hex() if item else ""


def attach(db, rows):
    """One indexed lookup per batch, including when the Well spans many rooms."""
    rows = [dict(row) for row in rows]
    keys = [PREFIX + str(row["id"]) for row in rows]
    tokens = {}
    if config.CLEAN_INSTANCE:
        for start in range(0, len(keys), 400):
            batch = keys[start:start+400]
            params = ",".join("?" for _ in batch)
            for item in fetchall(db, "SELECT state_key,value_bytes FROM publication_state "
                                 f"WHERE state_key IN ({params})", batch):
                tokens[item["state_key"]] = bytes(item["value_bytes"]).hex()
    for row, key in zip(rows, keys):
        row["game_revision"] = tokens.get(key, "")
    return rows
