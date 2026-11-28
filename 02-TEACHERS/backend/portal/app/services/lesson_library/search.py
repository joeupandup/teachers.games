"""Project eligible lesson versions into the local search generation."""
from collections import defaultdict
from datetime import date
from functools import lru_cache
import hashlib
import hmac
import json
import re

from ... import config
from ...db import fetchall, fetchone, get_db
from .. import lesson_sharing
from ..cartridge_store import CartridgeError
from ..lesson_records import check, format, views
from ..security import iso
from . import concepts, generation, lexicon, native
from .search_index import FILTERS

PUBLIC_ID = re.compile(r"lesson-[a-f0-9]{32}")
PAGE_SIZE = 10
PUBLIC_FILTERS = (FILTERS - {"board_ok", "chip_type"}) | {"lesson_type"}
SORT_OPTIONS = {"relevance", "newest", "most-used", "worked"}
_ELIGIBLE = """FROM lesson_library l
    JOIN game_cartridges c ON c.id=l.lesson_id AND c.owner_id=l.owner_id
    JOIN users u ON u.id=l.owner_id AND u.status='active'
    JOIN game_cartridge_versions v ON v.cartridge_id=l.lesson_id AND v.version_number=l.version_number
     AND v.content_sha256=l.content_sha256
    JOIN lesson_search_eligibility e ON e.public_id=l.public_id AND e.version_number=l.version_number
      AND e.projection_hash=l.content_sha256 AND e.portal_visible=1
    WHERE l.state='listed' AND c.status='active'
     AND NOT EXISTS (SELECT 1 FROM lesson_revocations r WHERE r.kind='key' AND r.target_id=l.lesson_key)
     AND NOT EXISTS (SELECT 1 FROM lesson_line_holds h WHERE h.lesson_id=l.lesson_id
                       AND h.version_number=l.version_number)"""


def has_public_lessons(db):
    return fetchone(db, "SELECT 1 " + _ELIGIBLE + " LIMIT 1") is not None


@lru_cache(maxsize=2)
def _store(path):
    return generation.GenerationStore(path)


def generation_store():
    return _store(config.STORAGE / "lesson-library-index")


def current_epoch(db):
    row = fetchone(db, "SELECT epoch FROM lesson_search_epoch WHERE id=1")
    return row["epoch"] if row else 0


def mark_changed(db, public_id):
    """Called by a listing mutation within the same transaction."""
    if not isinstance(public_id, str) or not PUBLIC_ID.fullmatch(public_id):
        raise ValueError("Invalid public lesson ID.")
    db.execute("UPDATE lesson_search_epoch SET epoch=epoch+1 WHERE id=1")
    epoch = current_epoch(db)
    listing = fetchone(db, """SELECT l.version_number,l.content_sha256,l.state,l.board_ok,
        c.status AS record_status,u.status AS owner_status FROM lesson_library l
        JOIN game_cartridges c ON c.id=l.lesson_id JOIN users u ON u.id=l.owner_id
        WHERE l.public_id=?""", (public_id,))
    if not listing:
        db.execute("UPDATE lesson_search_eligibility SET portal_visible=0,board_visible=0,epoch=? WHERE public_id=?",
                   (epoch, public_id))
        return epoch
    visible = listing["state"] == "listed" and listing["record_status"] == listing["owner_status"] == "active"
    exists = fetchone(db, "SELECT 1 FROM lesson_search_eligibility WHERE public_id=?", (public_id,))
    facts = (listing["version_number"], listing["content_sha256"], int(visible),
             int(visible and listing["board_ok"]), epoch, public_id)
    if exists:
        db.execute("""UPDATE lesson_search_eligibility
            SET version_number=?,projection_hash=?,portal_visible=?,board_visible=?,epoch=? WHERE public_id=?""", facts)
    else:
        db.execute("""INSERT INTO lesson_search_eligibility
            (version_number,projection_hash,portal_visible,board_visible,epoch,public_id) VALUES(?,?,?,?,?,?)""", facts)
    return epoch


def _safe_game(row, *, db=None, for_play=False):
    lesson = format.strict_parse(row["content_json"])
    format.validate(lesson, "storedLesson")
    if format.lesson_key(lesson) != row["lesson_key"]:
        raise format.LessonFormatError("unreadable")
    owner_record = {"id": row["lesson_id"], "public_id": row["record_selector"]} if db is not None else None
    if not lesson_sharing.public_source(lesson, db=db, row=owner_record):
        raise format.LessonFormatError("unreadable")
    if for_play:
        marks = check.play_checks(lesson)
        if refusal := check.refusal(marks):
            raise format.LessonFormatError(refusal["reason"])
        if any(problem["severity"] == "red" for problem in marks):
            raise CartridgeError("This lesson is unavailable.", 403)
    elif db is not None:
        if lesson_sharing.delivery_reds(db, owner_record, lesson):
            raise CartridgeError("This lesson is unavailable.", 403)
    return format.game_view(lesson)


def _fits(row):
    mask = row.get("fits_native_mask", 0)
    return [number for number in lexicon.CARTRIDGE_FORMS if mask & (1 << number)]


def _inline_alignments(row):
    raw = row.get("alignment")
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    items = parsed if isinstance(parsed, list) else [parsed]
    return [
        {key: value for key, value in item.items() if key in {"series", "publisher", "book", "unit"}}
        for item in items[:3] if isinstance(item, dict) and all(
            type(value) in (str, int) and len(str(value)) <= 80 for value in item.values()
        )
    ]


def _projection(row, facets=(), alignments=(), trusted=None):
    from .board_search import counts_for_board
    lesson = _safe_game(row)
    summary = views.summary(lesson)
    native_games = [slug for slug, block in (trusted or {}).items() if native.fits(lesson, block)]
    declared = {
        "subject": row["subject"],
        "level_text": row.get("level_text", ""),
        "topics": [facet["value_id"] for facet in facets if facet["facet"] == "topic"],
        "grammar": [facet["value_id"] for facet in facets if facet["facet"] == "grammar"],
        "phonics": [facet["value_id"] for facet in facets if facet["facet"] == "phonics"],
        "skills": [facet["value_id"] for facet in facets if facet["facet"] == "skill"],
        "textbook": [{"series": item["series_id"], "publisher": item["publisher_id"],
                      "book": item["book_no"], "unit": item["unit_no"]} for item in alignments] or _inline_alignments(row),
    }
    if row.get("age_min") is not None and row.get("age_max") is not None:
        declared["ages"] = {"min": row["age_min"], "max": row["age_max"]}
    date_text = (row.get("listed_at") or row.get("updated_at") or "")[:10]
    return {
        "id": row["public_id"], "version": row["version_number"], "title": row["title"],
        "summary": summary, "description": row.get("summary", ""),
        "owner": hmac.new(config.SECRET_KEY.encode(), f"lesson-owner:{row['owner_id']}".encode(), hashlib.sha256).hexdigest(),
        "owner_kind": "library" if row.get("made_from") == "built-in" else "teacher",
        "dup_head": row.get("dup_head"),
        "reviewed": row["review"] == "editor", "board_ok": bool(row["board_ok"]), "library": {"listed": True},
        "languages": {"taught_in": lesson["taught_in"], "meanings_in": lesson["meanings_in"]},
        "content": lesson, "declared": declared, "board_counts": counts_for_board(lesson),
        "projection_hash": row["content_sha256"],
        "derived": {"fits": _fits(row), "fits_count": len(native_games), "native_games": native_games,
                    "item_count": summary["ask_count"]},
        "signals": {"merits": row.get("merits", 0), "plays_30d": row.get("use_30d", 0),
                    "worked": row.get("worked_classes", 0), "updated": date_text},
    }


def _by_lesson(rows):
    result = defaultdict(list)
    for row in rows:
        result[row["lesson_id"]].append(row)
    return result


def capture(db):
    """Return the eligible projections in one read or None if eligibility moved."""
    epoch = current_epoch(db)
    # Refuse to publish a projection assembled from a moving collection. A later job will try again.
    rows = fetchall(db, "SELECT l.*, v.content_json " + _ELIGIBLE + " ORDER BY l.public_id")
    facets = _by_lesson(fetchall(db, """SELECT f.lesson_id, t.facet, t.code AS value_id
        FROM lesson_facets f JOIN taxonomy_values t ON t.id=f.value_id
        WHERE f.source IN ('editor','declared','confirmed') AND t.status='live'"""))
    alignments = _by_lesson(fetchall(db, """SELECT a.lesson_id, t.code AS series_id, a.publisher AS publisher_id,
        a.book AS book_no, a.unit AS unit_no FROM lesson_alignments a
        LEFT JOIN taxonomy_values t ON t.id=a.series_id WHERE a.source IN ('editor','declared')"""))
    trusted = native.trusted_games(db)
    if _fresh(db, current_epoch) != epoch:
        return None
    projections = []
    for row in rows:
        row = dict(row)
        try:
            projections.append(_projection(row, facets[row["lesson_id"]], alignments[row["lesson_id"]], trusted))
        except format.LessonFormatError:
            # A corrupt row never becomes browseable. Leave it for an editor's integrity review.
            continue
    return epoch, projections


def reserve(db, epoch, row_count):
    cursor = db.execute("""INSERT INTO lesson_search_generations(epoch,format,started_at,row_count)
        VALUES (?,?,?,?)""", (epoch, generation.FORMAT, iso(), row_count))
    return cursor.lastrowid


def activate(db, store, sequence):
    digest, size = store.info(sequence)
    store.open(sequence, digest)
    db.execute("""UPDATE lesson_search_generations SET state='ready',manifest_sha256=?,byte_size=?,ready_at=?
        WHERE sequence=? AND state='building'""", (digest, size, iso(), sequence))
    db.execute("""UPDATE lesson_search_epoch SET active_generation=? WHERE id=1
        AND (active_generation IS NULL OR active_generation<?)""", (sequence, sequence))


def build(db, *, store=None, today=None):
    """Build from a database snapshot. The scheduler releases its DB transaction before ranking."""
    captured = capture(db)
    if captured is None:
        return False
    epoch, projections = captured
    sequence = reserve(db, epoch, len(projections))
    target = store or generation_store()
    if not target.publish(projections, sequence=sequence, epoch=epoch, as_of=today or date.today(), select=False):
        return False
    activate(db, target, sequence)
    if store is not None:
        target.select(sequence)
    return True


def _active(db):
    return fetchall(db, """SELECT g.sequence,g.manifest_sha256 FROM lesson_search_generations g
        JOIN lesson_search_epoch e ON e.id=1 AND g.sequence<=e.active_generation
        WHERE g.state='ready' AND g.manifest_sha256 IS NOT NULL ORDER BY g.sequence DESC LIMIT 2""")


def open_active(db, store=None):
    target = store or generation_store()
    for row in _fresh(db, _active):
        try:
            return target.open(row["sequence"], row["manifest_sha256"])
        except generation.SearchUnavailable:
            continue
    raise generation.SearchUnavailable("The lesson library is refreshing.")


def read_public(db, public_id, *, for_play=False):
    """Serve a public lesson only while its editor-approved version is still eligible."""
    if not isinstance(public_id, str) or not PUBLIC_ID.fullmatch(public_id):
        return None
    row = fetchone(db, "SELECT l.*, v.content_json, c.public_id AS record_selector " + _ELIGIBLE +
                   " AND l.public_id=?", (public_id,))
    if not row:
        return None
    row = dict(row)
    try:
        lesson = _safe_game(row, db=db, for_play=for_play)
    except (format.LessonFormatError, CartridgeError):
        return None
    summary = views.summary(lesson)
    return {"id": public_id, "version": row["version_number"], "title": row["title"], "lesson": lesson, "summary": summary,
            "description": row.get("summary", ""), "taught_in": lesson["taught_in"], "ask_count": summary["ask_count"],
            "reviewed": row["review"] == "editor", "board_ok": bool(row["board_ok"]),
            "credit": row.get("credit_handle"), "licence": row.get("licence", "platform-terms")}


def attributed_lessons(db, owner_id):
    """List reviewed public metadata only when the teacher opted into their credit."""
    rows = fetchall(db, "SELECT l.*,v.content_json,c.public_id AS record_selector " + _ELIGIBLE +
                    " AND l.owner_id=? AND l.credit_handle=u.username ORDER BY l.updated_at DESC,l.public_id LIMIT 12",
                    (owner_id,))
    listed = []
    for row in rows:
        try:
            _safe_game(dict(row), db=db)
        except (format.LessonFormatError, CartridgeError):
            continue
        listed.append({"public_id": row["public_id"], "title": row["title"]})
    return listed


def _filters(filters):
    if filters is None:
        return {}
    if not isinstance(filters, dict) or set(filters) - PUBLIC_FILTERS:
        raise ValueError("Unknown library filter.")
    clean = {}
    for field, values in filters.items():
        values = values if isinstance(values, list) else [values]
        if not values or len(values) > 25 or any(
            type(value) not in (bool, int, str) or isinstance(value, str) and len(value) > 80 for value in values
        ):
            raise ValueError("Invalid library filter.")
        if field in {"unit", "fits"}:
            try:
                values = [int(value) for value in values]
            except (TypeError, ValueError):
                raise ValueError("Choose a valid library filter.") from None
        elif field == "reviewed":
            names = {"1": True, "0": False, "true": True, "false": False}
            values = [names.get(str(value).lower()) for value in values]
            if None in values:
                raise ValueError("Choose a valid library filter.")
        clean["chip_type" if field == "lesson_type" else field] = values
    return clean


def _pills(reading):
    for item in reading.concepts:
        if item["strong"] and item["facet"] not in {"grade", "series", "publisher", "band"}:
            key = (item["facet"], item["value"])
            label = concepts.D.label(key)
            if label.startswith("chip_type_soft:"):
                label = label.split(":", 1)[1]
            pill = {"key": f"concept:{key[0]}:{key[1]}", "label": label}
            facet = {"chip_type": "lesson_type", "chip_type_soft": "lesson_type",
                     "subject_primary": "subject"}.get(key[0], key[0])
            if facet in PUBLIC_FILTERS:
                pill.update(facet=facet, value=key[1])
            yield pill
    for grade in sorted(reading.grades):
        yield {"key": f"grade:{grade}", "label": concepts.D.label(("grade", grade)), "facet": "grade", "value": grade}
    for field in ("series", "publisher", "book", "unit"):
        if field not in reading.align:
            continue
        value = reading.align[field]
        if field in {"series", "publisher"}:
            label = concepts.D.label((field, value))
        else:
            label = ("Book " if field == "book" else "Unit ") + str(value)
        yield {"key": f"alignment:{field}", "label": label, "facet": field, "value": value}
    for position, word in reading.residual_pos:
        yield {"key": f"word:{position}", "label": concepts.echo_typed(reading.raw, word)}


def _results(library, matches):
    for match in matches:
        profile = library.by_id[match["id"]]
        summary = profile.chip.get("summary", {})
        declared = profile.chip.get("declared", {})
        yield {
            "id": match["id"], "title": match["title"], "section": match["section"],
            "why": match["why"], "missing": match.get("missing", []),
            "plays": match.get("plays", "ask-turn"),
            "native_count": profile.fits_count,
            "summary": summary, "taught_in": profile.taught_in, "ask_count": summary.get("ask_count", 0),
            "subject": declared.get("subject"), "level": declared.get("level_text"), "ages": declared.get("ages"),
            "alignment": declared.get("textbook", []), "reviewed": profile.chip.get("reviewed", False),
            "worked": profile.signals.get("worked", 0),
            "similar": match.get("similar", 0),
        }


def _epoch_changes(db, snapshot, *, audience="portal"):
    epoch = current_epoch(db)
    rows = fetchall(db, """SELECT public_id,version_number,projection_hash,portal_visible,board_visible
        FROM lesson_search_eligibility WHERE epoch>? AND epoch<=?""", (snapshot.epoch, epoch)) if epoch > snapshot.epoch else ()
    return epoch, {row["public_id"] for row in rows if not row[audience + "_visible"]
                   or snapshot.versions.get(row["public_id"]) != row["version_number"]
                   or snapshot.projections.get(row["public_id"]) != row["projection_hash"]}


def _fresh(db, reader, *fields):
    # MariaDB can keep repeatable-read snapshots across SELECTs. A separate short
    # read transaction observes changes committed while the worker was ranking.
    if getattr(db, "dialect_name", "sqlite") == "mysql":
        with get_db() as current:
            return reader(current, *fields)
    return reader(db, *fields)


def category_counts(db, categories, *, store=None):
    """Use the current public eligibility mask or omit counts while it moves."""
    snapshot = open_active(db, store)
    epoch, denied = _fresh(db, _epoch_changes, snapshot)
    if epoch < snapshot.epoch:
        return {}
    index = snapshot.library.search_index.with_denied(denied)
    counts = {category: (index.post.mask(("filter", *category)) & index.all_listed).bit_count()
              for category in categories}
    return counts if _fresh(db, current_epoch) == epoch else {}


def search(db, query, *, filters=None, page=1, sort="relevance", ignored=(), repair=None, store=None):
    """Search a stable index, masking changed entries before ranking and counts."""
    if not isinstance(query, str) or type(page) is not int or not 1 <= page <= 20 or sort not in SORT_OPTIONS:
        raise ValueError("Invalid library search.")
    if not isinstance(ignored, (tuple, list)) or len(ignored) > 100 or any(
        not isinstance(key, str) or len(key) > 200 for key in ignored
    ):
        raise ValueError("Invalid search reading.")
    if repair is not None and repair is not False and (not isinstance(repair, str) or len(repair) > 100):
        raise ValueError("Invalid search suggestion.")
    filters = _filters(filters)
    query = query[:100]
    store = store or generation_store()
    for _ in range(2):
        snapshot = open_active(db, store)
        epoch, denied = _fresh(db, _epoch_changes, snapshot)
        if epoch < snapshot.epoch:
            continue
        result = snapshot.library.search(query, k=page * PAGE_SIZE + 1, filters=filters, include_filter_counts=True,
                                         denied=denied, ignored=ignored, sort=sort, repair=repair)
        if _fresh(db, current_epoch) == epoch:
            break
    else:
        raise generation.SearchUnavailable("The lesson library is refreshing.")
    start = (page - 1) * PAGE_SIZE
    window = result["matches"][start:start + PAGE_SIZE]
    sections = result.get("sections") or {kind: sum(item.get("section") == kind for item in result["matches"])
                                         for kind in ("exact", "close", "related")}
    counts = result.get("filter_counts", {})
    return {
        "query": query, "sections": sections, "close_bands": result.get("close_bands", {}),
        "filter_counts": {("lesson_type" if key == "chip_type" else key): value
                          for key, value in counts.items() if key != "board_ok"},
        "results": list(_results(snapshot.library, window)), "apart": list(_results(snapshot.library, result["apart"][:5])),
        "pills": list(_pills(result["reading"])), "note": result.get("note", ""), "short": result.get("short", False),
        "suggestions": result.get("did_you_mean", []), "fixes": result["fixes"],
        "meanings": result.get("meaning_counts", []), "page": page, "has_more": len(result["matches"]) > page * PAGE_SIZE,
    }
