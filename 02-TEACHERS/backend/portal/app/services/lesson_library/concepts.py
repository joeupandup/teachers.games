"""The query reader (cbg-query/2): turns what a teacher types into categories, grades, book units and leftover words.

Search-first's reader with the judge's grafts:
  * request words and 國語 function words are removed first (幫我找, 我想找, 有沒有, 的; I need, looking for);
  * weak one-word forms (the, like, will, can, or, sh, a single Han character) count only in a query made of weak
    forms, beside a cue word for their facet, or contrasted with another form of the same facet (many vs much);
  * same-sound slips are repaired from full Mandarin readings (readings.tsv), not from a hand-written list of pairs;
  * the chip side (titles, descriptions, topic lines) is read with query=False: no repairs, no request words.
The same reader runs over a lesson's title and lines at save time, so "There is / There are 句型" is filed under that
grammar point even when its teacher chose nothing.

Changed after the challenge (14 Nov 2026):
  * CH-01 a correctly spelled word is never repaired: a word the full dictionary has, a common word or a name
    (endict.py), a library word or a category word stays as typed, and "Did you mean …?" is offered instead; only an
    editor's slip row changes a real word ('wether'); a 國語 run that is a dictionary word, or a repair that would cut
    one (適合 in 適合…的), is never changed (zhdict.py); 適合, 適用, 給…用的 are request words;
  * CH-05 book codes glued to a publisher, unspaced (lg2u3, 康軒B3U2), full width, after an ROC school year (113上,
    114學年度), as 7A-9B or 3A-6B, and the named series' own scheme (PEP 三上 = 3A);
  * CH-08 前 / 後 beside an exam word are request words; 七年级上册 is a book.
"""
import re

from . import snorm
from . import lexicon
from . import endict
from . import zhdict

TAX = lexicon.TAX

PRIMARY = {"topic", "grammar", "phonics", "series", "chip_type", "fits", "book", "first_day"}
COMMON = set("""a an the is am are was were be been do does did have has had can will would shall may might must
this that these those there here some any much many more most less few my your his her its our their me him us them
i you he she it we they and or but so if when before after like likes want go goes went to of in on at for with by from
up down out not no yes all each every one what where who how why which than then too very just also only own""".split())
SHORT_OK = {"tf", "mc", "mcq", "pe", "abc", "cvc", "kk"}


def _strip_paren(s):
    return re.sub(r"[（(][^）)]*[）)]", " ", s).strip()


def _han1(t):
    return len(t) == 1 and snorm.is_han(t)


def _stem_form(x):
    """Stems for matching forms; rime tokens are never stemmed (rimees and rimeed both stemmed to 'rime', so the set
    title 'Add -s, -es or -ies' read as the -ed past tense)."""
    return x if len(x) < 5 or x.startswith("rime") else snorm.stem(x)


class Dictionary:
    def __init__(self):
        self.forms = {}       # tuple(tokens) -> set((facet, value))
        self.stem_forms = {}  # tuple(stemmed tokens) -> set((facet, value))
        self.display = {}     # tuple(tokens) -> the form as an editor wrote it (for correction pills)
        self.labels = {}      # (facet, value) -> {'en':..., 'zh':...}
        self.parent = {}
        self.maxlen = 1
        self.vocab_words = set()
        t = TAX["facets"]
        for facet in ("subject", "level", "skill", "topic", "grammar", "phonics", "chip_type"):
            for v in t[facet]["values"]:
                if facet == "chip_type" and not v.get("available", True):
                    continue
                key = (facet, v["id"])
                self.labels[key] = {"en": v["label"]["en"], "zh": v["label"].get("zh-TW", "")}
                if facet == "topic":
                    self.parent[v["id"]] = v.get("parent")
                forms = [v["label"]["en"], v["label"].get("zh-TW", "")]
                forms += v.get("synonyms", {}).get("en", []) + v.get("synonyms", {}).get("zh", [])
                forms += v.get("text_names", [])
                for f in list(forms):
                    if "(" in f or "（" in f:
                        forms.append(_strip_paren(f))
                for f in forms:
                    self.add(f, key)
            if facet == "level":
                for v in t[facet].get("simple_levels", []):
                    for f in [v["label"]["en"], v["label"]["zh-TW"]] + v["synonyms"]["en"] + v["synonyms"]["zh"]:
                        self.add(f, ("level", v["maps_to"]))
        for v in t["grade"]["values"]:
            key = ("grade", v["id"])
            self.labels[key] = {"en": v["label"]["en"], "zh": v["label"]["zh-TW"]}
            for f in [v["label"]["en"], v["label"]["zh-TW"], _strip_paren(v["label"]["zh-TW"])] + v["synonyms"]["en"] + v["synonyms"]["zh"]:
                self.add(f, key)
        for b in t["grade"]["bands"]:
            key = ("band", b["id"])
            self.labels[key] = {"en": b["label"]["en"], "zh": b["label"]["zh-TW"]}
            for f in [b["label"]["en"], b["label"]["zh-TW"]] + b["synonyms"]["en"] + b["synonyms"]["zh"]:
                self.add(f, key)
        self.band_members = {b["id"]: b["members"] for b in t["grade"]["bands"]}
        self.series = {}
        for v in t["textbook"]["values"]:
            self.series[v["id"]] = v
            key = ("series", v["id"])
            self.labels[key] = {"en": v["label"]["en"], "zh": v["label"]["zh-TW"]}
            for a in v.get("abbreviations", []):
                if a in ("康軒", "康轩", "KH", "翰林", "HL", "南一", "Nani", "NI", "何嘉仁", "Hess"):
                    self.add(a, ("publisher", v["publisher_id"]))
                elif len(a) > 2 or not a.isascii():
                    # two-letter Latin codes (LG, EU...) only count before a number: see patterns. v1.1 (CH-21):
                    # two-character Han names (译林, 滬教, 人教, 外研) are names, not codes, and read on their own
                    self.add(a, key)
            if v["id"] not in ("chain-school",):
                self.add(v["label"]["en"], key)
        for grp in TAX["intent_words"]:
            iid = grp["meaning"]
            for f in grp["words"]["en"] + grp["words"]["zh"]:
                self.add(f, ("intent", iid))
        for facet, value, forms in lexicon.EXTRA_FORMS:
            for f in forms:
                self.add(f, (facet, value))
        # forms the query reader uses but a lesson's own title and lines never do (拼音: pinyin in a search box, but
        # 注音拼音 on a Taiwan lesson is zhuyin)
        self.query_only = {tuple(snorm.ctoks(f)) for f in lexicon.S.get("query_only_forms", [])}
        for n, names in lexicon.CARTRIDGE_FORMS.items():
            for f in names:
                self.add(f, ("fits", n))
        for f in lexicon.FIRST_DAY_FORMS:
            self.add(f, ("first_day", "start"))
        # whole member words become query senses only for one-word queries such as "orange" (see read())
        self.member_of = {}
        self.han_words = set()
        for topic, w in lexicon.member_entries():
            toks = tuple(snorm.ctoks(w))
            self.member_of.setdefault(toks, set()).add(topic)
            if toks and all(_han1(x) for x in toks) and len(toks) >= 2:
                self.han_words.add(toks)
                self.display.setdefault(toks, w)
        self.cue = {f: [tuple(snorm.ctoks(w)) for w in ws] for f, ws in lexicon.CUE_WORDS.items()}
        # same-sound index: toneless Mandarin reading of every Han form of 2-6 characters -> forms
        self.reading_index = {}
        for toks in list(self.forms) + sorted(self.han_words):
            if 2 <= len(toks) <= 6 and all(_han1(x) for x in toks):
                key = tuple(lexicon.READING_PLAIN.get(x) for x in toks)
                if None not in key:
                    lst = self.reading_index.setdefault(key, [])
                    if toks not in lst:
                        lst.append(toks)

    def add(self, text, key):
        toks = tuple(snorm.ctoks(text))
        if not toks:
            return
        self.forms.setdefault(toks, set()).add(key)
        self.display.setdefault(toks, text)
        st = tuple(_stem_form(x) for x in toks)
        self.stem_forms.setdefault(st, set()).add(key)
        self.maxlen = max(self.maxlen, len(toks))
        for x in toks:
            if x.isascii() and x.isalpha():
                self.vocab_words.add(x)

    def ancestors(self, topic):
        out = []
        while topic:
            out.append(topic)
            topic = self.parent.get(topic)
        return out

    def label(self, key):
        lab = self.labels.get(key)
        if lab:
            return lab["en"]
        return f"{key[0]}:{key[1]}"


D = Dictionary()
SOFT_SPANS = {tuple(snorm.ctoks(f)) for f in lexicon.SOFT_CHIP_TYPE_FORMS}
REQUEST_N = sorted({snorm.normalize(p) for p in lexicon.REQUEST_PHRASES if snorm.normalize(p)}, key=len, reverse=True)
REQUEST_HAN = re.compile("|".join(map(re.escape, (p for p in REQUEST_N if not p.isascii()))))
REQUEST_TAIL = re.compile(
    r"(?<![a-z])(?:" + "|".join(map(re.escape, sorted(lexicon.S["request_tail_en"], key=len, reverse=True))) + r")(?![a-z])")
REQUEST_TAIL_ZH = tuple(map(snorm.normalize, lexicon.S["request_tail_zh"]))
REQUEST_SOFT = {"am", "are", "was", "were", "fun", "use", "play", "can", "they", "we", "you", "that", "our",
                "their", "has", "have", "any", "could", "would", "us", "today", "really", "type", "topic"}


def echo_typed(query, folded):
    """Find the source Han span in the query, preserving its typed script and width."""
    if not folded or not snorm.is_han(folded[0]):
        return folded
    n = len(folded)
    for i in range(len(query) - n + 1):
        part = query[i:i + n]
        if snorm.normalize(part) == folded:
            return part
    return folded

# ------------------------------------------------------------------------------------------------ patterns
_HAN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "二十": 20}
_EN_NUM = {name: value for value, name in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 1)}
_REQUEST_WORDS = set("""
    after any can child children class could find for get good help how i id im kid kids learn lesson lessons
    look looking may need please point practice recommend resource resources show some teach teachers thank thanks
    their they use useful want what would you your
""".split())
_REQUEST_HAN = tuple(snorm.normalize(word) for word in (
    "推薦", "麻煩", "小朋友", "您好", "內容", "教材在哪裡", "謝謝", "請問", "有沒有",
))
_REQUEST_MODALS = {"can", "could", "may", "would", "will", "should", "might", "must"}


def _num(s):
    if s.isdigit():
        return int(s)
    if s in _HAN_NUM:
        return _HAN_NUM[s]
    if s in _EN_NUM:
        return _EN_NUM[s]
    if len(s) == 2 and s[0] == "十":
        return 10 + _HAN_NUM.get(s[1], 0)
    return None


SERIES_ABBR = {"lg": "lets-go", "eu": "everybody-up", "ff": "family-friends", "opw": "oxford-phonics-world",
               "sp": "smart-phonics", "sm": "super-minds", "kb": "kids-box", "pu": "power-up", "ow": "our-world",
               "ww": "kh-wonder-world", "et": "english-time"}
_L, _R = r"(?<![a-z0-9])", r"(?![a-z0-9])"   # CH-05: \b never fires between a Han character and a Latin letter
GRADE_PATTERNS = [
    (re.compile(r"(?:國中|国中|初中)\s*([一二三1-3])\s*年[級级]"), lambda m: [f"G{6 + _num(m.group(1))}"]),
    (re.compile(r"(?:國小|国小|小學|小学)?([一二三四五六1-6])\s*年[級级](?!\s*[上下])"), lambda m: [f"G{_num(m.group(1))}"]),
    (re.compile(r"([七八九789])\s*年[級级](?!\s*[上下])"), lambda m: [f"G{_num(m.group(1))}"]),
    (re.compile(r"小([一二三四五六])(?![班])"), lambda m: [f"G{_num(m.group(1))}"]),
    (re.compile(r"[國国初]([一二三])"), lambda m: [f"G{6 + _num(m.group(1))}"]),
    (re.compile(r"高([一二三])(?![年級级])"), lambda m: [f"G{9 + _num(m.group(1))}"]),
    (re.compile(_L + r"(?:g|gr|grade|year|p|pr|pri|primary)\s*\.?\s*(1[0-2]|[1-9])" + _R), lambda m: [f"G{m.group(1)}"]),
    (re.compile(_L + r"(1[0-2]|[1-9])(?:st|nd|rd|th)\s+grade(?:rs?)?" + _R), lambda m: [f"G{m.group(1)}"]),
    (re.compile(_L + r"(first|second|third|fourth|fifth|sixth)\s+grade(?:rs?)?" + _R),
     lambda m: [f"G{['first','second','third','fourth','fifth','sixth'].index(m.group(1)) + 1}"]),
    (re.compile(_L + r"k\s?([123])" + _R), lambda m: [f"K{m.group(1)}"]),
    (re.compile(r"幼幼班"), lambda m: ["toddler"]), (re.compile(r"小班"), lambda m: ["K1"]),
    (re.compile(r"中班"), lambda m: ["K2"]), (re.compile(r"大班"), lambda m: ["K3"]),
]
AGE_RE = re.compile(_L + r"(\d{1,2})\s*(?:-|\s)?(?:歲|岁|yo|y/o|year[-\s]olds?|years?\s*old)")
GUARD_RE = re.compile(_L + r"(?:1st|2nd|3rd|[4-9]th)\s+person" + _R)
# An ROC school year (113上, 114學年度, 115 before a publisher) is consumed first, so its last digit is never a grade.
ROC_RE = re.compile(r"(?<!\d)(1[01]\d)\s*(?=[上下]|學年|学年|年度|康|翰|南|何|版)")
SERIES_CODE = "lg|eu|ff|opw|sp|sm|kb|pu|ow|ww|et"
BOOK_UNIT_RES = [
    (re.compile(_L + r"(" + SERIES_CODE + r")\s*(\d{1,2})\s*[-_/.,]?\s*(?:unit|u|lesson|l)\s*(\d{1,2})" + _R), "sbu"),
    (re.compile(_L + r"b(\d{1,2})\s*[-_/., ]?\s*(?:u|l)(\d{1,2})" + _R), "bu"),
    (re.compile(_L + r"(?:book|bk|level|lv)\s*(\d{1,2})\s*[-_/.,]?\s*(?:unit|u|lesson|lsn|l|ch|chapter|module|m)\s*(\d{1,2})" + _R), "bu"),
    (re.compile(_L + r"(" + SERIES_CODE + r")\s*(\d)(?![0-9])"), "sb"),
    (re.compile(r"第\s*([0-9一二三四五六七八九十]+)\s*[冊册]"), "b"),
    (re.compile(_L + r"(?:book|bk)\s*(\d{1,2})" + _R), "b"),
    (re.compile(r"([一二三四五六七八九1-9])\s*年[级級]\s*([上下])\s*[册冊]?(?![课課學学])"), "gsem"),
    (re.compile(r"([七八九789])\s*([上下])"), "gsem"),
    # v1.1 (re-check's new medium problem): a grade and semester written in Latin letters must be glued (7A, 5B),
    # never after a unit, lesson, part or class word (Unit 5A, Lesson 3B are unit parts), and 3A-6B make a book slot
    # only beside a named series or publisher (PEP 3A); alone, 5B is grade 5 and nothing more (see read())
    (re.compile(_L + r"([3-9])([ab])" + _R), "gsem_latin"),
    (re.compile(r"([三四五六3-6])\s*([上下])(?![學学])"), "gsem"),
    (re.compile(r"第\s*([0-9一二三四五六七八九十]+)\s*(?:課|课|單元|单元)"), "u"),
    (re.compile(_L + r"(?:unit|lesson)\s+(" + "|".join(sorted(_EN_NUM, key=len, reverse=True)) + ")" + _R), "u"),
    (re.compile(r"(?<![a-z])(?:unit|u|lesson|lsn|l|ch|module)\s*(\d{1,2})(?:\s?[ab](?![a-z0-9]))?" + _R), "u"),
    (re.compile(r"(?<![\w-])(pre-primer|primer)(?![\w-])"), "list"),
    (re.compile(r"(第一次段考|一段|第1次段考)"), "exam1"), (re.compile(r"(第二次段考|二段)"), "exam2"),
]


def book_by_market(g, sem):
    """A grade and semester (三上, 七上, 7A, 三年级上册) as each market numbers its books."""
    out = {"mainland": f"{g}{'A' if sem == 1 else 'B'}"}
    if 3 <= g <= 6:
        out["tw-elementary"] = str((g - 3) * 2 + sem)
    if 7 <= g <= 9:
        out["tw-junior-high"] = str((g - 7) * 2 + sem)
    return out


def series_after_number(raw):
    """'Let's Go 3', 'Wonder World 3', 'Dino on the Go 5', 'Smart Phonics 4': a series name followed by its book number."""
    hits = []
    for sid, v in D.series.items():
        for name in [v["label"]["en"]] + [a for a in v.get("abbreviations", []) if len(a) > 2 and a.isascii()]:
            n = snorm.normalize(name)
            m = re.search(r"(?<![a-z])" + re.escape(n) + r"\s*(\d{1,2})(?![0-9])(?!\s*(?:[上下]|[ab](?![a-z])))", raw)
            if m:
                hits.append((sid, int(m.group(1)), m.span()))
    return hits


class Reading:
    def __init__(self, raw):
        self.raw = raw
        self.concepts = []     # dicts: facet, value, strong, span, pos
        self.grades = set()
        self.ages = []
        self.align = {}        # series, publisher, book, unit, market, exam
        self.residual = []
        self.soft_words = []
        self.request_words = []
        self.notes = []
        self.corrections = []
        self.fix_kinds = []    # per correction: 'typo' (not a word), 'real' (an uncommon real word), 'slip', 'sound'
        self.suggestions = []  # (typed, candidate): offered as "Did you mean …?", never applied
        self.senses = []       # alternative topic senses for one-word ambiguous queries
        self.residual_pos = []
        self.bilingual = False
        self.member_reading = None

    def primary(self):
        return [c for c in self.concepts if c["facet"] in PRIMARY and c["strong"]]

    def structured(self):
        """Parts that can stand on their own: categories, a book or unit, a grade or age."""
        book = any(k in self.align for k in ("series", "publisher", "book", "gsem", "unit"))
        return bool(self.primary() or self.grades or book or any(c["facet"] == "subject_primary" for c in self.concepts))

    def as_pills(self):
        pills = [D.label((c["facet"], c["value"])) for c in self.concepts if c["strong"]]
        pills += sorted(self.grades)
        if self.align:
            pills.append("book " + ",".join(f"{k}={v}" for k, v in sorted(self.align.items())))
        if self.residual:
            pills.append("words: " + " ".join(self.residual))
        for a, b in self.corrections:
            pills.append(f"fixed: {a} -> {b}")
        return pills


REQUEST_PATTERNS = [(re.compile(e["re"]), e["keep"]) for e in lexicon.S.get("request_patterns", [])]


def _remove_requests(rest, r):
    """English request phrases only at the start ('is there' must never cut 'there is there are'); 國語 ones anywhere,
    and the 國語 frames that wrap the request (給 … 用的, 適合 … 的, 段考 + 前)."""
    for rx, keep in REQUEST_PATTERNS:
        def _keep(m, keep=keep):
            r.request_words.append(m.group(0))
            return " " + " ".join(m.group(k) for k in keep) + " "
        rest = rx.sub(_keep, rest)
    for ph in REQUEST_N:
        if ph.isascii():
            rx = re.compile(r"^\s*" + re.escape(ph) + r"(?=\s+\S)")
            m = rx.search(rest)
            if m:
                tail = rest[m.end():]
                is_grammar = any(f == "grammar" for f, _ in D.forms.get(tuple(snorm.ctoks(ph)), ()))
                if is_grammar and re.search(r"\bgrammar\b|句型|文法", tail):
                    continue
                r.request_words.append(ph)
                rest = " " + tail
    def take_tail(match):
        r.request_words.append(match.group())
        return " "
    rest = REQUEST_HAN.sub(take_tail, rest)
    if r.request_words:
        rest = REQUEST_TAIL.sub(take_tail, rest)
        for ph in REQUEST_TAIL_ZH:
            if ph in rest:
                rest = rest.replace(ph, " ")
                r.request_words.append(ph)
    return rest


def _ctoks_chunks(rest):
    """Concept tokens with the index of the space-separated chunk each came from (a same-sound repair never crosses
    a gap left by a removed grade, book or request word)."""
    toks, chunks = [], []
    for ci, chunk in enumerate(rest.split()):
        for t in snorm.ctoks(chunk, normed=True):
            toks.append(t)
            chunks.append(ci)
    return toks, chunks


def read(q, speller=None, vocab=None, query=True, han_df=None, *, repairs=True):
    r = Reading(q)
    raw = snorm.fold(q)
    raw_n = snorm.normalize(q)
    consumed_raw = []
    # 0. an ROC school year (113上, 114學年度, 115康軒) is not a grade or a book
    for m in ROC_RE.finditer(raw):
        r.align["roc_year"] = int(m.group(1))
        consumed_raw.append(m.group(1))
    raw = ROC_RE.sub(" ", raw)
    raw_n = ROC_RE.sub(" ", raw_n)
    # 1. textbook patterns (before grades: 七上 is a book, not a grade word)
    for sid, book, span in series_after_number(raw_n):
        r.align.update({"series": sid, "book": book})
        consumed_raw.append(raw_n[span[0]:span[1]])
    for rx, kind in BOOK_UNIT_RES:
        for m in rx.finditer(raw if kind not in ("sb", "sbu") else raw_n):
            if kind == "sbu":
                r.align.setdefault("series", SERIES_ABBR[m.group(1)])
                r.align.setdefault("book", int(m.group(2)))
                r.align.setdefault("unit", int(m.group(3)))
            elif kind == "bu":
                r.align.setdefault("book", int(m.group(1)))
                r.align.setdefault("unit", int(m.group(2)))
            elif kind == "sb":
                r.align.setdefault("series", SERIES_ABBR[m.group(1)])
                r.align.setdefault("book", int(m.group(2)))
            elif kind == "b":
                r.align.setdefault("book", _num(m.group(1)))
            elif kind == "gsem_latin":
                g = _num(m.group(1))
                before = raw[:m.start()]
                if g is None or "gsem" in r.align or re.search(
                        r"(?<![a-z])(?:unit|u|lesson|lsn|l|part|page|p|ch|chapter|module|m|class|no)\s*\.?\s*$|班\s*$", before):
                    continue  # Unit 5A, Lesson 3B, class 5B: not a grade and semester
                if g >= 7:
                    r.align["gsem"] = (g, 1 if m.group(2) == "a" else 2)  # 7A = 七上 in every market
                else:
                    r.align["gsem_latin"] = (g, 1 if m.group(2) == "a" else 2)  # a book only beside a series
                r.grades.add(f"G{g}")
            elif kind == "gsem":
                g = _num(m.group(1))
                if g is None or "gsem" in r.align:
                    continue
                r.align["gsem"] = (g, 1 if m.group(2) in ("上", "a") else 2)
                r.grades.add(f"G{g}")
            elif kind == "u":
                r.align.setdefault("unit", _num(m.group(1)))
            elif kind == "list":
                r.align.setdefault("book", m.group(1))
            elif kind == "exam1":
                r.align["exam_units"] = [1, 2, 3]
            elif kind == "exam2":
                r.align["exam_units"] = [4, 5, 6]
            consumed_raw.append(m.group(0))
    # 2. grades and ages
    guard = GUARD_RE.search(raw)
    for rx, fn in GRADE_PATTERNS:
        for m in rx.finditer(raw):
            if guard and guard.start() <= m.start() < guard.end():
                continue
            r.grades.update(fn(m))
            consumed_raw.append(m.group(0))
    for m in AGE_RE.finditer(raw):
        r.ages.append(int(m.group(1)))
        consumed_raw.append(m.group(0))
    # 3. request words (幫我找, 我想找, 適合…的, I need ...) go first; then dictionary forms, longest first
    rest = raw_n
    for piece in sorted(set(consumed_raw), key=len, reverse=True):
        p = snorm.normalize(piece)
        if p and p in rest:
            rest = rest.replace(p, " ", 1)
    if query:
        rest = _remove_requests(rest, r)
    toks, chunks = _ctoks_chunks(rest)
    if query and repairs:
        toks = _fix_typos(toks, r, speller, vocab)
        toks = _same_sound(toks, r, han_df, chunks)
    i, matched = 0, []
    while i < len(toks):
        hit = None
        for L in range(min(D.maxlen, len(toks) - i), 0, -1):
            key = tuple(toks[i:i + L])
            keys = D.forms.get(key) or D.stem_forms.get(tuple(_stem_form(x) for x in key))
            if keys and not query and key in D.query_only:
                keys = None
            if keys:
                hit = (L, keys)
                break
        if hit:
            L, keys = hit
            span = tuple(toks[i:i + L])
            weak = (L == 1 and span[0] not in SHORT_OK and (span[0] in COMMON or (len(span[0]) <= 2 and span[0].isascii())
                                or _han1(span[0])))
            for facet, value in sorted(keys):
                matched.append({"facet": facet, "value": value, "strong": not weak, "span": span, "pos": i})
            i += L
        else:
            r.residual.append(toks[i])
            r.residual_pos.append((i, toks[i]))
            i += 1
    # 4. weak forms: cue rule and contrast rule
    fillers = lexicon.FILLER | REQUEST_SOFT if r.request_words and query else lexicon.FILLER
    resid_real = [t for t in r.residual if t not in fillers]
    _promote_weak(matched, toks, resid_real)
    # 5. ambiguity rules from the taxonomy (the ones a teacher meets most)
    vals = {(c["facet"], c["value"]) for c in matched if c["strong"]}
    request = (query and r.grades and len(snorm.ctoks(raw_n, normed=True)) >= 6
               and any(facet in {"topic", "grammar", "phonics"} for facet, _ in vals))
    if request:
        cue = re.search(r"\b(?:grammar|modal|verb|tense)\b|句型|文法", raw_n)
        if not cue and any(facet == "topic" for facet, _ in vals):
            matched = [c for c in matched if c["facet"] != "grammar" or not any(
                word in _REQUEST_MODALS for word in c["span"])]
        request_chars = set()
        residual = dict(r.residual_pos)
        for position, token in r.residual_pos:
            if not _han1(token):
                continue
            for phrase in _REQUEST_HAN:
                if "".join(residual.get(p, "") for p in range(position, position + len(phrase))) == phrase:
                    request_chars.update(range(position, position + len(phrase)))
        r.residual_pos = [(p, token) for p, token in r.residual_pos
                          if p not in request_chars and token not in _REQUEST_WORDS and token not in fillers]
        resid_real = [token for _, token in r.residual_pos]
    if ("topic", "people.family") in vals and ("phonics", "word-families") in vals:
        matched = [c for c in matched if (c["facet"], c["value"]) != ("topic", "people.family")]
    if ("subject", "science") in vals and any(c["facet"] == "phonics" for c in matched if c["strong"]):
        matched = [c for c in matched if (c["facet"], c["value"]) != ("subject", "science")]
    seen_c = set()
    r.concepts = []
    for c in matched:
        if c["strong"] and (c["facet"], c["value"]) not in seen_c:
            seen_c.add((c["facet"], c["value"]))
            r.concepts.append(c)
    r.soft_words = [t for t in r.residual if t in fillers]
    r.residual = resid_real
    r.residual_pos = [(i, t) for i, t in r.residual_pos if t not in fillers]
    # a query made only of weak single characters that no rule promoted (家法 once its repair is refused) is free
    # text, never "no condition at all": otherwise every lesson would show as a match
    if query and not r.concepts and not r.grades and not r.align:
        weak = {(c["pos"] + k, t) for c in matched if not c["strong"] for k, t in enumerate(c["span"]) if _han1(t)}
        if weak:
            both = sorted(set(r.residual_pos) | weak)
            r.residual = [t for _, t in both]
            r.residual_pos = both
    # chip-type words that only say "quiz" or "words" rank; they do not split results into tiers
    for c in r.concepts:
        if c["facet"] == "chip_type" and tuple(c["span"]) in SOFT_SPANS:
            c["facet"] = "chip_type_soft"
    # a lone subject word is the whole request (自然, 國語, 雙語 數學)
    if not r.primary() and not r.residual:
        for c in r.concepts:
            if c["facet"] == "subject":
                c["facet"] = "subject_primary"
    # one-word queries that name a thing in two categories (orange: colours and fruit) keep both senses
    if not r.concepts and len(r.residual) == 1:
        tops = D.member_of.get((r.residual[0],))
        if tops and len(tops) > 1:
            r.senses = sorted(tops)
    # a whole query that is a typical line of one topic ("How old are you?") reads as that topic
    if not r.concepts and len(r.residual) >= 2:
        tops = D.member_of.get(tuple(r.residual)) or D.member_of.get(tuple(x for x in toks if x not in lexicon.FILLER))
        if tops and len(tops) == 1:
            r.concepts.append({"facet": "topic", "value": next(iter(tops)), "strong": True, "span": tuple(r.residual),
                               "pos": 0, "via": "member phrase"})
            r.residual, r.residual_pos = [], []
        elif tops:
            r.senses = sorted(tops)
    # member words (added after the fresh-2 first run, 14 Nov): a search of two or more words with no category, whose
    # topic words agree ("proud and nervous", "driving a car") reads as the topic they share, when every other word is a
    # common or library word and at least two words carry meaning; a word nobody knows ("peppa pig"), two topics that
    # disagree ("rain forest") or one topic word among function words ("How old are you?") never do. The engine drops
    # this reading again when a lesson has all the typed words ("thunder and lightning": the text route wins).
    if query and not r.concepts and len(r.residual) >= 2:
        hits = {w: _member_topics(w) for w in r.residual}
        mapped = [w for w, t in hits.items() if t]
        others = [w for w, t in hits.items() if not t]
        content = [w for w in others if w not in COMMON]
        if mapped and (len(mapped) >= 2 or content) and all(w.isascii() and (protected_word(w, vocab) or w in COMMON)
                                                            for w in others):
            common = _shared_topic([hits[w] for w in mapped])
            if common:
                r.member_reading = {"residual": list(r.residual), "residual_pos": list(r.residual_pos)}
                r.concepts.append({"facet": "topic", "value": common, "strong": True, "span": tuple(mapped), "pos": 0,
                                   "via": "member words"})
                r.residual = [w for w in r.residual if w not in mapped]
                r.residual_pos = [(i, t) for i, t in r.residual_pos if t not in mapped]
    if "present" in r.residual and not any(c["facet"] == "grammar" for c in r.concepts):
        r.senses = ["grammar:present-simple", "grammar:present-continuous", "topic:festivals.christmas"]
    if r.ages:
        for a in r.ages:
            for gv in TAX["facets"]["grade"]["values"]:
                lo, hi = gv["ages"]
                if lo <= a <= hi:
                    r.grades.add(gv["id"])
    for c in r.concepts:
        if c["facet"] == "band":
            r.grades.update(D.band_members.get(c["value"], []))
        if c["facet"] == "grade":
            r.grades.add(c["value"])
        if c["facet"] == "publisher":
            r.align["publisher"] = c["value"]
        if c["facet"] == "series":
            r.align.setdefault("series", c["value"])
    gl = r.align.pop("gsem_latin", None)
    if gl and "gsem" not in r.align and ("series" in r.align or "publisher" in r.align):
        r.align["gsem"] = gl  # PEP 3A, 牛津上海 5B: the series says how its books are numbered
    elif gl:
        r.align["semester_hint"] = gl[1]  # 5B alone: grade 5 (already read); the semester only ranks
    gsem = r.align.get("gsem")
    if "publisher" in r.align and "series" not in r.align:
        # a publisher picks a series only when the market is clear (七上 = junior high; Book 7+ = elementary)
        market = None
        book = r.align.get("book")
        if gsem:
            market = "tw-junior-high" if gsem[0] >= 7 else "tw-elementary" if gsem[0] >= 3 else None
        elif isinstance(book, int) and book > 6:
            market = "tw-elementary"
        if market:
            for sid, v in D.series.items():
                if v.get("publisher_id") == r.align["publisher"] and v["market"] == market and v["books"].get("scheme") != "level":
                    r.align["series"] = sid
                    break
    if gsem:
        # CH-05: a grade and semester is numbered the way the named series numbers its books (PEP 三上 = 3A, 康軒 三上 =
        # Book 1); with no series, every market's number is accepted and the Taiwan one is shown
        bbm = book_by_market(*gsem)
        ser = D.series.get(r.align.get("series") or "")
        if ser:
            bbm = {k: v for k, v in bbm.items() if k == ser.get("market")} or bbm
        r.align["book_by_market"] = bbm
        primary = bbm.get("tw-junior-high") or bbm.get("tw-elementary") or bbm["mainland"]
        if ser and ser.get("market") in bbm:
            primary = bbm[ser["market"]]
        r.align.setdefault("book", primary)
        if len(bbm) == 1:
            r.align["market"] = next(iter(bbm))
    r.bilingual = bool(re.search(r"雙語|双语|bilingual", raw))
    return r


def _member_topics(w):
    tops = set(D.member_of.get((w,), ())) | set(D.member_of.get((snorm.stem(w),), ()))
    if not tops and w.endswith("s"):
        tops = set(D.member_of.get((w[:-1],), ()))
    return tops


def _shared_topic(topic_sets):
    """The deepest topic every word's topics reach (itself or an ancestor): chick (animals.farm) and puppy
    (animals.pets) share animals; rain (weather) and forest (animals.habitats) share nothing."""
    paths = []
    for ts in topic_sets:
        paths.append({a for t in ts for a in D.ancestors(t)})
    common = set.intersection(*paths) if paths else set()
    if not common:
        return None
    return max(common, key=lambda t: len(D.ancestors(t)))


def _has_seq(needle, toks, banned):
    L = len(needle)
    for i in range(len(toks) - L + 1):
        if tuple(toks[i:i + L]) == needle and not any(k in banned for k in range(i, i + L)):
            return True
    return False


def _promote_weak(matched, toks, resid_real):
    """Weak one-word forms count only (a) in a query made of weak forms, (b) beside a cue word for their facet that is
    not part of another strong form, or (c) contrasted with another form of the same facet (adjacent forms of the same
    value: 'can can't', 'is am are'; or one contrast word between forms of the same facet: 'many vs much')."""
    strong_spans = set()
    for x in matched:
        if x["strong"] and tuple(x["span"]) not in SOFT_SPANS:
            strong_spans.update(range(x["pos"], x["pos"] + len(x["span"])))
    # a contrast word between two forms of the same facet is a joiner, never a form of its own ('or' is not r-controlled)
    joiners = set()
    for p, t in enumerate(toks):
        if t in lexicon.CONTRAST_WORDS:
            before = {x["facet"] for x in matched if x["pos"] + len(x["span"]) == p}
            after = {x["facet"] for x in matched if x["pos"] == p + 1}
            if before & after:
                joiners.add(p)
    for x in matched:
        if not x["strong"] and len(x["span"]) == 1 and x["pos"] in joiners:
            x["joiner"] = True
    strong_primary = [x for x in matched if x["strong"] and x["facet"] in PRIMARY and tuple(x["span"]) not in SOFT_SPANS]
    only_weak = not resid_real and not strong_primary
    for c in matched:
        if c["strong"] or c.get("joiner") or c["facet"] not in ("grammar", "phonics", "topic", "chip_type"):
            continue
        cue = any(_has_seq(cw, toks, strong_spans) for cw in D.cue.get(c["facet"], []))
        if only_weak or cue or _contrasted(c, matched, toks):
            c["strong"] = True


def _contrasted(c, matched, toks):
    s, e = c["pos"], c["pos"] + len(c["span"])
    for o in matched:
        if o is c or o["facet"] != c["facet"] or o.get("joiner"):
            continue
        os_, oe = o["pos"], o["pos"] + len(o["span"])
        if (oe == s or e == os_) and o["value"] == c["value"] and o["span"] != c["span"]:
            return True
        if (oe + 1 == s and toks[oe] in lexicon.CONTRAST_WORDS) or (e + 1 == os_ and e < len(toks) and toks[e] in lexicon.CONTRAST_WORDS):
            return True
    return False


def protected_word(t, vocab):
    """CH-01: a word the speller must leave alone: a library word, a category word, a common English word or a name."""
    return _known(t, vocab) or t in COMMON or endict.protected(t)


def _fix_typos(toks, r, speller, vocab):
    """English: SymSpell + sounds-like over library words and category words, only for a word no dictionary has
    (CH-01). A real word is never changed, except through an editor's slip row ('wether'); when the library has nothing
    for a real word, the nearest library word is offered as "Did you mean …?" and nothing is applied."""
    out = []
    for t in toks:
        if not (t.isascii() and t.isalpha() and len(t) >= 4) or _known(t, vocab):
            out.append(t)
            continue
        fix = endict.slip(t)
        if fix:
            r.corrections.append((t, fix))
            r.fix_kinds.append("slip")
            out.append(fix)
            continue
        if speller and not protected_word(t, vocab) and not endict.is_real(t):
            fixes = speller.correct(t)
            if fixes:
                r.corrections.append((t, fixes[0]))
                r.fix_kinds.append("typo")
                out.append(fixes[0])
                continue
        elif speller and not protected_word(t, vocab):
            s = real_word_suggestion(t, speller)  # an uncommon real word ('stationary'): offered, never applied
            if s:
                r.suggestions.append((t, s))
        out.append(t)
    return out


def real_word_suggestion(t, speller):
    """v1.1 (re-check's low problem): "Did you mean …?" for a real word comes only from an editor's confusable row
    (stationary -> stationery) or from another form of the same word (mammal -> mammals, tomatos -> tomatoes), never
    from a word that merely looks alike (plum -> plus, knight -> night, racket -> jacket) and never from a word no
    dictionary has (alien -> alon)."""
    for cand in endict.CONFUSABLES.get(t, []):
        return cand
    for cand in (speller.correct(t) if speller else []):
        if cand != t and cand not in endict.lemmas(t) and endict.same_family(t, cand) and (endict.is_real(cand) or cand in D.vocab_words):
            return cand
        if cand not in endict.lemmas(t) and t not in endict.WEB2 and endict.inflected_real(t) and snorm.osa(t, cand, 1) == 1:
            return cand
    return None


def _same_sound(toks, r, han_df, chunks=None):
    """國語 input-method slips: a Han run that is not a known form is compared, by toneless Mandarin reading, with every
    known form; one changed character (two in forms of 4+ characters) is fixed when the typed run is not a library word.
    Exact tones rank first. 家仁 -> 家人, 教室用雨 -> 教室用語, 星其幾 -> 星期幾, 過去試 -> 過去式.
    CH-01: never when the typed run is itself a dictionary word (天空, 星星, 實物, 家法, 坊間, 佳人), never when the change
    would cut a dictionary word in the typed text (合的 inside 適合的), and never across a gap left by a removed word."""
    out = list(toks)
    n = len(out)
    chunks = chunks if chunks is not None and len(chunks) == n else [0] * n
    covered = [False] * n
    j = 0
    while j < n:
        if not _han1(out[j]):
            j += 1
            continue
        hit = 0
        for L in range(min(D.maxlen, n - j), 1, -1):
            seg = tuple(out[j:j + L])
            if all(_han1(x) for x in seg) and (seg in D.forms or seg in D.han_words):
                hit = L
                break
        if hit:
            for k in range(j, j + hit):
                covered[k] = True
            j += hit
        else:
            j += 1

    def run_of(k):
        a = k
        while a > 0 and _han1(out[a - 1]) and chunks[a - 1] == chunks[k]:
            a -= 1
        b = k
        while b + 1 < n and _han1(out[b + 1]) and chunks[b + 1] == chunks[k]:
            b += 1
        return a, b + 1

    j = 0
    while j < n:
        if not _han1(out[j]) or covered[j]:
            j += 1
            continue
        best = None
        ra, rb = run_of(j)
        if rb - ra > 16:  # a pasted passage is not an input-method slip (CH-09: keeps a long paste fast)
            j = rb
            continue
        run_text = "".join(out[ra:rb])
        for L in range(min(6, n), 1, -1):
            for s in range(max(0, j - L + 1), j + 1):
                seg = out[s:s + L]
                if len(seg) < L or not all(_han1(x) for x in seg) or s < ra or s + L > rb:
                    continue
                key = tuple(lexicon.READING_PLAIN.get(x) for x in seg)
                if None in key:
                    continue
                typed = "".join(seg)
                if zhdict.available() and zhdict.is_word(typed):
                    # a real word is never changed; if the library has none of it, the nearest category form is
                    # offered as "Did you mean …?" (行狀 → 形狀), never applied, and never a lesson type (天空 → 填空)
                    if han_df is not None and L == rb - ra and not any(han_df.get(typed[a:a + 2], 0) for a in range(L - 1)):
                        for cand in D.reading_index.get(key, ()):
                            diff = [k for k in range(L) if cand[k] != seg[k]]
                            keys = D.forms.get(tuple(cand), set())
                            if diff and len(diff) <= (1 if L <= 3 else 2) and any(
                                    f in ("topic", "grammar", "phonics", "subject") for f, _ in keys):
                                r.suggestions.append((typed, "".join(cand)))
                                break
                    continue
                if zhdict.available() and zhdict.cuts_word(run_text, s - ra, s + L - ra):
                    continue
                if zhdict.available() and phrase_like(run_text):
                    continue  # v1.1 (CH-01): 現在是幾點 is words plus 是, a sentence, never 現在式
                for cand in D.reading_index.get(key, ()):
                    diff = [k for k in range(L) if cand[k] != seg[k]]
                    if not diff or len(diff) > (1 if L <= 3 else 2):
                        continue
                    if zhdict.available() and any(seg[k] in FUNCTION_CHARS and standalone(run_text, s - ra + k)
                                                  for k in diff):
                        continue  # never change a function character standing on its own (是 -> 式, 的 -> 地)
                    if han_df is not None:  # the typed run must not be text the library already has
                        grams = {"".join(seg[a:a + 2]) for k in diff for a in (k - 1, k) if 0 <= a and a + 1 < L}
                        if grams and all(han_df.get(g, 0) > 0 for g in grams):
                            continue
                    tones = sum(1 for k in diff if lexicon.READING.get(cand[k]) == lexicon.READING.get(seg[k]))
                    score = (L, tones, -len(diff))
                    if best is None or score > best[0]:
                        best = (score, s, L, cand)
            if best:
                break
        if best:
            _, s, L, cand = best
            typed = "".join(out[s:s + L])
            out[s:s + L] = list(cand)
            for k in range(s, s + L):
                covered[k] = True
            r.corrections.append((typed, D.display.get(tuple(cand), "".join(cand))))
            r.fix_kinds.append("sound")
            j = s + L
        else:
            j += 1
    return out


def _known(t, vocab):
    return (vocab is not None and (vocab.get(t) or vocab.get(snorm.stem(t)))) or t in D.vocab_words


# v1.1 (CH-01, re-check): 國語 function characters. A run the segmenter splits into dictionary words and these
# characters is a phrase or a sentence (現在是幾點, 未來是什麼, 過去是怎樣), and a function character standing on its
# own is never the slip (是 is not a mistyped 式). Folded (Simplified) forms, as the reader holds its tokens.
FUNCTION_CHARS = set("是的了在有和跟很也都会要能可去来到给把被让用从对说吗呢吧啊不没就还又再才这那我你他她它们个些每几多少怎么什谁哪为着地得")


def standalone(text, i):
    """True when the segmenter gives the character at i a token of its own."""
    return any(a == i and b == i + 1 for a, b in zhdict.tokens(text))


def phrase_like(text):
    """Words plus function characters, and at least one of each: a phrase, never one mistyped word."""
    toks = zhdict.tokens(text)
    if len(toks) < 2:
        return False
    func = [text[a:b] for a, b in toks if b - a == 1 and text[a] in FUNCTION_CHARS]
    words = [text[a:b] for a, b in toks if b - a >= 2]
    other = [text[a:b] for a, b in toks if b - a == 1 and text[a] not in FUNCTION_CHARS]
    return bool(func) and bool(words) and not other


if __name__ == "__main__":
    for q in sys.argv[1:]:
        rd = read(q)
        print(q, "->", [(c["facet"], c["value"]) for c in rd.concepts], sorted(rd.grades), rd.align, rd.residual,
              rd.senses, rd.corrections, rd.request_words)
