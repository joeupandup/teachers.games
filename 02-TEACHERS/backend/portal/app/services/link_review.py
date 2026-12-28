"""Teachers.games external destinations. Never resolve or request a submitted URL.

A provider label is for display only. Only a published-project address or an
explicit decision on this immutable version permits automatic publication.
"""
import hashlib
from urllib.parse import urlsplit

from .. import config
from ..db import execute, fetchall, fetchone
from . import link_services
from .creations import EXTERNAL_RUNTIMES, public_creation_url
from .security import iso

PREFIX = "external-link:"


def published_project(url):
    """True for the address of a finished game at a service we know (link_services.py). All others wait for review."""
    try:
        return link_services.published(public_creation_url(url)) is not None
    except ValueError:
        return False


def _key(row):
    return f"{PREFIX}{row['game_id']}:{row['id']}"


def _identity(row):
    payload = "\n".join(str(row[key]) for key in
                        ("owner_id", "public_id", "version_number", "runtime_type", "external_url"))
    return hashlib.sha256(payload.encode("utf-8")).digest()


def _version(db, game_id, number):
    return fetchone(db, """SELECT v.id,v.game_id,v.version_number,v.runtime_type,v.external_url,
                      gm.owner_id,gm.public_id FROM game_versions v JOIN games gm ON gm.id=v.game_id
                      WHERE v.game_id=? AND v.version_number=COALESCE(?,gm.current_version)""", (game_id, number))


def needs_review(db, game_id, version_number=None):
    if not config.CLEAN_INSTANCE:
        return False
    row = _version(db, game_id, version_number)
    if not row:
        # Never make an unidentifiable version public via a fallback to the latest upload.
        return True
    if row["runtime_type"] not in EXTERNAL_RUNTIMES or published_project(row["external_url"]):
        return False
    decision = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?", (_key(row),))
    return not decision or decision["value_bytes"] != _identity(row)


def pending_game_ids(db, versions):
    """Validate current-version links in bulk without one query per private domain."""
    if not config.CLEAN_INSTANCE:
        return set()
    pending = {}
    for game in versions:
        if game["runtime_type"] in EXTERNAL_RUNTIMES and not published_project(game["external_url"]):
            row = dict(game, game_id=game["id"], id=game["version_id"], version_number=game["current_version"])
            pending[_key(row)] = row
    keys = list(pending)
    for start in range(0, len(keys), 400):
        batch = keys[start:start+400]
        placeholders = ",".join("?" for _ in batch)
        for decision in fetchall(db, "SELECT state_key,value_bytes FROM publication_state "
                                 f"WHERE state_key IN ({placeholders})", batch):
            key = decision["state_key"]
            if key in pending and decision["value_bytes"] == _identity(pending[key]):
                del pending[key]
    return {item["game_id"] for item in pending.values()}


def approve(db, game_id):
    """Caller has verified the administrator, locked the game and checked the submitted version."""
    row = _version(db, game_id, None)
    if not row or row["runtime_type"] not in EXTERNAL_RUNTIMES:
        return False
    try:
        public_creation_url(row["external_url"])
    except ValueError:
        return False
    execute(db, "DELETE FROM publication_state WHERE state_key=?", (_key(row),))
    execute(db, "INSERT INTO publication_state(state_key,value_bytes,issued_at) VALUES (?,?,?)",
            (_key(row), _identity(row), iso()))
    return True


def waiting(db):
    """Links that wait for staff, in the order of the queue.

    A link of an accepted service needs no review. When its game waits all the same (it was sent in before the
    service was accepted, or this site publishes only after review), it is listed too, so nothing gets stuck.
    """
    if not config.CLEAN_INSTANCE:
        return {}
    rows = fetchall(db, """SELECT v.id,v.game_id,v.version_number,v.runtime_type,v.external_url,
                    g.public_id,g.owner_id,g.title,g.status,g.status_serial,g.current_version,
                    g.updated_at,g.published_at,u.username,
                    EXISTS(SELECT 1 FROM copyright_checks c WHERE c.game_id=g.id AND c.state='open') AS flagged
                FROM games g JOIN game_versions v ON g.id=v.game_id AND g.current_version=v.version_number
                JOIN users u ON u.id=g.owner_id
                WHERE g.status IN ('pending_review','published')
                AND v.runtime_type IN ('external_launch','external_embed')
                ORDER BY CASE WHEN g.status='pending_review' THEN 0 ELSE 1 END,g.updated_at DESC,g.id DESC""")
    if not rows:
        return {}
    decisions = {r["state_key"]: r["value_bytes"] for r in fetchall(
        db, "SELECT state_key,value_bytes FROM publication_state WHERE state_key LIKE ?", (PREFIX + "%",))}
    pending = {}
    for row in rows:
        if ((published_project(row["external_url"]) or decisions.get(_key(row)) == _identity(row))
                and (row["status"] == "published" or row["flagged"])):
            continue
        try:
            host = urlsplit(public_creation_url(row["external_url"])).hostname
        except ValueError:
            host = ""
        pending[row["game_id"]] = dict(row, host=host)
    return pending
