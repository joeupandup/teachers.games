"""Private case study proposals. The original stays untouched until its creator publishes."""
import hashlib
import json

from .. import config
from ..db import execute, fetchone
from . import copyright_check, members_only, paper
from .auth_service import audit
from .publication.control import require_game
from .security import iso


def _key(game):
    return f"paper-review:{game['id']}:{game['current_version']}:{game['status_serial']}"


def _source(db, game):
    if (not config.CLEAN_INSTANCE or not game or game["status"] != "published"
            or game["creation_type"] != "question_set"):
        return None
    require_game(db, game_id=game["id"])
    row = fetchone(db, """SELECT v.id,v.external_url FROM game_versions v
        JOIN users u ON u.id=? WHERE v.game_id=? AND v.version_number=?
        AND v.runtime_type='external_launch' AND u.status='active' AND u.email_verified_at IS NOT NULL""",
        (game["owner_id"], game["id"], game["current_version"]))
    if (not row or not row["external_url"] or copyright_check.active_ban(db, game["id"])
            or copyright_check.open_check(db, game["id"]) or members_only.in_carousel(db, game["id"])):
        return None
    # Invalidate an invitation after any change to the work being replaced, including metadata edits.
    identity = [game[k] for k in ("public_id", "slug", "owner_id", "licence_id", "title", "summary",
                                   "description", "language_focus", "learning_objective", "updated_at")]
    identity.extend((row["id"], row["external_url"]))
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def propose(db, game_id, fields, actor_id):
    """Caller holds the game write lock. This does not grant rights or change the public version."""
    if not fetchone(db, "SELECT id FROM users WHERE id=? AND role='admin' AND status='active'", (actor_id,)):
        return False
    game = fetchone(db, "SELECT * FROM games WHERE id=?", (game_id,))
    source = _source(db, game)
    if (not source or set(fields) != set(paper.KEYS) or not all(isinstance(v, str) for v in fields.values())
            or fields["activity_format"] != "case_study" or fields["title"] != game["title"]
            or paper.errors(fields, publishing=True)):
        return False
    key = _key(game)
    if fetchone(db, "SELECT 1 AS found FROM publication_state WHERE state_key=?", (key,)):
        return False
    proposal = json.dumps({"source": source, "fields": fields}, ensure_ascii=False).encode()
    execute(db, "INSERT INTO publication_state(state_key,value_bytes,issued_at) VALUES (?,?,?)",
            (key, proposal, iso()))
    audit(db, actor_id, "paper.case_proposed", "game", str(game_id), {"version": game["current_version"]})
    return True


def current(db, game):
    """For the authenticated owner or the private notice sender only."""
    if not config.CLEAN_INSTANCE or game["creation_type"] != "question_set" or game["status"] != "published":
        return None
    row = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?", (_key(game),))
    if not row:
        return None
    data = json.loads(row["value_bytes"])
    if data["source"] and data["source"] == _source(db, game):
        return data["fields"]
    return None


def accepted(db, game, new_version):
    execute(db, "DELETE FROM publication_state WHERE state_key=?", (_key(game),))
    audit(db, game["owner_id"], "paper.case_accepted", "game", str(game["id"]),
          {"original_version": game["current_version"], "version": new_version})
