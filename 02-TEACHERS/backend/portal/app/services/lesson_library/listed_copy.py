"""Private copies of the exact lesson revision shown on a public library page."""
from ..cartridge_store import CartridgeError, lock_owner
from ..lesson_records import check, drafts, format, store, text, views
from . import moderation, search

MAX_SELECTED = 100
_FLAT = frozenset({"cards", "sentences", "questions", "magnets"})


def _indexes(items, prefix, requested):
    for index, item in enumerate(items):
        ref = f"{prefix}/{index}"
        if ref in requested:
            requested.remove(ref)
            yield item


def _select(lesson, refs):
    requested = set(refs)
    result = {key: value for key, value in lesson.items() if key not in format.SECTIONS}
    for section in format.SECTIONS:
        groups = lesson.get(section, ())
        selected = []
        if section in _FLAT:
            selected = list(_indexes(groups, section, requested))
        else:
            for index, group in enumerate(groups):
                prefix = f"{section}/{index}"
                if section == "sorts":
                    bins = []
                    for bin_index, bin_ in enumerate(group["bins"]):
                        items = list(_indexes(bin_["items"], f"{prefix}/{bin_index}", requested))
                        if items:
                            bins.append({**bin_, "items": items})
                    if bins:
                        selected.append({**group, "bins": bins})
                    continue
                field = "pages" if section == "stories" else "items"
                items = list(_indexes(group[field], prefix, requested))
                if items:
                    selected.append({**group, field: items})
        if selected or section in {"cards", "sentences", "questions"}:
            result[section] = selected
    if requested:
        raise CartridgeError("Choose lines from the listed lesson.", 400)
    topics = {item.get("group") for section in ("cards", "sentences", "questions") for item in result[section]}
    result["groups"] = [topic for topic in lesson["groups"] if topic in topics]
    return result


def create(db, user, body, *, on_saved=None):
    if not {"public_id", "version"} <= body.keys() <= {"public_id", "version", "lines"}:
        raise CartridgeError("This request could not be read.", 400)
    public_id, version = body["public_id"], body["version"]
    if type(version) is not int or not 1 <= version <= 2**31 - 1:
        raise CartridgeError("Choose the listed revision.", 400)
    lines = body.get("lines")
    if "lines" in body and (
        not isinstance(lines, list) or not 1 <= len(lines) <= MAX_SELECTED
        or any(not isinstance(ref, str) or not moderation.LINE.fullmatch(ref) for ref in lines)
        or len(lines) != len(set(lines))
    ):
        raise CartridgeError("Choose up to 100 different lines.", 400)
    lock_owner(db, user)
    moderation._row(db, public_id, lock=True)
    detail = search.read_public(db, public_id)
    if not detail or detail["licence"] != "platform-terms":
        store.unavailable()
    if detail["version"] != version:
        raise CartridgeError("This listed lesson changed. Open it again before copying.", 409)

    lesson = _select(detail["lesson"], lines) if lines else detail["lesson"]
    original = text.to_text(lesson)
    if len(original.encode("utf-8")) > drafts.MAX_RAW_BYTES:
        raise CartridgeError("This lesson is too long to copy.", 413)
    result = check.inspect(original)
    # Save the exact public projection with diagnostics tied to the editable text.
    result.update(lesson=lesson, summary=views.summary(lesson), text=original, source_form={},
                  source="another-lesson", names_confirmed=False)
    result["metadata"] = {"source": {"made_from": "another-lesson", "made_with": "file"},
                          "lineage": {"based_on": {"id": public_id.removeprefix("lesson-"), "version": version}}}
    return store.create(db, user, result, on_saved=on_saved)
