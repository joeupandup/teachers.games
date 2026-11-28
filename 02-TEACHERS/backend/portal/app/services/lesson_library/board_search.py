"""Stateless board search projection. Admission is provided by the board HTTP boundary."""
import os

from flask import current_app

from ...db import get_db
from ..cartridge_store import CartridgeError
from ..lesson_records import format as lesson_format
from . import concepts, eligibility, generation, native, search

PAGE_SIZE = 20
_CHANNEL = "cbg-lesson-search/1"
_RETRY = "Library search is resting."
_HEADINGS = {
    "en": {"exact": "Exact", "close": "Close", "related": "Related"},
    "zh-TW": {"exact": "完全符合", "close": "接近", "related": "相關"},
    "zh-Hans": {"exact": "完全符合", "close": "接近", "related": "相关"},
}


def counts_for_board(lesson):
    counts = {}
    for member, label in (("cards", "words"), ("sentences", "sentences"), ("questions", "questions")):
        if items := lesson.get(member):
            counts[label] = len(items)
    for member in ("true_false", "pairs", "orders", "values", "opinions", "prompts"):
        if groups := lesson.get(member):
            counts[member] = sum(len(group["items"]) for group in groups)
    if groups := lesson.get("sorts"):
        counts["sorts"] = sum(len(bin_["items"]) for group in groups for bin_ in group["bins"])
    if groups := lesson.get("stories"):
        counts["stories"] = sum(len(group["pages"]) for group in groups)
    if groups := lesson.get("magnets"):
        counts["magnets"] = sum(len(group["tiles"]) for group in groups)
    return counts


def _safe_level(value):
    return value and len(value) <= 24 and not lesson_format._INVISIBLE.search(value) and not lesson_format._PICTURE.search(value)


def _row(fact, profile, game_slug):
    result = {"share": fact["public_share_id"], "key": fact["lesson_key"], "title": fact["title"],
              "taught_in": fact["taught_in"], "meanings_in": fact["meanings_in"],
              "counts": profile.chip["board_counts"], "native": game_slug in profile.native_games,
              "badges": ["editor-read"] if fact["review"] == "editor" else []}
    if fact["subject"] in lesson_format.SCHEMA["$defs"]["subject"]["enum"]:
        result["subject"] = fact["subject"]
    if _safe_level(fact["level_text"]):
        result["level"] = fact["level_text"]
    if fact["worked_classes"] > 0:
        result["badges"].append("worked-in-classes")
        result["worked_in"] = fact["worked_classes"]
    return result


def _reading(reading, ui):
    labels = []
    for pill in search._pills(reading):
        if pill["key"].startswith("word:"):
            continue
        facet = pill.get("facet")
        kind = {"grade": "grade", "unit": "unit", "book": "book",
                "publisher": "book", "series": "book"}.get(facet, "category")
        label = pill["label"]
        if ui in {"zh-TW", "zh-Hans"} and facet:
            known = concepts.D.labels.get((facet, pill.get("value")))
            if known:
                label = known["zh"]
            elif facet in {"unit", "book"}:
                label = f"第 {pill['value']} {'單元' if facet == 'unit' else '冊'}"
        if label and _safe_label(label):
            labels.append({"kind": kind, "label": label})
    return labels[:12]


def _safe_label(label):
    """Only taxonomy labels and known structured readings cross the board search link."""
    return len(label) <= 120 and not lesson_format._INVISIBLE.search(label) and not lesson_format._PICTURE.search(label)


def answer(db, *, q, ui, fits, page, store=None):
    """Read one board generation and current visibility before ranking."""
    store = store or search.generation_store()
    for _ in range(2):
        snapshot = search.open_active(db, store)
        epoch, denied = search._fresh(db, lambda current: search._epoch_changes(current, snapshot, audience="board"))
        if epoch < snapshot.epoch:
            continue
        facts = {row["public_id"]: row for row in search._fresh(db, eligibility.facts)}
        excluded = denied | {id_ for id_, version in snapshot.versions.items()
                             if id_ not in facts or facts[id_]["version_number"] != version}
        game = native.trusted_games(db, fits).get(fits) if fits else None
        results = snapshot.library.search(q, k=page * PAGE_SIZE + 1, fits=fits if game else None,
                                          denied=excluded)
        if search._fresh(db, search.current_epoch) == epoch:
            break
    else:
        raise generation.SearchUnavailable(_RETRY)
    counts = results.get("sections", {})
    headings = _HEADINGS.get(ui, _HEADINGS["en"])
    selected = results["matches"][(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
    sections = []
    for kind in ("exact", "close", "related"):
        rows = [_row(facts[item["id"]], snapshot.library.by_id[item["id"]], fits if game else None)
                for item in selected if item["section"] == kind]
        count = counts.get(kind, 0)
        if count or rows:
            sections.append({"kind": kind, "heading": headings[kind], "count": max(count, len(rows)), "results": rows})
    next_page = page + 1 if page < 20 and len(results["matches"]) > page * PAGE_SIZE else None
    return {"format": _CHANNEL, "reading": _reading(results["reading"], ui), "sections": sections, "next_page": next_page}


def serve(*, q, ui, fits, page):
    if not current_app.config.get("LESSON_BOARD_SEARCH_LIVE"):
        raise CartridgeError(_RETRY, 503)
    try:
        with get_db() as db:
            return answer(db, q=q, ui=ui, fits=fits, page=page)
    except generation.SearchUnavailable:
        raise CartridgeError(_RETRY, 503) from None


def register(app):
    app.config.setdefault("LESSON_BOARD_SEARCH_LIVE", os.environ.get("LESSON_BOARD_SEARCH_LIVE") == "1")
    app.extensions["lesson_board_search"] = serve
    app.extensions["lesson_library_lookup"] = eligibility.resolve
    app.extensions["lesson_library_changed"] = search.mark_changed
