"""Public lesson library and its same-origin browser search."""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

from flask import Blueprint, abort, current_app, g, jsonify, make_response, render_template, request, url_for

from ..db import fetchall, fetchone, get_db
from ..i18n import current_locale
from ..services.lesson_library import generation, ready_sources, search
from ..services.lesson_library.lexicon import TAX
from ..services.lesson_records import format, views
from ..services.revival_copy import rt


bp = Blueprint("lesson_library_pages", __name__)
STANDARD_ID = "starter.standard.questions"
STANDARD_SHA256 = "f0bc93ec323d4f7874c011096a86a6bc8aa759ba3d678c3c39ea5ec7532658e3"
STANDARD_PATH = Path(__file__).parents[1] / "services/lesson_library/data/standard-lesson.readyMadeLesson.json"
BOARD = "https://classboardgames.com/"
FILTER_VALUE = re.compile(r"[A-Za-z0-9_. -]{1,100}")
FILTER_LABELS = {
    "grade": "Grade",
    "level": "Level",
    "lesson_type": "Lesson type",
    "fits": "Native game fit",
    "subject": "Subject",
    "meaning": "Meanings language",
    "language": "Taught in",
    "reviewed": "Editor review",
    "topic": "Topics",
    "grammar": "Grammar",
    "phonics": "Phonics",
    "series": "Textbook series",
    "publisher": "Publisher",
    "book": "Book",
    "unit": "Unit",
}
CATEGORY_PAGES = {"topic": "Topics", "grammar": "Grammar", "phonics": "Phonics", "subject": "Subject",
                  "lesson_type": "Lesson type", "textbook": "My textbook"}
SECTION_LABELS = {
    "cards": "Words",
    "sentences": "Sentences",
    "questions": "Questions",
    "true_false": "True or false",
    "pairs": "Pairs",
    "sorts": "Sort",
    "orders": "Order",
    "values": "Values",
    "opinions": "Opinions",
    "stories": "Story",
    "magnets": "Word magnets",
    "prompts": "Speaking questions",
    "diagrams": "Diagrams",
}


def _facet_entries(facet):
    source = {"lesson_type": "chip_type", "series": "textbook"}.get(facet, facet)
    return TAX["facets"].get(source, {}).get("values", [])


def _label(entry, locale=None):
    labels = entry["label"]
    return labels.get(locale or current_locale()) or labels["en"]


def _facet_entry(facet, value):
    return next((entry for entry in _facet_entries(facet) if value == entry["id"]), None)


def _type_id(value):
    return str(value).replace(" ", "-")


def _visible_series(item):
    return item["market"] not in ("mainland", "chain-school")


def _display_filter(facet, value):
    item = _facet_entry(facet, value)
    if item:
        return _label(item)
    if facet == "reviewed":
        return rt("Read by an editor" if value in (True, "true", "True") else "Awaiting editor review")
    if facet == "book":
        return rt("Book {number}", number=value)
    if facet == "unit":
        return rt("Unit {number}", number=value)
    return str(value)


def _render(title, *, shelf_items=(), doors=(), note=None, filters=None, browse=False, home=False, search_label=None, empty_home=False):
    maker = url_for("revival.make_lesson", lang=current_locale())
    rights_url = url_for("lesson_library_moderation.rights_page", lang=current_locale()) if home else None
    return render_template("revival/lesson_library.html", library={
        "title": title,
        "home_url": None if home else url_for(".index"),
        "note": note,
        "search_label": search_label,
        "locked_filters_json": json.dumps(filters or {}, ensure_ascii=False),
        "search_url": url_for(".search_lessons"),
        "categories_url": url_for(".typeahead", lang=current_locale()),
        "entry_base": url_for(".lesson", public_id="placeholder").removesuffix("placeholder"),
        "start_search": browse,
        "maker_url": maker,
        "guide_url": maker + "#lesson-guide",
        "doors": doors,
        "shelves": shelf_items,
        "empty_home": empty_home,
    }, lesson_rights_url=rights_url)


def _door(endpoint, label, **values):
    return {"url": url_for(endpoint, **values), "label": label}


@lru_cache(maxsize=1)
def standard_lesson():
    """The one pinned standard lesson shared with the release build."""
    raw = STANDARD_PATH.read_bytes()
    if sha256(raw).hexdigest() != STANDARD_SHA256:
        raise RuntimeError("Standard lesson fixture digest does not match.")
    lesson = format.strict_parse(raw)
    format.validate(lesson, "readyMadeLesson")
    if lesson["ready"] != STANDARD_ID or format.lesson_key(lesson) != "lc4817ac7ca5127c397ec":
        raise RuntimeError("Standard lesson fixture identity does not match.")
    return lesson


@lru_cache(maxsize=2)
def _read_optional_topics(directory, _generation):
    try:
        return ready_sources.available(directory)
    except (OSError, ValueError):
        current_app.logger.warning("Optional lesson source assets could not be read.")
        return {}


def _optional_topics():
    directory = Path(current_app.config.get("LESSON_READY_LIBRARY_DIR", ready_sources.SOURCE_DIRECTORY))
    try:
        generation = directory.stat().st_mtime_ns
    except OSError:
        return {}
    return _read_optional_topics(directory, generation)


@bp.get("/library")
def index():
    clean = current_app.config.get("CLEAN_INSTANCE")
    shelves = [] if clean else _ready_shelves()
    empty = False
    if clean:
        with get_db() as db:
            empty = not search.has_public_lessons(db)
    doors = [
        _door(".category_index", rt("Topics"), facet="topic"),
        _door(".category_index", rt("Grammar and phonics"), facet="grammar"),
        _door(".category_index", rt("My textbook"), facet="textbook"),
        _door(".category", rt("Festivals"), facet="topic", code="festivals"),
        _door(".category", rt("Maths"), facet="subject", code="maths"),
        _door(".category", "國語", facet="subject", code="mandarin"),
        _door(".category", rt("Speaking questions"), facet="lesson_type", code="PROMPTS"),
    ]
    return _render(rt("Lesson library"), shelf_items=shelves, doors=doors, home=True, empty_home=empty)


def _ready_shelves():
    standard = standard_lesson()
    standard_entry = {
        "title": standard["title"], "url": url_for(".ready", shape="standard", topic="questions"),
        "detail": rt("{count} things to ask", count=views.summary(standard)["ask_count"]),
    }
    shelves = [{"title": rt("Standard lesson"), "lessons": [standard_entry]}]
    topics, pictures = [], []
    for identity, source in _optional_topics().items():
        _, shape, topic = identity.split(".")
        shelf = pictures if identity in ready_sources.PICTURE_BOUND else topics
        shelf.append({"title": source["title"], "url": url_for(".ready", shape=shape, topic=topic)})
    if topics:
        shelves.append({"title": rt("Built-in topics"), "count": len(topics), "lessons": topics})
    if pictures:
        shelves.append({"title": rt("Lessons with pictures"), "count": len(pictures), "lessons": pictures})
    return shelves


@bp.get("/library/<facet>")
def category_index(facet):
    if facet not in CATEGORY_PAGES:
        abort(404)
    if facet == "textbook":
        titles = [{"title": _label(item), "url": url_for(".book", series=item["id"])}
                  for item in _facet_entries("series") if _visible_series(item)]
    else:
        titles = [{"title": _label(item), "url": url_for(".category", facet=facet, code=_type_id(item["id"]))}
                  for item in _facet_entries(facet) if not item.get("parent") and item.get("available", True)]
    heading = rt(CATEGORY_PAGES[facet])
    doors = [_door(".category_index", rt("Phonics"), facet="phonics")] if facet == "grammar" else []
    return _render(heading, shelf_items=[{"title": rt("Choose a category"), "lessons": titles}], doors=doors)


@bp.get("/library/<facet>/<code>")
def category(facet, code):
    if facet not in CATEGORY_PAGES or facet == "textbook":
        abort(404)
    item = _facet_entry(facet, code.replace("-", " ") if facet == "lesson_type" else code)
    if not item or not item.get("available", True):
        abort(404)
    title = _label(item)
    doors = [_door(".category", _label(child), facet=facet, code=child["id"])
             for child in _facet_entries(facet) if child.get("parent") == item["id"]]
    return _render(title, filters={facet: [_type_id(item["id"])]}, browse=True, doors=doors,
                   search_label=rt("Search in {category}", category=title))


def _book_codes(series):
    descriptor = series["books"]
    low, high = descriptor.get("range", (1, 0))
    return descriptor.get("values") or [str(n) for n in range(low, high + 1)]


@bp.get("/library/book/<series>")
@bp.get("/library/book/<series>/<book>")
@bp.get("/library/book/<series>/<book>/<int:unit>")
def book(series, book=None, unit=None):
    item = _facet_entry("series", series)
    if not item or not _visible_series(item) or (unit is not None and not 1 <= unit <= 20):
        abort(404)
    codes = list(map(str, _book_codes(item)))
    if book is not None and book not in codes:
        abort(404)
    parent = _label(item)
    if book is None:
        books = [{"title": rt("Book {number}", number=number), "url": url_for(".book", series=series, book=number)}
                 for number in codes]
        return _render(parent, shelf_items=[{"title": rt("My textbook"), "lessons": books}])
    title = f"{parent} · {rt('Book {number}', number=book)}"
    filters = {"series": [series], "book": [book]}
    domains = []
    if unit is None:
        domains = [_door(".book", rt("Unit {number}", number=n), series=series, book=book, unit=n)
                   for n in range(1, 9)]
    else:
        title += f" · {rt('Unit {number}', number=unit)}"
        filters["unit"] = [unit]
    return _render(title, filters=filters, browse=True, doors=domains,
                   note=rt("Not made or endorsed by the publisher"))


@bp.get("/library/categories.json")
def typeahead():
    labels = _suggestions(current_locale())
    categories = [("chip_type", item["value"].replace("-", " ")) if item["facet"] == "lesson_type"
                  else (item["facet"], item["value"]) for item in labels]
    try:
        with get_db() as db:
            counts = search.category_counts(db, categories)
    except generation.SearchUnavailable:
        return jsonify(labels)
    return jsonify([{**item, "count": counts[key]} if key in counts else item
                    for item, key in zip(labels, categories)])


@lru_cache(maxsize=10)
def _suggestions(locale):
    items = []
    for facet in ("topic", "grammar", "phonics", "subject", "grade", "series", "lesson_type"):
        for item in _facet_entries(facet):
            if not item.get("available", True) or (facet == "series" and not _visible_series(item)):
                continue
            label = _label(item, locale)
            forms = [value for value in item["label"].values() if value != label]
            forms.extend(item.get("abbreviations", ()))
            forms.extend(word for language in item.get("synonyms", {}).values() for word in language)
            items.append({"facet": facet, "value": _type_id(item["id"]), "label": label, "forms": forms})
    return items


def _filters(body):
    if not isinstance(body, dict) or not body.keys() <= FILTER_LABELS.keys():
        abort(400)
    result = {}
    for key, values in body.items():
        if not isinstance(values, list) or not 1 <= len(values) <= 20:
            abort(400)
        if any(type(value) not in (str, int, bool) or not FILTER_VALUE.fullmatch(str(value)) for value in values):
            abort(400)
        if key == "unit":
            if any(not str(value).isdigit() or not 1 <= int(value) <= 20 for value in values):
                abort(400)
            values = list(map(int, values))
        if key == "reviewed":
            if any(str(value).lower() not in ("true", "false") for value in values):
                abort(400)
            values = [str(value).lower() == "true" for value in values]
        if key == "lesson_type":
            values = [str(value).replace("-", " ") for value in values]
        result[key] = values
    return result


def _count_filters(counts):
    groups = []
    for facet, options in counts.items():
        facet = "lesson_type" if facet == "chip_type" else facet
        if facet not in FILTER_LABELS or not isinstance(options, dict):
            continue
        groups.append({"key": facet, "label": rt(FILTER_LABELS[facet]), "options": [
            {"value": _type_id(value), "label": _display_filter(facet, value), "count": count}
            for value, count in options.items()
        ]})
    return groups


def _matching_categories(pills):
    pairs = set()
    cards = []
    for pill in pills:
        facet, value = pill.get("facet"), pill.get("value")
        if facet not in {"topic", "grammar", "phonics", "subject", "lesson_type"}:
            continue
        entry = _facet_entry(facet, value)
        if not entry or not entry.get("available", True) or (facet, value) in pairs:
            continue
        pairs.add((facet, value))
        cards.append(_door(".category", _label(entry), facet=facet, code=_type_id(value)))
    return cards[:3]


def _result_labels(item):
    missing = [rt(FILTER_LABELS.get(str(part), str(part))) for part in item.get("missing", ())]
    if missing:
        item["missing_label"] = rt("Missing {parts}", parts=" · ".join(missing))
    ages = item.get("ages")
    if ages:
        item["age"] = rt("Ages {from}–{to}", **{"from": ages["min"], "to": ages["max"]})
    if item.get("subject"):
        item["subject"] = _display_filter("subject", item["subject"])
    if isinstance(item.get("ask_count"), int):
        item["summary_text"] = rt("{count} things to ask", count=item["ask_count"])
    item["section_counts"] = " · ".join(f"{count} {rt(SECTION_LABELS[section])}"
                                        for section, count in item.get("summary", {}).items()
                                        if section in SECTION_LABELS and type(count) is int and count > 0)
    if item.get("native_count"):
        item["fit"] = rt("Native fit ({count})", count=item["native_count"])
    else:
        item["fit"] = rt("Shared turns")
    alignments = []
    for alignment in item.get("alignment", ()):
        parts = [_display_filter(kind, alignment[kind]) for kind in ("series", "book", "unit") if alignment.get(kind)]
        if parts:
            alignments.append(" · ".join(parts))
    item["aligned_to"] = " / ".join(alignments)
    badges = [rt("Read by an editor")] if item.get("reviewed") else []
    if item.get("worked"):
        badges.append(rt("Worked in {count} classes", count=item["worked"]))
    item["badge"] = " · ".join(badges)
    if item.get("similar"):
        item["similar_label"] = rt("{count} similar lessons", count=item["similar"])


@bp.post("/api/lesson-library/search")
def search_lessons():
    if request.query_string or not request.is_json:
        abort(400)
    try:
        body = format.strict_parse(request.stream.read(8193), limit=8192)
    except ValueError:
        abort(400)
    if not body.keys() <= {"query", "filters", "sort", "page", "ignored", "repair"}:
        abort(400)
    query = body.get("query", "")
    sort = body.get("sort", "relevance")
    page = body.get("page", 1)
    ignored = body.get("ignored", [])
    repair = body.get("repair")
    if (
        not isinstance(query, str) or len(query) > 100 or type(page) is not int or not 1 <= page <= 20
        or not isinstance(sort, str) or sort not in search.SORT_OPTIONS
        or not isinstance(ignored, list) or len(ignored) > 20
        or any(not isinstance(key, str) or len(key) > 100 for key in ignored)
    ):
        abort(400)
    if repair is not None and repair is not False and (not isinstance(repair, str) or not 1 <= len(repair) <= 100):
        abort(400)
    try:
        with get_db() as db:
            data = search.search(
                db, query, filters=_filters(body.get("filters", {})), page=page,
                sort=sort, ignored=ignored, repair=repair,
            )
    except generation.SearchUnavailable:
        return jsonify(error=rt("Library search is resting. Please try again.")), 503, {
            "Retry-After": "30", "Cache-Control": "private, no-store",
        }
    except ValueError:
        abort(400)
    data["filter_options"] = _count_filters(data.pop("filter_counts", {}))
    data["category_matches"] = _matching_categories(data.get("pills", ()))
    bands = {band["id"]: band for band in TAX["facets"]["grade"]["bands"]}
    data["close_band_labels"] = [
        {"label": _label(bands[key]) if key in bands else key, "count": count}
        for key, count in data.get("close_bands", {}).items() if count
    ]
    for item in (*data["results"], *data.get("apart", ())):
        _result_labels(item)
    response = jsonify(data)
    response.headers["Cache-Control"] = "private, no-store"
    return response


def _line_refs(section, values):
    for index, value in enumerate(values):
        prefix = f"{section}/{index}"
        if section == "sorts":
            for bin_index, bin_ in enumerate(value["bins"]):
                for item_index, _ in enumerate(bin_["items"]):
                    yield f"{prefix}/{bin_index}/{item_index}"
        elif section in {"true_false", "pairs", "orders", "values", "opinions", "stories", "prompts"}:
            for item_index, _ in enumerate(value["pages" if section == "stories" else "items"]):
                yield f"{prefix}/{item_index}"
        else:
            yield prefix


def _lines(lesson, *, source_pictures=False, report_id=None):
    def picture(item):
        if source_pictures and item:
            preview = {"emoji": item.get("emoji"), "drawing": item.get("image")}
            if preview["drawing"] and preview["drawing"].startswith("drawn:diagram:"):
                labels = item.get("labels", ())
                preview["labels"] = [label["text"] for label in labels]
                preview["pins"] = json.dumps([[label["x"], label["y"]] for label in labels])
            return preview
        return {}

    def row(text, answer=None, *, group=None, starter=None, source=None, answer_source=None):
        return {"text": text, "answer": answer, "group": group, "starter": starter,
                "picture": picture(source), "answer_picture": picture(answer_source)}

    def join(items):
        return " · ".join(map(str, items))

    result = {
        "cards": [row(item["word"], item.get("meaning"), group=item.get("group"), source=item)
                  for item in lesson.get("cards", ())],
        "sentences": [row(item["text"], join(item.get("fills", ())), group=item.get("group"))
                      for item in lesson.get("sentences", ())],
        "questions": [row(item["q"], join([item["answer"], *item.get("also_right", ())]),
                          group=item.get("group"), starter=join(item.get("wrong", ())), source=item)
                      for item in lesson.get("questions", ())],
        "true_false": [row(item["text"], section.get("labels", {}).get(str(item["truth"]).lower(),
                                                                         rt("True" if item["truth"] else "False")),
                           group=section.get("title"), source=item)
                       for section in lesson.get("true_false", ()) for item in section["items"]],
        "pairs": [row(item["left"], item["right"].get("text"), group=section.get("title"),
                      answer_source=item["right"])
                  for section in lesson.get("pairs", ()) for item in section["items"]],
        "sorts": [row(item.get("text"), bin_["name"], group=section.get("title"), source=item, answer_source=bin_)
                  for section in lesson.get("sorts", ()) for bin_ in section["bins"] for item in bin_["items"]],
        "orders": [row(item.get("text"), group=section.get("title"), source=item)
                   for section in lesson.get("orders", ()) for item in section["items"]],
        "values": [row(item["text"], f'{item["value"]} {section["unit"]}'.rstrip(), group=section.get("title"),
                       source=item)
                   for section in lesson.get("values", ()) for item in section["items"]],
        "opinions": [row(item.get("text"), group=section.get("title"), starter=join(
            (f'{basket["name"]} {basket["emoji"]}' if source_pictures and basket.get("emoji") else basket["name"])
            for basket in section["baskets"]), source=item)
                     for section in lesson.get("opinions", ()) for item in section["items"]],
        "stories": [row(page, group=section.get("title"), starter=join(section.get("extra", ())))
                    for section in lesson.get("stories", ()) for page in section["pages"]],
        "magnets": [row(join(section["tiles"]), group=section.get("title")) for section in lesson.get("magnets", ())],
        "prompts": [row(item["text"], item.get("answer"), group=section.get("title"), starter=item.get("starter"),
                        source=item)
                    for section in lesson.get("prompts", ()) for item in section["items"]],
    }
    if source_pictures:
        result["diagrams"] = [row(section.get("title"), source=section) for section in lesson.get("diagrams", ())]
    sections = []
    for key, lines in result.items():
        if not lines:
            continue
        if report_id:
            for line, ref in zip(lines, _line_refs(key, lesson[key]), strict=True):
                line["copy_ref"] = ref
                line["report_url"] = url_for("lesson_library_moderation.report_lesson", public_id=report_id,
                                             line=ref, lang=current_locale())
        previous = None
        for line in lines:
            group = line["group"]
            if group == previous:
                line["group"] = None
            previous = group
        sections.append({"label": rt(SECTION_LABELS[key]), "lines": lines})
    return sections


def _entry(detail, *, standard=False, optional=False):
    lesson = detail["lesson"]
    waiting = optional and lesson["ready"] in ready_sources.PICTURE_BOUND
    actions = []
    if not current_app.config.get("CLEAN_INSTANCE") and not waiting and (standard or detail.get("board_ok")):
        actions.append({"label": rt("Play on a board"), "url": BOARD, "new_tab": True})
    ask_count = detail.get("ask_count")
    if ask_count is None and not optional:
        ask_count = views.summary(lesson)["ask_count"]
    public_id = detail.get("id")
    sections = _lines(lesson, source_pictures=optional, report_id=public_id)
    available_clips = detail.get("voice_clips", {})
    clip_indices = {}
    if available_clips:
        for section in sections:
            for line in section["lines"]:
                clip = available_clips.get(line["text"])
                if clip:
                    line["voice_index"] = clip_indices.setdefault(clip, len(clip_indices))
    return make_response(render_template("revival/lesson_library_entry.html", entry={
        "public_id": public_id,
        "version": detail.get("version"),
        "title": lesson["title"],
        "summary": rt("{count} things to ask", count=ask_count) if ask_count else None,
        "description": detail.get("description"),
        "library_url": url_for(".index"),
        "reviewed": detail.get("reviewed", False),
        "saved": detail.get("saved", False),
        "collections": detail.get("collections", ()),
        "author": detail.get("author", False),
        "credit": detail.get("credit"),
        "teacher_reads": not (standard or optional),
        "waits_for_pictures": waiting,
        "source_pictures": optional,
        "source_picture": {"emoji": lesson.get("emoji")} if optional else {},
        "sections": sections,
        "voice_clips": json.dumps(list(clip_indices), separators=(",", ":")) if clip_indices else None,
        "report_url": url_for("lesson_library_moderation.report_lesson", public_id=public_id,
                              lang=current_locale()) if public_id else None,
        "actions": actions,
    }))


@bp.get("/library/ready/<shape>/<topic>")
def ready(shape, topic):
    if current_app.config.get("CLEAN_INSTANCE"):
        abort(404)
    standard = (shape, topic) == ("standard", "questions")
    source = standard_lesson() if standard else _optional_topics().get(f"starter.{shape}.{topic}")
    if source is None:
        abort(404)
    response = _entry({"lesson": source}, standard=standard, optional=not standard)
    response.headers["Cache-Control"] = "public, max-age=300"
    return response


@bp.get("/library/lesson/<public_id>")
def lesson(public_id):
    if not search.PUBLIC_ID.fullmatch(public_id):
        abort(404)
    with get_db() as db:
        detail = search.read_public(db, public_id)
        if detail and g.user:
            owner = g.user["id"]
            state = fetchone(db, """SELECT l.owner_id=? AS author,s.owner_id IS NOT NULL AS saved
                FROM lesson_library l LEFT JOIN lesson_saves s ON s.lesson_id=l.lesson_id AND s.owner_id=?
                WHERE l.public_id=?""", (owner, owner, public_id))
            detail.update(dict(state) if state else {})
            detail["collections"] = fetchall(db, """SELECT public_id AS id,title FROM lesson_collections
                WHERE owner_id=? ORDER BY created_at DESC,id DESC""", (owner,))
            voice = current_app.extensions.get("lesson_library_voice")
            if voice:
                detail["voice_clips"] = voice(db, detail, owner)
    if detail is None:
        abort(404)
    response = _entry(detail)
    response.headers["Cache-Control"] = "private, no-store"
    return response
