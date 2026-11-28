"""Portal adapter to the pinned Lessons contract consumer checks."""
from ...vendor.lesson_consumer_red import POLICY_SHA256, REFERENCE_SHA256, UNICODE_SHA256, consumer_red


RED_IDS = frozenset({"blocked-word", "email", "link"})


def pointer_path(pointer):
    """Convert a reference JSON pointer to the path used by the portal's marks."""
    return tuple(int(part) if part.isdecimal() else part.replace("~1", "/").replace("~0", "~")
                 for part in pointer.split("/")[1:])


def text_errors(value, language="en"):
    return consumer_red.check_field(value, language)


def lesson_errors(lesson):
    return {pointer_path(pointer): marks for pointer, marks in consumer_red.check_lesson(lesson).items()}
