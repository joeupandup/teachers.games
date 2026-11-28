"""Small, explainable metadata recommendations; never read uploaded packages."""
import re

from ..db import fetchall
from . import search_text

STOP = frozenset("a an and are at by for from game games in is it lesson of on or play teacher the their this to with your classroom english vocabulary practice learning students children maths mathematics phonics".split())


def words(row):
    value = " ".join(str(row[key] or "") for key in ("title", "language_focus", "learning_objective"))
    han = r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002ebef]"
    tokens = set()
    for word in re.findall(r"[^\W_]+", search_text.normalize(value)):
        for piece in re.split("(" + han + "+)", word):
            if re.fullmatch(han + "+", piece):
                tokens.update(piece[n:n+2] for n in range(len(piece)-1))
            elif len(piece) > 2:
                tokens.add(piece)
    return tokens - STOP - search_text.STOP_WORDS


def suggestions(db, game, select):
    # The category/subject prefilter bounds work as the catalogue grows. Topic
    # matches also use stored metadata, never a per-request package scan.
    from .copyright_check import not_quiet_sql
    quiet = " AND " + not_quiet_sql("gm")  # D94: flagged games are not suggested
    same = fetchall(db, select + """ WHERE gm.owner_id=? AND gm.id<>?
        AND gm.status='published' AND gm.creation_type='game' AND u.status='active'""" + quiet + """
        ORDER BY gm.published_at DESC,gm.id DESC LIMIT 8""", (game["owner_id"], game["id"]))
    candidates = fetchall(db, select + """ WHERE gm.id<>? AND gm.owner_id<>?
        AND gm.status='published' AND gm.creation_type='game' AND u.status='active'""" + quiet + """
        AND ((gm.language_focus<>'' AND LOWER(gm.language_focus)=LOWER(?)) OR EXISTS (
            SELECT 1 FROM game_categories ours JOIN game_categories theirs
            ON ours.category_id=theirs.category_id WHERE ours.game_id=? AND theirs.game_id=gm.id))
        ORDER BY gm.published_at DESC,gm.id DESC LIMIT 200""",
        (game["id"], game["owner_id"], game["language_focus"], game["id"]))
    category_map = {}
    for row in fetchall(db, "SELECT game_id,category_id FROM game_categories WHERE game_id IN (" +
                        ",".join("?" for _ in [game, *candidates]) + ")", tuple(row["id"] for row in [game, *candidates])):
        category_map.setdefault(row["game_id"], set()).add(row["category_id"])
    topic = words(game)
    ranked = []
    for candidate in candidates:
        shared = len(topic & words(candidate))
        categories = len(category_map.get(game["id"], set()) & category_map.get(candidate["id"], set()))
        subject = bool(game["language_focus"] and game["language_focus"].casefold() == candidate["language_focus"].casefold())
        score = shared * 5 + min(categories, 2) * 2 + int(subject) * 3
        if score:
            ranked.append((score, candidate["id"], candidate))
    ranked.sort(key=lambda value: (-value[0], -value[1]))
    return same, [value[2] for value in ranked[:8]]
