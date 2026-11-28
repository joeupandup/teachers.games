"""Who may play and copy which games (the owner's rules, 6 Nov 2026).

- Everyone can search, browse and play ordinary published games.
- Downloading or viewing the code of any game needs a free account (owners and staff keep their own access).
- The owner's Game carousel games (the games an admin put in the carousel for the Class Cup) stay listed for
  everyone, but only signed-in teachers can play them, and nobody except their owner and admins can
  download, view the code of or remix them.

The rule reads the game_carousel rows (migration 19): every published game with a row is members only,
whatever its kind, so nothing in the table is ever open by mistake. The admin switch lets only games of the
"game" kind that play on ClassBoard itself in (a game that opens on its creator's site cannot be kept for
signed-in teachers). A game that leaves the carousel is an ordinary published game again at once. This code
needs the table: a missing table is an error, never "no members-only games".
"""
from ..db import fetchall, fetchone

_MEMBERS_ONLY = """SELECT c.game_id FROM game_carousel c JOIN games g ON g.id = c.game_id
    WHERE g.status = 'published'"""


def is_members_only(db, game_id):
    """True for a published game an admin has put in the Game carousel."""
    if game_id is None:
        return False
    return fetchone(db, _MEMBERS_ONLY + " AND c.game_id = ?", (int(game_id),)) is not None


def in_carousel(db, game_id):
    """True for any game with a carousel row, whatever its status. Copying is decided by this, so a
    carousel game is never copyable while it is unpublished or waiting for review."""
    if game_id is None:
        return False
    return fetchone(db, "SELECT game_id FROM game_carousel WHERE game_id = ?", (int(game_id),)) is not None


def members_only_ids(db, game_ids):
    """The members-only games among these ids, in one query (for cards and lists)."""
    ids = sorted({int(game_id) for game_id in game_ids if game_id is not None})
    if not ids:
        return set()
    marks = ",".join("?" for _ in ids)
    return {row["game_id"] for row in fetchall(db, _MEMBERS_ONLY + " AND c.game_id IN (" + marks + ")", ids)}


def may_copy(user, game):
    """Only a members-only game's owner and admins may download it, read its code or remix it."""
    return bool(user) and (user.get("id") == game["owner_id"] or user.get("role") == "admin")
