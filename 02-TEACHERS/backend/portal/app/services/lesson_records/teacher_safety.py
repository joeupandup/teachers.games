"""Teacher-side checks with context that consumer games need not carry."""
import json
import re
from pathlib import Path
import unicodedata

from . import teacher_contact, teacher_lexicon
from .teacher_normalization import fold

PHONE_CUE = re.compile(
    r"\b(?:phone|mobile|tel(?:ephone)?|call|text me|whatsapp)\b|電話|手機|聯絡|联系|手机|电话"
)
PHONE_SHAPE = re.compile(
    r"(?:^|[^0-9])(?:09[0-9]{2}[- ]?[0-9]{3}[- ]?[0-9]{3}"
    r"|\+886[- ]?[0-9](?:[- ]?[0-9]){8}|\(0[0-9]\)[- ]?[0-9]{3,4}[- ]?[0-9]{4}"
    r"|0[0-9]-[0-9]{4}-[0-9]{4})(?:$|[^0-9])"
)
CUE_NUMBER = re.compile(r"(?:^|[^0-9])\+?[0-9](?:[ ().-]*[0-9]){7,14}(?:$|[^0-9])")
LONG_NUMBER = re.compile(r"(?:^|[^0-9])[0-9](?:[ -]*[0-9]){15,18}(?:$|[^0-9])")
HANDLE = re.compile(
    r"\b(?:instagram|whatsapp|wechat|line id|discord|telegram|snapchat)\s*[:=]?\s*@[a-z0-9_.-]{3,}"
    r"|(?:加我|加我的|帳號[:：])\s*@?[a-z][a-z0-9_.-]{3,}", flags=re.ASCII,
)
CURRICULUM_AMBERS = ("陰莖", "陰道", "倭寇", "阴茎", "阴道")
MANDARIN_CONTEXT = ("他媽的", "你媽的", "媽逼", "雞歪", "靠北", "做愛", "小日本",
                    "他妈的", "你妈的", "妈逼", "鸡歪", "做爱")
_WORDS_PATH = Path(__file__).parent / "data" / "teacher-safety-words.json"
_WORDS = json.loads(_WORDS_PATH.read_text(encoding="utf-8"))
_HAN_OR_BOPOMOFO = re.compile(r"[\u3105-\u312f\u3400-\u9fff]+")
_BOPOMOFO = re.compile(r"[\u3105-\u312fˊˇˋ˙]+")
_PHONICS_CUES = ("聲母", "声母", "韻母", "韵母", "聲調", "声调", "注音", "拼讀", "拼读")
_HAN_RED = tuple(dict.fromkeys(row for row in (*_WORDS["mandarin"]["red"], *MANDARIN_CONTEXT)
                               if not row.startswith("=") and row not in CURRICULUM_AMBERS))
_HAN_WHOLE = {row[1:] for row in _WORDS["mandarin"]["red"] if row.startswith("=")}
_HAN_AMBER = tuple(row.lstrip("=") for row in _WORDS["mandarin"]["amber"])
CLAUSE_END = re.compile(r"^(?:\s*[，。！？、；：,.!?;:]|\s*$)")


def number_or_contact(value, *, joined=False):
    folded = fold(value)
    folded = "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in folded)
    if HANDLE.search(folded):
        return "contact-handle", "red"
    if joined:
        if PHONE_SHAPE.search(folded) or LONG_NUMBER.search(folded):
            return "number-review", "amber"
        return None
    if PHONE_SHAPE.search(folded) or (PHONE_CUE.search(folded) and CUE_NUMBER.search(folded)):
        return "phone-number", "red"
    extended = teacher_contact.expanded(value)
    if extended:
        return extended
    if LONG_NUMBER.search(folded):
        return "number-review", "amber"
    return None


def _mandarin_rank(value):
    if value in _HAN_WHOLE or value == "ㄍㄢˋ":
        return "red"
    hits = [(term, match.start(), match.end()) for term in _HAN_RED for match in re.finditer(re.escape(term), value)]
    if not hits:
        return "amber" if any(term in value for term in _HAN_AMBER) else None
    from ..lesson_library import zhdict

    with zhdict.without_cache():
        starts = {start for start, _end in zhdict.tokens(value)}
    for term, start, end in hits:
        if _BOPOMOFO.fullmatch(term):
            context = term == "ㄍㄢˋ" and _HAN_OR_BOPOMOFO.search(value.replace(term, ""))
            if context or any(cue in value for cue in _PHONICS_CUES):
                continue
        if value == term or (start in starts and
            (term not in MANDARIN_CONTEXT or CLAUSE_END.match(value[end:]))):
            return "red"
    return "amber"


def contextual_term(value, *, word_has_context=False):
    """Classify terms whose severity depends on the rest of the teacher's field."""
    folded = fold(value)
    if folded in {"幹", "干"} and word_has_context:
        return "term-review", "amber"
    ranks = (teacher_lexicon.rank(value), _mandarin_rank(folded) if _HAN_OR_BOPOMOFO.search(folded) else None)
    if "red" in ranks:
        return "term-review", "red"
    phonics = "ㄍㄢˋ" in folded and _HAN_OR_BOPOMOFO.search(folded.replace("ㄍㄢˋ", ""))
    if "amber" in ranks or phonics or any(term in folded for term in CURRICULUM_AMBERS):
        return "term-review", "amber"
    return None
