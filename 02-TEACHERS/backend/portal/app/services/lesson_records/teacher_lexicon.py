"""Teacher-only English marking, with stable vocabulary and place guards."""
from functools import lru_cache
import gzip
import json
from pathlib import Path
import re
import unicodedata

from .teacher_normalization import fold


_DATA = Path(__file__).with_name("data")
_DRAFT = json.loads((_DATA / "teacher-safety-words.json").read_text(encoding="utf-8"))["english"]
_GUARDS = json.loads((_DATA / "teacher-english-guards.json").read_text(encoding="utf-8"))
_PLACE_WORDS = Path(__file__).parents[1] / "lesson_library" / "data" / "en_places.txt"
_ORDINARY_AMBERS = ("drop dead", "suck my", "hand job", "horny")
_TOKEN = re.compile(r"[a-z0-9]+(?:[@$!][a-z0-9]+)*")
_MASKABLE = re.compile(r"[a-z*#]+")
_LETTERS = re.compile(r"[a-z]+")
_ENDING = ("s", "es", "ed", "d", "ing", "in", "er", "ers", "y", "ey", "ie", "ier", "iest", "ty",
           "head", "heads", "hole", "holes", "face", "faces", "bag", "bags", "wit", "wits", "load", "loads",
           "z", "o", "os", "ography", "ographic", "ic", "ism", "ist", "ists", "ous", "ity", "ry", "sm", "off")
_LEET = str.maketrans("013457@$!", "oieastasi")
_STRETCH = re.compile(r"([a-z])\1{2,}")
_SINGLE_LETTERS = re.compile(r"(?<![a-z0-9@$!])[a-z0-9@$!](?:[^a-z0-9@$!]+[a-z0-9@$!]){2,15}(?![a-z0-9@$!])")
_SPLIT = re.compile(r"(?=\b([a-z]{1,8})[\s_.-]+([a-z]{1,8})\b)")
_ABBREVIATIONS = frozenset("""mrs mr dr st pls thx cvc tv dvd cd pc ccvc cvcc nt ppt pdf html nth
    hmm shh brr pst tsk grr zzz rpg sms mms wc bbq km cm mm kg ml nyc usb gps dj mc mvp cnn bbc lgbt""".split())


def _edge(value):
    return re.compile(r"(?<![a-z0-9])" + value + r"(?![a-z0-9])")


_BENIGN = [_edge(r"\s+".join(re.escape(word) for word in span.split())) for span in _GUARDS["benign"]]
_PLACE_TERMS = set(_GUARDS["places"]) | {
    word.capitalize() for line in _PLACE_WORDS.read_text(encoding="utf-8").splitlines()
    if not line.startswith("#") for word in line.split()
}
_PLACES = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(_PLACE_TERMS, key=lambda s: (-len(s), s))))
                     + r")(?!\w)")


def _base_forms(word, endings):
    if not endings:
        return {word}
    return {word, *(word + end for end in _ENDING)}


def _phrase(word):
    # The first word carries an ordinary verb ending; the final noun may be plural.
    first, *rest = word.split()
    forms = {first, first + "s", first + "es", first + "ing"}
    if first.endswith("e"):
        forms.add(first[:-1] + "ing")
    if first.endswith(("op", "it")):
        forms.add(first + first[-1] + "ing")
    parts = ["(?:" + "|".join(map(re.escape, sorted(forms))) + ")", *map(re.escape, rest)]
    if len(parts) > 1:
        parts[-1] += "(?:s|es)?"
    return _edge(r"[^a-z0-9]+".join(parts))


def _word_rules(rank):
    words, exact, others = set(), set(), []
    rows = [row for row in _DRAFT[rank] if row not in _ORDINARY_AMBERS]
    if rank == "amber":
        rows.extend(_ORDINARY_AMBERS)
    for row in rows:
        if row.startswith("="):
            exact.add(row[1:])
            continue
        base = row.rstrip("*")
        if _LETTERS.fullmatch(base):
            words.update(_base_forms(base, row.endswith("*")))
        elif " " in row:
            others.append(_phrase(row))
        else:
            escaped = re.escape(row)
            others.append(_edge(escaped) if row.isascii() else re.compile(escaped))
    return words, exact, others


_RULES = {rank: _word_rules(rank) for rank in ("red", "amber")}
_RED_WORDS = _RULES["red"][0]
_RED_BASES = {row.rstrip("*") for row in _DRAFT["red"] if _LETTERS.fullmatch(row.rstrip("*"))
              and len(row.rstrip("*")) >= 3 and row not in _ORDINARY_AMBERS}


def _sound(word):
    word = word.replace("ph", "f").replace("ck", "k").replace("q", "k").replace("x", "ks")
    word = re.sub(r"(?<=[^aeiou])v(?=[^aeiou])", "u", word)
    return re.sub(r"(.)\1+", r"\1", word[:-1] + "s" if word.endswith("z") else word)


_SOUNDS = {_sound(base) for base in _RED_BASES if len(base) >= 4}
_VOWELLESS = {skeleton for base in _RED_BASES if len(base) >= 4
              for skeleton in (re.sub(r"[aeiouy]", "", base),) if len(skeleton) >= 3} - _ABBREVIATIONS


@lru_cache(maxsize=1)
def _wordlist():
    with gzip.open(_DATA / "teacher-english-words.txt.gz", "rt", encoding="ascii") as source:
        return frozenset(source.read().splitlines())


def _clear(value):
    for pattern in _BENIGN:
        value = pattern.sub(" ", value)
    return value


def _rank_direct(value):
    words = _TOKEN.findall(value)
    for rank, (listed, whole, other) in _RULES.items():
        if value.strip() in whole or any(word in listed for word in words) or any(pattern.search(value) for pattern in other):
            return rank
    return None


def _masked(word, vocabulary):
    masked = "*" in word or "#" in word
    disguised_x = len(word) > 3 and word.count("x") == 1 and "x" in word[1:-1] and word not in vocabulary
    if not (masked or disguised_x) or len(word.strip("*#")) < 2:
        return False
    pattern = "".join(r"[a-z]{1,2}" if char in "*#" else r"[aeiou]" if char == "x" and disguised_x else char
                      for char in word)
    return any(re.fullmatch(pattern, candidate) for candidate in _RED_WORDS)


def _disguised_word(word, vocabulary):
    if word not in vocabulary and (word in _VOWELLESS or _sound(word) in _SOUNDS):
        return True
    return any(base in word and base != word for base in _RED_BASES)


def _derived(value, vocabulary):
    for word in _MASKABLE.findall(value):
        if _masked(word, vocabulary):
            return True
        if len(word) >= 3 and _LETTERS.fullmatch(word) and _disguised_word(word, vocabulary):
            return True
    for left, right in _SPLIT.findall(value):
        joined = left + right
        if not (left in vocabulary and right in vocabulary) and (joined in _RED_WORDS or _disguised_word(joined, vocabulary)):
            return True
    return False


def rank(value):
    """Mark derived forms amber. Only direct list matches can mark a line red."""
    normalized = unicodedata.normalize("NFKC", value)
    direct = _clear(fold(normalized))
    direct_rank = _rank_direct(direct)
    if direct_rank:
        return direct_rank
    # Keep the original case until capitalized territory names are removed from sound comparisons.
    source = _clear(fold(_PLACES.sub(" ", normalized)))
    unaccented = "".join(c for c in unicodedata.normalize("NFKD", source) if not unicodedata.combining(c))
    if not re.search(r"[a-z]", unaccented):
        return None
    leet = _TOKEN.sub(lambda m: m[0].translate(_LEET) if re.search(r"[a-z]", m[0]) else m[0], unaccented)
    joined = _SINGLE_LETTERS.sub(lambda m: "".join(c for c in m[0] if c.isascii() and (c.isalnum() or c in "@$!"))
                                 .translate(_LEET), leet)
    vocabulary = _wordlist()
    for candidate in {_clear(variant) for variant in (source, unaccented, leet, joined, _STRETCH.sub(r"\1", leet))}:
        if _rank_direct(candidate) or _derived(candidate, vocabulary):
            return "amber"
    return None
