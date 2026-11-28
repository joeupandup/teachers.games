"""Lesson-library search prototype and its local SQLite comparison index.

The serving selector intersects the current generation's category, alignment, grade,
text and eligibility postings and hydrates a bounded candidate set.
"""
import copy
import json
import math
import re
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from . import profile as CP
from . import concepts
from . import endict
from . import lexicon
from . import postings
from .search_index import SearchIndex, matching_alignment, lesson_units
from . import snorm
from . import zhdict

D = concepts.D
SLOT_W = {"topic": 10.0, "grammar": 10.0, "phonics": 10.0, "book": 12.0, "chip_type": 6.0, "fits": 6.0,
          "first_day": 8.0, "subject_primary": 5.0}
FTS_COLS = ("title", "words", "cats", "meta", "descr", "body", "extra")
FTS_W = (10.0, 6.0, 5.0, 3.0, 3.0, 1.0, 2.0)
PH_PARENT = [("short-", "short-vowels"), ("rime-", "word-families"), ("magic-e-", "magic-e"), ("rc-", "r-controlled"),
             ("vt-", "vowel-teams"), ("dip-", "diphthongs"), ("digraph-", "digraphs"), ("blends-", "blends")]
TODAY = date(2026, 11, 14)
MAX_QUERY = 100        # CH-09: characters kept from a query (client and server)
MAX_CANDIDATES = 1000  # CH-09: the ranker never scores more
RARE_LIMIT = 200       # CH-09: rows the rare-word pass may return
RARE_DF_MAX = 500      # v1.1 (CH-09): a word in more lessons than this is not rare and never enters the rare pass
RARE_TOKENS = 6        # v1.1 (CH-09): at most this many words in the rare pass, rarest first
PER_OWNER = 2          # CH-07: lessons per teacher in the first 10
UNPROVEN_10 = 3        # v1.1 (CH-17): lessons nobody else has used yet, in the first 10 (1 in the first 3)
EXEMPT_KINDS = {"library", "editor"}  # v1.1: seed accounts (ready-made and editor-made lessons) have no per-teacher cap
GRADE_W = 0.5          # CH-06: a grade or age band counts half a category in the tier
BANDS = [(b["id"], set(b["members"])) for b in concepts.TAX["facets"]["grade"]["bands"]]


def _beginner_phonics(reading):
    beginner = any((c["facet"] == "level" and c["value"] in {"pre-a1", "a1"}) or
                   (c["facet"] == "intent" and c["value"] == "below the class level") for c in reading.concepts)
    phonics = any(c["facet"] == "phonics" or
                  (c["facet"] in {"subject_primary", "subject", "skill"} and c["value"] == "phonics")
                  for c in reading.concepts)
    return beginner and phonics


def _without_pills(reading, ignored):
    if not ignored:
        return reading
    reading.concepts = [item for item in reading.concepts
                        if f"concept:{item['facet']}:{item['value']}" not in ignored]
    reading.grades = {grade for grade in reading.grades if f"grade:{grade}" not in ignored}
    reading.residual_pos = [(pos, word) for pos, word in reading.residual_pos if f"word:{pos}" not in ignored]
    reading.residual = [word for _, word in reading.residual_pos]
    for field in ("series", "publisher", "book", "unit"):
        if f"alignment:{field}" in ignored:
            reading.align.pop(field, None)
            if field == "book":
                for dependent in ("book_by_market", "gsem", "semester_hint"):
                    reading.align.pop(dependent, None)
            elif field == "unit":
                reading.align.pop("exam_units", None)
    return reading


def ph_parent(v):
    for pre, par in PH_PARENT:
        if v.startswith(pre):
            return par
    return None


class Library:
    fts_cols = FTS_COLS
    fts_weights = FTS_W

    def idf(self, count):
        return math.log((self.n_docs - count + 0.5) / (count + 0.5))

    def __init__(self, catalogue, suggestions=True, max_candidates=MAX_CANDIDATES, *,
                 indexed_threshold=MAX_CANDIDATES, today=TODAY, saved_postings=None):
        self.max_candidates = max_candidates
        self.indexed_threshold = indexed_threshold
        self.today = today
        cat = json.loads(Path(catalogue).read_text(encoding="utf-8")) if isinstance(catalogue, (str, Path)) else catalogue
        chips = [c for c in cat["chips"] if c["library"]["listed"]]  # private book-page lessons never enter the library
        self.private_ids = {c["id"] for c in cat["chips"] if not c["library"]["listed"]}
        self.profiles = [CP.Profile(c) for c in chips]
        if suggestions:
            CP.neighbour_votes(self.profiles)
        self.by_id = {p.id: p for p in self.profiles}
        for p in self.profiles:
            p.owner = p.chip.get("owner") or p.id   # the test catalogue has one teacher per lesson unless it says so
            p.owner_kind = p.chip.get("owner_kind", "teacher")
            sg = p.chip.get("signals", {})
            # v1.1: proven = another teacher (an account with history) used or praised it, or an editor read it
            p.proven = bool(sg.get("merits", 0) or sg.get("plays_30d", 0) or p.chip.get("reviewed")
                            or p.owner_kind in EXEMPT_KINDS)
            p.lines = {snorm.normalize(x) for x in p.words + p.sents + p.items if x and len(x) > 1}
        self.han_forms = sorted({"".join(k) for k in D.forms if len(k) >= 2 and all(concepts._han1(x) for x in k)},
                                key=len)
        self._build_indexes()
        sig = [p.signals for p in self.profiles]
        self.max_merits = max((s.get("merits", 0) for s in sig), default=0) or 1
        self.max_plays = max((s.get("plays_30d", 0) for s in sig), default=0) or 1
        self._build_terms()
        self.phonics_ids = {p.id for p in self.profiles
                            if any(f == "phonics" and strength >= 0.75 for (f, _), (strength, _) in p.facets.items())}
        self.search_index = SearchIndex(self, saved_postings=saved_postings)

    # ----------------------------------------------------------------------------------------------- index build
    def _build_indexes(self):
        """The category route's lookups (chip_facets by value, grades, alignments, fits): the candidate generator."""
        self.fidx = defaultdict(set)
        self.gidx = defaultdict(set)
        self.aligned = set()
        for p in self.profiles:
            for (f, v) in p.facets:
                self.fidx[(f, str(v))].add(p.id)
            for g in p.grades:
                self.gidx[g].add(p.id)
            if p.align:
                self.aligned.add(p.id)
            for n in p.fits:
                self.fidx[("fits", str(n))].add(p.id)

    def _fields(self, p):
        c = p.chip
        cats = []
        for (f, v), (s, src) in p.facets.items():
            if f in ("topic", "grammar", "phonics", "subject", "skill") and s >= 0.75:
                lab = D.labels.get((f, v))
                if lab:
                    cats += [lab["en"], lab["zh"]]
        meta = [c["declared"].get("level_text") or ""] + [D.label(("grade", g)) for g in sorted(p.grades)]
        for a in p.align:
            v = D.series.get(a.get("series") or "")
            if v:
                meta += [v["label"]["en"], v["label"]["zh-TW"]] + v.get("abbreviations", [])
            meta.append(f"book {a.get('book', '')} unit {a.get('unit', '')}")
        body = list(p.sents) + [x for a in p.answers for x in a[2]] + list(p.items) + list(p.names)
        return {"title": p.title, "words": " | ".join(p.words + [cd.get("meaning", "") for cd in c["content"].get("cards", [])]),
                "cats": " ".join(cats), "meta": " ".join(meta), "descr": c.get("description", ""), "body": " ".join(body)}

    def _build_terms(self):
        t0 = time.perf_counter()
        self.df = Counter()
        spell_words = Counter()
        for p in self.profiles:
            fl = self._fields(p)
            seen, extra = set(), []
            p.cols, p.tf = {}, {}
            for col in FTS_COLS[:-1]:
                toks = snorm.index_tokens(fl[col])
                seen.update(toks)
                p.cols[col] = set(toks)
                p.tf[col] = Counter(toks)
                extra += snorm.extra_tokens(fl[col])
            seen.update(extra)
            spell_words.update(t for t in set().union(*(p.cols[c] for c in FTS_COLS[:-1]))
                               if t.isascii() and t.isalpha() and len(t) >= 3 and not t.startswith("rime"))
            p.cols["extra"] = set(extra)
            p.tf["extra"] = Counter(extra)
            p.dl = sum(sum(c.values()) for c in p.tf.values())
            tt = snorm.index_tokens(p.title)
            # a title that repeats its words ("Weather weather 天氣 weather") earns less of the text bonus (CH-07)
            p.title_variety = min(1.0, (len(set(tt)) / len(tt)) / 0.8) if tt else 1.0
            p.fulltext = " | ".join(snorm.normalize(fl[c]) for c in ("title", "words", "descr", "body"))
            self.df.update(seen)
        vocab = dict(spell_words)
        # A dictionary headword can match a real inflection even if only the inflected form occurs.
        # Stems, rime/glue tokens and non-words are not spelling targets.
        for word in spell_words:
            base = snorm.stem(word)
            if base != word and base in endict.WEB2 and word in endict.inflections(base):
                vocab[base] = max(vocab.get(base, 0), self.df[base])
        for w in D.vocab_words:
            if not w.startswith("rime"):
                vocab[w] = max(vocab.get(w, 0), 2)
        self.speller = snorm.Speller(vocab)
        self.vocab = vocab
        self.n_docs = max(1, len(self.profiles))
        self.avgdl = sum(p.dl for p in self.profiles) / self.n_docs
        self._prior_cache = {p.id: self.prior(p) for p in self.profiles}
        self.build_ms = (time.perf_counter() - t0) * 1000

    # ----------------------------------------------------------------------------------------------- matching
    def concept_match(self, p, c):
        f, v = c["facet"], c["value"]
        if f == "topic":
            if ("topic", v) in p.facets:
                st, src = p.facets[("topic", v)]
                # words alone do not make a lesson "about" a topic when its own title names a grammar or phonics point
                if src in ("detector", "neighbour") and any(f2 in ("grammar", "phonics") for f2, _ in p.title_concepts):
                    st *= 0.6
                return st
            par = D.parent.get(v)
            if par and ("topic", par) in p.facets:
                return 0.35 * p.facets[("topic", par)][0]
            return 0.0
        if f == "grammar":
            best, src0 = p.facets.get(("grammar", v), (0.0, ""))
            if src0 == "detector" and p.subject not in (None, "english"):
                best *= 0.6  # a maths lesson that says "How many are there?" is not a there-is-are lesson
            for (a, b), w in lexicon.RELATED.items():
                other = b if a == v else a if b == v else None
                if other and ("grammar", other) in p.facets:
                    best = max(best, w * p.facets[("grammar", other)][0])
            return best
        if f == "phonics":
            best = p.facets.get(("phonics", v), (0.0, ""))[0]
            for (ff, vv), (s, src) in p.facets.items():
                if ff == "phonics" and ph_parent(vv) == v:
                    best = max(best, s)
                if ff == "phonics" and ph_parent(v) == vv:
                    best = max(best, 0.5 * s)
            return best
        if f == "chip_type":
            return 1.0 if v in p.chip_types else 0.0
        if f == "series":  # the series a teacher named is part of the book slot; here it counts on its own
            return max([1.0 if a.get("series") == v else 0.0 for a in p.align] or [0.0])
        if f == "fits":
            return 1.0 if v in p.fits else 0.0
        if f == "first_day":  # getting to know you first, then rules and classroom language
            return max(w * p.facets.get(("topic", t), (0.0, ""))[0] for t, w in lexicon.FIRST_DAY_GROUP)
        if f == "subject_primary":
            st = p.facets.get(("subject", v), (0.0, ""))[0]
            if v == "phonics":  # a phonics lesson filed under English is still a phonics lesson
                st = max([st] + [s2 for (f2, v2), (s2, src) in p.facets.items() if f2 == "phonics" and s2 >= 0.75])
            return st
        return 0.0

    def align_match(self, p, qa):
        best = 0.0
        bbm = qa.get("book_by_market")
        for a in p.align:
            ser = D.series.get(a.get("series") or "", {})
            a_pub = ser.get("publisher_id") or a.get("publisher")
            if qa.get("series") and a.get("series") != qa["series"]:
                if not (a.get("series") is None and a_pub and a_pub == D.series[qa["series"]].get("publisher_id")):
                    continue
            if qa.get("publisher") and not qa.get("series") and a_pub != qa["publisher"]:
                continue
            if qa.get("market") and ser and ser.get("market") != qa["market"]:
                continue
            if bbm:  # a grade and semester (三上, 7A): each market's own book number
                mk = ser.get("market") if ser else None
                if ser and mk not in bbm:
                    continue
                book_ok = str(a.get("book")) in ({bbm[mk]} if mk else set(bbm.values()))
            else:
                book_ok = "book" not in qa or str(a.get("book")) == str(qa["book"])
            units = qa.get("exam_units") or ([qa["unit"]] if "unit" in qa else None)
            unit_ok = units is None or a.get("unit") in units
            s = 1.0 if book_ok and unit_ok else 0.4 if book_ok else 0.15
            best = max(best, s * (1.0 if a["source"] == "declared" else 0.9))
        return best

    def grade_score(self, p, qgrades):
        if not qgrades:
            return 0.0
        if not p.grades:
            return 0.5
        if p.grades & qgrades:
            return 3.0
        qi = {CP.GRADE_ORDER.index(g) for g in qgrades if g in CP.GRADE_ORDER}
        pi = {CP.GRADE_ORDER.index(g) for g in p.grades if g in CP.GRADE_ORDER}
        d = min(abs(a - b) for a in qi for b in pi) if qi and pi else 9
        return 1.2 if d == 1 else -1.0

    def prior(self, p):
        """Published: 0.35 merits + 0.35 use (30 days) + 0.15 recency (e^-days/120) + 0.15 fit breadth; at most 1.0."""
        s = p.signals
        rec = 0.0
        # CH-07: no recency credit until another teacher has used or praised the lesson (a flood is all "new")
        if s.get("updated") and (s.get("merits", 0) > 0 or s.get("plays_30d", 0) > 0):
            days = max(0, (self.today - date.fromisoformat(s["updated"])).days)
            rec = math.exp(-days / 120)
        return (0.35 * math.log1p(s.get("merits", 0)) / math.log1p(self.max_merits)
                + 0.35 * math.log1p(s.get("plays_30d", 0)) / math.log1p(self.max_plays) + 0.15 * rec
                + 0.15 * min(1.0, p.fits_count / 26))

    # ----------------------------------------------------------------------------------------------- text route
    def _groups(self, r):
        groups, unknown, han_items = [], [], []
        han_run, last = "", None
        items = []
        for pos, t in r.residual_pos:
            if snorm.is_han(t[0]) and last is not None and pos == last + 1 and han_run:
                han_run += t
            else:
                if han_run:
                    items.append(han_run)
                han_run = t if snorm.is_han(t[0]) else ""
                if not snorm.is_han(t[0]):
                    items.append(t)
            last = pos
        if han_run:
            items.append(han_run)
        for t in items:
            if snorm.is_han(t[0]):
                if len(t) == 1:
                    continue  # CH-08: a single Han character only ranks; it never forms a slot or an unknown word
                toks = [t[i:i + 2] for i in range(len(t) - 1)]
                if not all(self.df.get(x) for x in toks):
                    unknown.append(t)
                    continue
                groups.extend((x,) for x in toks)
                han_items.append((len(groups) - 1, t))
                continue
            alts = {t, snorm.stem(t)}
            if not (self.df.get(t) or self.df.get(snorm.stem(t))):
                fixes = self.speller.correct(t)
                if self._repair is not False and fixes and not concepts.protected_word(t, self.vocab) and not endict.is_real(t):
                    r.corrections.append((t, fixes[0]))
                    r.fix_kinds.append("typo")
                    alts = {fixes[0], snorm.stem(fixes[0])}
                elif not concepts.protected_word(t, self.vocab):
                    # an uncommon real word: "Did you mean …?", never applied, and only from an editor's confusable
                    # row or another form of the same word (v1.1: never plum -> plus, alien -> alon)
                    sg = concepts.real_word_suggestion(t, self.speller)
                    if sg:
                        r.suggestions.append((t, sg))
            alts = [a for a in alts if self.df.get(a)]
            if not alts:
                unknown.append(t)
                continue
            groups.append(tuple(sorted(alts)))
        return groups, unknown, han_items

    def _inside_longer(self, pid, word, supers=None):
        """CH-08: True when every place the lesson has this Han word is inside a longer known word (名詞 in 代名詞)."""
        text = self.by_id[pid].fulltext
        if supers is None:
            supers = [(f, o) for f in self.han_forms if len(f) > len(word) for o in [f.find(word)] if o >= 0]
        if not supers:
            return False
        i = text.find(word)
        if i < 0:
            return False
        while i >= 0:
            if not any(text[max(0, i - o):i - o + len(f)] == f for f, o in supers if i - o >= 0):
                return False
            i = text.find(word, i + 1)
        return True

    @staticmethod
    def _bonus_tokens(q, rare=False):
        raw = snorm.index_tokens(q) + snorm.extra_tokens(q)
        out = []
        for t in dict.fromkeys(raw):
            if not t or (len(t) == 1 and snorm.is_han(t)) or t in concepts.COMMON:
                continue  # CH-09: stopwords and single Han characters never enter an OR pass
            if rare and t in lexicon.FILLER:
                continue
            out.append(t)
        return out

    def bonus_scores(self, q, cands, rare=False):
        """The phrase-and-title boost, computed in Python for the candidates only (CH-09). It is FTS5's own bm25 with the
        same column weights (k1 1.2, b 0.75, idf log((N-n+0.5)/(n+0.5))), so the ranking matches the old OR pass, but
        it never touches a lesson outside the candidates, and stopwords and single Han characters never take part.
        rare=True keeps only words that are not common English words or fillers: what makes a lesson 'related' by text."""
        toks = [t for t in self._bonus_tokens(q, rare) if self.df.get(t)]
        if not toks or not cands:
            return {}
        n = self.n_docs
        idf = {t: max(1e-6, math.log((n - self.df[t] + 0.5) / (self.df[t] + 0.5))) for t in toks}
        sc = {}
        k1, b = 1.2, 0.75
        for pid in cands:
            p = self.by_id[pid]
            norm = k1 * (1 - b + b * p.dl / self.avgdl)
            v = 0.0
            for t in toks:
                tf = sum(wt * p.tf[col].get(t, 0) for col, wt in zip(FTS_COLS, FTS_W))
                if tf:
                    v += idf[t] * tf * (k1 + 1) / (tf + norm)
            if v > 0:
                sc[pid] = v * p.title_variety
        self._bonus_scored += len(cands)
        m = max(sc.values()) if sc else 1
        return {k: v / m for k, v in sc.items()}

    def rare_coverage(self, q, cands):
        """Share of the query's uncommon words (by idf) a lesson has anywhere: text makes a lesson 'related' only when
        it covers at least half of them ('present continuous' never answers 'present perfect' through 'present')."""
        toks = [t for t in self._bonus_tokens(q, rare=True) if self.df.get(t)]
        if not toks:
            return {}
        idf = {t: math.log(1 + self.n_docs / (1 + self.df[t])) for t in toks}
        total = sum(idf.values())
        out = {}
        for pid in cands:
            cols = self.by_id[pid].cols
            got = sum(idf[t] for t in toks if any(t in c for c in cols.values()))
            if got:
                out[pid] = got / total
        return out

    # ----------------------------------------------------------------------------------------------- candidates
    def _concept_ids(self, c):
        f, v = c["facet"], str(c["value"])
        ids = set(self.fidx.get((f if f != "subject_primary" else "subject", v), ()))
        if f == "topic":
            par = D.parent.get(c["value"])
            if par:
                ids |= self.fidx.get(("topic", par), set())
        elif f == "grammar":
            for (a, b), w in lexicon.RELATED.items():
                other = b if a == c["value"] else a if b == c["value"] else None
                if other:
                    ids |= self.fidx.get(("grammar", other), set())
        elif f == "phonics":
            for (ff, vv), idset in self.fidx.items():
                if ff == "phonics" and (ph_parent(vv) == c["value"] or ph_parent(c["value"]) == vv):
                    ids |= idset
        elif f == "first_day":
            for t, _ in lexicon.FIRST_DAY_GROUP:
                ids |= self.fidx.get(("topic", t), set())
        return ids

    def _select(self, r, slots, qgrades, book_primary, groups, han_items, q, fits):
        index = self.search_index
        post = index.post
        scope = index.scope(self._filters)
        strict = post.intersect(([("term", token) for token in group] for group in groups), index.all_listed) if groups else 0
        for _, word in han_items:
            strict &= ~post.mask(("nested_only", word))
        self._and_count = max(self._and_count, (strict & scope).bit_count())
        conditions, features = [], []
        pool = strict
        for facet, cs in slots.items():
            slot_hit = 0
            named = 0
            strengths = defaultdict(int)
            amount = SLOT_W.get(facet, 5)
            for c in cs:
                value = c["value"]
                for strength, mask in index.masks_for(facet, value):
                    pool |= mask
                    if strength >= 500:
                        slot_hit |= mask
                        named |= post.mask(("named", facet, value)) & mask
                    strengths[strength] |= mask
                    weight = round(0.3 * amount * strength / len(cs) / 2)
                    features.append((mask, weight))
            stronger = 0
            for strength in sorted(strengths, reverse=True):
                mask = strengths[strength]
                features.append((mask & ~stronger, round(0.7 * amount * strength / 2)))
                stronger |= mask
            conditions.append((slot_hit, 2))
            features.append((named, 500))
        unit_only = "unit" in r.align and not book_primary
        if book_primary:
            matched, alignment = 0, 0
            strengths = defaultdict(int)
            for _, key in post.keys("alignment"):
                strength = matching_alignment(key, r.align)
                if strength:
                    mask = post.mask(("alignment", key))
                    alignment |= mask
                    strengths[strength] |= mask
                    if strength >= 0.5:
                        matched |= mask
            pool |= alignment
            conditions.append((matched, 2))
            stronger = 0
            for strength in sorted(strengths, reverse=True):
                mask = strengths[strength]
                features.append((mask & ~stronger, round(6000 * strength)))
                stronger |= mask
        if unit_only:
            matching = post.mask(("filter", "unit", r.align["unit"]))
            pool |= matching | post.either(key for key in post.keys("alignment"))
            conditions.append((matching, 2))
            features.append((matching, 1000))
        if qgrades:
            grades = post.either(("filter", "grade", g) for g in qgrades)
            pool |= grades
            conditions.append((grades, 1))
            grade_order = CP.GRADE_ORDER
            adjacent = {grade_order[j] for g in qgrades if g in grade_order
                        for i in [grade_order.index(g)]
                        for j in range(max(0, i - 1), min(len(grade_order), i + 2))}
            adjacent = post.either(("filter", "grade", g) for g in adjacent)
            features.extend(((grades, 2000), (adjacent & ~grades, 1100),
                             (~post.mask(("graded", True)), 750)))
        if groups:
            conditions.append((strict, 1))
        rare = self.rare_tokens(r)
        self._rare_postings += sum(self.df[t] for t in rare)
        rare_pool = post.either(("term", t) for t in rare)
        pool |= rare_pool
        if not pool and not conditions and not self._has_unknown:
            pool = index.all_listed  # an empty or intentional browse request
        eligible = pool & scope
        tiers = postings.split_tiers(eligible, conditions)
        self._cands_before_cap = max(self._cands_before_cap, eligible.bit_count())
        counts = self._counts(pool, tiers, conditions, qgrades, unit_only and not slots)
        if not r.structured() and self._has_unknown:
            counts["sections"] = dict.fromkeys(counts["sections"], 0)
            counts["close_bands"] = {}
            counts["filter_counts"] = {}
            counts["_visible_masks"] = (0, 0)
        scores = []
        if eligible.bit_count() <= self._indexed_threshold:
            picked = eligible
            if eligible.bit_count() > self._candidate_budget:
                picked = postings.take(eligible, [], self._candidate_budget)
        else:
            for _, digit in post.keys("prior"):
                postings.add_bits(scores, post.mask(("prior", digit)) & eligible, 1 << digit)
            if "topic" in slots and not ({"grammar", "phonics"} & set(slots)):
                features.append((eligible & ~post.mask(("focus", "grammar-phonics")), 750))
            if r.bilingual:
                features.append((post.mask(("filter", "language", "en")), 2250))
            for c in r.concepts:
                f, v = c["facet"], c["value"]
                if f == "skill":
                    features.extend((post.mask(("skill", v, quality)), round(0.75 * quality))
                                    for quality in index.skills[v])
                elif f in ("level", "subject", "chip_type_soft"):
                    key = "chip_type" if f == "chip_type_soft" else f
                    features.append((post.mask(("filter", key, v)), 750 if f != "subject" else 500))
                elif f == "intent":
                    types, weight = lexicon.INTENT_CHIP_TYPES.get(v, ((), 0))
                    mask = post.either(("filter", "chip_type", typ) for typ in types)
                    features.append((mask, round(weight * 500)))
                    if v == "short":
                        features.append((post.mask(("short", True)), 250))
            if _beginner_phonics(r):
                features.extend((post.mask(key), max(0, round(2000 * (1 - key[1] / 8))))
                                for key in post.keys("phonics-stage"))
            if fits is not None:
                feature = ("native-game", fits) if isinstance(fits, str) else ("filter", "fits", fits)
                features.append((post.mask(feature), 1000))
            features.extend(index.score_features("bonus", self._bonus_tokens(q), self, eligible, 1000))
            strict_tokens = list(dict.fromkeys(token for group in groups for token in group))
            features.extend(index.score_features("strict", strict_tokens, self, strict & eligible, 2000))
            for mask, weight in features:
                postings.add_bits(scores, mask & eligible, weight)
            if self._sort != "relevance":
                scores = []
                for key in post.keys("sort"):
                    if key[1] == self._sort:
                        postings.add_bits(scores, post.mask(key) & eligible, 1 << key[2])
            picked, left = 0, self._candidate_budget
            for tier in reversed(index.thin_duplicates(tiers.copy(), scores)):
                if not tier or not left:
                    continue
                part = postings.take(tier, scores, left)
                picked |= part
                left -= part.bit_count()
        self._candidate_budget -= picked.bit_count()
        self._hydrated += picked.bit_count()
        self._rows_touched += (picked & strict).bit_count()
        ids = [index.ids[i] for i in postings.ordinal_iter(picked)]
        strict_ids = [index.ids[i] for i in postings.ordinal_iter(picked & strict)]
        matched_tokens = list(dict.fromkeys(token for group in groups for token in group))
        within_tier = defaultdict(int)
        for digit, mask in enumerate(scores):
            impact = 1 << digit
            for ordinal in postings.ordinal_iter(picked & mask):
                within_tier[index.ids[ordinal]] += impact
        return ids, self._strict_scores(strict_ids, matched_tokens), counts, within_tier

    def _counts(self, pool, tiers, conditions, qgrades, unit_fallback):
        exact, close = self._section_masks(tiers, conditions, unit_fallback)
        missing_grade = (exact | close) & ~self.search_index.post.either(
            ("filter", "grade", g) for g in qgrades)
        bands = {
            name: (missing_grade & self.search_index.post.either(("filter", "grade", g) for g in members)).bit_count()
            for name, members in BANDS
        } if qgrades else {}

        def count_visible(eligible):
            masks = postings.split_tiers(eligible, conditions)
            exact, close = self._section_masks(masks, conditions, unit_fallback)
            return (exact | close).bit_count()

        return {
            "sections": {"exact": exact.bit_count(), "close": close.bit_count(), "related": 0},
            "close_bands": {k: v for k, v in bands.items() if v},
            "_visible_masks": (exact, close),
            "filter_counts": self.search_index.filter_counts(pool, self._filters, count_visible)
            if self._include_filter_counts else {},
        }

    @staticmethod
    def _section_masks(tiers, conditions, unit_fallback):
        # Count the raw eligible lessons in each section before folding or display caps.
        top = max((i for i, rows in enumerate(tiers) if rows), default=0)
        total_slots = sum(w for _, w in conditions)
        hard = 0
        for rows, weight in conditions:
            if weight == 2:
                hard |= rows
        has_hard_slot = any(weight == 2 for _, weight in conditions)
        floor = max(2 if has_hard_slot else 1, top - 2)
        if not total_slots:
            return tiers[0], 0
        if not top or (has_hard_slot and not any(rows & hard for rows in tiers)):
            return 0, tiers[0] if unit_fallback else 0
        close = 0
        for rows in tiers[floor:total_slots]:
            close |= rows
        return tiers[-1], close

    def _strict_scores(self, ids, tokens):
        """Use the same FTS5 weights on only the AND hits admitted to the ranker."""
        n, b, k1 = self.n_docs, 0.75, 1.2
        idf = {t: max(1e-6, math.log((n - self.df[t] + 0.5) / (self.df[t] + 0.5))) for t in tokens}
        out = {}
        for pid in ids:
            p = self.by_id[pid]
            norm = k1 * (1 - b + b * p.dl / self.avgdl)
            score = 0.0
            for t in tokens:
                tf = sum(wt * p.tf[col].get(t, 0) for col, wt in zip(FTS_COLS, FTS_W))
                score += idf[t] * tf * (k1 + 1) / (tf + norm)
            out[pid] = score
        maximum = max(out.values(), default=1)
        return {pid: score / maximum for pid, score in out.items()}


    def rare_tokens(self, r):
        """v1.1 (CH-09 re-check): the rare-word pass takes the words the reader could not place and the words of the
        categories it did read (sound, letter: what makes a lesson 'related' when few lessons match), but never a
        grade, book, request word, filler or stopword (三年, 年级, 适合, 用的 are gone before this). Han text gives
        bigrams only inside one dictionary word (现在进行式 -> 现在, 进行; never 在进, 行式 or 式选 across words), words
        in at most RARE_DF_MAX lessons, and at most RARE_TOKENS of them, rarest first. So the rows its MATCH visits are
        at most RARE_TOKENS x RARE_DF_MAX (3,000) at any library size."""
        toks, han_runs, run, last = [], [], "", None
        for pos, t in r.residual_pos:
            if snorm.is_han(t[0]):
                run = run + t if (last is not None and pos == last + 1 and run) else t
                if len(run) == 1:
                    han_runs.append(None)
                han_runs[-1] = run
            else:
                run = ""
                if t not in concepts.COMMON and t not in lexicon.FILLER and len(t) >= 3:
                    toks += [t, snorm.stem(t)]
            last = pos
        for c in r.concepts:
            if c["facet"] in ("grade", "band", "intent", "level") or not c.get("span"):
                continue
            span = list(c["span"])
            if all(snorm.is_han(t[0]) for t in span):
                han_runs.append("".join(span))
            else:
                toks += [x for t in span if t not in concepts.COMMON and t not in lexicon.FILLER and len(t) >= 3
                         for x in (t, snorm.stem(t))]
        for text in han_runs:
            if not text or len(text) < 2:
                continue
            spans = zhdict.words(text) if zhdict.available() else [(0, len(text))]
            for a, b in spans:
                toks += [text[i:i + 2] for i in range(a, b - 1)]
        out = sorted({t for t in toks if 0 < self.df.get(t, 0) <= RARE_DF_MAX}, key=lambda t: (self.df[t], t))
        return out[:RARE_TOKENS]

    # ----------------------------------------------------------------------------------------------- search
    def search(self, q, k=10, fits=None, filters=None, include_filter_counts=False, *,
               denied=(), ignored=(), sort="relevance", repair=None):
        # Requests own their counters and denial overlays. Generations are shared read-only.
        request = copy.copy(self)
        if hasattr(self.by_id, "for_request"):
            request.by_id = self.by_id.for_request()
        request._ignored = frozenset(ignored)
        request._sort = sort
        request._repair = repair
        if denied:
            request.search_index = self.search_index.with_denied(denied)
        return request._request_search(q, k, fits, filters, include_filter_counts)

    def _request_search(self, q, k, fits, filters, include_filter_counts):
        t0 = time.perf_counter()
        self._rows_touched = 0
        self._bonus_scored = 0
        self._rare_postings = 0
        self._cands_before_cap = 0
        self._and_count = 0
        self._hydrated = 0
        self._new_waiting = 0
        self._filters = {} if filters is None else filters
        self._include_filter_counts = include_filter_counts
        self._candidate_budget = self.max_candidates
        self._indexed_threshold = self.indexed_threshold
        q = (q or "")[:MAX_QUERY]  # CH-09: a pasted page is cut, never scored whole
        r = concepts.read(q, self.speller, self.vocab, han_df=self.df, repairs=self._repair is not False)
        if self._repair:
            for typed, suggested in r.suggestions:
                if suggested == self._repair:
                    if snorm.is_han(typed[0]):
                        q = snorm.normalize(q).replace(typed, suggested)
                    else:
                        q = re.sub(rf"(?i)\b{re.escape(typed)}\b", suggested, q)
                    r = concepts.read(q, self.speller, self.vocab, han_df=self.df, repairs=self._repair is not False)
                    break
        r = _without_pills(r, self._ignored)
        normalized = snorm.normalize(q)
        bare_filler = normalized in lexicon.FILLER & concepts.COMMON and not r.structured() and not r.residual
        single_letter = len(normalized) == 1 and normalized.isascii() and normalized.isalpha()
        no_terms = bool(q.strip()) and not r.structured() and not r.residual and not r.concepts
        if bare_filler or single_letter or no_terms:
            res = {"matches": [], "apart": [], "unknown": [], "short": True,
                   "note": f"'{q}' is too short to search on its own."}
        else:
            res = self._senses(q, r, k, fits) if r.senses else self._search(q, r, k, fits)
        sugg = list(dict.fromkeys(r.suggestions))
        if not res["matches"] and sugg and self._candidate_budget:
            # CH-01: a real word is never changed; when the library has nothing for it, the lessons for the nearest
            # library word are shown apart under "Did you mean stationery?", and the search box keeps what was typed
            q2 = q
            for a, b in sugg:
                if snorm.is_han(a[0]):
                    q2 = snorm.normalize(q2).replace(a, b)  # 國語: the reader's own (folded) form of both
                else:
                    q2 = re.sub(rf"(?i)\b{re.escape(a)}\b", b, q2)
            r2 = _without_pills(concepts.read(q2, self.speller, self.vocab, han_df=self.df,
                                                 repairs=self._repair is not False), self._ignored)
            alt = self._senses(q2, r2, k, fits) if r2.senses else self._search(q2, r2, k, fits)
            if alt["matches"]:
                res["apart"] = alt["matches"][:k]
                shown = [D.display.get(tuple(snorm.ctoks(b)), b) if snorm.is_han(b[0]) else b for _, b in sugg]
                res["note"] = (res.get("note", "") + " Did you mean " + ", ".join(shown) + "?").strip()
        res["ms"] = round((time.perf_counter() - t0) * 1000, 2)
        if "meaning_counts" not in res:
            res.setdefault("sections", {"exact": 0, "close": 0, "related": 0})
            res.setdefault("close_bands", {})
            res.setdefault("filter_counts", {})
        res.pop("_visible_masks", None)
        res["reading"] = r
        res["rows"] = {"text_rows": self._rows_touched, "bonus_scored": self._bonus_scored,
                       "rare_postings": getattr(self, "_rare_postings", 0),
                       "candidates_before_cap": self._cands_before_cap, "and_count": self._and_count,
                       "hydrated": self._hydrated}
        res["did_you_mean"] = list(dict.fromkeys(r.suggestions)) if len(res["matches"]) < 3 else []
        res["new_waiting"] = getattr(self, "_new_waiting", 0)
        res["fixes"] = [{"typed": a, "shown": b, "kind": kd} for (a, b), kd in zip(r.corrections, r.fix_kinds + ["typo"] * 9)]
        return res

    def _senses(self, q, r, k, fits):
        lists, meaning_counts = [], []
        exact, close = 0, 0
        threshold = self._indexed_threshold
        self._indexed_threshold = threshold // len(r.senses)
        for i, s in enumerate(r.senses):
            facet, _, v = s.partition(":") if ":" in s else ("topic", None, s)
            rr = concepts.read(q, self.speller, self.vocab, han_df=self.df)
            rr.senses = []
            rr.concepts = [{"facet": facet, "value": v, "strong": True, "span": (), "pos": 0}]
            rr.residual, rr.residual_pos = [], []
            remaining = self._candidate_budget
            share = remaining // (len(r.senses) - i)
            self._candidate_budget = share
            result = self._search(q, rr, k, fits)
            lists.append(result["matches"])
            exact_mask, close_mask = result.get("_visible_masks", (0, 0))
            exact |= exact_mask
            close |= close_mask
            meaning_counts.append({"reading": s, "sections": result["sections"],
                                   "close_bands": result["close_bands"], "filter_counts": result["filter_counts"]})
            self._candidate_budget += remaining - share
        self._indexed_threshold = threshold
        out, seen = [], set()
        for i in range(k):
            for lst in lists:
                if i < len(lst) and lst[i]["id"] not in seen:
                    seen.add(lst[i]["id"])
                    out.append(lst[i])
        close &= ~exact
        visible = []
        for match in out[:k]:
            mask = 1 << self.search_index.ordinal[match["id"]]
            section = "exact" if mask & exact else "close" if mask & close else "related"
            visible.append(dict(match, section=section))
        sections = {"exact": exact.bit_count(), "close": close.bit_count(),
                    "related": sum(match["section"] == "related" for match in visible)}
        return {"matches": visible, "apart": [], "unknown": [], "sections": sections,
                "meaning_counts": meaning_counts, "note": "more than one meaning: " + ", ".join(r.senses)}

    def _search(self, q, r, k, fits=None):
        if r.member_reading:
            # the member-word reading yields to the text route when one lesson has every word typed
            words = [t for t in r.member_reading["residual"] if self.df.get(t) or self.df.get(snorm.stem(t))]
            if len(words) == len(r.member_reading["residual"]):
                groups = [[("term", term) for term in {t, snorm.stem(t)}] for t in words]
                if self.search_index.post.intersect(groups, self.search_index.scope(self._filters)):
                    r.concepts = [c for c in r.concepts if c.get("via") != "member words"]
                    r.residual, r.residual_pos = r.member_reading["residual"], r.member_reading["residual_pos"]
        groups, unknown, han_items = self._groups(r)
        self._has_unknown = bool(unknown)
        if unknown and not r.primary() and set(r.residual) <= set(unknown) | {t for t in r.residual if len(t) == 1 and snorm.is_han(t)}:
            # only unknown words beside a subject ("ela phonics"): the subject is the request, as when it stands alone
            for c in r.concepts:
                if c["facet"] == "subject":
                    c["facet"] = "subject_primary"
        slots = defaultdict(list)
        for c in r.primary():
            slots[c["facet"]].append(c)
        for c in r.concepts:
            if c["facet"] == "subject_primary":
                slots["subject_primary"].append(c)
        qa = dict(r.align)
        book_primary = bool(qa.get("series") or qa.get("publisher") or "book" in qa or "book_by_market" in qa)
        unit_only = "unit" in qa and not book_primary
        singles = [t for t in r.residual if len(t) == 1 and snorm.is_han(t)]
        intents0 = [c for c in r.concepts if c["facet"] == "intent"]
        if singles and not slots and not groups and not unknown and not r.structured() and not intents0:
            # only single characters are left (天, or 家法 once its repair is refused): an honest zero, with the
            # lessons that have every one of them shown apart, never "every lesson matches"
            scope = self.search_index.scope(self._filters)
            mask = self.search_index.post.intersect([[("term", t)] for t in singles], scope)
            limit = min(k, self._candidate_budget)
            ids = [self.search_index.ids[i] for i in postings.ordinal_iter(mask, limit)]
            self._hydrated += len(ids)
            self._candidate_budget -= len(ids)
            apart = [{"id": i, "title": self.by_id[i].title, "tier": 0, "score": 0.0, "why": ["text"], "section": "apart"}
                     for i in ids]
            word = concepts.echo_typed(r.raw, "".join(singles))
            note = f"'{word}' is too short to search on its own."
            return {"matches": [], "apart": apart, "unknown": [word], "note": note, "short": True}
        qgrades = set(r.grades)
        cands, strict, counts, indexed_scores = self._select(r, slots, qgrades, book_primary, groups, han_items, q, fits)
        bonus = self.bonus_scores(q, cands)
        rare = self.bonus_scores(q, cands, rare=True)
        cover = self.rare_coverage(q, cands)
        intents = {c["value"] for c in r.concepts if c["facet"] == "intent"}
        soft = [c for c in r.concepts if c["facet"] in ("skill", "level", "subject", "chip_type_soft")]
        beginner_phonics = _beginner_phonics(r)
        slot_names = list(slots) + (["book"] if book_primary else ["unit"] if unit_only else [])
        slot_names += (["grade"] if qgrades else []) + (["words"] if groups else [])
        hard_slots = [x for x in slot_names if x not in ("words", "grade")]
        n_slots = len(slot_names)
        scored = []
        for pid in cands:
            p = self.by_id[pid]
            tier, score, why, hit = 0, 0.0, [], set()
            for facet, cs in slots.items():
                ms = [self.concept_match(p, c) for c in cs]
                best = max(ms)
                if best >= 0.5:
                    tier += 1
                    hit.add(facet)
                    srcs = sorted({p.facets.get((facet, c["value"]), (0, "related"))[1] for c, m in zip(cs, ms) if m >= 0.5})
                    why.append(f"{facet}:{','.join(str(c['value']) for c, m in zip(cs, ms) if m >= 0.5)}"
                               + (f" [{'/'.join(srcs)}]" if facet in ("topic", "grammar", "phonics") else ""))
                score += SLOT_W.get(facet, 5.0) * (0.7 * best + 0.3 * sum(ms) / len(ms))
                if best >= 0.5 and any((c["facet"], c["value"]) in p.title_concepts for c in cs):
                    score += 1.0 * p.title_variety  # the title names what was asked for (once: stuffing earns less)
            # focus: a topic search prefers lessons about the topic over grammar or phonics lessons that only use its words
            if "topic" in slots and not ({"grammar", "phonics"} & set(slots)):
                if any(f in ("grammar", "phonics") and (src == "declared" or (f, v) in p.title_concepts)
                       for (f, v), (st, src) in p.facets.items()):
                    score -= 1.5
            if r.bilingual:
                score += 1.5 if p.taught_in == "en" else -3.0
            if book_primary:
                am = self.align_match(p, qa)
                if am >= 0.5:
                    tier += 1
                    hit.add("book")
                    why.append("book")
                score += SLOT_W["book"] * am
            elif unit_only and qa["unit"] in lesson_units(p):
                tier += 1
                hit.add("unit")
                score += 2.0
                why.append("unit")
            if qgrades and p.grades & qgrades:
                tier += GRADE_W  # CH-06: the grade is a slot, so "exact" means the ages fit too
                hit.add("grade")
                why.append("grade")
            if groups and p.id in strict:
                tier += 0.5  # a free word is weaker evidence than a category: missing a category costs more
                hit.add("words")
                score += 4.0 * strict[p.id]
                why.append("words")
            if hard_slots and not (hit - {"grade", "words"}) and not (groups and p.id in strict):
                if not (bonus.get(p.id, 0) > 0.2 and not unknown) and rare.get(p.id, 0) < 0.3 and \
                        max([self.concept_match(p, c) for cs in slots.values() for c in cs] or [0]) < 0.3:
                    continue
            score += self.grade_score(p, qgrades)
            for c in soft:
                f, v = c["facet"], c["value"]
                if f == "skill":
                    score += 1.5 * p.facets.get(("skill", v), (0.0, ""))[0]
                elif f == "level":
                    score += 1.5 if v in p.levels else 0.0
                elif f == "subject":
                    score += 1.0 if p.subject == v else 0.0
                elif f == "chip_type_soft":
                    score += 1.5 if v in p.chip_types else 0.0
            for it in intents:
                types, w = lexicon.INTENT_CHIP_TYPES.get(it, (set(), 0))
                if types & set(p.chip_types):
                    score += w
                if it == "short" and p.item_count <= 8:
                    score += 0.5
                if it == "nothing specific":
                    score += 0.6 * min(1.0, p.fits_count / 26)
                if it == "below the class level" and (p.levels & {"pre-a1", "a1"} or p.grades & {"K1", "K2", "K3", "G1", "G2"}):
                    score += 1.0
            if beginner_phonics and (stage := CP.phonics_stage(p)) is not None:
                score += 4.0 * (1 - stage / 8)
            fits_natively = fits in (p.native_games if isinstance(fits, str) else p.fits)
            if fits_natively:
                score += 2.0  # CH-18: plays natively in the game in hand; the rest play through the ask turn (D44)
            score += 2.0 * bonus.get(p.id, 0.0)
            score += self.prior(p)
            cat_rel = max([self.concept_match(p, c) for cs in slots.values() for c in cs]
                          + [self.align_match(p, qa) if book_primary else 0.0])
            rel = max(cat_rel, rare.get(p.id, 0.0) if rare.get(p.id, 0.0) >= 0.3 and cover.get(p.id, 0.0) >= 0.5 else 0.0)
            if self._sort != "relevance":
                score = CP.sort_values(p)[self._sort]
            elif indexed_scores:
                score = indexed_scores[p.id] / 500
            scored.append({"id": p.id, "title": p.title, "tier": tier, "score": round(score, 3), "why": why, "rel": rel,
                           "cat_rel": cat_rel, "missing": [x for x in slot_names if x not in hit],
                           "plays": "native" if fits_natively or (fits is None and p.fits_count) else "ask-turn"})
        scored.sort(key=lambda x: (-x["tier"], -x["score"], x["id"]))
        top_tier = scored[0]["tier"] if scored else 0
        top_hard = max([len(set(hard_slots) - set(x["missing"])) for x in scored] or [0])
        if hard_slots and not top_hard:
            top_tier = 0  # only the grade or a free word matched: nothing the teacher asked for is in the library
        if n_slots and not top_tier and not (unit_only and not slots):
            # no lesson matches any part that was asked for (Valentine's Day): an honest zero; lessons that only share
            # a word ('day') are shown apart, never as matches (fix made after the fresh-query run)
            return {"matches": [], "apart": self._fold(scored)[:k], "unknown": unknown,
                    "note": "No lessons for this yet.", **counts}
        if top_tier and n_slots:
            floor = max(1 if hard_slots else 0.5, top_tier - 1)
            keep = [x for x in scored if x["tier"] >= floor]
            if len(keep) < 5:  # few answers: related lessons follow them, marked as related (category kin first)
                rel = sorted((x for x in scored if x["tier"] < floor and x.get("rel", 0) >= 0.3),
                             key=lambda x: (-(x["cat_rel"] >= 0.3), -x["score"]))
                keep += [dict(x, why=x["why"] + ["related"]) for x in rel][:5]
            scored = keep
        for x in scored:  # CH-06: exact means nothing asked for is missing
            x["section"] = "related" if "related" in x["why"] else "exact" if not x["missing"] else "close"
        scored = self._diversify(scored, slots)
        scored = self._fold(scored)
        note = ""
        if unknown:
            unknown = [concepts.echo_typed(r.raw, word) for word in unknown]
            words = ", ".join(unknown)
            if not r.structured():
                # only free words are known (peppa pig: "pig"): an honest zero; their lessons are shown apart
                return {"matches": [], "apart": scored[:k] if n_slots else [], "unknown": unknown,
                        "note": f"No lesson has '{words}' yet.", **counts}
            note = f"No lesson has '{words}'. Showing lessons for the rest of your search."
        if not scored:
            note = note or "No lessons for this yet."
        counts["sections"]["related"] = sum(x["section"] == "related" for x in scored[:k])
        return {"matches": scored[:k], "apart": [], "unknown": unknown, "note": note, **counts}

    def _fold(self, scored):
        """CH-07: a teacher's own near-copies (50 % of lines shared; another teacher's at 80 %) fold under the best one
        ('+N similar'), and the first page shows at most 1 lesson per teacher in the first 3 and 2 in the first 10. The
        rest wait behind '+N more from this teacher' and never fill the first page, even when it has fewer than 10."""
        out, heads, held, per3, per10 = [], [], [], Counter(), Counter()
        unproven = {"3": 0, "10": 0}
        proven_left = sum(1 for x in scored if self.by_id[x["id"]].proven)
        scanned = 0
        for x in scored:
            # v1.1: keep scanning past the first 80 until 10 lessons are showing. At scale, 80 near-copies of two
            # popular lessons folded into 2 results and the page stopped there (found by the cap-safety gate).
            if scanned >= 80 and len(out) >= 10:
                break
            scanned += 1
            p = self.by_id[x["id"]]
            dup = None
            for h in heads:
                q2 = self.by_id[h["id"]]
                a, b = p.lines, q2.lines
                if a and b and len(a & b) / len(a | b) >= (0.5 if q2.owner == p.owner else 0.8):
                    dup = h
                    break
            if dup is not None:
                dup["similar"] = dup.get("similar", 0) + 1
                continue
            heads.append(x)
            if p.proven:
                proven_left -= 1
            exempt = p.owner_kind in EXEMPT_KINDS  # v1.1: seed accounts (library, editors) have no per-teacher cap
            capped = not exempt and (per10[p.owner] >= PER_OWNER or (len(out) < 3 and per3[p.owner] >= 1))
            # v1.1 (CH-17): lessons nobody else has used yet fill at most 3 of the first 10 and 1 of the first 3
            # while used ones are waiting, so 5 new accounts cannot fill page one between them
            ring = (not p.proven and proven_left > 0 and
                    (unproven["10"] >= UNPROVEN_10 or (len(out) < 3 and unproven["3"] >= 1)))
            if len(out) < 10 and (capped or ring):
                held.append(x)
                continue
            if len(out) < 3:
                per3[p.owner] += 1
                if not p.proven:
                    unproven["3"] += 1
            per10[p.owner] += 1
            if not p.proven:
                unproven["10"] += 1
            out.append(x)
        page = []
        for x in out:
            page.append(x)
        # a held lesson may come back after position 3 once its teacher is under the cap there
        rest = []
        for x in held:
            px = self.by_id[x["id"]]
            o = px.owner
            mine = sum(1 for y in page[:10] if self.by_id[y["id"]].owner == o)
            new_ones = sum(1 for y in page[:10] if not self.by_id[y["id"]].proven)
            if (len(page) >= 3 and len(page) < 10 and (px.owner_kind in EXEMPT_KINDS or mine < PER_OWNER)
                    and (px.proven or new_ones < UNPROVEN_10)):
                page.append(x)
            else:
                rest.append(x)
        new_waiting = 0
        for x in rest:
            o = self.by_id[x["id"]].owner
            last = max((i for i, y in enumerate(page[:10]) if self.by_id[y["id"]].owner == o), default=None)
            if last is not None:
                page[last]["more_from_teacher"] = page[last].get("more_from_teacher", 0) + 1
            elif not self.by_id[x["id"]].proven:
                new_waiting += 1  # v1.1: shown behind "N new lessons nobody has used yet · Show them"
        self._held = rest
        self._new_waiting = new_waiting
        return page + [dict(x, held=True) for x in rest] + scored[scanned:] if len(page) >= 10 else page

    def _diversify(self, scored, slots):
        """Broad one-category queries: no two near-copies, and mix sub-topics and lesson types in the first ten."""
        if len(scored) < 6 or len(slots) != 1 or "topic" not in slots:
            return scored
        head, tail = scored[:25], scored[25:]
        out = []
        while head and len(out) < 10:
            best, bi = None, 0
            for i, x in enumerate(head):
                p = self.by_id[x["id"]]
                pen = 0.0
                for o in out:
                    po = self.by_id[o["id"]]
                    if snorm.normalize(po.title) == snorm.normalize(p.title):
                        pen = max(pen, 3.0)
                    elif set(po.chip_types) == set(p.chip_types) and (po.topics() - {"animals", "food"}) == (p.topics() - {"animals", "food"}):
                        pen = max(pen, 1.5)
                val = x["score"] - pen if x["tier"] == head[0]["tier"] else x["score"] - 100
                if best is None or val > best:
                    best, bi = val, i
            out.append(head.pop(bi))
        return out + head + tail

    # ----------------------------------------------------------------------------------------------- category counts
    def category_counts(self):
        """The static type-ahead file: every category in three scripts, its search forms, and honest counts
        (filed = what the teacher declared, or derived from the lesson's own sections; suggested = read from its title
        or lines, shown apart as 'Also mentions' until someone confirms it). The test catalogue has no confirmations,
        so its 'filed' counts are what teachers declared."""
        filed, sugg = Counter(), Counter()
        for p in self.profiles:
            for (f, v), (s, src) in p.facets.items():
                if f in ("topic", "grammar", "phonics", "subject", "chip_type"):
                    if src in ("declared", "derived") and s >= 0.9:
                        filed[(f, v)] += 1
                    elif s >= 0.55:
                        sugg[(f, v)] += 1
        out = []
        for facet in ("subject", "topic", "grammar", "phonics", "chip_type"):
            for v in concepts.TAX["facets"][facet]["values"]:
                if str(v.get("status", "")).startswith("hidden"):
                    continue  # pinyin and other values hidden until the owner opens the mainland (CH-21)
                key = (facet, v["id"])
                forms = [f for f in v.get("synonyms", {}).get("en", []) + v.get("synonyms", {}).get("zh", [])][:12]
                out.append({"f": facet, "id": v["id"], "en": v["label"]["en"], "zh": v["label"].get("zh-TW", ""),
                            "hans": v["label"].get("zh-Hans", ""), "forms": forms, "n": filed[key], "also": sugg[key]})
        return out
