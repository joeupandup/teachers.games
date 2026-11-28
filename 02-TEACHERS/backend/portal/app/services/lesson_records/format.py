"""Lessons contract v1.4 document views and the I-JSON boundary."""
import hashlib
import json
import math
import re
import unicodedata
from functools import cache
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from ...vendor.rfc8785 import dumps as canonical_bytes

FORMAT = "cbg-lesson/1"
MAX_DOCUMENT_BYTES = 80 * 1024
MAX_GAME_BYTES = 65_536
SCHEMA = json.loads((Path(__file__).parent / "data" / "lesson-v1.4.schema.json").read_text(encoding="utf-8"))
_DEFS = SCHEMA["$defs"]
_SCHEMA_ID = SCHEMA["$id"]
_VIEWS = {"storedLesson", "sharedLesson", "readyMadeLesson", "gameView"}
_PICTURE = re.compile(_DEFS["lessonText"]["not"]["pattern"])
_INVISIBLE = re.compile(_DEFS["text"]["not"]["pattern"].split("|", 1)[0])
_SURROGATE = re.compile(r"[\ud800-\udfff]")
_SECTIONS = ("cards", "sentences", "questions", "true_false", "pairs", "sorts", "orders",
             "values", "opinions", "stories", "magnets", "prompts")
SECTIONS = _SECTIONS
CONTENT_FIELDS = set(SCHEMA["properties"]) - {"meta", "share", "seal", "ready", "diagrams", "emoji"}
_REGISTRY = Registry().with_resource(_SCHEMA_ID, Resource.from_contents(SCHEMA))


class LessonFormatError(ValueError):
    def __init__(self, reason, path=(), rule=None):
        super().__init__(reason)
        self.reason = reason
        self.path = tuple(path)
        self.rule = rule


def _members(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise LessonFormatError("unreadable")
    return result


def _constant(_value):
    raise LessonFormatError("unreadable")


def _number(value):
    number = float(value)
    if not math.isfinite(number):
        raise LessonFormatError("unreadable")
    return number


def _scan(value):
    if isinstance(value, str) and _SURROGATE.search(value):
        raise LessonFormatError("unreadable")
    if type(value) is int and abs(value) > (2**53 - 1):
        raise LessonFormatError("unreadable")
    if isinstance(value, dict):
        for key, item in value.items():
            _scan(key)
            _scan(item)
    elif isinstance(value, list):
        for item in value:
            _scan(item)


def strict_parse(raw, limit=MAX_DOCUMENT_BYTES):
    """Read a bounded JSON object with unique members and finite, interoperable numbers."""
    try:
        if not isinstance(raw, (bytes, str)):
            raise LessonFormatError("unreadable")
        data = raw if isinstance(raw, bytes) else raw.encode("utf-8")
        if len(data) > limit:
            raise LessonFormatError("too-big")
        document = json.loads(data.decode("utf-8"), object_pairs_hook=_members,
                              parse_constant=_constant, parse_float=_number)
        if not isinstance(document, dict):
            raise LessonFormatError("unreadable")
        _scan(document)
        return document
    except LessonFormatError:
        raise
    except (ValueError, RecursionError):
        raise LessonFormatError("unreadable") from None


def scrub_text(text, *, keep_tabs=False):
    """Return tidy NFC text, the removed picture count, and then whether invisible characters were removed."""
    pictures = sum(1 for match in _PICTURE.finditer(text) if match.group() not in "\u200d\ufe0f\u20e3")
    text = _PICTURE.sub("", text)
    text = "".join(
        "\t" if ch == "\t" and keep_tabs else " " if ch.isspace() and ch not in "\u2800" else ch
        for ch in text
    )
    hidden = bool(_INVISIBLE.search(text.replace("\t", "")))
    if keep_tabs:
        cleaned = "\t".join(_INVISIBLE.sub("", cell) for cell in text.split("\t"))
    else:
        cleaned = _INVISIBLE.sub("", text)
    return unicodedata.normalize("NFC", re.sub(r" +", " ", cleaned)).strip(" "), pictures, hidden


def fold(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def game_view(lesson):
    """Project only playable content, including the one standard ready-made ID."""
    result = {key: value for key, value in lesson.items() if key in CONTENT_FIELDS}
    if lesson.get("ready") == "starter.standard.questions":
        result["ready"] = lesson["ready"]
    return result


def lesson_key(lesson):
    return "l" + hashlib.sha256(canonical_bytes(game_view(lesson))).hexdigest()[:20]


def _ref(schema):
    reference = schema.get("$ref")
    if reference == "#":
        return SCHEMA
    if reference and reference.startswith("#/$defs/"):
        return _DEFS[reference.removeprefix("#/$defs/")]
    return {}


def _branches(schema):
    yield schema
    reference = _ref(schema)
    if reference:
        yield from _branches(reference)
    for rule in schema.get("allOf", ()):
        yield from _branches(rule)


def _preflight(value, schema, path=()):
    """Check local size limits before any regular expression can read a value."""
    if not isinstance(schema, dict):
        return
    for rule in _branches(schema):
        if isinstance(value, str) and len(value) > rule.get("maxLength", MAX_DOCUMENT_BYTES):
            raise LessonFormatError("too-big", path, "maxLength")
        if isinstance(value, list):
            if len(value) > rule.get("maxItems", MAX_DOCUMENT_BYTES):
                raise LessonFormatError("too-big", path, "maxItems")
            if "items" in rule:
                for index, item in enumerate(value):
                    _preflight(item, rule["items"], (*path, index))
            condition = rule.get("if", {})
            if path == ("prompts",) and "minItems" in condition and len(value) >= condition["minItems"]:
                _preflight(value, rule["then"], path)
        if isinstance(value, dict):
            for key, child in rule.get("properties", {}).items():
                if key in value:
                    _preflight(value[key], child, (*path, key))


@cache
def _validator(view):
    return Draft202012Validator({"$ref": f"{_SCHEMA_ID}#/$defs/{view}"}, registry=_REGISTRY)


def validate(lesson, view="gameView"):
    """Validate a prepared document in the specified view; raise with a field path and reason."""
    if view not in _VIEWS:
        raise ValueError("Unknown lesson view")
    if not isinstance(lesson, dict):
        raise LessonFormatError("unreadable")
    requires = lesson.get("requires", [])
    if lesson.get("format") != FORMAT or (isinstance(requires, list) and requires):
        raise LessonFormatError("format")
    _preflight(lesson, _DEFS[view])
    try:
        if len(canonical_bytes(game_view(lesson))) > MAX_GAME_BYTES or len(canonical_bytes(lesson)) > MAX_DOCUMENT_BYTES:
            raise LessonFormatError("too-big")
    except (ValueError, OverflowError, RecursionError) as error:
        if isinstance(error, LessonFormatError):
            raise
        raise LessonFormatError("unreadable") from None
    empty = False
    for error in _validator(view).iter_errors(lesson):
        if error.validator == "anyOf" and not error.absolute_path and error.schema is SCHEMA:
            # Only the root's content requirement failed if every other shape rule passes.
            empty = True
            continue
        reason = "too-big" if error.validator in {"maxLength", "maxItems"} else "unreadable"
        raise LessonFormatError(reason, error.absolute_path, error.validator)
    if empty:
        raise LessonFormatError("cannot-start")


def _known(value, schema):
    """Fill no defaults. NFC-normalise text and retain fields defined by the pinned schema."""
    branches = [branch for branch in schema if isinstance(branch, dict)]
    rules = [rule for branch in branches for rule in _branches(branch)]
    if isinstance(value, dict):
        properties = {}
        for rule in rules:
            for key, child in rule.get("properties", {}).items():
                properties.setdefault(key, []).append(child)
        return {key: _known(item, properties[key]) for key, item in value.items() if key in properties}
    if isinstance(value, list):
        items = [rule["items"] for rule in rules if "items" in rule]
        return [_known(item, items) for item in value]
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else value


def known_view(lesson, view="gameView"):
    if view not in _VIEWS:
        raise ValueError("Unknown lesson view")
    return _known(lesson, [_DEFS[view]])
