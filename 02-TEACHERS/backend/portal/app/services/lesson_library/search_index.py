"""Generation-local index shared by the candidate routes, filters and counts."""
from collections import Counter, defaultdict
from copy import copy
from hashlib import sha256
import re

from . import concepts
from . import lexicon
from . import postings
from .profile import phonics_stage, sort_values
from . import snorm


UNIT_TITLE = re.compile(r"(?<![a-z])(?:unit|u|lesson|l)\s*(\d{1,2})(?![0-9])")
FACETS = {"topic", "grammar", "phonics", "subject_primary", "chip_type", "fits", "first_day"}
IMPACT_BITS = 13
IMPACT_FULL = (1 << IMPACT_BITS) - 1
FILTERS = {"grade", "level", "chip_type", "fits", "subject", "meaning", "language", "reviewed",
           "board_ok", "topic", "grammar", "phonics", "series", "publisher", "book", "unit"}


def lesson_units(profile):
    aligned = {a["unit"] for a in profile.align if a.get("unit") is not None}
    if aligned:
        return aligned
    return {int(m.group(1)) for m in UNIT_TITLE.finditer(snorm.fold(profile.title))}


def matching_alignment(a, qa):
    """Each posting is from one alignment, so book and unit cannot match two different rows."""
    series, pub, market, book, unit, source = a
    bbm = qa.get("book_by_market")
    if qa.get("series") and series != qa["series"]:
        if series or not pub or pub != concepts.D.series[qa["series"]].get("publisher_id"):
            return 0.0
    if qa.get("publisher") and not qa.get("series") and pub != qa["publisher"]:
        return 0.0
    if qa.get("market") and series and market != qa["market"]:
        return 0.0
    if bbm:
        if series and market not in bbm:
            return 0.0
        book_ok = book in ({str(bbm[market])} if series else set(map(str, bbm.values())))
    else:
        book_ok = "book" not in qa or book == str(qa["book"])
    units = qa.get("exam_units") or ([qa["unit"]] if "unit" in qa else None)
    unit_ok = units is None or unit in units
    quality = 1.0 if book_ok and unit_ok else 0.4 if book_ok else 0.15
    return quality if source == "declared" else quality * 0.9


class SearchIndex:
    def __init__(self, lib, *, saved_postings=None):
        self.ids = sorted(lib.by_id)
        self.ordinal = {pid: i for i, pid in enumerate(self.ids)}
        self.post = saved_postings if saved_postings is not None else self._build(lib)
        self.all_listed = (1 << len(self.ids)) - 1
        self.filter_values = defaultdict(list)
        for _, category, value in self.post.keys("filter"):
            self.filter_values[category].append(value)
        self.skills = defaultdict(list)
        for _, skill, strength in self.post.keys("skill"):
            self.skills[skill].append(strength)
        self.strengths = defaultdict(list)
        for _, facet, value, quality in self.post.keys("concept"):
            self.strengths[facet, value].append(quality)

    def _build(self, lib):
        build = postings.Builder()
        duplicate_keys = {profile.id: _duplicate_key(profile) for profile in lib.profiles}
        duplicate_counts = Counter(key for key in duplicate_keys.values() if key is not None)
        nested = defaultdict(list)
        for word in lib.han_forms:
            for n in range(2, len(word)):
                for start in range(len(word) - n + 1):
                    nested[word[start:start + n]].append(word)
        nested = {word: tuple((longer, longer.find(word)) for longer in dict.fromkeys(forms))
                  for word, forms in nested.items()}
        nested_keys = set(nested)
        for row, pid in enumerate(self.ids):
            p = lib.by_id[pid]
            mark = lambda *key: build.mark(key, row)
            frequencies = Counter()
            for col, weight in zip(lib.fts_cols, lib.fts_weights):
                for tok, count in p.tf[col].items():
                    frequencies[tok] += count * weight
            norm = 1.2 * (0.25 + 0.75 * p.dl / lib.avgdl)
            for tok, frequency in frequencies.items():
                mark("term", tok)
                impact = frequency / (frequency + norm)
                for typ, v in (("strict", impact), ("bonus", impact * p.title_variety)):
                    value = round(IMPACT_FULL * v)
                    while value:
                        bit = value & -value
                        mark("impact", typ, tok, bit.bit_length() - 1)
                        value ^= bit
            for word in nested_keys & (p.cols["title"] | p.cols["body"] | p.cols["words"] | p.cols["descr"]):
                if lib._inside_longer(pid, word, supers=nested[word]):
                    mark("nested_only", word)
            for facet, val in p.title_concepts:
                mark("named", facet, val)
            focus = any(f in ("grammar", "phonics") and (src == "declared" or (f, v) in p.title_concepts)
                        for (f, v), (_, src) in p.facets.items())
            if focus:
                mark("focus", "grammar-phonics")
            if p.item_count <= 8:
                mark("short", True)
            if p.proven:
                mark("proven", True)
            if (stage := phonics_stage(p)) is not None:
                mark("phonics-stage", stage)
            if duplicate_counts[duplicate_keys[pid]] > 3:
                mark("duplicates", duplicate_keys[pid])
            for order, score in sort_values(p).items():
                while score:
                    bit = score & -score
                    mark("sort", order, bit.bit_length() - 1)
                    score ^= bit
            prior = max(0, round(lib._prior_cache[pid] * 500))
            while prior:
                bit = prior & -prior
                mark("prior", bit.bit_length() - 1)
                prior ^= bit
            if p.grades:
                mark("graded", True)
            for grade in p.grades:
                mark("filter", "grade", grade)
            for level in p.levels:
                mark("filter", "level", level)
            for typ in p.chip_types:
                mark("filter", "chip_type", typ)
            for fit in p.fits:
                mark("filter", "fits", fit)
            for slug in sorted(p.native_games):
                mark("native-game", slug)
            mark("filter", "subject", p.subject)
            mark("filter", "language", p.taught_in)
            meanings = p.chip["languages"].get("meanings_in", [])
            if isinstance(meanings, str):
                meanings = [meanings]
            for language in meanings or []:
                mark("filter", "meaning", language)
            for field in ("board_ok", "reviewed"):
                mark("filter", field, bool(p.chip.get(field, p.chip["library"].get(field, False))))
            for unit in lesson_units(p):
                mark("filter", "unit", unit)
            for a in p.align:
                ser = concepts.D.series.get(a.get("series"), {})
                pub = ser.get("publisher_id") or a.get("publisher")
                key = (a.get("series"), pub, ser.get("market"), str(a.get("book")), a.get("unit"), a["source"])
                mark("alignment", key)
                for k, v in (("series", a.get("series")), ("publisher", pub), ("book", str(a.get("book")))):
                    if v is not None:
                        mark("filter", k, v)
            for (f, v), (strength, _) in p.facets.items():
                if f in ("topic", "grammar", "phonics") and strength >= 0.5:
                    mark("filter", f, v)
                if f == "skill":
                    mark("skill", v, round(strength * 1000))
        for facet in FACETS:
            if facet == "first_day":
                values = {"start"}
            elif facet == "fits":
                values = set(lexicon.CARTRIDGE_FORMS)
            elif facet == "subject_primary":
                values = {v["id"] for v in concepts.TAX["facets"]["subject"]["values"]}
            else:
                values = {v["id"] for v in concepts.TAX["facets"][facet]["values"]}
            for value in values:
                c = {"facet": facet, "value": value}
                ids = lib._concept_ids(c)
                if (facet, value) == ("subject_primary", "phonics"):
                    ids |= lib.phonics_ids
                for pid in sorted(ids):
                    strength = lib.concept_match(lib.by_id[pid], c)
                    if strength:
                        build.mark(("concept", facet, value, round(strength * 1000)), self.ordinal[pid])
        return build.finish()

    def with_denied(self, ids):
        """Return a request-local index view excluding stale or withdrawn public versions."""
        snapshot = copy(self)
        for lesson_id in ids:
            ordinal = self.ordinal.get(lesson_id)
            if ordinal is not None:
                snapshot.all_listed &= ~(1 << ordinal)
        return snapshot

    def thin_duplicates(self, tiers, scores):
        """Give at most three candidate places to a known copy group, across all tiers."""
        for key in self.post.keys("duplicates"):
            copies = self.post.mask(key)
            remaining = 3
            for index in range(len(tiers) - 1, -1, -1):
                hits = tiers[index] & copies
                if not hits:
                    continue
                picked = postings.take(hits, scores, remaining) if remaining else 0
                tiers[index] = (tiers[index] & ~copies) | picked
                remaining -= picked.bit_count()
        return tiers

    def masks_for(self, facet, value):
        return [(quality, self.post.mask(("concept", facet, value, quality)))
                for quality in self.strengths[facet, value]]

    def score_features(self, kind, tokens, lib, scope, weight):
        """Quantised BM25 accumulation on bit planes. The support is the generation's postings."""
        bits = []
        for tok in tokens:
            n = lib.df[tok]
            if not n:
                continue
            coefficient = max(1e-6, lib.idf(n))
            coefficient = max(1, round(coefficient * 1_000_000))
            for i in range(IMPACT_BITS):
                mask = self.post.mask(("impact", kind, tok, i)) & scope
                if mask:
                    postings.add_bits(bits, mask, coefficient << i)
        maximum = postings.maximum(bits, scope)
        return [(mask, round(weight * (1 << i) / maximum)) for i, mask in enumerate(bits)] if maximum else []

    def scope(self, filters, skip=None):
        scope = self.all_listed
        alignment = {}
        for kind, values in filters.items():
            if kind == skip:
                continue
            if kind not in FILTERS:
                raise ValueError(f"Unknown hard filter: {kind}")
            if not isinstance(values, (tuple, list, set, frozenset)):
                values = [values]
            if kind == "book":
                values = [str(v) for v in values]
            if kind in {"series", "publisher", "book", "unit"}:
                alignment[kind] = values
            scope &= self.post.either(("filter", kind, value) for value in values)
        if len(alignment) > 1:
            # A series/book/unit combination must occur in the same alignment row.
            places = {"series": 0, "publisher": 1, "book": 3, "unit": 4}
            scope &= self.post.either(row for row in self.post.keys("alignment")
                                      if all(row[1][places[kind]] in values for kind, values in alignment.items()))
        return scope

    def filter_counts(self, query_pool, filters, count_visible):
        """Count Exact and Close as the page does after each alternative is selected."""
        return {
            kind: {
                value: count_visible(query_pool & self.scope({**filters, kind: value}))
                for value in values
            }
            for kind, values in self.filter_values.items()
        }


def _duplicate_key(profile):
    head = profile.chip.get("dup_head")
    if head:
        return "group:" + str(head)
    if not profile.lines:
        return None
    # Without a reviewed cluster ID, identical lesson lines have a deterministic common key.
    return "lines:" + sha256("\n".join(sorted(profile.lines)).encode()).hexdigest()
