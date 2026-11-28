"""The optional built-in topic sources used by the Teachers.games library."""
from pathlib import Path

from ..lesson_records import check, format
from ..lesson_seals import STANDARD_REF

PICTURE_BOUND = frozenset({
    *("starter.quiz." + name for name in ("things", "animals", "prepositions", "shapes", "time", "body")),
    *("starter.pairs." + name for name in (
        "animals", "fruit", "classroom", "thisthese", "routines", "christmas", "easter",
    )),
    *("starter.diagrams." + name for name in ("plant", "face", "body", "house")),
    "starter.numbers.count",
})
SOURCE_DIRECTORY = Path(__file__).with_name("data") / "ready-library"


def available(directory=SOURCE_DIRECTORY):
    """Read validated library sources placed by the local release build."""
    output = {}
    for path in sorted(directory.glob("starter.*.json")):
        lesson = format.strict_parse(path.read_bytes())
        format.validate(lesson, "readyMadeLesson")
        identity = lesson["ready"]
        if path.stem != identity or identity == STANDARD_REF or identity in output:
            raise ValueError("A built-in library source has an invalid identity.")
        output[identity] = lesson
    return output


def _text_only(value):
    if isinstance(value, dict):
        return {key: _text_only(item) for key, item in value.items()
                if key not in {"emoji", "image", "pictures", "diagrams", "ready", "share", "meta", "seal"}}
    if isinstance(value, list):
        return [_text_only(item) for item in value]
    return value


def board_projection(source):
    """Use only a checked, text-fit ordinary lesson outside the source shelf."""
    if source["ready"] == STANDARD_REF or source["ready"] in PICTURE_BOUND:
        return None
    lesson = _text_only(source)
    format.validate(lesson, "gameView")
    if any(problem["severity"] == "red" for problem in check.checks(lesson, view="gameView")):
        return None
    return lesson
