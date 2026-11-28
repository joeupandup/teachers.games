"""Copy comparisons against independently verified passages of a source."""
import re
from collections import defaultdict
from dataclasses import dataclass

from .snorm import T2S, fold

HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af]")
WORDS = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)*")
SENTENCE_END = re.compile(r"[。！？!?\n]+|\.(?:\s|$)")
BOOK_SECTIONS = {"cards", "sentences", "questions", "true_false"}
MAX_SOURCE_CHARS = 16_384


@dataclass(frozen=True)
class Passage:
    reference: str
    text: str


def _streams(text):
    value = fold(text).translate(T2S).replace("’", "'")
    return tuple(HAN.findall(value)), tuple(WORDS.findall(HAN.sub(" ", value)))


def _positions(units, width):
    result = defaultdict(set)
    for index in range(len(units) - width + 1):
        result[units[index:index + width]].update(range(index, index + width))
    return result


def _overlap(units, positions, width):
    result = set()
    for index in range(len(units) - width + 1):
        result.update(positions.get(units[index:index + width], ()))
    return result


def _fields(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _fields(item)
    elif isinstance(value, list):
        for item in value:
            yield from _fields(item)


def _rows(document):
    for index, item in enumerate(document.get("cards", ())):
        yield f"cards/{index}", "cards", tuple(_fields(item))
    for index, item in enumerate(document.get("sentences", ())):
        fills = [item["text"].replace("___", fill, 1) for fill in item.get("fills", ())]
        yield f"sentences/{index}", "sentences", (*_fields(item), *fills)
    for index, item in enumerate(document.get("questions", ())):
        yield f"questions/{index}", "questions", tuple(_fields(item))
    for set_index, group in enumerate(document.get("true_false", ())):
        labels = tuple(_fields(group.get("labels", {})))
        for index, item in enumerate(group["items"]):
            yield f"true_false/{set_index}/{index}", "true_false", (*_fields(item), *labels)


def compare(document, passages, *, approved_refs=(), rights_verified=False):
    """Return decisions per row. Source strings are transient inputs from the reviewer."""
    candidate_rows = list(_rows(document))
    # Sections outside the approved set always remain part of the editable original.
    other = set(document) & {"pairs", "sorts", "orders", "values", "opinions", "stories", "magnets", "prompts"}
    result = {"public": [], "private": sorted(other), "held": []}
    complete = (
        rights_verified and passages and all(item.reference and item.text.strip() for item in passages)
        and sum(len(item.text) for item in passages) <= MAX_SOURCE_CHARS
    )
    if not complete:
        result["private"].extend(path for path, _, _ in candidate_rows)
        return result
    passages_data = []
    for item in passages:
        streams = _streams(item.text)
        sentences = [set(), set()]
        for sentence in SENTENCE_END.split(item.text):
            for script, units in enumerate(_streams(sentence)):
                if len(units) >= 4:
                    sentences[script].add(units)
        passages_data.append((streams, [_positions(units, 4) for units in streams],
                              [_positions(units, 6) for units in streams], sentences))
    covered = [[set(), set()] for _ in passages_data]
    approved_refs = frozenset(approved_refs)
    for path, section, fields in candidate_rows:
        assert section in BOOK_SECTIONS
        components = [_streams(field) for field in fields]
        overlaps = [[set(), set()] for _ in passages_data]
        directly_copied = False
        for index, (_, short, long, sentences) in enumerate(passages_data):
            for component in components:
                for script, units in enumerate(component):
                    if units in sentences[script] or _overlap(units, long[script], 6):
                        directly_copied = True
                    overlaps[index][script].update(_overlap(units, short[script], 4))
        if directly_copied:
            result["private"].append(path)
            continue
        if path not in approved_refs and any(len(units) >= 6 for parts in components for units in parts):
            result["held"].append(path)
            continue
        next_covered = [[old | more for old, more in zip(before, extra)] for before, extra in zip(covered, overlaps)]
        if any(len(hits) * 4 > len(units) for hits_pair, (streams, *_) in zip(next_covered, passages_data)
               for hits, units in zip(hits_pair, streams)):
            result["private"].append(path)
        else:
            result["public"].append(path)
            covered = next_covered
    return result
