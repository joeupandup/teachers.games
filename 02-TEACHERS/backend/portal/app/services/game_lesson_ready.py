"""Readiness belongs to immutable game bytes. Staff trust belongs to one version."""
import json
import re
from collections import Counter

from ..db import fetchone
from ..storage_paths import StoragePathError, resolve_under_game_version
from . import cartridge_ready
from .lesson_records import format as lesson_format


KEY = "classboard_lesson"
_QUALIFIERS = {
    "quiz": {"multi", "short", "pictured"}, "tf": {"short"}, "pairs": {"short"},
    "groups": set(), "ordered": set(), "words": {"letters", "clued", "letters-clued", "scramble"},
    "sentences": {"tiles"}, "cloze": set(), "diagrams": set(), "lists": {"short"},
    "numbers": set(), "values": set(), "opinions": set(), "magnets": set(),
}
_PLAY = re.compile(r"([a-z]+)(?:\.([a-z-]+))?:([1-9][0-9]{0,2})(?:-([1-9][0-9]{0,2}))?")
_LETTERS = re.compile(r"[A-Za-z](?:[ '-]?[A-Za-z]){1,19}")


def parse_line(content):
    if not isinstance(content, str) or not 1 <= len(content) <= 300 or any(not 32 <= ord(c) < 127 for c in content):
        return None
    declared = {}
    for item in content.split(";"):
        key, sep, value = map(str.strip, item.partition("="))
        if not sep or key in declared:
            return None
        declared[key] = value
    if (declared.get("version") not in {"3", "1,3"} or declared.get("lesson") != "1"
            or declared.get("views") != "2" or declared.get("turn") not in {None, "0", "1"}):
        return None
    counts = declared.get("teams", "").split(",")
    if any(count not in {"1", "2", "3", "4"} for count in counts) or counts != sorted(set(counts)):
        return None
    # An explicit empty plays is a turn-only declaration. Missing plays is plain play.
    if "plays" not in declared:
        return None
    turn = declared.get("turn") == "1"
    entries = declared["plays"].split(",") if declared["plays"] else []
    if len(entries) > 20 or (not turn and not entries):
        return None
    plays = []
    for entry in entries:
        match = _PLAY.fullmatch(entry)
        if not match:
            return None
        view, qualifier, minimum, maximum = match.groups()
        if view not in _QUALIFIERS or (qualifier and qualifier not in _QUALIFIERS[view]):
            return None
        limit = int(maximum or 200)
        if not int(minimum) <= limit <= 200:
            return None
        play = {"view": view, "min": int(minimum)}
        if qualifier:
            play["qualifier"] = qualifier
        if maximum:
            play["max"] = limit
        if play in plays:
            return None
        plays.append(play)
    return {"format": "cbg-lesson/1", "views": 2, "turn": turn, "teams": list(map(int, counts)), "plays": plays}


def declared_validation(public_id, version, validation):
    if version.get("runtime_type", "hosted") != "hosted" or not version.get("html_path"):
        return validation
    try:
        entry = resolve_under_game_version(version["html_path"], public_id, version["version_number"])
        if entry.is_symlink() or not entry.is_file():
            return validation
        with entry.open("rb") as stream:
            prefix = stream.read(cartridge_ready.HEAD_BYTES)
        reader = cartridge_ready._FirstLine()
        reader.feed(prefix.decode("utf-8", errors="replace")[:cartridge_ready.HEAD_BYTES])
        block = parse_line(reader.found)
        return {**validation, KEY: block} if block else validation
    except (OSError, StoragePathError, TypeError, ValueError, KeyError):
        return validation


def declaration(version):
    if version is None:
        return None
    try:
        return json.loads(version["validation_json"] or "{}").get(KEY)
    except (TypeError, ValueError, AttributeError):
        return None


def block(db, version):
    """What the catalogue may put in release.lesson for this exact version."""
    declared = declaration(version)
    if declared and fetchone(db, "SELECT game_version_id FROM lesson_trust WHERE game_version_id = ?", (version["id"],)):
        return declared
    return None


def _unique_pairs(pairs, short=None):
    items = [(lesson_format.fold(left), lesson_format.fold(right)) for left, right in pairs
             if left and right and (short is None or max(len(left), len(right)) <= short)]
    lefts = Counter(left for left, _ in items)
    rights = Counter(right for _, right in items)
    return sum(lefts[left] == rights[right] == 1 for left, right in items)


def _words(lesson, qualifier):
    cards = lesson["cards"]
    keys = Counter(lesson_format.fold(card["word"]) for card in cards)
    meanings = Counter(lesson_format.fold(card["meaning"]) for card in cards)
    count = 0
    for card in cards:
        word = card["word"]
        clued = card.get("clue") or (card["meaning"] and meanings[lesson_format.fold(card["meaning"])] == 1)
        if keys[lesson_format.fold(word)] != 1:
            continue
        if qualifier in {"letters", "letters-clued"} and not _LETTERS.fullmatch(word):
            continue
        if qualifier in {"clued", "letters-clued"} and not clued:
            continue
        if qualifier == "scramble" and not (2 <= len(word) <= 12 and len(set(word)) > 1 and " " not in word):
            continue
        count += 1
    return count


def native_count(lesson, play):
    """Count the largest compatible native set. Board lessons contain no pictures."""
    view, qualifier = play["view"], play.get("qualifier")
    cards, questions, sentences = (lesson[key] for key in ("cards", "questions", "sentences"))
    if view == "quiz":
        if qualifier == "pictured":
            return 0
        eligible = sum((qualifier == "multi" or not item.get("also_right"))
                       and (qualifier != "short" or all(len(answer) <= 24 for answer in [item["answer"], *item["wrong"]]))
                       for item in questions)
        meanings = _unique_pairs((card["word"], card["meaning"]) for card in cards)
        return max(eligible, meanings if meanings >= 4 and qualifier != "short" else 0)
    if view == "words":
        return _words(lesson, qualifier)
    if view == "pairs":
        short = 24 if qualifier == "short" else None
        sources = [[(item["left"], item["right"]["text"]) for item in group["items"]] for group in lesson.get("pairs", ())]
        sources.extend([(card["word"], card.get(field, "")) for card in cards] for field in ("meaning", "clue"))
        sources.append([(item["q"], item["answer"]) for item in questions])
        return max((_unique_pairs(source, short) for source in sources), default=0)
    if view == "groups":
        sets = [sum(len(bin_["items"]) for bin_ in group["bins"]) for group in lesson.get("sorts", ())]
        topics = Counter(card["group"] for card in cards if card["group"])
        if lesson.get("sort_by_topic") and 2 <= len(topics) <= 8 and min(topics.values()) >= 2:
            sets.append(sum(topics.values()))
        return max(sets, default=0)
    if view == "tf":
        sets = [Counter(item["truth"] for item in group["items"] if qualifier != "short" or len(item["text"]) <= 60)
                for group in lesson.get("true_false", ())]
        return max((min(group[True], group[False]) for group in sets), default=0)
    if view == "sentences":
        if qualifier != "tiles":
            return len(sentences)
        return sum(3 <= len(item.get("tiles") or (item["text"].split() if lesson["taught_in"] not in {"zh-TW", "zh-Hans", "ja", "th"} else ())) <= 12
                   for item in sentences)
    if view == "lists":
        sets = [[item["text"] for item in group["items"]] for group in lesson.get("prompts", ())]
        sets.append([card["word"] for card in cards])
        if qualifier != "short":
            sets.extend(([item["text"] for item in sentences], [item["q"] for item in questions]))
        return max((sum(qualifier != "short" or len(item) <= 24 for item in group) for group in sets), default=0)
    if view == "numbers":
        return sum(re.fullmatch(r"[0-9]{1,6}", item["answer"]) is not None for item in questions)
    if view == "cloze":
        sets = [sum(page.count("[") for page in story["pages"]) for story in lesson.get("stories", ())]
        return max([sum("___" in item["text"] for item in sentences), *sets])
    if view in {"ordered", "values", "opinions", "magnets"}:
        field = "orders" if view == "ordered" else view
        key = "tiles" if view == "magnets" else "items"
        sets = [len(group[key]) for group in lesson.get(field, ())]
        if view == "magnets":
            sets.append(len({item for sentence in sentences for item in sentence["text"].split()}))
            sets.append(len(cards))
        return max(sets, default=0)
    return 0


def fits(lesson, lesson_block):
    return lesson_block["turn"] or any(native_count(lesson, play) >= play["min"] for play in lesson_block["plays"])
