"""Search only the current teacher's lessons, in request memory."""
from ...db import fetchall
from ..cartridge_store import MAX_TOTAL
from ..lesson_records import drafts, format, store, views
from . import engine, zhdict


class _OwnerRanker(engine.Library):
    def _fold(self, ranked):
        return ranked

    def _diversify(self, ranked, slots):
        return ranked


def _candidate(row):
    source_only = row["format"] == drafts.FORMAT
    try:
        lesson = {} if source_only else store._read(row, {**row, "created_at": row["version_created_at"]})[0]
        if row["format"] in {drafts.FORMAT, format.FORMAT}:
            summary = format.strict_parse(row["summary_json"])
        else:
            summary = views.summary(lesson)
    except (format.LessonFormatError, KeyError, TypeError):
        lesson, summary = {}, {}
    blocked = summary.pop("draft", False)
    card = store._card(row, summary, draft=source_only or blocked)
    meta = lesson.get("meta", {})
    return card, {
        "id": card["public_id"],
        "title": card["title"],
        "library": {"listed": True},
        "content": lesson,
        "declared": {"subject": meta.get("subject"), "ages": meta.get("ages"), "level_text": meta.get("level")},
        "derived": {"item_count": summary.get("ask_count", 0)},
        "languages": {"taught_in": lesson.get("taught_in", ""), "meanings_in": lesson.get("meanings_in", "")},
        "signals": {"updated": str(card["updated_at"] or "")[:10]},
    }


def find(db, user, query):
    """Reuse the same reader while disabling library copy folding and public caches."""
    if not query.strip():
        return {"active": [], "archived": []}
    rows = fetchall(db, """SELECT c.*, v.format, v.content_json, v.created_at AS version_created_at,
                                 v.version_number
                          FROM game_cartridges c LEFT JOIN game_cartridge_versions v
                            ON v.cartridge_id=c.id AND v.version_number=c.current_version
                          WHERE c.owner_id=? AND c.status IN ('active','archived')
                          ORDER BY c.updated_at DESC,c.id DESC LIMIT ?""", (user["id"], MAX_TOTAL))
    result = {"active": [], "archived": []}
    if not rows:
        return result
    with zhdict.without_cache():
        cards, candidates = zip(*(_candidate(dict(row)) for row in rows))
        ranker = _OwnerRanker({"chips": candidates}, suggestions=False,
                              indexed_threshold=MAX_TOTAL * engine.MAX_QUERY)
        matches = ranker.search(query, k=len(cards), repair=False)["matches"]
    by_id = {card["public_id"]: card for card in cards}
    for match in matches:
        card = by_id[match["id"]]
        result[card["status"]].append(card)
    return result
