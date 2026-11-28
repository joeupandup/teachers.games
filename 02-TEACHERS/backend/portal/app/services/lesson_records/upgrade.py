"""Frozen cbg-lesson-upgrade/1 and the text-only projection for November games."""
from copy import deepcopy
import re

from .. import cartridges
from . import format
from .text import blank, problem

LEGACY_FORMATS = {"cbg-cartridge/1", "cbg-lesson-chip/1"}
_NO_SPACE = {"zh-TW", "zh-Hans", "ja", "th"}


def upgrade(document, *, ready_made=False):
    """Build the new content without mutating old rows. Return content and conversion advice."""
    if not isinstance(document, dict):
        raise format.LessonFormatError("unreadable")
    old = deepcopy(document)
    if not isinstance(old.get("format"), str) or old["format"] not in LEGACY_FORMATS:
        raise format.LessonFormatError("format")
    share = old.get("share", {})
    if not isinstance(share, dict):
        raise format.LessonFormatError("unreadable", ("share",))
    if not ready_made and ("ready" in old or str(share.get("id", "")).startswith("starter.")):
        raise format.LessonFormatError("unreadable", ("share", "id"), "claims-ready-made")
    warnings = []
    pictured = False
    diagrammed = bool(old.get("diagrams"))

    def without_pictures(value):
        nonlocal pictured
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if key in {"emoji", "image"}:
                    pictured |= bool(item)
                    continue
                result[key] = without_pictures(item)
            return result
        if isinstance(value, list):
            return [without_pictures(item) for item in value]
        if isinstance(value, str):
            cleaned, pictures, _ = format.scrub_text(value)
            pictured |= pictures > 0 or bool(format._PICTURE.search(value))
            return cleaned
        return value

    content = without_pictures({key: item for key, item in old.items() if key in format.CONTENT_FIELDS or key == "meta"})
    converted = {**blank(), **content, "format": format.FORMAT, "format_revision": 0}
    meta = converted.get("meta", {})
    for key in ("ages", "from"):
        if old.get(key) and not meta.get(key):
            meta[key] = format.scrub_text(old[key])[0] if isinstance(old[key], str) else old[key]
    if isinstance(meta.get("ages"), str):
        numbers = re.findall(r"[0-9]{1,2}", meta.pop("ages"))
        if numbers and 2 <= int(numbers[0]) <= int(numbers[-1]) <= 18:
            meta["ages"] = {"min": int(numbers[0]), "max": int(numbers[-1])}
    if isinstance(meta.get("source"), dict) and meta["source"].get("made_from") == "another-chip":
        meta["source"]["made_from"] = "another-lesson"
    if meta.get("safety", {}).get("checker") != "cbg-lesson-check/1":
        meta.pop("safety", None)
    if meta:
        converted["meta"] = meta
    for group in converted.get("prompts", []):
        group["items"] = [{"text": item["text"]} for item in group["items"] if item.get("text")]
    if "prompts" in converted:
        converted["prompts"] = [group for group in converted["prompts"] if group["items"]]
    if old["format"] == "cbg-cartridge/1" and converted["taught_in"] in _NO_SPACE:
        for sentence in converted["sentences"]:
            tiles = sentence["text"].split()
            if len(tiles) > 1:
                sentence.update(text="".join(tiles), tiles=tiles)
                if not any(item["id"] == "spaces-to-tiles" for item in warnings):
                    warnings.append(problem("spaces-to-tiles", "Spaces in sentences became word pieces.", severity="amber"))
    if pictured:
        warnings.append(problem("pictures-left-out", "Pictures were left out. Lessons use text.", severity="amber"))
    if diagrammed:
        warnings.append(problem("diagram-left-out", "The diagram was left out.", severity="amber"))
    return converted, warnings


def downgrade(lesson):
    """Create the payload the frozen helper understands, or None if it would have no content."""
    if lesson.get("format") == cartridges.FORMAT:
        return cartridges.for_games(lesson)
    result = {key: lesson[key] for key in ("title", "taught_in", "meanings_in", "groups")}
    result["format"] = cartridges.FORMAT
    result["cards"] = [{**{field: card[field] for field in ("word", "meaning", "group")}, "emoji": ""}
                       for card in lesson["cards"]]
    result["sentences"] = [{field: sentence[field] for field in ("text", "fills", "group")}
                           for sentence in lesson["sentences"]]
    result["questions"] = [{field: question[field] for field in ("q", "answer", "wrong")}
                           for question in lesson["questions"] if not question.get("also_right") and question["wrong"]]
    return result if any(result[key] for key in ("cards", "sentences", "questions")) else None
