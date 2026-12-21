"""One live, published-only catalogue query for browse, categories and creators.

Cards are bounded and projected; categories use EXISTS rather than expanding and
deduplicating every game. No static export, thumbnail job or cache gates visibility.
"""
from datetime import datetime, timezone
from hashlib import sha256
import re

from .. import config
from ..db import fetchall, fetchone
from . import game_search_content, search_text

PAGE_SIZE = 48
SORTS = {
    "newest": "g.published_at DESC, g.id DESC",
    "updated": "g.updated_at DESC, g.id DESC",
    "popular": "g.play_count DESC, g.published_at DESC, g.id DESC",
    "remixed": "g.remix_count DESC, g.published_at DESC, g.id DESC",
    "title": "g.title COLLATE NOCASE ASC, g.id ASC",
}
SEED_PATTERN = re.compile(r"[0-9a-f]{8}\Z")
CARD_FIELDS = """g.id, g.slug, g.owner_id, g.title, g.summary, g.learning_objective, g.status,
    g.creation_type, g.thumbnail_path, g.play_count, g.remix_count,
    g.age_band, g.classroom_mode, g.language_focus, g.published_at, g.updated_at,
    u.username, u.display_name, u.avatar_key, u.avatar_path"""


def filters_from(values, *, default_sort="newest", **overrides):
    filters = {key: (values.get(key) or "").strip()[:limit] for key, limit in (
        ("q", 200), ("category", 120), ("type", 40), ("age", 120),
        ("mode", 180), ("subject", 180), ("creator", 30), ("sort", 20), ("moment", 16))}
    filters.update(overrides)
    # "Most recommended" left with the teacher recommendations (6 Nov 2026): old links get "Most opened".
    if filters["sort"] == "recommended":
        filters["sort"] = "popular"
    filters["_sort_chosen"] = filters["sort"] in SORTS
    if not filters["sort"] and "sort" not in values:
        filters["sort"] = default_sort
    elif filters["sort"] not in SORTS and filters["sort"] != "discover":
        filters["sort"] = "newest"
    return filters


def daily_seed(day=None):
    day = day or datetime.now(timezone.utc).date()
    return sha256(("cbg-discover-v2:" + day.isoformat()).encode("ascii")).hexdigest()[:8]


def valid_seed(value):
    return isinstance(value, str) and len(value) <= 32 and bool(SEED_PATTERN.fullmatch(value))


def round_keys(seed):
    x = (seed ^ 0xA5A5A5A5) & 0xFFFFFFFF
    keys = []
    for i in range(6):
        x = (x * 0x9E3779B1 + 0x85EBCA6B + i) & 0xFFFFFFFF
        keys.append(x & 0xFFFF)
    return keys


def discover_score(game_id, keys):
    value = game_id & 0xFFFFFFFF
    left, right = value & 0xFFFF, (value >> 16) & 0xFFFF
    for i, key in enumerate(keys):
        mixed = ((right * 40503) + (key * 32586) + (i * 4369)) & 0xFFFF
        mixed = ((mixed * 34283) + 49842) & 0xFFFF
        left, right = right, (left ^ mixed) & 0xFFFF
    return ((left << 16) | right) & 0xFFFFFFFF


def discover_order(ids, seed):
    keys = round_keys(int(seed, 16))
    return sorted(ids, key=lambda game_id: (discover_score(game_id, keys), game_id))


def literal_like(value):
    return "%" + value.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def conditions(filters, owner_id=None, *, text=True, subject=True):
    from .publication.control import public_game_conditions

    kill_clauses, args = public_game_conditions()
    clauses = ["g.status = 'published'", *kill_clauses]
    if owner_id is not None:
        clauses.append("g.owner_id = ?")
        args.append(owner_id)
    else:
        # D94: a game with an open copyright check shows on its teacher's page, not in search or browse.
        from .copyright_check import not_quiet_sql
        clauses.append(not_quiet_sql("g"))
    if (config.CLEAN_INSTANCE and owner_id is None and not filters.get("type")
            and not filters.get("q") and not filters.get("category")):
        # Regular games browse and board picks stay separate from the paper library.
        clauses.append("g.creation_type <> 'paper'")
    if text and filters.get("q"):
        fields = ("g.title", "g.summary", "g.description", "g.learning_objective",
                  "g.language_focus", "g.made_with", "u.username", "u.display_name")
        clauses.append("(" + " OR ".join(field + " LIKE ? ESCAPE '!'" for field in fields) +
                       " OR EXISTS (SELECT 1 FROM game_categories sq JOIN categories sc ON sc.id=sq.category_id"
                       " WHERE sq.game_id=g.id AND sc.is_active=1 AND sc.name LIKE ? ESCAPE '!'))")
        args.extend([literal_like(filters["q"])] * (len(fields) + 1))
    if filters.get("category"):
        clauses.append("EXISTS (SELECT 1 FROM game_categories gc JOIN categories c ON c.id=gc.category_id"
                       " WHERE gc.game_id=g.id AND c.slug=? AND c.is_active=1)")
        args.append(filters["category"])
    for key, field in (("type", "g.creation_type"), ("age", "g.age_band"),
                       ("mode", "g.classroom_mode"), ("creator", "u.username")):
        if filters.get(key):
            clauses.append(field + " = ? COLLATE NOCASE")
            args.append(filters[key])
    if subject and filters.get("subject"):
        clauses.append("g.language_focus LIKE ? ESCAPE '!'")
        args.append(literal_like(filters["subject"]))
    from .lesson_moments import MOMENTS
    if filters.get("moment") in MOMENTS:
        # A lesson moment the creator ticked (quick starts, 7 Nov 2026).
        clauses.append("EXISTS (SELECT 1 FROM game_moments gm WHERE gm.game_id=g.id AND gm.moment=?)")
        args.append(filters["moment"])
    return "FROM games g JOIN users u ON u.id=g.owner_id WHERE " + " AND ".join(clauses), args


def page_number(value):
    try:
        return max(1, int(value or 1))
    except (ValueError, TypeError):
        return 1


_CARD_KEYS = (
    "id", "slug", "owner_id", "title", "summary", "learning_objective", "status",
    "creation_type", "thumbnail_path", "play_count", "remix_count", "age_band",
    "classroom_mode", "language_focus", "published_at", "updated_at", "username",
    "display_name", "avatar_key", "avatar_path",
)


def _page(total, page, size=PAGE_SIZE):
    pages = max(1, (total + size - 1) // size)
    page = min(page_number(page), pages)
    return page, pages


def _result(games, total, page, pages, size=PAGE_SIZE):
    return dict(games=games, total=total, page=page, pages=pages,
                first=(page - 1) * size + 1 if total else 0,
                last=min(page * size, total))


def _card(row):
    return {key: row[key] for key in _CARD_KEYS}


def _ordered(rows, filters, owner_id, chosen_sort, scores):
    sort = filters["sort"]
    if sort == "discover" and owner_id is not None:
        sort = "newest"
    if scores is not None and not chosen_sort:
        return sorted(rows, key=lambda row: (scores[row["id"]], row["published_at"] or "", row["id"]), reverse=True)
    if scores is not None:
        # An explicit sort orders each relevance group; title matches still
        # precede game-content matches, which precede metadata-only matches.
        ordered = _ordered(rows, filters, owner_id, chosen_sort, None)
        return sorted(ordered, key=lambda row: scores[row["id"]][0], reverse=True)
    if sort == "discover":
        keys = round_keys(int(filters.get("seed") or "00000000", 16))
        return sorted(rows, key=lambda row: (discover_score(row["id"], keys), row["id"]))
    if sort == "title":
        return sorted(rows, key=lambda row: ((row["title"] or "").casefold(), row["id"]))
    if sort == "popular":
        return sorted(rows, key=lambda row: (row["play_count"] or 0, row["published_at"] or "", row["id"]), reverse=True)
    if sort == "remixed":
        return sorted(rows, key=lambda row: (row["remix_count"] or 0, row["published_at"] or "", row["id"]), reverse=True)
    if sort == "updated":
        return sorted(rows, key=lambda row: (row["updated_at"] or "", row["id"]), reverse=True)
    return sorted(rows, key=lambda row: (row["published_at"] or "", row["id"]), reverse=True)


def _categories_for(db, ids):
    grouped = {game_id: [] for game_id in ids}
    if not ids:
        return grouped
    placeholders = ",".join("?" for _ in ids)
    rows = fetchall(db, "SELECT gc.game_id, c.slug, c.name FROM game_categories gc"
                    " JOIN categories c ON c.id=gc.category_id"
                    " WHERE c.is_active=1 AND gc.game_id IN (" + placeholders + ")", ids)
    for row in rows:
        grouped[row["game_id"]].append((row["slug"], row["name"]))
    return grouped


def _content_for(db, ids):
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    # Match the player's current-version selection, including legacy rows with
    # a missing pointer. Never index a newer draft in place of a valid live one.
    rows = fetchall(db, """SELECT g.id, v.validation_json
        FROM games g JOIN game_versions v ON v.game_id=g.id AND v.version_number=COALESCE(
            (SELECT cv.version_number FROM game_versions cv
             WHERE cv.game_id=g.id AND cv.version_number=g.current_version),
            (SELECT MAX(lv.version_number) FROM game_versions lv WHERE lv.game_id=g.id))
        WHERE g.status='published' AND g.id IN (""" + placeholders + ")", ids)
    return {row["id"]: game_search_content.stored_text(row["validation_json"]) or "" for row in rows}


def _browse_text(db, filters, page, owner_id, chosen_sort, facet, rank, size=PAGE_SIZE):
    base, args = conditions(filters, owner_id, text=False, subject=not facet)
    rows = fetchall(db, "SELECT " + CARD_FIELDS + ", g.description " + base, args)
    categories = _categories_for(db, [row["id"] for row in rows])
    content = _content_for(db, [row["id"] for row in rows]) if rank else {}
    kept = []
    scores = {} if rank else None
    for row in rows:
        pairs = categories.get(row["id"], [])
        labels = []
        for slug, name in pairs:
            labels.extend(search_text.labels_for(slug, name))
        doc = search_text.Doc({
            "id": row["id"], "title": row["title"], "summary": row["summary"],
            "learning_objective": row["learning_objective"], "description": row["description"],
            "content": content.get(row["id"], ""),
            "display_name": row["display_name"], "username": row["username"],
            "language_focus": row["language_focus"], "categories": [slug for slug, _name in pairs],
        }, labels)
        if facet and facet not in doc.facets:
            continue
        if rank:
            score = search_text.rank_query(doc, filters.get("q") or "")
            if score is None:
                continue
            scores[row["id"]] = score
        kept.append(row)
    ordered = _ordered(kept, filters, owner_id, chosen_sort, scores)
    total = len(ordered)
    page, pages = _page(total, page, size)
    start = (page - 1) * size
    return _result([_card(row) for row in ordered[start:start + size]], total, page, pages, size)


def browse(db, filters, page=1, *, owner_id=None, page_size=PAGE_SIZE):
    # The lesson builder asks for longer pages of compact rows. Every other
    # caller keeps the default page size and identical ordering.
    size = page_size
    chosen_sort = bool(filters.pop("_sort_chosen", False))
    facet = search_text.chip_facet(filters.get("subject") or "")
    rank = search_text.has_terms(filters.get("q") or "")
    if rank or facet:
        return _browse_text(db, filters, page, owner_id, chosen_sort, facet, rank, size)
    base, args = conditions(filters, owner_id)
    if filters["sort"] == "discover" and owner_id is None:
        ids = [row["id"] for row in fetchall(db, "SELECT g.id " + base, args)]
        total = len(ids)
    else:
        total = fetchone(db, "SELECT COUNT(*) AS c " + base, args)["c"]
    pages = max(1, (total + size - 1) // size)
    page = min(page_number(page), pages)
    if filters["sort"] == "discover" and owner_id is None:
        chosen = discover_order(ids, filters["seed"])[(page - 1) * size:page * size]
        if chosen:
            placeholders = ",".join("?" for _ in chosen)
            rows = fetchall(db, "SELECT " + CARD_FIELDS + " FROM games g JOIN users u ON u.id=g.owner_id"
                            " WHERE g.status='published' AND g.id IN (" + placeholders + ")", chosen)
            by_id = {row["id"]: row for row in rows}
            games = [by_id[game_id] for game_id in chosen if game_id in by_id]
        else:
            games = []
    else:
        games = fetchall(db, "SELECT " + CARD_FIELDS + " " + base +
                         " ORDER BY " + SORTS[filters["sort"]] + " LIMIT ? OFFSET ?",
                         args + [size, (page - 1) * size])
    return dict(games=games, total=total, page=page, pages=pages,
                first=(page-1)*size+1 if total else 0,
                last=min(page*size, total))


def age_levels(db):
    # Bounded saved labels retain legacy metadata. Numeric overlap filtering is
    # a future additive schema change, not a guessed rewrite of old age strings.
    return [row["age_band"] for row in fetchall(db,
        "SELECT DISTINCT age_band FROM games WHERE status='published' AND age_band<>'' ORDER BY age_band LIMIT 150")]


def creator_totals(db, owner_id):
    return fetchall(db, "SELECT creation_type, COUNT(*) AS count, COALESCE(SUM(play_count),0) AS plays"
                    " FROM games WHERE owner_id=? AND status='published' GROUP BY creation_type", (owner_id,))
