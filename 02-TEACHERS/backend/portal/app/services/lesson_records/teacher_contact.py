"""Teacher-side contact variants. Consumer link checks remain independent."""
import re
import unicodedata

from .teacher_normalization import fold
from .teacher_lexicon import _wordlist


_PLATFORMS = (r"(?:instagram|insta|ig|facebook|fb|line|賴|赖|wechat|weixin|微信|薇信|威信|v信|vx|qq|扣扣|"
              r"telegram|tg|whatsapp|discord|snapchat|snap|zoom|tiktok|抖音|小紅書|小红书|youtube|yt|twitter|"
              r"threads|dcard|plurk|噗浪|kakao(?:talk)?|viber|signal|skype|zalo|messenger|加v|x(?=\s*:\s*@))")
_HAN_IDENT = r"帳號|账号|帳戶|账户|號碼|号码|號|号|頻道|频道|搜尋|搜寻"
_LATIN_IDENT = r"\b(?:id|channel|account|user(?:name)?|search)\b"
_USERNAME = r"(@?[a-z0-9_][a-z0-9_.#-]{2,})"
_ACTION = (r"(?:加我|賴我|赖我|加好友|私訊|私信|私讯|密我|敲我|聯絡我|联系我|聯繫我|"
           r"\b(?:dm|message|text|call|follow|find|add)\s+me\b)")
_PLATFORM_ID = re.compile(r"(?<![a-z0-9])" + _PLATFORMS + r"(?![a-z])\s*"
                          r"(?:(?:" + _HAN_IDENT + "|" + _LATIN_IDENT + r")\s*)?"
                          r"(?:(?:是|為|为|叫|is\b)\s*)?[:?]?\s*" + _USERNAME)
_REVERSE_ID = re.compile(r"\b(?:search|find|follow|add)\s+" + _USERNAME + r"\s+on\s+" + _PLATFORMS)
_REQUEST = re.compile(r"私訊我|私信我|私讯我|密我|聯絡我|联系我|聯繫我|加我好友|加我(?:賴|赖|line)|"
                      r"[掃扫]我的\s*qr\s*code|報名請洽|报名请洽|找我\s*(?:fb|ig|line)|"
                      r"\b(?:dm|message)\s+me\b|" + _ACTION + r"\s*(?:on\s*|在\s*)?" + _PLATFORMS)
_TLD = r"(?:com|net|org|tw|cn|hk|io|me|co|edu|gov|info|biz|app|xyz|ly|tv|cc)"
_LINK = re.compile(r"(?:h(?:tt|xx)ps?\s*:\s*/\s*/|\bwww\s*\.\s*\w|"
                   r"\b[a-z0-9-]{2,}\s*\.\s*" + _TLD + r"\b|\b(?:youtu\.be|forms\.gle|lin\.ee)\s*/\s*\w)")
_EMAIL = re.compile(r"[a-z0-9_.+-]+\s*(?:@|\(\s*at\s*\)|\[\s*at\s*\]|\s+at\s+)\s*[a-z0-9-]+\s*\.\s*" + _TLD
                    + r"\b|[a-z0-9_.+-]+\s*@\s*(?:gmail|yahoo|hotmail|outlook|icloud)\b")
_DOTS = re.compile(r"\s*(?:[([{]\s*(?:\.|dot)\s*[)\]}]|\s+dot\s+|[。｡]|點|点)\s*")
_AT_HANDLE = re.compile(r"(?<![\w.])@\s*([a-z0-9_][a-z0-9_.-]{2,})")
_DISCORD = re.compile(r"\b[a-z0-9_.]{2,}#\d{4}(?!\d)")
_QQ = re.compile(r"(?<![a-z0-9])(?:qq|扣扣)\s*[:#]?\s*\d{5,}")
_MEETING = re.compile(r"\bzoom\s*(?:meeting\s*(?:id)?\s*)?[:]?\s*\d{3}(?:[ -]\d{3,4}){2}\b")
_ADDRESS = re.compile(r"[㐀-鿿]{2,}(?:市|縣|县)[㐀-鿿]{1,40}(?:路|街|巷|段)\s*\d{1,5}\s*[號号]|"
                      r"\bno\.\s*\d{1,5},?\s*(?:sec\.\s*\d+\s*,?\s*)?[a-z][a-z .]{1,38}\s+(?:rd|road|st|street|ln|lane)\b|"
                      r"\b(?:address\s+(?:is|at)|(?:come|visit|meet|live)\s+(?:me\s+)?at)\s*\d{1,5}\s+"
                      r"(?:[a-z0-9'-]+\s+){1,5}(?:rd|road|st|street|ln|lane|ave|avenue|drive|dr|way|court|ct)\b")
_NATIONAL_ID = re.compile(r"(?<![a-z0-9])[a-z][12]\d{8}(?![a-z0-9])")
_SENSITIVE = re.compile(r"\b(?:my\s+)?password\s*[:=]\s*[a-z0-9_-]+|\bmy\s+password\s+is\s+\d\w*|"
                        r"(?:生日|出生日期|date of birth)\s*[:]?\s*\d{4}[-/]\d{1,2}[-/]\d{1,2}")
_NUMERALS = dict(zip("zero one two three four five six seven eight nine oh".split(), "01234567890"))
_HAN_DIGITS = str.maketrans("〇零一二三四五六七八九壹貳參肆伍陸柒捌玖", "00123456789123456789")
_LETTER_DIGITS = str.maketrans({"o": "0", "i": "1", "l": "1"})
_SPELLED = re.compile(r"\b(?:" + "|".join(_NUMERALS) + r")(?:[ ,.-]+(?:" + "|".join(_NUMERALS) + r")){7,14}\b")
_DIGIT_LOOKALIKES = re.compile(r"(?<![a-z0-9])[0-9oil ()+\-,]{8,32}(?![a-z0-9])")
_FULL_PHONE = re.compile(r"(?:09[0-9]{8}|\+886[0-9]{9})")
_PHONE_CUE = re.compile(r"\b(?:phone|mobile|cell|call|contact|tel(?:ephone)?|text me)\b|電話|电话|手機|手机|專線|专线")
_PLATFORM_LOOK = re.compile(r"(?<![a-z0-9])l[li1!]ne(?![a-z])")


def _link_text(value):
    linked = _DOTS.sub(".", value)
    linked = re.sub(r"\b([a-z0-9-]{4,}),\s*(?=" + _TLD + r"\b)", r"\1.", linked)
    return re.sub(r"\.\s*c\s*[o0]\s*m\b", ".com", linked)


def _handle(candidate, *, explicit=False):
    value = candidate.lstrip("@").rstrip(".-")
    if value.isdecimal() or re.fullmatch(r"\d{1,3}(?:cm|mm|m|km|kg|g)", value):
        return False
    if not explicit and re.fullmatch(r"\d{1,4}[a-z]", value):
        return False
    if re.search(r"\d|_|[a-z]\.[a-z]", value):
        return True
    return len(value) >= (3 if explicit else 4) and value not in _wordlist()


def _digits(value, *, has_cue):
    value = value.translate(_HAN_DIGITS)
    value = "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char
                    for char in value if char not in "\u20e3\ufe0f")
    for match in _DIGIT_LOOKALIKES.finditer(value):
        raw = match[0].strip()
        if not has_cue and ("," in raw or len(raw.split()) > 3):
            continue
        if sum(char.isdigit() for char in raw) >= 5:
            yield re.sub(r"[^0-9+]", "", raw.translate(_LETTER_DIGITS))
    if has_cue:
        for match in _SPELLED.finditer(value):
            yield "".join(_NUMERALS[word] for word in re.findall(r"[a-z]+", match[0]))


def expanded(value):
    """Return one attached teacher mark for variants beyond the portable consumer."""
    val = fold(value)
    linked = _link_text(val)
    if _LINK.search(linked) or _EMAIL.search(linked):
        return "contact-link", "red"
    if _ADDRESS.search(val) or _NATIONAL_ID.search(val) or _SENSITIVE.search(val):
        return "contact-details", "red"
    handles = _PLATFORM_LOOK.sub("line", val)
    if (_DISCORD.search(handles) or _QQ.search(handles) or _MEETING.search(handles)
            or any(_handle(match[1], explicit=True) for match in _AT_HANDLE.finditer(handles))
            or any(_handle(match[1]) for pattern in (_PLATFORM_ID, _REVERSE_ID) for match in pattern.finditer(handles))):
        return "contact-handle", "red"
    has_cue = bool(_PHONE_CUE.search(val))
    for number in _digits(val, has_cue=has_cue):
        if _FULL_PHONE.fullmatch(number) or (has_cue and 8 <= len(number.lstrip("+")) <= 15):
            return "phone-number", "red"
    if _REQUEST.search(handles):
        return "contact-request", "amber"
    return None
