"""Native fit uses the declaration for a public game’s current trusted version."""
from ...db import fetchall
from .. import game_lesson_ready
from ..members_only import members_only_ids


def trusted_games(db, slug=None):
    parameters = (slug,) if slug else ()
    by_slug = " AND g.slug=?" if slug else ""
    rows = fetchall(db, """SELECT g.id AS game_id,g.slug,v.validation_json
        FROM games g JOIN users u ON u.id=g.owner_id AND u.status='active'
        JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
        JOIN lesson_trust t ON t.game_version_id=v.id
        WHERE g.status='published' AND g.creation_type='game'""" + by_slug, parameters)
    locked = members_only_ids(db, [row["game_id"] for row in rows])
    return {row["slug"]: declaration for row in rows
            if row["game_id"] not in locked and (declaration := game_lesson_ready.declaration(row))
            and isinstance(declaration.get("plays"), list)}


def fits(lesson, block):
    return any(game_lesson_ready.native_count(lesson, play) >= play["min"] for play in block["plays"])
