"""What the library knows about a chip: declared facets, derived facets, and the site's suggestions.

Sources and strengths (chip_facets.source / .strength):
  declared 1.00 (the teacher chose it; in production also 'confirmed' suggestions)
  title    0.90 (category words in the title, read by the query reader)
  text     0.75 (category words in the description, topic lines and set titles)
  detector 0.75 (grammar tested by the answers, phonics patterns in the words, topic member words)
  neighbour 0.55 (topics of declared chips that share the most words)
The catalogue's 'truth' block is never read here.
"""
import math
import re
from collections import Counter, defaultdict
from datetime import date

from . import concepts
from . import lexicon
from . import snorm

D = concepts.D
SECTION_TYPES = [("cards", "WORDS"), ("sentences", "SENTENCES"), ("questions", "QUESTIONS"), ("true_false", "TRUE OR FALSE"),
                 ("pairs", "PAIRS"), ("sorts", "SORT"), ("orders", "ORDER"), ("values", "VALUES"), ("opinions", "OPINIONS"),
                 ("stories", "STORY"), ("magnets", "MAGNETS"), ("prompts", "PROMPTS")]
TYPE_SKILL = {"WORDS": ["vocabulary"], "PROMPTS": ["speaking", "discussion"], "OPINIONS": ["speaking", "discussion"],
              "STORY": ["reading"], "MAGNETS": ["writing"], "VALUES": ["knowledge"]}
GRADES = {g["id"]: tuple(g["ages"]) for g in concepts.TAX["facets"]["grade"]["values"]}
GRADE_ORDER = ["toddler", "K1", "K2", "K3", "G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9", "G10", "G11", "G12", "adult"]
CEFR = {"pre-a1": 0, "a1": 1, "a2": 2, "b1": 3, "b2-plus": 4}
GRADE_CEFR = {"toddler": {"pre-a1"}, "K1": {"pre-a1"}, "K2": {"pre-a1"}, "K3": {"pre-a1"}, "G1": {"pre-a1"},
              "G2": {"pre-a1", "a1"}, "G3": {"a1"}, "G4": {"a1"}, "G5": {"a1", "a2"}, "G6": {"a2"}, "G7": {"a2"},
              "G8": {"a2"}, "G9": {"a2", "b1"}, "G10": {"b1"}, "G11": {"b1"}, "G12": {"b1", "b2-plus"}}
PHONICS_STAGE = {value["id"]: value.get("teaching_order", 4)
                 for value in concepts.TAX["facets"]["phonics"]["values"]}


def sort_values(profile):
    signals = profile.signals
    day = signals.get("updated")
    return {"newest": date.fromisoformat(day).toordinal() if day else 0,
            "most-used": max(0, int(signals.get("plays_30d", 0))),
            "worked": max(0, int(signals.get("worked", 0)))}


def phonics_stage(profile):
    return min((PHONICS_STAGE.get(value, 4) for (facet, value), (strength, _) in profile.facets.items()
                if facet == "phonics" and strength >= 0.75), default=None)


DOLCH_PP = set("""a and away big blue can come down find for funny go help here i in is it jump little look make me my not one
play red run said see the three to two up we where yellow you""".split())
DOLCH_P = set("""all am are at ate be black brown but came did do eat four get good have he into like must new no now on our
out please pretty ran ride saw say she so soon that there they this too under want was well went what white who will with yes""".split())


def lines_of(content):
    """Every pupil-facing line, grouped: words (cards), answers (right/wrong options and fills), sentences, items."""
    words, answers, sents, items, names = [], [], [], [], []
    for c in content.get("cards", []):
        words.append(c.get("word", ""))
        items.append(c.get("meaning", ""))
    for s in content.get("sentences", []):
        sents.append(s.get("text", "").replace("___", " ___ "))
        answers.append(("fill", s.get("text", ""), list(s.get("fills", []))))
    for q in content.get("questions", []):
        sents.append(q.get("q", ""))
        answers.append(("q", q.get("q", ""), [q.get("answer", "")] + list(q.get("wrong", []))))
    for tf in content.get("true_false", []):
        names.append(tf.get("title", ""))
        for it in tf.get("items", []):
            sents.append(it.get("text", ""))
    for p in content.get("pairs", []):
        names.append(p.get("title", ""))
        for it in p.get("items", []):
            items.append(it.get("left", ""))
            items.append((it.get("right") or {}).get("text", ""))
    for s in content.get("sorts", []):
        names.append(s.get("title", ""))
        for b in s.get("bins", []):
            names.append(b.get("name", ""))
            items.extend(f.get("text", "") for f in b.get("items", []))
    for o in content.get("orders", []):
        names.append(o.get("title", ""))
        items.extend(f.get("text", "") for f in o.get("items", []))
    for v in content.get("values", []):
        names.append(v.get("title", ""))
        items.extend(f.get("text", "") for f in v.get("items", []))
    for o in content.get("opinions", []):
        names.append(o.get("title", ""))
        items.extend(f.get("text", "") for f in o.get("items", []))
    for st in content.get("stories", []):
        names.append(st.get("title", ""))
        sents.extend(re.sub(r"[\[\]]", "", p) for p in st.get("pages", []))
    for m in content.get("magnets", []):
        names.append(m.get("title", ""))
        items.extend(m.get("tiles", []))
    for p in content.get("prompts", []):
        names.append(p.get("title", ""))
        sents.extend(f.get("text", "") for f in p.get("items", []))
    names += [g for g in content.get("groups", []) if isinstance(g, str)]
    return [w for w in words if w], answers, [s for s in sents if s], [i for i in items if i], [n for n in names if n]


# ---------------------------------------------------------------------------------------------- grammar detectors
IRREG = set("""went ate saw had did made took came got ran swam drank bought wrote sang sat slept gave found flew drove rode
wore met left felt told said thought knew began broke caught chose drew fell forgot grew heard kept lost paid sent spoke stood
taught threw understood won was were""".split())
SETS = [
    ("be-verbs", {"am", "is", "are"}, 2), ("was-were", {"was", "were"}, 2), ("articles-a-an", {"a", "an"}, 2),
    ("demonstratives", {"this", "that", "these", "those"}, 2), ("countable-uncountable", {"some", "any"}, 2),
    ("how-many-much", {"much", "many"}, 2), ("can-ability", {"can", "cant", "cannot"}, 2), ("have-has", {"have", "has"}, 2),
    ("do-does", {"do", "does", "dont", "doesnt"}, 2), ("like-likes", {"like", "likes"}, 2),
    ("possessive-adjectives", {"my", "your", "his", "her", "its", "our", "their"}, 2),
    ("subject-pronouns", {"i", "you", "he", "she", "it", "we", "they"}, 3), ("object-pronouns", {"me", "him", "us", "them"}, 2),
    ("adverbs-frequency", {"always", "usually", "often", "sometimes", "never", "seldom"}, 2),
    ("conjunctions", {"and", "but", "or", "so", "because"}, 2), ("modals", {"should", "must", "have to", "has to"}, 2),
    ("relative-clauses", {"who", "which", "that", "whose"}, 2), ("too-to-so-that", {"too", "so"}, 2),
    ("wh-questions", {"what", "where", "who", "when", "why", "how", "which", "whose"}, 2),
    ("prepositions-place", {"in", "on", "under", "behind", "next to", "between", "in front of", "above", "below", "near"}, 2),
    ("prepositions-time", {"in", "on", "at"}, 2),
]
PATTERNS = [
    ("there-is-are", r"\bthere\s+(?:___|is|are|isnt|arent)\b|\b(?:is|are|___)\s+there\b", 2),
    ("present-continuous", r"\b(?:am|is|are|im|hes|shes|its|theyre|were|youre)\s+(?:not\s+)?\w{2,}ing\b", 2),
    ("past-continuous", r"\b(?:was|were)\s+\w{2,}ing\b", 2),
    ("comparatives", r"\b\w+er\s+than\b|\bmore\s+\w+\s+than\b|___\s+than\b", 2),
    ("superlatives", r"\bthe\s+(?:\w+est|most\s+\w+)\b|\bthe\s+___\b.*\bin\b", 2),
    ("future-will", r"\b(?:will|wont)\b", 3), ("future-going-to", r"\b(?:am|is|are|im)\s+going\s+to\b", 2),
    ("present-perfect", r"\b(?:have|has|havent|hasnt)\s+(?:ever|never|already|just|been|\w+ed|\w+en)\b|\bever\b", 2),
    ("used-to", r"\bused\s+to\b", 2), ("want-would-like", r"\bwould\s+like\b|\bid\s+like\b|\bwants?\s+to\b", 2),
    ("imperatives", r"^(?:please\s+)?(?:dont\s+)?(?:open|close|sit|stand|look|listen|put|take|wash|turn|go|come|be|line|raise|clean|write|read)\b", 3),
    ("lets", r"^lets\b", 2), ("can-requests", r"^(?:can|could|may)\s+(?:i|we)\b", 2), ("passive", r"\b(?:is|are|was|were)\s+\w+(?:ed|en)\s+by\b|\bwas\s+(?:built|made|written|invented)\b", 2),
    ("conditionals", r"^if\b|\bif\b.*\bwill\b", 2), ("too-to-so-that", r"\btoo\s+\w+\s+to\b|\bso\s+\w+\s+that\b", 1),
    ("it-takes-spend", r"\bit\s+takes\b|\bspends?\b|\bspent\b", 2),
    ("sense-verbs", r"\b(?:looks|sounds|smells|tastes|feels)\s+(?:\w+|___)", 2),
    ("causative-verbs", r"\b(?:makes?|made|lets?|has|have)\s+(?:me|him|her|us|them)\s+\w+", 2),
    ("tag-questions", r",\s*(?:isnt|arent|dont|doesnt|cant|wont|didnt|wasnt|werent|is|are|do|does|can|will|did)\s+(?:it|he|she|they|you|we|i)\s*\?", 2),
    ("indirect-questions", r"\b(?:do you know|can you tell me|i wonder)\s+(?:where|what|when|who|how|why|if)\b", 2),
    ("exclamations", r"^(?:what an?|how)\b.*!", 2), ("possessive-s", r"\b\w+s\s+(?:book|bag|pen|dog|cat|car|house|mother|father|toy)\b", 99),
    ("third-person-s", r"\b(?:he|she|it|my \w+|tom|amy)\s+(?:\w+s|___)\b(?!\s+than)", 3),
]


def _norm_opt(s):
    return snorm.normalize(s)


def grammar_suggestions(answers, sents):
    found = Counter()
    for kind, text, opts in answers:
        o = {_norm_opt(x) for x in opts if x}
        if len(o) < 2:
            continue
        for gid, vocab, need in SETS:
            if len(o & vocab) >= need and len(o - vocab) <= max(0, len(o) - need - 1) + (1 if kind == "q" else 0):
                found[gid] += 1
        ing = [x for x in o if x.endswith("ing") and len(x) > 4]
        if len(ing) >= 1 and len(ing) >= len(o) - 1:
            found["present-continuous"] += 1
        past = [x for x in o if x in IRREG or (x.endswith("ed") and len(x) > 3)]
        if past and len(past) >= len(o) / 2:
            found["past-simple-irregular" if any(x in IRREG for x in past) else "past-simple-regular"] += 1
        er = [x for x in o if x.endswith("er") or x.startswith("more ")]
        if len(er) >= 1 and "than" in snorm.normalize(text):
            found["comparatives"] += 1
        est = [x for x in o if x.endswith("est") or x.startswith("most ") or x.startswith("the most")]
        if est:
            found["superlatives"] += 1
        if o & {"like", "likes"} or (len(o) == 2 and any(a + "s" in o or a + "es" in o for a in o)):
            found["third-person-s"] += 1
    for gid, rx, need in PATTERNS:
        r = re.compile(rx)
        n = sum(1 for s in sents if r.search(snorm.normalize(s.replace("___", " ___ ")).replace(" ___ ", " ___ ")))
        if n >= need:
            found[gid] += n
    past_lines = sum(1 for s in sents if re.search(r"\b(?:yesterday|last (?:week|night|year|sunday|monday))\b", s.lower()))
    if past_lines >= 2:
        found["past-simple-regular"] += past_lines
    # one SETS hit is a coincidence; a chip is about a grammar point when two or more lines test it
    return {g: n for g, n in found.items() if n >= 2}


# ---------------------------------------------------------------------------------------------- phonics detectors
DOLCH = set("""a and away big blue can come down find for funny go help here i in is it jump little look make me my not one
play red run said see the three to two up we where yellow you all am are at ate be black brown but came did do eat four get
good have he into like must new no now on our out please pretty ran ride saw say she so soon that there they this too under
want was well went what white who will with yes""".split())
RIMES = sorted({v["id"][5:] for v in concepts.TAX["facets"]["phonics"]["values"] if v["id"].startswith("rime-")}, key=len, reverse=True)
V = "aeiou"


def phonics_suggestions(words, pairs_items, subject, title_hit):
    w = [snorm.normalize(x) for x in words]
    w = [x for x in w if x.isalpha() and x.isascii()]
    out = {}
    n = len(w)
    if n < 3:
        return out
    strict = subject == "phonics" or title_hit
    need = 0.5 if strict else 0.8

    def share(cond):
        k = sum(1 for x in w if cond(x))
        return k, k / n

    for rime in RIMES:
        k, f = share(lambda x, r=rime: x.endswith(r) and len(x) > len(r))
        if k >= 3 and f >= need:
            out["rime-" + rime] = 1
            out["word-families"] = 1
            break
    k, f = share(lambda x: len(x) == 3 and x[0] not in V and x[1] in V and x[2] not in V + "wxy")
    if k >= 3 and f >= need:
        out["cvc"] = 1
        vow = Counter(x[1] for x in w if len(x) == 3 and x[1] in V)
        top, cnt = vow.most_common(1)[0]
        if cnt / max(1, sum(vow.values())) >= 0.7:
            out["short-" + top] = 1
        out["short-vowels"] = 1
    k, f = share(lambda x: re.fullmatch(r"[^aeiou]+[aeiou][^aeiou]e", x) is not None)
    if k >= 3 and f >= need:
        out["magic-e"] = 1
        out["long-vowels"] = 1
        vow = Counter(re.fullmatch(r"[^aeiou]+([aeiou])[^aeiou]e", x).group(1) for x in w if re.fullmatch(r"[^aeiou]+[aeiou][^aeiou]e", x))
        top, cnt = vow.most_common(1)[0]
        if cnt / sum(vow.values()) >= 0.7 and top in "aiou":
            out["magic-e-" + top] = 1
    digs = {d: share(lambda x, d=d: d in x)[0] for d in ("sh", "ch", "th", "wh", "ph", "ck", "ng")}
    hit = [d for d, k in digs.items() if k >= 2]
    if hit and share(lambda x: any(d in x for d in hit))[1] >= need:
        for d in hit:
            out["digraph-" + d] = 1
        out["digraphs"] = 1
    for gid, pre in (("blends-l", ("bl", "cl", "fl", "gl", "pl", "sl")), ("blends-r", ("br", "cr", "dr", "fr", "gr", "pr", "tr")),
                     ("blends-s", ("sc", "sk", "sm", "sn", "sp", "st", "sw"))):
        k, f = share(lambda x, p=pre: x.startswith(p))
        if k >= 3 and f >= need:
            out[gid] = 1
            out["blends"] = 1
    for gid, subs in (("rc-ar", ("ar",)), ("rc-or", ("or",)), ("rc-er-ir-ur", ("er", "ir", "ur")), ("oo", ("oo",)),
                      ("vt-ai-ay", ("ai", "ay")), ("vt-ee-ea", ("ee", "ea")), ("vt-oa-ow", ("oa",)),
                      ("dip-ou-ow", ("ou",)), ("dip-oi-oy", ("oi", "oy")), ("dip-au-aw", ("au", "aw"))):
        k, f = share(lambda x, s=subs: any(t in x for t in s))
        if k >= 3 and f >= need:
            out[gid] = 1
            if gid.startswith("rc-"):
                out["r-controlled"] = 1
            if gid.startswith("vt-"):
                out["vowel-teams"] = 1
    k, f = share(lambda x: len(x) == 1)
    if k >= 5 and f >= 0.6:
        out["letter-names"] = 1
    k, f = share(lambda x: x in DOLCH)
    if k >= 4 and f >= 0.7:
        out["sight-words"] = 1
    rh = 0
    for a, b in pairs_items:
        a, b = snorm.normalize(a), snorm.normalize(b)
        if a.isalpha() and b.isalpha() and a != b and len(a) > 2 and a[-2:] == b[-2:]:
            rh += 1
    if rh >= 3:
        out["rhyming"] = 1
    return out


# ---------------------------------------------------------------------------------------------- topic suggestions
MEMBER_INDEX = {}
for _t, _w in lexicon.member_entries():
    MEMBER_INDEX.setdefault(snorm.normalize(_w), set()).add(_t)
MEMBER_PHRASES = sorted([k for k in MEMBER_INDEX if " " in k], key=len, reverse=True)


def member_topics(units):
    hits = defaultdict(set)
    for i, u in enumerate(units):
        n = " " + snorm.normalize(u) + " "
        toks = set(n.split()) | {snorm.stem(t) for t in n.split()}
        for t in toks:
            for topic in MEMBER_INDEX.get(t, ()):
                hits[topic].add(i)
        for ph in MEMBER_PHRASES:
            if " " + ph + " " in n:
                for topic in MEMBER_INDEX[ph]:
                    hits[topic].add(i)
    n = max(1, len(units))
    return {t: len(ix) for t, ix in hits.items() if len(ix) >= 3 and len(ix) / n >= 0.35}


# ---------------------------------------------------------------------------------------------- the profile
class Profile:
    def __init__(self, chip):
        self.chip = chip
        self.id = chip["id"]
        self.title = chip["title"]
        self.listed = chip["library"]["listed"]
        self.facets = {}  # (facet, value) -> (strength, source)
        self.grades = set()
        self.grade_src = None
        self.levels = set()
        self.align = []
        self.title_concepts = set()
        dec, der = chip.get("declared", {}), chip.get("derived", {})
        self.subject = dec.get("subject")
        self.taught_in = chip["languages"]["taught_in"]
        self.meanings_in = chip["languages"]["meanings_in"]
        self.fits = set(der.get("fits", []))
        self.native_games = frozenset(der.get("native_games", ()))
        self.fits_count = der.get("fits_count", len(self.fits))
        self.item_count = der.get("item_count", 0)
        self.chip_types = der.get("chip_types") or [t for k, t in SECTION_TYPES if chip["content"].get(k)]
        self.signals = chip.get("signals", {})
        words, answers, sents, items, names = lines_of(chip["content"])
        self.words, self.answers, self.sents, self.items, self.names = words, answers, sents, items, names
        # declared
        if self.subject:
            self.put("subject", self.subject, 1.0, "declared")
        for t in dec.get("topics", []) or []:
            for i, a in enumerate(D.ancestors(t)):
                self.put("topic", a, 1.0 if i == 0 else 0.9, "declared")
        for g in dec.get("grammar", []) or []:
            self.put("grammar", g, 1.0, "declared")
        for p in dec.get("phonics", []) or []:
            self.put("phonics", p, 1.0, "declared")
        for s in dec.get("skills", []) or []:
            self.put("skill", s, 1.0, "declared")
        for a in dec.get("textbook", []) or []:
            self.align.append(dict(a, source="declared"))
        if dec.get("ages"):
            lo, hi = dec["ages"]["min"], dec["ages"]["max"]
            self.grades |= {g for g, (a, b) in GRADES.items() if a < hi and b > lo or (lo == hi and a <= lo <= b)}
            self.grade_src = "declared"
        if dec.get("level_text"):
            rd = concepts.read(dec["level_text"], query=False)
            self.grades |= rd.grades
            self.levels |= {c["value"] for c in rd.concepts if c["facet"] == "level"}
            self.grade_src = self.grade_src or "declared"
        # derived
        for t in self.chip_types:
            self.put("chip_type", t, 1.0, "derived")
            for s in TYPE_SKILL.get(t, []):
                self.put("skill", s, 0.6, "derived")
        for f in self.fits:
            self.put("fits", f, 1.0, "derived")
        if self.subject == "phonics":
            self.put("skill", "phonics", 0.8, "derived")
        # text evidence: the query reader over title, description, topic lines and set names
        for text, strength, src in ([(self.title, 0.9, "title"), (chip.get("description", ""), 0.75, "text")]
                                    + [(n, 0.75, "text") for n in names]):
            if not text:
                continue
            rd = concepts.read(text, query=False)
            for c in rd.concepts:
                if c["facet"] in ("topic", "grammar", "phonics"):
                    vals = D.ancestors(c["value"]) if c["facet"] == "topic" else [c["value"]]
                    for i, v in enumerate(vals):
                        self.put(c["facet"], v, strength * (1.0 if i == 0 else 0.9), src)
                        if src == "title":
                            self.title_concepts.add((c["facet"], v))
                elif c["facet"] in ("subject", "subject_primary") and not self.subject:
                    self.put("subject", c["value"], strength, src)
                elif c["facet"] == "skill":
                    self.put("skill", c["value"], 0.6, src)
            if rd.grades and not self.grades:
                self.grades |= rd.grades
                self.grade_src = src
            if rd.align and ("book" in rd.align or "series" in rd.align) and not any(a["source"] == "declared" for a in self.align):
                a = {k: rd.align[k] for k in ("series", "publisher", "book", "unit", "market") if k in rd.align}
                a["source"] = src
                self.align.append(a)
        # detectors (English lines only)
        if self.taught_in == "en":
            for g, n in grammar_suggestions(answers, sents).items():
                self.put("grammar", g, 0.75, "detector")
            title_ph = any(k[0] == "phonics" for k in self.facets)
            pairs = [(it.get("left", ""), (it.get("right") or {}).get("text", "")) for p in chip["content"].get("pairs", [])
                     for it in p.get("items", [])]
            ph_words = words + [f.get("text", "") for s in chip["content"].get("sorts", []) for b in s.get("bins", []) for f in b.get("items", [])]
            for p, _ in phonics_suggestions(ph_words, pairs, self.subject, title_ph).items():
                self.put("phonics", p, 0.75, "detector")
            if any(k[0] == "phonics" for k in self.facets) and not self.subject:
                self.put("subject", "phonics", 0.6, "detector")
        units = words + items + [a[2][0] for a in answers if a[2]] + sents
        for t, n in member_topics(units).items():
            for i, a in enumerate(D.ancestors(t)):
                self.put("topic", a, 0.75 if i == 0 else 0.7, "detector")
        # word lists: a chip whose words are one Dolch level is aligned to that level (series 'dolch')
        lw = [snorm.normalize(x) for x in words]
        if len(lw) >= 5 and not self.align:
            for lvl, lst in (("pre-primer", DOLCH_PP), ("primer", DOLCH_P)):
                if sum(1 for x in lw if x in lst) / len(lw) >= 0.8:
                    self.align.append({"series": "dolch", "book": lvl, "source": "detector"})
                    self.put("phonics", "sight-words", 0.75, "detector")
                    break
        # a level the teacher did not give is read from the grades (Taiwan EFL norms), weakly
        if not self.levels and self.grades:
            for g in self.grades:
                self.levels |= GRADE_CEFR.get(g, set())
            self.level_src = "grades"

    def put(self, facet, value, strength, source):
        key = (facet, value)
        if key not in self.facets or self.facets[key][0] < strength:
            self.facets[key] = (strength, source)

    def topics(self):
        return {v for (f, v) in self.facets if f == "topic"}

    def tokens_for_vote(self):
        out = set()
        for w in self.words + [a[2][0] for a in self.answers if a[2]] + self.items:
            for t in snorm.normalize(w).split():
                if t.isascii() and t.isalpha() and len(t) > 2 and t not in concepts.COMMON:
                    out.add(snorm.stem(t))
        return out


POSTINGS_CAP = 200  # CH-09: a word shared by more declared lessons than this is read from its first 200 only


def vote_index(profiles):
    """The stored side of the vote (chip_terms in production): each lesson's words, their idf, and word -> declared
    lessons (at most POSTINGS_CAP per word). Rebuilt nightly; a save adds its own lesson."""
    toks = {p.id: p.tokens_for_vote() for p in profiles}
    df = Counter(t for s in toks.values() for t in s)
    n = len(profiles)
    idf = {t: math.log(n / c) for t, c in df.items()}
    post = defaultdict(list)
    for q in profiles:
        if any(src == "declared" for (f, v), (s, src) in q.facets.items() if f == "topic"):
            for t in toks[q.id]:
                if len(post[t]) < POSTINGS_CAP:
                    post[t].append(q)
    return {"toks": toks, "idf": idf, "post": post}


def vote_one(p, index):
    """One lesson's vote: the declared lessons that share the most words with it (idf-weighted, top 5, 60 % agree)."""
    if any(f == "topic" for (f, v) in p.facets):
        return
    toks = index["toks"].get(p.id) or p.tokens_for_vote()
    acc, ref = defaultdict(float), {}
    for t in toks:
        for q in index["post"].get(t, ()):
            if q.id != p.id:
                acc[q.id] += index["idf"].get(t, 0.0)
                ref[q.id] = q
    sims = sorted(((sc, ref[qid]) for qid, sc in acc.items() if sc >= 6.0), key=lambda x: -x[0])
    vote = Counter()
    for sc, q in sims[:5]:
        for (f, v), (st, src) in q.facets.items():
            if f == "topic" and src == "declared":
                vote[v] += sc
    if vote:
        total = sum(sc for sc, _ in sims[:5])
        for v, sc in vote.items():
            if sc / total >= 0.6:
                p.put("topic", v, 0.55, "neighbour")


def neighbour_votes(profiles, only=None, index=None):
    """Topics for chips the teacher left bare, voted by the declared chips that share the most words with them.

    CH-09: an inverted index (word -> declared lessons, at most 200 per word) replaces the all-pairs comparison, so a
    lesson's vote costs the same at 300 or 200,000 lessons and runs per save (only= the lessons just saved, with the
    stored index); the nightly job runs it for every bare lesson. With no word over the cap the result equals the
    all-pairs vote."""
    index = index or vote_index(profiles)
    for p in profiles:
        if only is None or p.id in only:
            vote_one(p, index)
