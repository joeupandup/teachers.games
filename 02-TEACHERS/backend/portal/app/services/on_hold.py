"""A game that waits for a decision is nowhere on the website (the owner, 28 Dec 2026).

Every public page already shows only games whose status is 'published', and every new hold takes its game out of
that status at once. This module does the same for games that were already public: with an open copyright check, or
with a link that nobody has approved. It runs each time the website starts, moves only what must move, and writes
each move into audit_events, so nothing disappears without a trace. "Let it through" and "Approve link" put a game
back where it was.
"""
from .. import config
from ..db import execute, fetchall
from . import copyright_check, link_review, publication_queue
from .auth_service import audit
from .creations import EXTERNAL_RUNTIMES
from .security import iso


def settle(db):
    """Take every held game off the website. Returns the ids of the games that moved."""
    if not config.CLEAN_INSTANCE:
        return []
    reasons = {}
    for check in fetchall(db, """SELECT c.id, c.game_id, c.level FROM copyright_checks c JOIN games g ON g.id=c.game_id
                                 WHERE c.state='open' AND g.status='published' ORDER BY c.id"""):
        if copyright_check.holds(check["level"]):
            # The game was public, so that is what it goes back to when staff let it through.
            execute(db, "UPDATE copyright_checks SET wanted_status='published' WHERE id=?", (check["id"],))
            reasons.setdefault(check["game_id"], []).append("copyright_check")
    links = fetchall(db, """SELECT g.id, g.owner_id, g.public_id, g.current_version, v.id AS version_id,
                                   v.runtime_type, v.external_url
                            FROM games g JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
                            WHERE g.status='published' AND v.runtime_type IN (?,?)""", tuple(sorted(EXTERNAL_RUNTIMES)))
    for game_id in link_review.pending_game_ids(db, links):
        reasons.setdefault(game_id, []).append("link_review")
    moved = []
    for game_id in sorted(reasons):
        if execute(db, "UPDATE games SET status='pending_review', updated_at=? WHERE id=? AND status='published'",
                   (iso(), game_id)).rowcount:
            publication_queue.withdraw(db, game_id, "game_status")
            audit(db, None, "game.hold", "game", str(game_id), {"previous": "published", "reasons": reasons[game_id]})
            moved.append(game_id)
    return moved
