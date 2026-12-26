"""Catalogue text search. Standard library only, so a search engine can replace this module later.

Every non-stopword query term must match some field, in any order. Traditional and
Simplified Chinese are folded with the Unicode Hant-Hans table before matching.
"""
import json
import unicodedata
from pathlib import Path

_DATA = Path(__file__).resolve().parent / "data" / "t2s_chars.txt"
_APP = Path(__file__).resolve().parents[1]
_LOCALES = _APP / "static" / "revival" / "locales"
_I18N = _APP / "static" / "i18n"


def _load_t2s():
    table = {}
    for line in _DATA.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        trad, _, simp = line.partition("\t")
        if trad and simp and trad != simp:
            table[ord(trad)] = simp
    return table


T2S = _load_t2s()

_LATIN = ((0x0041, 0x024F), (0x1E00, 0x1EFF))


def _is_latin(ch):
    return any(lo <= ord(ch) <= hi for lo, hi in _LATIN)


def normalize(text):
    """Casefold, fold Chinese variants, drop Latin accents, punctuation -> spaces."""
    text = unicodedata.normalize("NFKC", text or "").casefold().translate(T2S)
    text = text.replace("đ", "d")
    kept = []
    for ch in unicodedata.normalize("NFD", text):
        if unicodedata.category(ch) == "Mn" and kept and _is_latin(kept[-1]):
            continue
        kept.append(ch)
    text = unicodedata.normalize("NFC", "".join(kept))
    text = "".join(ch if unicodedata.category(ch)[0] in "LNM" else " " for ch in text)
    return " ".join(text.split())


def _spaceless(term):
    """Scripts written without spaces between words: match as substrings."""
    for ch in term:
        name = unicodedata.name(ch, "")
        if name.startswith(("CJK", "HIRAGANA", "KATAKANA", "THAI", "HANGUL", "BOPOMOFO")):
            return True
    return False


def stem(word):
    """Very light English stemming: plurals, -ing, -ed, final -e."""
    if not word.isascii() or not word.isalpha() or len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("ing") and len(word) > 5:
        word = word[:-3]
    elif word.endswith("ed") and len(word) > 4:
        word = word[:-2]
    elif word.endswith(("ses", "xes", "zes", "ches", "shes")):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        word = word[:-1]
    if word.endswith("e") and len(word) > 4:
        word = word[:-1]
    return word


def _osa(a, b, limit):
    """Optimal-string-alignment distance with an early exit above limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _typo_budget(term):
    return 0 if len(term) < 4 else (1 if len(term) < 8 else 2)


SYNONYM_GROUPS = [
    ["maths", "math", "mathematics", "数学", "算数", "matematicas", "математика", "toan", "matematik", "คณิตศาสตร์", "수학"],
    ["money", "coins", "coin", "cash", "钱", "钱币", "硬币", "金钱", "新台币", "dinero", "деньги", "tien", "wang", "เงิน", "돈", "お金"],
    ["注音", "zhuyin", "bopomofo", "国语拼音", "注音符号"],
    ["clothes", "clothing", "outfit", "outfits", "衣服", "服装"],
    ["feelings", "emotions", "sel", "情绪", "感受"],
    ["colours", "colors", "colour", "color", "颜色"],
]
_SYNONYMS = {}
for _group in SYNONYM_GROUPS:
    _norm = [normalize(w) for w in _group]
    for _w in _norm:
        _SYNONYMS[_w] = [x for x in _norm if x != _w]

CHIP_TO_FACET = {"english / esl": "english", "mathematics": "maths", "phonics": "phonics",
                 "vocabulary": "vocabulary", "mandarin": "mandarin"}
CATEGORY_TO_FACET = {"esl-efl": "english", "maths": "maths", "phonics": "phonics", "vocabulary": "vocabulary"}
SUBJECT_TEXT_TO_FACET = {
    "english": "english", "esl": "english", "efl": "english", "英文": "english", "英语": "english",
    "math": "maths", "maths": "maths", "mathematics": "maths", "数学": "maths",
    "phonics": "phonics", "自然发音": "phonics", "自然拼读": "phonics",
    "国语": "mandarin", "华语": "mandarin", "中文": "mandarin", "普通话": "mandarin",
    "mandarin": "mandarin", "chinese": "mandarin", "注音": "mandarin",
    "geography": "geography", "地理": "geography", "science": "science", "科学": "science",
}
SLUG_TO_I18N = {"esl-efl": "esl", "team-games": "teamGames", "hybrid-movement": "hybrid",
                "interactive-whiteboard": "iwb"}

FIELD_WEIGHTS = {"title": 10, "content": 6, "labels": 5, "learning_objective": 4, "summary": 3,
                 "creator": 3, "description": 1}
STOP_WORDS = {"a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "with",
              "game", "games", "activity", "activities", "游戏"}


def subject_facets(text):
    norm = normalize(text)
    candidates = set(norm.split()) | {norm}
    return {SUBJECT_TEXT_TO_FACET[c] for c in candidates if c in SUBJECT_TEXT_TO_FACET}


def chip_facet(subject):
    return CHIP_TO_FACET.get((subject or "").strip().casefold())


def has_terms(query):
    return bool(normalize(query).split())


def _string_value(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        if isinstance(value.get("value"), str):
            return value["value"]
        if isinstance(value.get("one"), str):
            return value["one"]
    return ""


def _load_label_index():
    # macOS keeps "._name" files beside the real ones on an external drive. They are not text.
    by_english = {}
    for path in sorted(_LOCALES.glob("[!.]*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        for key, value in data.items():
            text = _string_value(value)
            if text:
                by_english.setdefault(key, set()).add(key)
                by_english[key].add(text)
    by_i18n = {}
    for path in sorted(_I18N.glob("[!.]*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        for key, entry in data.items():
            if not (key.startswith("category.") and key.endswith(".name")):
                continue
            text = _string_value(entry)
            if not text:
                continue
            i18n_key = key[len("category."):-len(".name")]
            by_i18n.setdefault(i18n_key, set()).add(text)
    return by_english, by_i18n


_BY_ENGLISH, _BY_I18N = _load_label_index()


def labels_for(slug, english_name):
    labels = set()
    if english_name:
        labels.add(english_name)
        labels.update(_BY_ENGLISH.get(english_name, ()))
    labels.update(_BY_I18N.get(SLUG_TO_I18N.get(slug, slug), ()))
    return labels


class Doc:
    def __init__(self, game, labels):
        self.game_id = game.get("id")
        self.title = game.get("title") or ""
        raw = {
            "title": self.title,
            "content": game.get("content") or "",
            "labels": " ".join(labels or []),
            "learning_objective": game.get("learning_objective") or "",
            "summary": game.get("summary") or "",
            "creator": f"{game.get('display_name') or ''} {game.get('username') or ''}",
            "description": game.get("description") or "",
        }
        focus = game.get("language_focus") or ""
        if focus:
            raw["labels"] = (raw["labels"] + " " + focus).strip()
        self.norm = {field: normalize(value) for field, value in raw.items()}
        self.words = {field: set(value.split()) for field, value in self.norm.items()}
        self.stems = {field: {stem(word) for word in words} for field, words in self.words.items()}
        slugs = game.get("categories") or []
        self.facets = {CATEGORY_TO_FACET[slug] for slug in slugs if slug in CATEGORY_TO_FACET}
        self.facets |= subject_facets(focus)


def _field_score(term, doc, field):
    if _spaceless(term):
        return 1.0 if term in doc.norm[field] else 0.0
    words = doc.words[field]
    if term in words:
        return 1.0
    if len(term) >= 3 and any(word.startswith(term) for word in words):
        return 0.85
    if stem(term) in doc.stems[field]:
        return 0.8
    # The full game can contain many thousands of words. Fuzzy matching every
    # code/data string is noisy and expensive; keep typos on the short metadata
    # fields, while game text supports exact words, prefixes and word forms.
    if field == "content":
        return 0.0
    budget = _typo_budget(term)
    if budget:
        for word in words:
            if not word.isalpha():
                continue
            if _osa(term, word, budget) <= budget:
                return 0.5
            if len(word) > len(term) and _osa(term, word[:len(term)], budget) <= budget:
                return 0.5
    return 0.0


def _term_fields(term, doc):
    alternatives = [(term, 1.0)] + [(synonym, 0.7) for synonym in _SYNONYMS.get(term, [])]
    return {field: max(_field_score(alt, doc, field) * factor for alt, factor in alternatives)
            for field in FIELD_WEIGHTS}


def score_query(doc, query):
    """Return a positive score when every required term matches, else 0."""
    ranked = rank_query(doc, query)
    return ranked[-1] if ranked else 0.0


def rank_query(doc, query):
    """Lexicographic relevance: full title, partial title, game text, metadata.

    The first value is a priority group, so extra topic/description matches
    cannot push a game above a title match. Subsequent values rank within a group.
    """
    terms = normalize(query).split()
    required = [term for term in terms if term not in STOP_WORDS] or terms
    if not required:
        return None
    total, title_scores, content_scores = 0.0, [], []
    for term in required:
        fields = _term_fields(term, doc)
        weighted = [score * FIELD_WEIGHTS[field] for field, score in fields.items()]
        best = max(weighted)
        if not best:
            return None
        total += best + 0.2 * (sum(weighted) - best)
        title_scores.append(fields["title"])
        content_scores.append(fields["content"])
    if len(terms) > 1 and " ".join(terms) in doc.norm["title"]:
        total += 15
    group = 3 if all(title_scores) else 2 if any(title_scores) else 1 if any(content_scores) else 0
    return group, sum(title_scores), sum(content_scores), total
