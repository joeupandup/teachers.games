"""The library's search data beside the facets, read from ../taxonomy.json -> "search" (taxonomy_terms and
taxonomy_relations rows in production; editors change rows, not code).

Same names as the search-first prototype's lexicon, plus the grafts: request phrases, single-character 國語 fillers,
cue words, contrast words, and the same-sound reading table.
"""
import json
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
TAX = json.loads((HERE / "data" / "taxonomy.json").read_text(encoding="utf-8"))
S = TAX["search"]

MEMBER = S["member_words"]
EXTRA_FORMS = [(e["facet"], e["value"], e["forms"]) for e in S["extra_forms"]]
SEARCH_ONLY = {(e["facet"], e["value"], f) for e in S["extra_forms"] if e["kind"] == "search_only" for f in e["forms"]}
SOFT_CHIP_TYPE_FORMS = set(S["soft_chip_type_forms"])
CARTRIDGE_FORMS = {int(k): v for k, v in S["cartridge_forms"].items()}
RELATED = {(r["a"], r["b"]): r["weight"] for r in S["related_grammar"]}
FILLER = set(S["fillers"]["en"]) | set(S["fillers"]["zh_chars"])
REQUEST_PHRASES = S["request_phrases"]["en"] + S["request_phrases"]["zh"]
CUE_WORDS = {k: list(v) for k, v in S["cue_words"].items()}
CONTRAST_WORDS = set(S["contrast_words"])
FIRST_DAY_FORMS = S["first_day"]["forms"]
FIRST_DAY_GROUP = [(g["topic"], g["weight"]) for g in S["first_day"]["group"]]
INTENT_CHIP_TYPES = {k: (set(v["chip_types"]), v["weight"]) for k, v in S["intent_chip_types"].items()}


def member_entries():
    """(topic, word or phrase) pairs."""
    for topic, spec in MEMBER.items():
        for w in spec["words"]:
            yield topic, w
        for ph in spec["phrases"]:
            yield topic, ph


# ----------------------------------------------------------------------------------------------- same-sound readings
def _toneless(r):
    r = unicodedata.normalize("NFD", r.lower()).replace("ü", "v")
    return "".join(c for c in r if unicodedata.category(c) != "Mn")


def _load_readings():
    toned, plain = {}, {}
    for line in (HERE / "data" / "readings.tsv").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        ch, _, r = line.partition("\t")
        r = r.strip()
        if ch and r and " " not in r:
            toned[ch] = r
            plain[ch] = _toneless(r)
    return toned, plain


READING, READING_PLAIN = _load_readings()
