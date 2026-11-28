"""Recognize more name-like contexts using the retained teaching lexicons."""
import re

from ..lesson_library.lexicon import READING_PLAIN
from ..lesson_library.snorm import T2S
from ..lesson_library import zhdict
from .teacher_lexicon import _PLACES, _wordlist


_HAN_RUN = re.compile(r"[㐀-鿿]+")
_SPACED_HAN = re.compile(r"(?<![㐀-鿿])([㐀-鿿])\s+([㐀-鿿])\s+([㐀-鿿])(?![㐀-鿿])")
_HAN_PERSON = re.compile(r"(?:我[和跟]|同學[：:]|同学[：:]|叫做?|名叫)([㐀-鿿]{2,3})")
_HAN_PERSON_END = re.compile(r"([㐀-鿿]{2,3})(?=同[學学]|今天沒來|今天没来)")
_HAN_ATTRIBUTE = re.compile(r"^([㐀-鿿]{2})(?=很[高矮忙]|坐在|請假|请假)")
_HAN_NICKENTIRE = re.compile(r"([小阿][㐀-鿿]|([㐀-鿿])\2)")
_WORD = re.compile(r"\b[A-Za-z]{2,12}\b")
_ROMAN = re.compile(r"\b([A-Za-z]{2,8})[ ,\-]+([A-Za-z]{2,8})(?:[ \-]+([A-Za-z]{2,8}))?\b")
_HYPNAME = re.compile(r"\b([A-Z][a-z]{1,7})-([A-Za-z]{2,8})\b")
_TITLE = re.compile(r"(?:\b(?i:coach|principal|aunt|uncle|grandma|grandpa|teacher)\.?\s+|(?:老師|老师)\s+)([A-Z][a-z]{2,})")
_PERSON = re.compile(r"\b([A-Z][a-z]+)(?: and ([A-Z][a-z]+))? "
                     r"(?:is absent|are (?:sisters|brothers)|is (?:in my class|our classmate))\b")
_INITIAL = re.compile(r"\b(?:([A-Z][a-z]+) [A-Z]\.(?![A-Za-z])|[A-Z]\. ([A-Z][a-z]+)\b)")
_NOMINAL = re.compile(r"(?=(\b[A-Z][a-z]+) ([A-Z][a-z]+)\b)")
_REDUP = re.compile(r"([a-z]{2,3})\1")
_NONPERSON_REPEATS = frozenset("mama papa dada tutu yoyo bonbon couscous tartar beriberi murmur tomtom".split())
_SYLLABLES = {word for word in READING_PLAIN.values() if word.isascii() and word.isalpha()} | set("""
    hsiao hsin hsiu hsu hsien hsieh hsing hsuan hsueh chih chia chien chieh chin ching chiu chiung chou chu chuan
    chun chung tsai tsao tse tsou tsung tzu szu ssu jung jen jou kuo kuan kuang kung kai kang ko kao pai pao pei
    peng pi pin ping po tai tan tang te teng ti tien ting to tu tuan tun tung wei wen yeh yi yu yun yung
""".split())


def _name_syllables(word):
    return any(word[:index] in _SYLLABLES and word[index:] in _SYLLABLES for index in range(2, len(word) - 1))


def _roman_name(match, surnames, vocabulary):
    a, b, c = (part.lower() if part else "" for part in match.groups())
    if (a in surnames and b in _SYLLABLES and c in _SYLLABLES) or (c in surnames and a in _SYLLABLES and b in _SYLLABLES):
        if sum(word in vocabulary for word in (a, b, c)) < 2 or "-" in match[0] or "," in match[0]:
            return match[0]
    first_pair = match[1].istitle() and match[2].istitle() and not (a in vocabulary and b in vocabulary)
    if first_pair and a in _SYLLABLES and b in _SYLLABLES:
        return match.string[match.start(1):match.end(2)]
    return None


def _english(value, given, surnames):
    if not _WORD.search(value):
        return
    vocabulary = _wordlist()
    value = _PLACES.sub(lambda match: " " * len(match[0]), value)
    for match in _PERSON.finditer(value):
        yield from (name for name in match.groups() if name)
    for match in _TITLE.finditer(value):
        if match[1].lower() in surnames or match[1].lower() in given:
            yield match[0]
    for match in _INITIAL.finditer(value):
        if (match[1] and match[1].lower() in given) or (match[2] and match[2].lower() in surnames):
            yield match[0]
    for match in _NOMINAL.finditer(value):
        first, last = match[1].lower(), match[2].lower()
        if first in given and last not in vocabulary:
            yield value[match.start(1):match.end(2)]
    for token in _WORD.finditer(value):
        match = _ROMAN.match(value, token.start())
        roman = match and _roman_name(match, surnames, vocabulary)
        if roman:
            yield roman
        word = token[0].lower()
        if word not in vocabulary and _name_syllables(word):
            yield token[0]
        elif token[0].istitle() and _REDUP.fullmatch(word) and word not in _NONPERSON_REPEATS:
            yield token[0]
    for match in _HYPNAME.finditer(value):
        if match[1].lower() in _SYLLABLES and match[2].lower() in _SYLLABLES:
            yield match[0]


def _han(value, given, surnames):
    for match in _SPACED_HAN.finditer(value):
        family, first, second = [word.translate(T2S) for word in match.groups()]
        if family in surnames and first in given and second in given:
            yield match[0]
    for pattern in (_HAN_PERSON, _HAN_PERSON_END, _HAN_ATTRIBUTE):
        for match in pattern.finditer(value):
            name = match[1][-2:] if pattern is _HAN_PERSON_END else match[1][:2]
            if set(name.translate(T2S)) <= given and not zhdict.is_word(name):
                yield name
    for run in _HAN_RUN.finditer(value):
        name = run[0]
        folded = name.translate(T2S)
        nickname = _HAN_NICKENTIRE.fullmatch(name)
        if nickname and folded[-1] in given and not zhdict.is_word(name):
            yield name
        if len(name) == 2 and name == value.strip(" .!?。！？") and set(folded) <= given:
            if not zhdict.is_word(name):
                yield name


def additional_names(value, *, given, surnames, han_given, han_surnames):
    """Emit possible names for author review. The caller supplies the existing name lists."""
    yield from _english(value, given, surnames)
    with zhdict.without_cache():
        yield from _han(value, han_given, han_surnames)
