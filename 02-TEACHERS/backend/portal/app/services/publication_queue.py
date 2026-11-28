"""The private revision ledger and moderation operations for board listings."""
import json
import secrets
from datetime import timedelta
from pathlib import Path

from flask import current_app, g, has_app_context, has_request_context
from PIL import Image

from .. import config
from ..db import fetchall, fetchone
from ..storage_paths import StoragePathError, resolve_under_game
from . import lesson_moments
from .auth_service import audit
from .creations import external_runtime
from .creation_metadata import age_fields
from .avatars import photo_path
from .publication_inventory import contact_review_files, InventoryError, canonical, digest, image_derivative, inspect
from .security import iso, parse_iso, utcnow

CANDIDATES = """FROM games g JOIN users u ON u.id=g.owner_id
    JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
    WHERE g.status='published' AND u.status='active' AND g.creation_type='game'
      AND v.html_path IS NOT NULL AND v.html_path<>''
      AND NOT EXISTS (SELECT 1 FROM game_carousel c WHERE c.game_id=g.id)"""
TUPLE = ("game_id", "version_number", "release_digest", "metadata_sha256",
         "card_image_sha256", "search_terms_sha256", "creator_card_sha256")
FROZEN = (*TUPLE, "metadata_bytes", "manifest_bytes", "terms_bytes", "creator_card_bytes",
          "picture_bytes", "avatar_bytes", "inventory_bytes")


def write_lock(db):
    if getattr(db, "dialect_name", "sqlite") != "mysql":
        db.execute("BEGIN IMMEDIATE")
        return ""
    return " FOR UPDATE"


def owner_account(user_id):
    owner = (current_app.config.get("PUBLICATION_OWNER_ID") if has_app_context()
             else config.PUBLICATION_OWNER_ID)
    return user_id == owner


def trusted(db, user_id):
    return owner_account(user_id) or bool(fetchone(
        db, "SELECT state_key FROM publication_state WHERE state_key=?", (f"trusted-uploader:{user_id}",)
    ))


def outbox(db, kind, game_id, reason, release=None):
    if config.CLEAN_INSTANCE:
        return
    event = db.execute("""INSERT INTO publication_outbox(kind,target_id,release_digest,reason,created_at)
                  VALUES(?,?,?,?,?)""", (kind, str(game_id), release, reason, iso()))
    if has_request_context() and kind in {"withdraw", "purge", "creator_card"}:
        g.setdefault("publication_events", set()).add(event.lastrowid)


def withdraw(db, game_id, cause, *, force=False):
    listing = fetchone(db, "SELECT * FROM catalogue_listings WHERE game_id=?", (game_id,))
    if not listing and not force:
        return
    if listing:
        active = [key for key in (listing["listed_sha256"], listing["approved_sha256"]) if key]
        releases = {row["release_digest"] for key in active if (row := fetchone(
            db, "SELECT release_digest FROM publication_revisions WHERE revision_sha256=?", (key,)
        ))}
    else:
        releases = set()
    for release in sorted(releases) or [None]:
        outbox(db, "withdraw", game_id, cause, release)
    if listing:
        db.execute("DELETE FROM publication_state WHERE state_key=?", (f"render:{game_id}",))
        db.execute("DELETE FROM publication_state WHERE state_key=?", (f"grace:{game_id}",))
        db.execute("""UPDATE catalogue_listings SET
            state=CASE WHEN state='blocked' THEN state ELSE 'withdrawn' END,
            pending_sha256=NULL, approved_sha256=NULL, listed_sha256=NULL, render_status=NULL
            WHERE game_id=?""", (game_id,))


def game_context(db, game_id, lock=""):
    return fetchone(db, """SELECT g.*, u.status owner_status, u.status_serial owner_serial,
            u.username, u.display_name, u.avatar_path, l.slug licence_slug
        FROM games g JOIN users u ON u.id=g.owner_id JOIN licences l ON l.id=g.licence_id
        WHERE g.id=?""" + lock, (game_id,))


def eligible_version(db, game):
    if (not game or game["status"] != "published" or game["owner_status"] != "active"
            or game["creation_type"] != "game"
            or fetchone(db, "SELECT 1 FROM game_carousel WHERE game_id=?", (game["id"],))):
        return None
    version = fetchone(db, "SELECT * FROM game_versions WHERE game_id=? AND version_number=?",
                       (game["id"], game["current_version"]))
    return version if version and version["html_path"] and not external_runtime(version) else None


def _metadata(db, game, content_languages):
    age = game["age_band"]
    bounds = age_fields(age)
    label = game["classroom_mode"]
    code = {"Whole Class (One Player)": "whole_class", "Teams": "teams",
            "Hybrid Movement": "hybrid_movement"}.get(label, "other")
    categories = fetchall(db, """SELECT c.slug FROM categories c JOIN game_categories gc ON gc.category_id=c.id
        WHERE gc.game_id=?""", (game["id"],))
    return {
        **{key: game[key] for key in ("slug", "title", "summary", "description",
                                    "learning_objective", "creation_type", "language_focus",
                                    "made_with", "licence_slug")},
        "classroom_mode": {"code": code, "label": label} if label else None,
        "format": "cbg-listing-metadata/1", "game_id": game["id"], "access": "public",
        "content_languages": content_languages, "remix_of_game_id": game["parent_game_id"],
        "category_slugs": sorted({row["slug"] for row in categories}),
        "lesson_moments": sorted(lesson_moments.for_game(db, game["id"])),
        "age": ({"min": int(bounds["age_min"]) if bounds["age_min"] else None,
                 "max": int(bounds["age_max"]) if bounds["age_max"] else None, "label": age} if age else None),
    }


def freeze(db, game, version, extensions):
    blocked = {row["sha256"] for row in fetchall(db, "SELECT sha256 FROM blocked_file_hashes")}
    manifest, inventory, terms, remote, flags = inspect(
        game, version, blocked, extensions)
    validation = json.loads(version["validation_json"] or "{}")
    if not isinstance(validation, dict):
        raise InventoryError("Invalid version validation record.")
    languages = validation.get("content_languages", [])
    if not isinstance(languages, list) or not all(isinstance(value, str) for value in languages):
        raise InventoryError("Invalid content languages.")
    meta = _metadata(db, game, sorted(set(languages)))
    picture = None
    if game["thumbnail_path"]:
        picture = image_derivative(resolve_under_game(game["thumbnail_path"], game["public_id"]))
    avatar = None
    if game["avatar_path"]:
        avatar = image_derivative(photo_path(game["owner_id"], Path(game["avatar_path"]).name), avatar=True)
    card = {"format": "cbg-creator-card/1", "handle": game["username"],
            "display_name": game["display_name"] or game["username"],
            "avatar_sha256": digest(avatar) if avatar else None}
    terms_document = {"format": "cbg-search-terms/1", "game_id": game["id"], "terms": terms}
    revisions = {
        "game_id": game["id"], "version_number": version["version_number"],
        "metadata_bytes": canonical(meta), "manifest_bytes": canonical(manifest),
        "terms_bytes": canonical(terms_document), "creator_card_bytes": canonical(card),
        "picture_bytes": picture, "avatar_bytes": avatar,
        "inventory_bytes": canonical({"files": inventory, "static_origins": remote,
                                      "flags": flags}),
    }
    for field, key in (("metadata_bytes", "metadata_sha256"), ("manifest_bytes", "release_digest"),
                       ("terms_bytes", "search_terms_sha256"), ("creator_card_bytes", "creator_card_sha256"),
                       ("picture_bytes", "card_image_sha256")):
        revisions[key] = digest(revisions[field]) if revisions[field] is not None else None
    fields = {key: revisions[key] for key in TUPLE}
    # Include staff-visible evidence in the review identity, even when it is absent from the public tuple.
    revisions["revision_sha256"] = digest(canonical([fields, digest(revisions["inventory_bytes"])]))
    return revisions


def persist_revision(db, revision):
    key = revision["revision_sha256"]
    if not fetchone(db, "SELECT 1 FROM publication_revisions WHERE revision_sha256=?", (key,)):
        columns = ("revision_sha256", *FROZEN, "created_at")
        values = (key, *(revision[name] for name in FROZEN), iso())
        db.execute(f"INSERT INTO publication_revisions({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", values)


def review_listing(game, revision, stored):
    """Project what the editor can decide without writing the listing or outbox."""
    row = dict(stored) if stored else {"state": "pending", "approved_sha256": None,
        "listed_sha256": None, "pending_sha256": None, "release_digest": None}
    if stored and (row["approved_sha256"] or row["listed_sha256"]) and (
        row["game_status_serial"], row["owner_status_serial"]
    ) != (game["status_serial"], game["owner_serial"]):
        row.update(state="withdrawn", approved_sha256=None, listed_sha256=None, pending_sha256=None)
    if row["state"] != "blocked":
        key = revision["revision_sha256"]
        pending = None if key in (row["approved_sha256"], row["listed_sha256"]) else key
        if pending and pending != row["pending_sha256"]:
            row["state"] = "pending"
        row["pending_sha256"] = pending
    return row


def sync_pending(db, game, revision):
    game_id = game["id"]
    listing = fetchone(db, "SELECT * FROM catalogue_listings WHERE game_id=?", (game_id,))
    if listing and (listing["approved_sha256"] or listing["listed_sha256"]) and (
            listing["game_status_serial"], listing["owner_status_serial"]
    ) != (game["status_serial"], game["owner_serial"]):
        withdraw(db, game_id, "status_serial")
        listing = fetchone(db, "SELECT * FROM catalogue_listings WHERE game_id=?", (game_id,))

    key = revision["revision_sha256"]
    persist_revision(db, revision)
    if listing is None:
        db.execute("INSERT INTO catalogue_listings(game_id,state,pending_sha256) VALUES (?,'pending',?)", (game_id, key))
    elif listing["state"] != "blocked":
        pending = None if key in (listing["approved_sha256"], listing["listed_sha256"]) else key
        if pending != listing["pending_sha256"] or listing["state"] == "withdrawn":
            db.execute("""UPDATE catalogue_listings SET pending_sha256=?,
                state=CASE WHEN ? IS NULL THEN state ELSE 'pending' END WHERE game_id=?""",
                       (pending, pending, game_id))
    listing = fetchone(db, "SELECT * FROM catalogue_listings WHERE game_id=?", (game_id,))
    # Keep the previous public revision and the in-flight approval until the publisher
    # has reconciled it. An open revision report also pins its evidence.
    if listing["state"] != "blocked":
        grace = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?", (f"grace:{game_id}",))
        retained = json.loads(grace["value_bytes"])["release"] if grace else None
        db.execute("""DELETE FROM publication_revisions WHERE game_id=? AND revision_sha256<>?
          AND revision_sha256<>COALESCE(?,'') AND revision_sha256<>COALESCE(?,'')
          AND release_digest<>COALESCE(?,'')
          AND release_digest NOT IN (SELECT release_digest FROM reports WHERE game_id=? AND release_digest IS NOT NULL
                                       AND status IN ('open','reviewing'))
          AND release_digest NOT IN (SELECT SUBSTR(state_key,12) FROM publication_state WHERE state_key LIKE 'legal-hold:%')""",
                   (game_id, key, listing["approved_sha256"], listing["listed_sha256"], retained, game_id))
    return listing


def review_identity(db, game, revision, listing, reviewer_id):
    event = fetchone(db, "SELECT MAX(id) AS id FROM publication_outbox WHERE target_id=?",
                     (str(game["id"]),))
    return [reviewer_id, revision["revision_sha256"], game["status_serial"], game["owner_serial"],
            listing["state"], listing["pending_sha256"], listing["approved_sha256"], listing["listed_sha256"], event["id"]]


def approve(db, game, revision, actor_id, remove_previous, interaction, *, contact_files=()):
    expected = contact_review_files(json.loads(revision["inventory_bytes"]))
    if sorted(contact_files) != expected:
        raise InventoryError("Review every flagged file before approving.")
    key = f"approval-time:{game['id']}"
    previous = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?", (key,))
    listing = fetchone(db, "SELECT approved_at FROM catalogue_listings WHERE game_id=?", (game["id"],))
    last = [parse_iso(value) for value in (
        json.loads(previous["value_bytes"]) if previous else None, listing["approved_at"]
    ) if value]
    approved_at = iso(max(utcnow(), max(last) + timedelta(seconds=1)) if last else utcnow())
    db.execute("DELETE FROM publication_state WHERE state_key=?", (key,))
    db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)", (key, canonical(approved_at)))
    parameters = (revision["revision_sha256"], *(revision[key] for key in TUPLE[1:]),
                  game["status_serial"], game["owner_serial"], actor_id, approved_at, int(remove_previous), game["id"])
    db.execute("""UPDATE catalogue_listings SET state='approved', pending_sha256=NULL, approved_sha256=?,
        version_number=?,release_digest=?,metadata_sha256=?,card_image_sha256=?,search_terms_sha256=?,
        creator_card_sha256=?,game_status_serial=?,owner_status_serial=?,decided_by=?,approved_at=?,
        render_status='pending',remove_previous=? WHERE game_id=?""", parameters)
    key = f"render:{game['id']}"
    db.execute("DELETE FROM publication_state WHERE state_key=?", (key,))
    db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)", (key, canonical({"job_id": secrets.token_hex(16), "actions": interaction,
                                   "contact_files": expected})))
    outbox(db, "render", game["id"], "approval", revision["release_digest"])
    audit(db, actor_id, "publication.approve", "game", str(game["id"]),
          {"revision": revision["revision_sha256"], "owner_self_approval": actor_id == game["owner_id"],
           "contact_files_reviewed": expected})


def render_result(db, game_id, revision_sha256, job_id, passed, *, board_facts=None, inner_frames=()):
    """Trusted worker hook inside a publication lock and a database write transaction.

    The worker takes the failed tree out of service before calling this hook.
    """
    game = game_context(db, game_id, " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else "")
    listing = fetchone(db, "SELECT * FROM catalogue_listings WHERE game_id=?", (game_id,))
    job = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?", (f"render:{game_id}",))
    details = json.loads(job["value_bytes"]) if job else {}
    if (not game or not listing or listing["render_status"] != "pending"
            or not details or details["job_id"] != job_id
            or listing["approved_sha256"] != revision_sha256
            or not eligible_version(db, game)
            or not trusted(db, game["owner_id"])
            or (listing["game_status_serial"], listing["owner_status_serial"]) !=
               (game["status_serial"], game["owner_serial"])):
        return False
    if type(passed) is not bool:
        return False
    if passed:
        facts = board_facts if board_facts is not None else {"needs_3d": False, "reads": False, "own_pages": False}
        if set(facts) != {"needs_3d", "reads", "own_pages"} or any(type(value) is not bool for value in facts.values()):
            return False
        revision = fetchone(db, "SELECT manifest_bytes FROM publication_revisions WHERE revision_sha256=?",
                            (revision_sha256,))
        expected = [item["path"] for item in json.loads(revision["manifest_bytes"])["files"]
                    if item["path"].startswith("inner/") and Path(item["path"]).suffix.lower() in {".html", ".htm"}]
        if not isinstance(inner_frames, (list, tuple)) or list(inner_frames) != expected:
            return False
        proof = {"observed_at": iso(max(utcnow(), parse_iso(listing["approved_at"]))),
                 "approved_at": listing["approved_at"], "board": facts,
                 "remote_origins": [], "inner_frames": expected, "contact_files": details.get("contact_files", [])}
        key = f"render-proof:{revision_sha256}"
        db.execute("DELETE FROM publication_state WHERE state_key=?", (key,))
        db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)",
                   (key, canonical(proof)))
        db.execute("UPDATE catalogue_listings SET render_status='passed' WHERE game_id=?", (game_id,))
    else:
        db.execute("""UPDATE catalogue_listings SET state='pending',
            pending_sha256=COALESCE(pending_sha256, approved_sha256), approved_sha256=NULL,
            render_status='failed' WHERE game_id=?""", (game_id,))
    return True


def block(db, game, revision, actor_id, reason, quarantine):
    for member in json.loads(revision["manifest_bytes"])["files"]:
        db.execute("INSERT OR IGNORE INTO blocked_file_hashes(sha256,blocked_at) VALUES (?,?)", (member["sha256"], iso()))
    if quarantine:
        db.execute("UPDATE games SET status='quarantined',updated_at=? WHERE id=?", (iso(), game["id"]))
    withdraw(db, game["id"], "moderator_block")
    db.execute("UPDATE catalogue_listings SET state='blocked',decided_by=? WHERE game_id=?", (actor_id, game["id"]))
    audit(db, actor_id, "publication.block", "game", str(game["id"]),
          {"revision": revision["revision_sha256"], "reason": reason, "quarantine": quarantine})


REVIEW_ERRORS = (InventoryError, StoragePathError, OSError, ValueError, Image.DecompressionBombError)
