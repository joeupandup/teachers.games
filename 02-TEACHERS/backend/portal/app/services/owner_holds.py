"""A suspended teacher's games leave the site, and come back when the account is reinstated (D94, 26 Nov 2026).

Every public surface already shows only games whose status is 'published', so suspending an account moves its
published games to 'unpublished' and records each one in game_owner_holds. Reinstating the account puts back
exactly those games, and only while staff have not changed them in the meantime.
"""
from ..db import execute, fetchall
from . import publication_queue
from .security import iso


def hide_games(db, user_id):
    """Take down every published game of a suspended account. Returns how many were taken down."""
    now = iso()
    rows = fetchall(db, "SELECT id FROM games WHERE owner_id=? AND status='published'", (user_id,))
    for row in rows:
        execute(db, "UPDATE games SET status='unpublished', updated_at=? WHERE id=? AND status='published'",
                (now, row["id"]))
        publication_queue.withdraw(db, row["id"], "owner_status")
        execute(db, "DELETE FROM game_owner_holds WHERE game_id=?", (row["id"],))
        execute(db, "INSERT INTO game_owner_holds (game_id, user_id, held_at) VALUES (?,?,?)",
                (row["id"], user_id, now))
    return len(rows)


def restore_games(db, user_id):
    """Put back the games a suspension took down, unless staff changed them since. Returns how many came back."""
    from . import link_review
    now = iso()
    restored = 0
    for row in fetchall(db, """SELECT h.game_id, gm.status, gm.current_version FROM game_owner_holds h
                               JOIN games gm ON gm.id=h.game_id AND gm.owner_id=h.user_id
                               WHERE h.user_id=?""", (user_id,)):
        if row["status"] == "unpublished":
            # Account reinstatement is not a review of the current destination.
            pending = link_review.needs_review(db, row["game_id"], row["current_version"])
            target = "pending_review" if pending else "published"
            changed = execute(db, """UPDATE games SET status=?, updated_at=?
                        WHERE id=? AND status='unpublished' AND current_version=?""",
                    (target, now, row["game_id"], row["current_version"]))
            # Any board listing was withdrawn with the suspension; it is approved again only through review.
            publication_queue.withdraw(db, row["game_id"], "owner_status")
            if not pending and changed.rowcount == 1:
                restored += 1
    execute(db, "DELETE FROM game_owner_holds WHERE user_id=?", (user_id,))
    return restored


def held_game_ids(db, user_id=None):
    """Games currently taken down by an account suspension (for the admin list)."""
    if user_id is None:
        return {row["game_id"] for row in fetchall(db, "SELECT game_id FROM game_owner_holds")}
    return {row["game_id"] for row in fetchall(db, "SELECT game_id FROM game_owner_holds WHERE user_id=?",
                                               (user_id,))}


def forget_game(db, game_id):
    """A deleted game leaves no hold behind."""
    execute(db, "DELETE FROM game_owner_holds WHERE game_id=?", (game_id,))
