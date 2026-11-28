"""cbg-search-norm/3 (prototype): the stack research's norm/2 plus three changes found by the test set.

  1. '-at' at the start of a token is a rime and becomes the token 'rimeat' (so '-at family' never reads as 'at').
  2. Apostrophes inside words join (can't -> cant, o'clock -> oclock, let's -> lets).
  3. Stop words are never dropped here: the query reader decides which words are soft.
Encoding for an InnoDB FULLTEXT / FTS5 column is the stack research's (h/b/w/g/s prefixes, plain [a-z0-9]).
"""
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load_t2s():
    table = {}
    for line in (HERE / "data" / "t2s_chars.txt").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        trad, _, simp = line.partition("\t")
        if trad and simp and trad != simp:
            table[ord(trad)] = simp
    return table


T2S = _load_t2s()
for _a, _b in (("臺", "台"), ("裏", "里"), ("裡", "里")):
    T2S[ord(_a)] = _b
_LATIN = ((0x0041, 0x024F), (0x1E00, 0x1EFF))
_ACCENTED = re.compile("[\u0080-ɏḀ-ỿ̀-ͯ]")


def is_han(ch):
    cp = ord(ch)
    return (0x3400 <= cp <= 0x4DBF or 0x4E00 <= cp <= 0x9FFF or 0xF900 <= cp <= 0xFAFF or 0x20000 <= cp <= 0x2FFFF
            or 0x3100 <= cp <= 0x312F or 0x31A0 <= cp <= 0x31BF)


def _keep_cp(cp):
    ch = chr(cp)
    cat = unicodedata.category(ch)
    return (ch not in "ˊˇˋ˙") and (cat[0] in "LN" or cat in ("Mn", "Mc"))


_TABLE = {cp: " " for cp in range(0x30000) if not _keep_cp(cp)}
_TABLE.update(T2S)
_RIME = re.compile(r"(?<![\w\-])-([a-z]{2,4})\b")
_APOS = re.compile(r"(?<=[a-z])['’‘＇](?=[a-z])")


def fold(text):
    """NFKC + casefold + accent strip, before punctuation is removed (patterns read this form)."""
    text = unicodedata.normalize("NFKC", text or "").casefold()
    if _ACCENTED.search(text):
        kept = []
        for ch in unicodedata.normalize("NFD", text):
            if unicodedata.category(ch) == "Mn" and kept and any(lo <= ord(kept[-1]) <= hi for lo, hi in _LATIN):
                continue
            kept.append(ch)
        text = unicodedata.normalize("NFC", "".join(kept))
    return text


def normalize(text):
    text = fold(text)
    text = _APOS.sub("", text)
    text = _RIME.sub(lambda m: " rime" + m.group(1) + " ", text)
    text = text.translate(_TABLE)
    return " ".join(text.split())


def stem(word):
    """The portal's light English stemmer (search_text.stem)."""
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


def ctoks(text, normed=False):
    """Concept tokens: Latin words and digit runs as tokens, every Han character its own token."""
    out = []
    for chunk in (text if normed else normalize(text)).split():
        buf = ""
        for ch in chunk:
            if is_han(ch):
                if buf:
                    out.append(buf)
                    buf = ""
                out.append(ch)
            else:
                buf += ch
        if buf:
            out.append(buf)
    return out


_HAN_CLASS = "㐀-䶿一-鿿豈-﫿\U00020000-\U0002ffff㄀-ㄯㆠ-ㆿ"
_PIECE = re.compile(f"([{_HAN_CLASS}]+)|([^{_HAN_CLASS}]+)")
_ALNUM_SPLIT = re.compile(r"[a-z]+|\d+")


def index_tokens(text):
    """Main column tokens: Han unigrams + bigrams, Latin words as written."""
    out = []
    for chunk in normalize(text).split():
        for m in _PIECE.finditer(chunk):
            if m.group(1):
                run = m.group(1)
                out.extend(run)
                out.extend(run[i:i + 2] for i in range(len(run) - 1))
            else:
                out.append(m.group(2))
    return out


def extra_tokens(text):
    """Side column: light stems, letter/digit splits (b4u5 -> b4 u5), number glue (unit 3 -> unit3, 5上)."""
    out, pieces = [], []
    for ci, chunk in enumerate(normalize(text).split()):
        for m in _PIECE.finditer(chunk):
            pieces.append(("han", m.group(1), ci) if m.group(1) else ("word", m.group(2), ci))
    for i, (kind, run, ci) in enumerate(pieces):
        if kind != "word":
            continue
        st = stem(run)
        if st != run:
            out.append(st)
        parts = _ALNUM_SPLIT.findall(run)
        if len(parts) > 1:
            out.extend(parts[j] + parts[j + 1] for j in range(len(parts) - 1) if parts[j].isalpha() and parts[j + 1].isdigit())
        if run.isdigit():
            if i > 0 and pieces[i - 1][0] == "word" and not pieces[i - 1][1].isdigit():
                out.append(pieces[i - 1][1] + run)
            if i > 0 and pieces[i - 1][0] == "han" and pieces[i - 1][2] == ci:
                out.append(pieces[i - 1][1][-1] + run)
            if i + 1 < len(pieces) and pieces[i + 1][0] == "han" and pieces[i + 1][2] == ci:
                out.append(run + pieces[i + 1][1][0])
    return out


_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _b36(n, width=4):
    s = ""
    while n:
        n, r = divmod(n, 36)
        s = _B36[r] + s
    return s.rjust(width, "0")


_ASCII_TOKEN = re.compile(r"[a-z0-9]+")


def encode(tok):
    """Every token becomes plain [a-z0-9] of 3 to 84 characters, so InnoDB FULLTEXT (ascii columns) and FTS5 keep it
    whole. Han tokens and Han-mixed tokens are base-36 code points (h, b, g); any other non-ASCII token (Vietnamese
    đi, Thai, Cyrillic, Greek, Japanese kana, Korean, ø, ł) is base-36 code points with the prefix u (CH-14: the ascii
    column refused them and the save failed). A token that would pass InnoDB's 84-character limit becomes a hash (v)."""
    if any(is_han(c) for c in tok) and not all(is_han(c) for c in tok):
        out = "g" + "".join(_b36(ord(c)) for c in tok)
    elif tok and is_han(tok[0]):
        out = ("h" if len(tok) == 1 else "b") + "".join(_b36(ord(c)) for c in tok)
    elif not _ASCII_TOKEN.fullmatch(tok or "-"):
        out = "u" + "".join(_b36(ord(c)) for c in tok)
    elif len(tok) < 3:
        return "s" + tok + "q" * (3 - len(tok))
    elif tok in INNODB_STOP:
        return "x" + tok
    else:
        out = tok
    if len(out) > 84:
        import hashlib
        out = "v" + hashlib.sha1(tok.encode("utf-8")).hexdigest()[:24]
    return out


# InnoDB's default stop words: an encoded token must never be one, or the server would drop it.
INNODB_STOP = set("a about an are as at be by com de en for from how i in is it la of on or that the this to was what "
                  "when where who will with und www".split())


def phonetic(word):
    """A small sounds-like key for English typo matching (phonix ~ phonics, fonics ~ phonics)."""
    w = word
    for a, b in (("ph", "f"), ("ck", "k"), ("x", "ks"), ("qu", "kw"), ("q", "k"), ("c", "k"), ("z", "s"),
                 ("ee", "i"), ("ea", "i"), ("y", "i"), ("oo", "u"), ("ou", "u")):
        w = w.replace(a, b)
    out = w[:1]
    for ch in w[1:]:
        if ch != out[-1]:
            out += ch
    return out[0] + "".join(ch for ch in out[1:] if ch not in "aeiouh") if out else out


def osa(a, b, limit):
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
        prev2, prev = prev, cur
    return prev[-1]


def typo_budget(term):
    return 0 if len(term) < 4 else (1 if len(term) < 8 else 2)


class Speller:
    """SymSpell-style deletion index over a vocabulary (library words + category words), plus the sounds-like key."""

    def __init__(self, vocab):
        self.vocab = {w: n for w, n in vocab.items() if w.isascii() and w.isalpha() and len(w) >= 3}
        self.dels, self.keys = {}, {}
        for w in self.vocab:
            for d in self._deletes(w, max(1, typo_budget(w))):
                self.dels.setdefault(d, []).append(w)
            self.keys.setdefault(phonetic(w), []).append(w)

    @staticmethod
    def _deletes(word, d):
        out, frontier = {word}, {word}
        for _ in range(d):
            nxt = set()
            for w in frontier:
                for i in range(len(w)):
                    nxt.add(w[:i] + w[i + 1:])
            out |= nxt
            frontier = nxt
        return out

    def correct(self, term, k=2):
        if term in self.vocab or not term.isascii() or not term.isalpha() or len(term) < 4:
            return []
        budget = typo_budget(term)
        cands = set()
        for d in self._deletes(term, budget):
            cands.update(self.dels.get(d, ()))
        scored = [(osa(term, c, budget), -self.vocab[c], c) for c in cands]
        scored = [s for s in scored if s[0] <= budget]
        key = phonetic(term)
        if not scored and len(key) >= 3:  # sounds-like fallback: same key (f = ph, k = c, ks = x), length within 1
            scored = [(budget + 1, -self.vocab[c], c) for c in self.keys.get(key, ())
                      if abs(len(c) - len(term)) <= 1 and len(c) >= 4]
        scored.sort()
        return [c for _, _, c in scored[:k]]
