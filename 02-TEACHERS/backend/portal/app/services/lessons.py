"""Lesson bags: a few public games in teaching order, played like a playlist.

A lesson link carries public game slugs only. Every read resolves them against
live publication state, so a lesson never reveals drafts, removed games or
inactive creators. Saving creates an ordinary private curriculum folder under
the owner lock; folder limits, revisions and sharing consent still apply.
"""
import re
from urllib.parse import quote

from .. import config
from ..db import fetchall
from . import catalogue, collections as folders
from .creations import external_runtime

MAX_GAMES = 20
SEARCH_PAGE_SIZE = 60
ABOUT_LIMIT = 600
SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?")
LESSON_FIELDS = """g.id, g.slug, g.title, g.summary, g.creation_type, g.age_band,
    g.classroom_mode, g.language_focus, g.current_version, g.thumbnail_path, u.username, u.display_name"""


def slugs_from(value):
    """Ordered, de-duplicated and bounded. Malformed entries are dropped."""
    seen, result = set(), []
    for part in str(value or "")[:MAX_GAMES * 90].split(","):
        slug = part.strip().lower()
        if SLUG.fullmatch(slug) and slug not in seen:
            seen.add(slug)
            result.append(slug)
            if len(result) == MAX_GAMES:
                break
    return result


def excerpt(value, limit=ABOUT_LIMIT):
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0] or text[:limit]
    return cut.rstrip(" ,.;:") + "…"


def search(db, args):
    """Compact rows for planning: the catalogue's own filters and ranking, no pictures."""
    filters = catalogue.filters_from(args, default_sort="popular")
    if filters["sort"] == "discover":
        filters["sort"] = "popular"
    # The builder has no sort menu, so its order counts as chosen: "Most opened" also orders the
    # relevance groups of a typed search, not only plain browsing.
    filters["_sort_chosen"] = True
    result = catalogue.browse(db, filters, args.get("page"), page_size=SEARCH_PAGE_SIZE)
    ids = [row["id"] for row in result["games"]]
    about = {}
    if ids:
        marks = ",".join("?" for _ in ids)
        about = {row["id"]: row["description"] for row in fetchall(db,
            "SELECT id, description FROM games WHERE id IN (" + marks + ")", ids)}
    from .members_only import members_only_ids
    locked = members_only_ids(db, ids)
    games = []
    for row in result["games"]:
        summary = excerpt(row["summary"], 300)
        description = excerpt(about.get(row["id"]))
        game = {key: row[key] for key in ("id", "slug", "title", "age_band", "classroom_mode",
                                          "language_focus", "creation_type", "username", "display_name")}
        game.update(summary=summary, about="" if description == summary else description,
                    goal=excerpt(row["learning_objective"], 300), members_only=row["id"] in locked)
        games.append(game)
    filters.pop("_sort_chosen", None)
    return {"games": games, "total": result["total"], "page": result["page"], "pages": result["pages"],
            "filters": {key: filters.get(key, "") for key in ("q", "subject", "age", "mode", "sort")}}


def resolve(db, slugs):
    """Public games in the requested order. Unknown and non-public slugs are skipped."""
    if not slugs:
        return []
    from .publication.control import public_game_conditions

    clauses, params = public_game_conditions()
    visible = " AND " + " AND ".join(clauses) if clauses else ""
    marks = ",".join("?" for _ in slugs)
    rows = fetchall(db, "SELECT " + LESSON_FIELDS + " FROM games g JOIN users u ON u.id=g.owner_id"
                    " WHERE g.status='published' AND u.status='active' AND g.slug IN (" + marks + ")" + visible,
                    (*slugs, *params))
    by_slug = {row["slug"]: row for row in rows}
    from ..routes.public import _current_version
    from .members_only import members_only_ids
    locked = members_only_ids(db, [row["id"] for row in rows])
    games = []
    for slug in slugs:
        row = by_slug.get(slug)
        if not row:
            continue
        game = {key: row[key] for key in ("id", "slug", "title", "creation_type", "age_band",
                                          "classroom_mode", "language_focus", "username", "display_name")}
        game["summary"] = excerpt(row["summary"], 300)
        # The same public picture address as a game card, for the Class Cup's carousel tiles.
        game["thumbnail"] = (config.PUBLIC_BASE_URL.rstrip("/") + "/game-thumb/" + quote(row["slug"])
                             if row["thumbnail_path"] else "")
        # External creations open on their own site; the lesson player links to
        # the existing play page, which names the destination before launch.
        game["external"] = bool(external_runtime(_current_version(db, row)))
        game["members_only"] = row["id"] in locked
        games.append(game)
    return games


def save(db, user, form):
    """One private folder holding the lesson's games in order. The caller holds the owner lock."""
    slugs = slugs_from(form.get("games", ""))
    games = resolve(db, slugs)
    if not games:
        raise folders.CollectionError("Add at least one public game to your playlist.")
    public_id = folders.create(db, user, {
        "title": form.get("title", ""), "description": form.get("description", ""),
        "kind": "collection", "subject": form.get("subject", ""), "level": form.get("level", ""),
        "visibility": "private"})
    # The existing item path keeps eligibility, duplicate and limit checks in one place.
    for revision, game in enumerate(games, start=1):
        folders.save_item(db, user, public_id, {"kind": "game", "target_id": str(game["id"]),
                                                "revision": str(revision)})
    return public_id, len(games), len(slugs) - len(games)
