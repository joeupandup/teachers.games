"""English words the speller must never change (CH-01), and whether a typed word is a real word.

  protected(w)  common words (data/en_common.txt), names (given names, romanised Mandarin surnames) and their endings
                taken off: never repaired. The library's own words and the category words are protected by the
                reader as before.
  is_real(w)    a protected word, or a word of the full dictionary as written (the pinned CMUdict word list). The reader never changes a real word: when the
                library has nothing for it, the page offers "Did you mean …?" and applies nothing (CH-01).
  slip(w)       an editor's row for a real-word slip (data/slips.json; search_word_rules rule='slip'), the one way a
                real word is changed: 'wether' in a teacher's search box is nearly always weather. Editors add rows
                from the weekly zero-result list; the pill always offers the typed word back.

Production uses a frequency list in place of en_common.txt (a word is protected when it is common enough; for example
wordfreq's Zipf 3.0 or more) and a modern dictionary in place of Webster's; the two calls stay the same.
"""
import json
from functools import cache

import cmudict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"


def _words(name):
    out = set()
    for line in (DATA / name).read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        out.update(w.lower() for w in line.split())
    return out


COMMON = _words("en_common.txt")
from ..lesson_records.check import _GIVEN as GIVEN_NAMES, _SURNAMES as SURNAMES
NAMES = GIVEN_NAMES | SURNAMES
SLIPS = json.loads((DATA / "slips.json").read_text(encoding="utf-8"))
PLACES = _words("en_places.txt")
COMMON.update({"satay", "tangyuan", "boba", "tapioca", "bao", "tofu", "tempeh", "miso", "mochi"})


@cache
def _dictionary():
    return frozenset(word.casefold() for word in cmudict.words() if word.isalpha())


class _WordMembership:
    def __contains__(self, word):
        return word in _dictionary()


WEB2 = _WordMembership()


def lemmas(w):
    """The word and what it may be with an ending taken off (two levels: singers -> singer -> sing). -es comes off only
    after s, x, z, ch, sh or o (boxes, watches, potatoes: never 'jobes' -> job); -er, -est and -ly leave at least four
    letters (singer -> sing, quickly -> quick; never 'sumer' -> sum)."""
    out = {w}
    frontier = {w}
    rules = (("iest", ("y",), 3), ("ies", ("y",), 3), ("ied", ("y",), 3), ("ier", ("y",), 3), ("ily", ("y",), 3),
             ("es", ("",), 3), ("s", ("",), 3), ("ed", ("", "e"), 3), ("ing", ("", "e"), 3),
             ("er", ("", "e"), 4), ("est", ("", "e"), 4), ("ly", ("",), 4))
    for _ in range(2):
        nxt = set()
        for x in frontier:
            n = len(x)
            for suf, reps, least in rules:
                if not x.endswith(suf) or n - len(suf) < least:
                    continue
                stem = x[:-len(suf)]
                if suf == "s" and stem.endswith("s"):
                    continue
                if suf == "es" and not stem.endswith(("s", "x", "z", "ch", "sh", "o")):
                    continue
                for r in reps:
                    nxt.add(stem + r)
                if suf in ("ed", "ing", "er", "est") and len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in "aeiouls":
                    nxt.add(stem[:-1])  # stopped -> stop, running -> run, bigger -> big
        nxt -= out
        out |= nxt
        frontier = nxt
    return out


def protected(w):
    return any(x in COMMON or x in NAMES or x in PLACES for x in lemmas(w))


# ---------------------------------------------------------------------------------------------- v1.1 (21 Nov 2026)
# CH-01 (re-check): is_real() looked the typed word up in Webster's as written, and Webster's lists base forms, so
# 'floods', 'plums', 'valleys' and 'stomping' counted as typos and were "repaired" into other categories. A word is
# now real when it is a regular inflection of a dictionary word, by English spelling rules: plums = plum + s, but
# 'stoped' is not stop + ed (a one-syllable consonant-vowel-consonant word doubles: stopped) and 'familys' is not
# family + s by these rules. (A misspelt ending on a word of the common list, such as 'runing', was and is protected
# by protected() and matches through its stem, as on 14 Nov.) Production does the same with a word list that already
# holds inflected forms (the frequency list named in the build plan).
_V = "aeiou"


def _syllables(b):
    groups = 0
    prev = False
    for i, ch in enumerate(b):
        v = ch in _V or (ch == "y" and i > 0)
        if v and not prev:
            groups += 1
        prev = v
    if b.endswith("e") and not b.endswith(("le", "ee", "ye", "oe")) and groups > 1:
        groups -= 1  # a silent final e (make, hope) adds no syllable
    return max(1, groups)


def _cvc(b):
    """Ends consonant-vowel-consonant (stop, quiz: the u of qu counts as a consonant)."""
    if len(b) < 3 or b[-1] in _V + "wxy" or b[-2] not in _V or (b[-2] == "u" and b[-3] == "q"):
        return False
    return b[-3] not in _V or (b[-3] == "u" and len(b) >= 4 and b[-4] == "q")


def inflections(b):
    """The regular inflected forms of a base word, as English spelling makes them."""
    out = set()
    # plural and third person
    if b.endswith(("s", "x", "z", "ch", "sh")):
        out.add(b + "es")
    elif len(b) > 1 and b.endswith("y") and b[-2] not in _V:
        out.add(b[:-1] + "ies")
    elif b.endswith("o"):
        out |= {b + "s", b + "es"}
    elif b.endswith("fe"):
        out |= {b + "s", b[:-2] + "ves"}
    elif b.endswith("f"):
        out |= {b + "s", b[:-1] + "ves"}
    else:
        out.add(b + "s")
    # -ing, -ed, -er, -est
    mono = _syllables(b) == 1
    for suf in ("ing", "ed", "er", "est"):
        if suf == "ing" and b.endswith("ie"):
            out.add(b[:-2] + "ying")
        elif b.endswith("e") and not (suf == "ing" and b.endswith(("ee", "ye", "oe"))):
            out.add((b[:-1] if suf == "ing" else b) + (suf if suf == "ing" else suf[1:]))
        elif suf != "ing" and len(b) > 1 and b.endswith("y") and b[-2] not in _V:
            out.add(b[:-1] + "i" + suf)
        elif _cvc(b):
            out.add(b + b[-1] + suf)
            if not mono:
                out.add(b + suf)  # visited, travelled / traveled: stress decides, so both are accepted
        else:
            out.add(b + suf)
    # -y adjectives, plain form only (stink -> stinky), v1.1. The doubled and e-dropping forms (sunny, shiny) are in
    # Webster's as written, and allowing them made typos real (morry from 'mor', cloty from 'clote')
    if not b.endswith("y") and not b.endswith("e") and not _cvc(b):
        out.add(b + "y")
    # -ly
    if b.endswith("le") and len(b) > 3:
        out.add(b[:-1] + "y")
    elif len(b) > 1 and b.endswith("y") and b[-2] not in _V:
        out.add(b[:-1] + "ily")
    elif b.endswith("ic"):
        out.add(b + "ally")
    else:
        out.add(b + "ly")
    return out


def _bases(w):
    """Every base the typed word may come from (lemmas() plus the short words it leaves alone: cries, dies, knives,
    quizzes). Over-generating is safe: a base counts only when the typed word is one of its regular inflections."""
    out = set(lemmas(w))
    for suf, reps in (("y", ("", "e")), ("ies", ("y", "ie")), ("ied", ("y", "ie")), ("ier", ("y",)), ("iest", ("y",)), ("ily", ("y",)),
                      ("ying", ("ie",)), ("ves", ("f", "fe")), ("es", ("",)), ("s", ("",)), ("ed", ("", "e")),
                      ("d", ("",)), ("ing", ("", "e")), ("er", ("", "e")), ("r", ("",)), ("est", ("", "e")),
                      ("st", ("",)), ("ly", ("", "le")), ("ally", ("",))):
        if w.endswith(suf) and len(w) - len(suf) >= 2:
            stem = w[:-len(suf)]
            for r in reps:
                out.add(stem + r)
            if len(stem) >= 3 and stem[-1] == stem[-2]:
                out.add(stem[:-1])  # stopped -> stop, quizzes -> quiz
    return out


def _plural_of(w, b):
    return w in {b + "s", b + "es", b[:-1] + "ies", b[:-1] + "ves", b[:-2] + "ves"} | _doubled_plural(b)


def inflected_real(w):
    """True when w is a regular inflection of a dictionary word (plums, valleys, stomping, cocoons, planning).
    Which ending made it decides how short the base may be. Webster's holds many short rare words (fam, tele, rune),
    and the typos 'famly' (fam + ly) and 'teling' (tele + ing) must stay typos that are repaired:
      * a plural or third-person form counts for any dictionary base (plums, cells);
      * a doubled consonant (stopped, planning) for a base of 3 or more letters;
      * a plain ending (lacking, jumped, quickly) for a base of 4 or more;
      * a dropped final e (hoping, making) only for a base of 5 or more, or a common word, since 'teling' looks
        exactly like tele + ing."""
    if not WEB2:
        return False
    for base in _bases(w):
        if base == w or not (base in WEB2 or base in COMMON):
            continue
        if not (w in inflections(base) or w in _doubled_plural(base)):
            continue
        n = len(base)
        if _plural_of(w, base):
            return True
        doubled = any(w == base + base[-1] + suf for suf in ("ing", "ed", "er", "est"))
        edrop = base.endswith("e") and any(w == base[:-1] + suf for suf in ("ing",)) or (
            base.endswith("e") and any(w == base + suf for suf in ("d", "r", "st")))
        plain = any(w == base + suf for suf in ("ing", "ed", "er", "est", "ly", "y"))
        if doubled and n >= 3:
            return True
        if edrop and (n >= 5 or base in COMMON):
            return True
        if plain and not edrop and n >= 4:
            return True
        if not (doubled or edrop or plain) and n >= 4:
            return True  # happier, cried, dying, gently, basically
    return False


def _doubled_plural(b):
    return {b + b[-1] + "es"} if b.endswith("z") and _cvc(b) else set()  # quiz -> quizzes


def is_real(w):
    return protected(w) or w in WEB2 or inflected_real(w)


def same_family(a, b):
    """True when two words are forms of one word (tomatos and tomatoes, mammal and mammals): the one kind of
    "Did you mean …?" an English real word may get besides an editor's confusable row."""
    return bool(lemmas(a) & lemmas(b))


# Real words that teachers confuse. Editors keep these rows (search_word_rules rule='confusable'); a real word gets
# "Did you mean …?" only from a row like these or from another form of the same word, never from a word that merely
# looks alike (plum -> plus, knight -> night, racket -> jacket: the re-check's examples).
CONFUSABLES = {}
for _a, _b in (("stationary", "stationery"), ("desert", "dessert"), ("quite", "quiet"), ("lose", "loose"),
               ("loose", "lose"), ("whether", "weather"), ("wether", "weather"), ("then", "than"), ("affect", "effect"),
               ("principle", "principal"), ("compliment", "complement"), ("breath", "breathe"), ("advise", "advice"),
               ("accept", "except"), ("peace", "piece"), ("brake", "break"), ("bare", "bear"), ("hole", "whole"),
               ("weak", "week"), ("piece", "peace"), ("council", "counsel"), ("cloths", "clothes"),
               ("diary", "dairy"), ("dairy", "diary"), ("costume", "custom"), ("cereal", "serial"),
               ("flower", "flour"), ("flour", "flower"), ("aloud", "allowed"), ("pear", "pair"), ("meat", "meet"),
               ("tail", "tale"), ("tale", "tail"), ("sail", "sale"), ("sale", "sail"), ("plain", "plane"),
               ("plane", "plain"), ("right", "write"), ("write", "right"), ("there", "their"), ("its", "it's")):
    CONFUSABLES.setdefault(_a, []).append(_b)


def slip(w):
    return SLIPS["en"].get(w)
