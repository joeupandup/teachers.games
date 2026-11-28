"""Build VO1 teaching-line candidates without sending private metadata to a provider."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from .. import cartridges
from ..lesson_records import check, consumer_safety, format, teacher_safety


VOICE = "en-GB-RyanNeural"
MAX_LINES = 1_000
_NORMALIZER = Path(__file__).with_name("spoken.cjs")
_STANDARD = Path(__file__).parents[1] / "lesson_library" / "data" / "standard-lesson.readyMadeLesson.json"
_SECTION_FLAGS = {"cards": "words", "sentences": "sentences", "questions": "questions"}
_ASCII_FORM = re.compile(r"[a-z0-9]+(?: [a-z0-9]+)*")


@dataclass(frozen=True, slots=True)
class Line:
    id: str
    key: str
    text: str
    say: str
    kind: str


def line_id(spoken):
    slug = re.sub(r"[^a-z0-9]+", "-", spoken.lower()).strip("-")
    if _ASCII_FORM.fullmatch(spoken) and len(slug) <= 58:
        return f"std-l-{slug}"
    head = slug[:40].rstrip("-")
    if len(slug) > 40 and slug[40] != "-" and slug[39] != "-":
        head = head.rpartition("-")[0]
    digest = sha256(spoken.encode()).hexdigest()[:6]
    return f"std-l-{head}-{digest}" if head else f"std-l-{digest}"


def clip_key(spoken, kind):
    rate = "-18%" if kind == "cue" else "-6%"
    value = "\n".join(("voicekit-1", VOICE, rate, "48k", spoken))
    return sha256(value.encode()).hexdigest()[:20]


def _primary(lesson, scopes):
    for section, flag in _SECTION_FLAGS.items():
        if not scopes.get(flag, True):
            continue
        for item in lesson[section]:
            if section == "cards":
                yield item["word"]
            elif section == "sentences":
                yield item["text"]
                yield from (item["text"].replace("___", fill, 1) for fill in item["fills"])
            else:
                for field in ("q", "starter", "answer", "key"):
                    if item.get(field):
                        yield item[field]
                yield from item.get("also_right", ())


def _additional(lesson, scopes):
    for section in ("true_false", "pairs", "sorts", "orders", "values", "opinions", "stories", "magnets", "prompts"):
        if section == "prompts" and not scopes.get("questions", True):
            continue
        for group in lesson.get(section, ()):
            if not group.get("read_aloud", True):
                continue
            if section == "pairs":
                for item in group["items"]:
                    yield item["left"]
                    yield item["right"]["text"]
            elif section == "sorts":
                for bin_ in group["bins"]:
                    yield from (item["text"] for item in bin_["items"])
            elif section == "stories":
                for page in group["pages"]:
                    yield from (match.group(1) for match in re.finditer(r"\[([^\[\]]+)\]", page))
                    yield from (match.strip() for match in re.findall(r"[^.?!。？！]+[.?!。？！]*", re.sub(r"\[([^\[\]]+)\]", r"\1", page)))
            elif section == "magnets":
                yield from group["tiles"]
            elif section == "prompts":
                for item in group["items"]:
                    for field in ("text", "starter", "answer", "key"):
                        if item.get(field):
                            yield item[field]
            else:
                yield from (item["text"] for item in group["items"])


def _eligible(line):
    # Reuse the author-side names and contact filters at dispatch as well as before the spoken transform.
    if (consumer_safety.text_errors(line, "en") or cartridges._MARKUP.search(line)
            or check.names({"prompts": [{"items": [{"text": line}]}]})):
        return False
    checks = teacher_safety.number_or_contact(line), teacher_safety.contextual_term(line, word_has_context=False)
    return not any(mark and mark[1] == "red" for mark in checks)


def normalize(values):
    if not values:
        return []
    result = subprocess.run(["node", str(_NORMALIZER)], input=json.dumps(values, ensure_ascii=False),
                            capture_output=True, text=True, check=True, timeout=20)
    return json.loads(result.stdout)


@lru_cache(maxsize=1)
def standard_spoken():
    document = format.strict_parse(_STANDARD.read_bytes())
    format.validate(document, "readyMadeLesson")
    if document["ready"] != "starter.standard.questions":
        raise ValueError("The embedded standard lesson has a different identity.")
    values = [item[key] for group in document["prompts"] for item in group["items"]
              for key in ("text", "starter") if item.get(key)]
    return frozenset(row["say"] for row in normalize(values) if row)


def extract(lesson, *, standard=None):
    document = format.game_view(lesson)
    if document["taught_in"] != "en":
        return []
    scopes = document.get("read_aloud", {})
    sources = dict.fromkeys((*_primary(document, scopes), *_additional(document, scopes)))
    values = [item for item in sources if item and _eligible(item)]
    if standard is None and values:
        standard = standard_spoken()
    lines, used_keys = {}, set()
    for value, normalized in zip(values, normalize(values), strict=True):
        if normalized is None:
            continue
        spoken, kind = normalized["say"], normalized["kind"]
        if spoken in standard or not _eligible(spoken):
            continue
        key, ident = clip_key(spoken, kind), line_id(spoken)
        if key in used_keys:
            continue
        if ident in lines:
            raise ValueError("Voice line IDs collide in this lesson.")
        used_keys.add(key)
        lines[ident] = Line(ident, key, value, spoken, kind)
        if len(lines) > MAX_LINES:
            raise ValueError("This lesson needs more than 1,000 voice lines.")
    return list(lines.values())
