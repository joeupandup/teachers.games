"""Lesson moments (the owner's proposal, 7 Nov 2026).

Creators tick the moments of a lesson their game suits when they publish or edit it: a warm-up, a review,
a team game, or getting the class moving. The home page then offers one-tap quick starts for each moment
(empty ones stay hidden), and the Games page can be filtered by moment.

The ticks live in game_moments (migration 20), one row per game and moment. Only published games count
towards the quick starts, by the same rules as the catalogue. Deleting a game removes its rows here;
scripts/rollback_moments_table.py reverses the migration.
"""
from ..db import execute, fetchall

MOMENTS = ("warmup", "review", "team", "moving")


def read(form):
    """The moments ticked in a submitted form, in their fixed order; anything else is ignored."""
    chosen = set(form.getlist("moments")) if hasattr(form, "getlist") else set()
    return [moment for moment in MOMENTS if moment in chosen]


def save(db, game_id, moments):
    """Replace a game's moments with these (already checked against MOMENTS)."""
    execute(db, "DELETE FROM game_moments WHERE game_id = ?", (int(game_id),))
    for moment in MOMENTS:
        if moment in moments:
            execute(db, "INSERT INTO game_moments (game_id, moment) VALUES (?, ?)", (int(game_id), moment))


def for_game(db, game_id):
    found = {row["moment"] for row in fetchall(db, "SELECT moment FROM game_moments WHERE game_id = ?",
                                                (int(game_id),))}
    return [moment for moment in MOMENTS if moment in found]


def counts(db):
    """How many published games suit each moment, by the catalogue's own visibility rules."""
    from .catalogue import conditions
    base, args = conditions({})
    rows = fetchall(db, "SELECT gm.moment, COUNT(*) AS c FROM game_moments gm WHERE gm.game_id IN (SELECT g.id "
                    + base + ") GROUP BY gm.moment", args)
    found = {row["moment"]: int(row["c"]) for row in rows}
    return {moment: found.get(moment, 0) for moment in MOMENTS}


def delete_for_game(db, game_id):
    execute(db, "DELETE FROM game_moments WHERE game_id = ?", (int(game_id),))
