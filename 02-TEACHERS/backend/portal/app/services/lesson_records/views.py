"""The ordered ask list and its rung-two cuts."""
from collections import Counter, defaultdict
import re

from .format import fold

_NO_SPACES = {"zh-TW", "zh-Hans", "ja", "th"}
_GAP = re.compile(r"\[([^\[\]]+)\]")


def words(item, taught):
    if "tiles" in item:
        return item["tiles"]
    return [] if taught in _NO_SPACES else item["text"].split(" ")


def word_key(word):
    folded = fold(word)
    left, right = 0, len(folded)
    while left < right and not folded[left].isalnum():
        left += 1
    while right > left and not folded[right - 1].isalnum():
        right -= 1
    return folded[left:right]


def _voice(lesson, field, setting=True):
    return lesson["taught_in"] == "en" and setting and lesson.get("read_aloud", {}).get(field, True)


def _ask(lesson):
    for item_no, item in enumerate(lesson["questions"]):
        yield {
            "kind": "ask", "text": item["q"], "answer": item["answer"],
            **{key: item[key] for key in ("starter", "key", "tiles") if key in item},
            "voice": _voice(lesson, "questions"), "src": f"questions/0/{item_no}",
        }
    for set_no, group in enumerate(lesson.get("prompts", ())):
        for item_no, item in enumerate(group["items"]):
            yield {"kind": "ask", **item, "voice": _voice(lesson, "prompts", group.get("read_aloud", True)),
                   "src": f"prompts/{set_no}/{item_no}"}


def _read(lesson, field, set_no, item_no, text, *, setting=True, tiles=None):
    item = {"kind": "read", "text": text, "answer": text, "voice": _voice(lesson, field, setting),
            "src": f"{field}/{set_no}/{item_no}"}
    if tiles:
        item["tiles"] = tiles
    return item


def _sentences_and_words(lesson):
    for item_no, item in enumerate(lesson["sentences"]):
        fill = next(iter(item["fills"]), "")
        text = item["text"].replace("___", fill, 1)
        tiles = [tile.replace("___", fill, 1) for tile in item.get("tiles", ())]
        yield _read(lesson, "sentences", 0, item_no, text, tiles=tiles)
    for item_no, item in enumerate(lesson["cards"]):
        yield _read(lesson, "words", 0, item_no, item["word"])


def _other(lesson):
    for section in ("true_false", "pairs", "sorts", "orders", "values", "opinions", "magnets", "stories"):
        for set_no, group in enumerate(lesson.get(section, ())):
            if section == "pairs":
                texts = [item["left"] for item in group["items"]]
            elif section == "sorts":
                texts = [item["text"] for bin_ in group["bins"] for item in bin_["items"]]
            elif section == "stories":
                texts = [match.strip() for page in group["pages"]
                         for match in re.findall(r"[^.?!。？！]+[.?!。？！]*", _GAP.sub(r"\1", page))]
            elif section == "magnets":
                texts = [" ".join(group["tiles"])]
            else:
                texts = [item["text"] for item in group["items"]]
            for item_no, text in enumerate(texts):
                yield _read(lesson, section, set_no, item_no, text, setting=group.get("read_aloud", True))


def ask_list(lesson):
    """Return the ordered list, the duplicate count and whether the list was cut."""
    unique = {}
    repeated = 0
    for source in (_ask, _sentences_and_words, _other):
        for item in source(lesson):
            if not item["text"] or len(item["text"]) > 160:
                continue
            key = fold(item["text"])
            if key in unique:
                repeated += 1
            else:
                unique[key] = item
        if unique:
            break
    items = [{"n": index, **item} for index, item in enumerate(unique.values(), 1) if index <= 300]
    return items, repeated, len(unique) > 300


def _gap(item, key, taught):
    tokens = words(item, taught)
    for candidate in tokens:
        if word_key(candidate) != key:
            continue
        prefix = len(candidate) - len(candidate.lstrip("".join(ch for ch in candidate if not ch.isalnum())))
        last = len(candidate)
        while last > prefix and not candidate[last - 1].isalnum():
            last -= 1
        if taught in _NO_SPACES and "tiles" in item:
            at = item["text"].find(candidate[prefix:last])
            if at >= 0:
                return item["text"][:at] + "___" + item["text"][at + last - prefix:]
        else:
            token = re.escape(candidate[prefix:last])
            return re.sub(rf"(?<![^\W_]){token}(?![^\W_])", "___", item["text"], count=1)
    return None


def cuts(items, taught):
    item_words = [[(word_key(word), word) for word in words(item, taught)] for item in items]
    distinct = {}
    by_first = defaultdict(list)
    by_count = defaultdict(list)
    frequencies = Counter(key for tokens in item_words for key in {key for key, _ in tokens if key})
    used, gapped_seen = set(), set()
    keys, gapped, tiles, mixed = [], [], [], []
    shared = False
    for item, tokens in zip(items, item_words):
        raw_words = [word for _, word in tokens]
        tiles.append(raw_words)
        if tokens:
            if tokens[0][0]:
                by_first[tokens[0][0]].append(" ".join(raw_words[1:]))
            by_count[len(tokens)].append(item["text"])
        for key, word in tokens:
            if key:
                distinct.setdefault(key, word.strip(".,!?;:。！？"))
        chosen, gap = None, None
        if "key" in item:
            chosen = word_key(item["key"])
            gap = _gap(item, chosen, taught)
            shared |= chosen in used
        else:
            candidates = sorted((key for key, word in tokens if sum(ch.isalpha() for ch in key) >= 3),
                                key=lambda key: (frequencies[key], -len(key)))
            for key in candidates:
                if key not in used and (candidate := _gap(item, key, taught)) and candidate not in gapped_seen:
                    chosen, gap = key, candidate
                    break
        if chosen:
            used.add(chosen)
        if gap:
            gapped_seen.add(gap)
        keys.append(chosen)
        gapped.append(gap)
        if len(raw_words) >= 3 and raw_words[1] != raw_words[2]:
            mixed.append(" ".join([raw_words[0], raw_words[2], raw_words[1], *raw_words[3:]]))
    groups = by_first if 2 <= len(by_first) <= 8 else by_count if 2 <= len(by_count) <= 8 else {}
    return {"keys": keys, "gapped": gapped, "tiles": tiles, "mixed": mixed, "groups": dict(groups),
            "first_word_group_count": len(by_first), "different_word_count": len(distinct),
            "different_words": list(distinct.values())[:40], "shared_key": shared}


def summary(lesson):
    """The maker and cards use one set of counts."""
    asks, _, _ = ask_list(lesson)
    counts = {field: len(lesson.get(field, ())) for field in (
        "cards", "sentences", "questions", "groups", "true_false", "pairs", "sorts",
        "orders", "values", "opinions", "stories", "magnets", "prompts")}
    counts.update(
        title=lesson["title"], taught_in=lesson["taught_in"], meanings_in=lesson["meanings_in"],
        ask_count=len(asks), asks=len(asks),
        prompts=sum(len(group["items"]) for group in lesson.get("prompts", ())),
        gap_sentences=sum("___" in item["text"] for item in lesson["sentences"]),
        cards_with_meaning=sum(bool(item["meaning"]) for item in lesson["cards"]),
        cards_with_picture=0, cards_with_both=0, cover=[],
    )
    return counts
