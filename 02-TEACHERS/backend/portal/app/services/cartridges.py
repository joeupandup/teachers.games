"""Game cartridges (the owner's names, 6-7 Nov 2026): the words, sentences and questions of a course-book unit,
made once and played in any cartridge-ready game.

Version 1: a teacher's own chat tool reads the course-book pages with ClassBoard's prompt, and its reply is
pasted here. This module reads that reply forgivingly (``read_text``), keeps one checked shape (``normalise``),
points out what matters before saving (``checks``: red stops a save, amber is advice) and writes the text back
(``to_text``) so that reading it again gives the same cartridge. Nothing here touches the database or the app
(it loads on its own by path); teacher text is never treated as HTML.

The shape, format ``cbg-cartridge/1``, frozen on 7 Nov 2026 (uploaded games never change, so from now on
fields may only be added)::

    {"format": "cbg-cartridge/1", "title": "My body", "ages": "4–5", "taught_in": "en", "meanings_in": "zh-TW",
     "from": "Unit 3", "groups": ["Body"],
     "cards": [{"word": "head", "meaning": "頭", "emoji": "🙂", "group": "Body"}],
     "sentences": [{"text": "Touch your ___.", "fills": ["head", "knees"], "group": ""}],
     "questions": [{"q": "What do you see with?", "answer": "eyes", "wrong": ["ears", "toes"]}]}

``from`` (book and unit), ``ages`` and the chat tool's NOTE lines are for the teacher only and never reach a game.
Text is stored in NFC; comparisons use NFKC and casefold. Limits are counted in code points and never cut text
silently: a field over its limit is a red problem, so it cannot be saved.
"""
import hashlib
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

FORMAT = "cbg-cartridge/1"
LIMITS = {"title": 120, "ages": 20, "from": 160, "group": 60, "groups": 20,
          "word": 60, "meaning": 120, "emoji": 16, "cards": 200,
          "sentence": 200, "fill": 60, "fills": 12, "sentences": 100,
          "question": 200, "answer": 80, "wrong": 5, "questions": 60, "notes": 20, "note": 300}
MAX_BYTES = 65_536
GAP = "___"

# Languages are kept as codes and written back by their own names.
LANGUAGES = {"en": "English", "zh-TW": "繁體中文", "zh-Hans": "简体中文", "ja": "日本語", "ko": "한국어",
             "ru": "Русский", "es": "Español", "th": "ไทย", "ms": "Bahasa Melayu", "vi": "Tiếng Việt"}
_LANGUAGE_NAMES = {name.casefold(): code for code, name in LANGUAGES.items()}
_LANGUAGE_NAMES.update({code.casefold(): code for code in LANGUAGES})
_LANGUAGE_NAMES.update({
    "english": "en", "國語": "zh-TW", "正體中文": "zh-TW", "繁體": "zh-TW", "繁中": "zh-TW", "traditional chinese": "zh-TW",
    "zh-hant": "zh-TW", "简体": "zh-Hans", "簡體中文": "zh-Hans", "普通话": "zh-Hans", "simplified chinese": "zh-Hans",
    "zh-cn": "zh-Hans", "japanese": "ja", "korean": "ko", "russian": "ru", "spanish": "es", "thai": "th",
    "malay": "ms", "bahasa malaysia": "ms", "ms-my": "ms", "vietnamese": "vi",
    # Everyday Chinese names for the languages; never a bare 中文, which could mean either script.
    "英語": "en", "英文": "en", "英语": "en", "日語": "ja", "日文": "ja", "日语": "ja", "韓語": "ko", "韓文": "ko",
    "韩语": "ko", "韩文": "ko", "俄語": "ru", "俄文": "ru", "俄语": "ru", "西班牙語": "es", "西班牙文": "es",
    "西班牙语": "es", "泰語": "th", "泰文": "th", "泰语": "th", "馬來語": "ms", "馬來文": "ms", "马来语": "ms",
    "马来文": "ms", "越南語": "vi", "越南文": "vi", "越南语": "vi"})
# A name may end in a word for "language" ("Thai language", "國語文"): it is tried again without it.
_LANGUAGE_ENDINGS = (" language", "語言", "语言", "語", "语", "文")
_NO_LANGUAGE = {"", "none", "no meanings", "-", "—", "無", "无", "不寫意思", "不写意思"}

# Markers count only from these closed lists, and Latin ones only in capitals ("end" and "six pack" are words).
_START = {"GAME CARTRIDGE", "CARTRIDGE", "CONTENT PACK", "遊戲卡匣", "游戏卡匣", "游戏卡带"}
_END = {"END", "END CARTRIDGE", "END GAME CARTRIDGE", "END PACK", "END CONTENT PACK"}
# Section headers: the prompt's own three in any case; the other names only in capitals or followed by a colon
# (Chinese names, which have no capitals, also alone on their line).
_CORE = {"WORDS": "words", "SENTENCES": "sentences", "QUESTIONS": "questions"}
_ALIASES = {"WORD": "words", "VOCABULARY": "words", "單字": "words", "单词": "words", "詞彙": "words", "词汇": "words",
            "SENTENCE": "sentences", "PATTERNS": "sentences", "PHRASES": "sentences", "句子": "sentences", "句型": "sentences",
            "QUESTION": "questions", "QUIZ": "questions", "問題": "questions", "问题": "questions"}
_HEADS = {"TITLE": "title", "標題": "title", "标题": "title", "AGES": "ages", "AGE": "ages", "年齡": "ages",
          "年龄": "ages", "MEANINGS IN": "meanings_in", "TAUGHT IN": "taught_in", "FROM": "from", "來源": "from",
          "来源": "from"}

_SEPARATORS = "|｜\t"
# A bullet, a number or a Markdown heading mark at the start of a line (see _bullet). After "-", "*" and "#", which
# can be words, the spaces never include a tab, which separates fields: "-\t減" is the word "-". After a number or a
# round bullet a tab counts as a space, since Word, Pages and TextEdit put one after a list mark ("1.\tapple").
_BULLET = re.compile(r"(?:#{1,6}|[-*])[^\S\t]+|(?:[•·・▪◦]|\d{1,3}[.)])\s+|[（(]\d{1,3}[)）]\s*")
_FENCE = re.compile(r"\s*```")
_SPLIT = re.compile(r"\s*[|｜\t]\s*")
_UNDERSCORES = re.compile(r"_{2,}|＿+")
_BIDI = set("؜‎‏‪‫‬‭‮⁦⁧⁨⁩")

# A subdivision flag (Scotland, England, Wales): 🏴, 3 to 6 tag digits or small tag letters, the cancel tag. Tag
# characters are kept only in this shape, so they can never carry hidden text such as a link.
_TAG_FLAG_SHAPE = "\U0001F3F4[\U000E0030-\U000E0039\U000E0061-\U000E007A]{3,6}\U000E007F"
_TAG_FLAG = re.compile(_TAG_FLAG_SHAPE)

# One picture: a single pictographic grapheme, by explicit code-point ranges so the answer is the same on every
# Python (local tests run Unicode 13, production Unicode 15): variation selectors, skin tones, ZWJ joins,
# regional-indicator pairs (flags), keycaps and tag flags.
_PICTO = ("©®‼⁉™ℹ↔-↙↩↪⌚⌛⌨⏏⏩-⏳"
          "⏸-⏺Ⓜ▪▫▶◀◻-◾☀-➿⤴⤵⬅-⬇"
          "⬛⬜⭐⭕〰〽㊗㊙\U0001F000-\U0001F1E5\U0001F200-\U0001FAFF\U0001FC00-\U0001FFFD")
_ELEMENT = (f"(?:[{_PICTO}][︎️]?[\U0001F3FB-\U0001F3FF]?"
            "|[0-9#*]️?⃣"
            "|[\U0001F1E6-\U0001F1FF]{2}"
            f"|{_TAG_FLAG_SHAPE})")
_ONE_EMOJI = re.compile(f"{_ELEMENT}(?:‍{_ELEMENT})*")
_PICTO_BEFORE_ZWJ = re.compile(f"[{_PICTO}️\U0001F3FB-\U0001F3FF]")
_PICTO_AFTER_ZWJ = re.compile(f"[{_PICTO}]")

# Links and contact details: comments.py's reviewed patterns (this module cannot import the app), widened for
# Chinese text, short-link hosts and messaging labels, plus script and data addresses. They run on a _probe copy
# (NFKC with spacing collapsed and every dash as "-"), so full-width forms are plain ASCII. A name starts after
# anything but a Latin letter or a digit, never at \b, which Python never puts between a Chinese character and a
# letter ("請看example.com").
_LINK = re.compile(
    r"(?:https?|ftp)://"
    r"|(?<![a-z0-9])www\d?\."
    r"|//[a-z0-9][a-z0-9-]*\.[a-z]{2,}"
    r"|(?<![a-z0-9])[a-z0-9][a-z0-9-]{0,62}(?:\.| ?\[\.\] ?| ?\(\.\) ?| dot )"
    r"(?:com|net|org|edu|gov|io|tw|cn|hk|jp|kr|sg|uk)(?![a-z0-9])"
    # Named even though the catch-all below covers them, so narrowing it for a false positive keeps these.
    r"|(?<![a-z0-9])[a-z0-9][a-z0-9-]{0,62}\.(?:co|me|my|us|info|biz|app|dev|xyz|top|site|online|link|ly|gg|tv|"
    r"vn|th|ru|es|de|fr|be|ee|cc|is|gl|gle|ai|to)/"
    r"|(?<![a-z0-9])(?:youtu\.be|lin\.ee|line\.me|reurl\.cc|ppt\.cc|pse\.is|forms\.gle|goo\.gl|t\.me|wa\.me)(?![a-z0-9])"
    # Any name.tld/ with a 2-6 letter ending: a path after a dot is a link ("a.m./p.m." has no such name).
    r"|(?<![a-z0-9])[a-z0-9][a-z0-9-]{0,62}\.[a-z]{2,6}/"
    # Endings in the classes' own scripts, which the Latin names above never reach ("школа.рф/урок", "學校.台灣"):
    # only after a name, two or more letters of another script or a Latin name, never after a list's number or
    # letter ("1.瓷器 2.中國", "A.台灣 B.日本"). Under IGNORECASE [^\W\d_a-z] leaves out the capitals too. The last two
    # letters before the dot decide, and a Latin name is at most a 63-letter label: unbounded runs made a long line of
    # Chinese text take seconds to check.
    r"|(?:[^\W\d_a-z]{2}|(?<![a-z0-9])[a-z][a-z0-9-]{0,61}[a-z0-9])\.(?:рф|中国|中國|台灣|台湾|香港)(?!\w)",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[^\s@]{1,64} ?(?:@|\(at\)|\[at\]) ?[^\s@]{1,253}\.[a-z]{2,}", re.IGNORECASE)
# Long runs of digits are phone numbers, except a round number (1000000000), a 13-digit ISBN and the rest of a
# number after a decimal mark (_NUMBER_TAIL). Local forms: Taiwan and Japan (0 first), China (1[3-9], with dots
# only when both marks are dots, 138.1234.5678, so the decimal 141.42135623 saves), Russia (8 (912) 345-67-89) and
# the US (555-123-4567, 1-555-123-4567), never inside a longer run of dashes: "998-999-1000-1001" and counting by
# hundreds to 1000 are numbers. Never three groups of three digits with spaces: "100 200 300 400" is counting.
_PHONE = re.compile(
    r"\+\d{1,3}(?:[ \-().]{0,2}\d){7,}"
    r"|(?<!\d)\(?0\d{1,3}\)?[ \-.]?\d{3,4}[ \-.]?\d{3,4}(?!\d)"
    r"|(?<!\d)1[3-9]\d(?:\.\d{4}\.|[ \-]?\d{4}[ \-]?)\d{4}(?!\d)"
    r"|(?<!\d)8[ \-]?\(?9\d\d\)?[ \-]?\d{3}[ \-]?\d\d[ \-]?\d\d(?!\d)"
    r"|(?<![\d-])(?:1-)?\d{3}-\d{3}-\d{4}(?![\d-])"
    r"|(?<!\d)(?!(?:[1-9]0{8,}|97[89]\d{10})(?!\d))\d{9,}"
)
# The rest of a number, which a phone form may read right after a digit and "." or "," (a decimal mark): digits
# alone (3.14159265358979, 0.000001234, 3,14159265358979) or groups of three joined by one mark (0.000 001 234,
# 1.000.000.000). _phone lets only these through, so a phone after a list's number stays red: a dash, a group of
# four or two different marks make a phone (1.0912-345-678, 2.02-2345-6789, 1.138 1234 5678, 3.0912 345 678).
_NUMBER_TAIL = re.compile(r"\d+|\d{3}([ .,])\d{3}(?:\1\d{3})*")
_DECIMAL_MARK = re.compile(r"\d[.,]")
# A book number is never a phone ("ISBN 0194402048", "ISBN-10: 9861234567", "ISBN 019440204X"): _contact takes it
# out of the copy before the phone forms read it. Exactly the digits of an ISBN-10 or an ISBN-13, so a phone right
# after it is still read ("ISBN 9789861234567 02-2345-6789").
_ISBN = re.compile(r"isbn(?:[- ]?1[03])?:? ?(?:97[89][- ]?)?\d(?:[- ]?\d){8}[- ]?[\dx](?![\dx])", re.IGNORECASE)
# Messaging labels before a colon (ig and fb only as words of their own, never inside "big:"), an id after
# 加 LINE, 加微信, 加 WeChat, LINE ID or 微信號 even without a colon, and an @handle.
_HANDLE = re.compile(
    r"(?:line ?id|(?:wechat|weixin|whatsapp|telegram|kakao(?:talk)?|instagram|discord|微信)(?: ?(?:id|號|号))?) ?[:：]"
    r"|(?<![a-z0-9])(?:ig|fb|facebook|insta) ?[:：]"
    r"|(?<![a-z])line ?[:：] ?@"
    r"|(?:加(?:我的?)? ?(?:line|微信|wechat)(?: ?(?:id|號|号))?|(?<![a-z])line ?id(?![a-z])|微信(?:號|号)(?: ?是)?)"
    r" ?[:：]? ?@?[a-z0-9][a-z0-9._-]{2,}"
    r"|(?<![a-z0-9_.])@[a-z0-9_][a-z0-9_.]{2,}"
    # LINE in capitals before 是 or a colon ("LINE：teacher_lin", "LINE帳號：x"), as Taiwan writes it; a lower-case
    # "Draw a line: from A to B." saves, and so does a title all in capitals ("FINISH LINE: Sports Day").
    r"|(?-i:(?<![A-Za-z])(?<![A-Z] )LINE ?(?:ID|帳號|账号)? ?(?:是|[:：]) ?@?[A-Za-z0-9][A-Za-z0-9._-]{2,})"
    # "我的微信是 lin_2026", QQ numbers, and the classes' own names for messaging apps before a colon ("賴：abc123",
    # "카톡: teacher01", "ВК: teacher"). An ASCII id must follow the label, so "賴：你好嗎？" and "online是 網路上" save,
    # and an app's own name is no id ("微信是WeChat。", "臉書是Facebook."), unless the id goes on after it
    # ("微信是 wechat_lin", "wechat.lin"). 賴 is also in everyday words and a surname (依賴, 信賴, 耍賴, 無賴, 小賴), and
    # ライン ends katakana words (スタートライン, ゴールライン, whose ー reads as "-").
    r"|(?:(?<![a-z0-9])(?:line|wechat|ig|fb)|微信|臉書|脸书)(?: ?(?:id|號|号|帳號|账号))? ?是 ?"
    r"(?!(?:wechat|weixin|facebook|instagram|line)(?![a-z0-9_-]|\.+[a-z0-9_-]))@?[a-z0-9][a-z0-9._-]{2,}"
    r"|(?<![a-z0-9])qq(?:號|号|群)? ?(?:[:：]|是)? ?\d{5,}"
    r"|(?:臉書|脸书|(?<![依信仰耍無抵聊小阿老])賴|微博|抖音|小紅書|小红书|카톡|카카오톡|(?<![ァ-ヺ-])ライン|ไลน์|(?<![a-z])zalo"
    r"|(?<![a-zа-я])вк|(?<![a-z])vk|телеграмм?|ватсап)"
    r"(?: ?(?:id|號|号|帳號|账号|아이디))? ?[:：] ?@?[a-z0-9][a-z0-9._-]{2,}",
    re.IGNORECASE,
)
# Script addresses, and data addresses only with a media type (data:text/html,...) or none (data:,...), so
# "Collect data: ask five friends." saves.
_SCHEME = re.compile(r"(?:javascript|vbscript)\s*:|data:(?:,|[a-z]+/[a-z0-9.+-]+[;,])", re.IGNORECASE)
_MARKUP = re.compile(r"<[A-Za-z/!?]")

RED = {"no_title", "empty", "over_limit", "too_many", "too_big", "bad_value", "link_or_contact", "markup",
       "separator_in_field", "semicolon_in_list", "answer_also_wrong", "no_wrong_answers", "gap_without_fills",
       "fills_without_gap", "more_than_one_gap"}
AMBER = {"too_long", "new_words", "no_meaning", "simplified", "traditional", "not_a_picture", "hidden_characters",
         "cut", "duplicate", "unknown_language", "maybe_list"}


# ----- characters -----------------------------------------------------------------------------------------------
def _scrub(text, keep_tabs=False):
    """(text, hidden): control, format, surrogate and private-use characters dropped (never unassigned ones, so a
    newer emoji survives an older Python); a zero-width joiner kept between pictures, and tag characters kept only
    inside a whole subdivision flag (_TAG_FLAG). ``hidden`` says bidi controls or any other tag characters were
    removed. Tabs and line breaks become spaces, except tabs in a reply's line (``keep_tabs``), where they separate
    the fields."""
    out, hidden, flag_end = [], False, 0
    for i, ch in enumerate(text):
        if i < flag_end:
            continue  # the rest of a whole flag, already kept
        flag = _TAG_FLAG.match(text, i) if ch == "\U0001F3F4" else None
        if flag:
            out.append(flag.group())
            flag_end = flag.end()
            continue
        if ch == "‍":
            before, after = text[i - 1:i], text[i + 1:i + 2]
            if before and after and _PICTO_BEFORE_ZWJ.match(before) and _PICTO_AFTER_ZWJ.match(after):
                out.append(ch)
            continue
        if "\U000E0020" <= ch <= "\U000E007F":
            hidden = True
            continue
        if ch in _BIDI:
            hidden = True
            continue
        if ch in "\t\n\r":
            out.append("\t" if keep_tabs and ch == "\t" else " ")
            continue
        if unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co"):
            continue
        out.append(ch)
    return "".join(out), hidden


def _clean(value):
    """(one line of teacher text in NFC with single spaces, hidden): never cut to a limit."""
    text, hidden = _scrub(unicodedata.normalize("NFC", value))
    return re.sub(r"\s+", " ", text).strip(), hidden


def clean(value):
    return _clean(str(value or ""))[0]


def _fold(text):
    """For comparisons only: NFKC, casefold, single spaces."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).casefold().strip()


def one_emoji(text):
    return bool(text) and len(text) <= LIMITS["emoji"] and bool(_ONE_EMOJI.fullmatch(text))


# ----- reading a chat tool's reply ------------------------------------------------------------------------------
def _bullet(line):
    """How much of the start of a line the reader drops as one bullet, number or heading mark ("1. ", "- ", "## "):
    nothing when only a separator or nothing follows it, so the word "-" in "- | 減 | ➖" stays a word. The writer
    asks the same question (_content), so every line it writes reads back unchanged."""
    start = len(line) - len(line.lstrip())
    match = _BULLET.match(line, start)
    if not match or not line[match.end():].strip() or line[match.end()] in _SEPARATORS:
        return 0
    return match.end()


def _strip_markup(line):
    line = line[_bullet(line):]
    bold = None
    while bold != line:  # "****head****" loses both pairs, so reading the written text again changes nothing
        bold, line = line, re.sub(r"\*\*(.+?)\*\*", r"\1", line)
    line = line.replace("`", "")
    return _UNDERSCORES.sub(GAP, line)


def _has_separator(line):
    return any(mark in line for mark in _SEPARATORS)


def _head(line):
    if _has_separator(line):
        return None
    match = re.match(r"^\s*([^:：]{1,20})\s*[:：]\s*(.*)$", line)
    if not match:
        return None
    key = re.sub(r"\s+", " ", match.group(1).strip()).upper()
    return (_HEADS[key], match.group(2)) if key in _HEADS else None


def _section(line):
    if _has_separator(line):
        return None
    match = re.fullmatch(r"\s*([^\s:：]+(?: [^\s:：]+)?)\s*(?:([:：])\s*(.*))?", line)
    if not match:
        return None
    word, colon, group = match.group(1), match.group(2), match.group(3) or ""
    key = word.upper()
    if key in _CORE:
        return _CORE[key], group
    if key in _ALIASES and (colon or word == key):
        return _ALIASES[key], group
    return None


def _note(line):
    return not _has_separator(line) and bool(re.match(r"^\s*NOTE\s*[:：]", line, re.I))


def _list_items(fields):
    """The fills or wrong answers of a line: one per field, each after its own bar, never split on commas, so an
    answer may hold one ("Yes, it is.", "1,000"). Empty fields (a closing bar) are dropped. A line with a single
    list field may still separate several items with semicolons, as the first prompt asked."""
    fields = [field.strip() for field in fields if field.strip()]
    if len(fields) == 1:
        fields = [part.strip() for part in re.split(r"[;；]", fields[0]) if part.strip()]
    return fields


def _has_content(cartridge):
    return bool(cartridge["title"] or cartridge["cards"] or cartridge["sentences"] or cartridge["questions"])


def read_text(text):
    """A chat tool's reply, read forgivingly.

    Returns ``{"cartridges": [...], "found": [[problem, ...], ...], "notes": [...], "unread": [(line, text), ...]}``:
    each cartridge normalised, with the problems found while cleaning it. Chatter before the first marker or Title
    line and after an END line is ignored; several cartridges in one reply are split; NOTE lines go to the teacher;
    a line that cannot be read is kept in ``unread``, never dropped silently. In SENTENCES every field after the
    sentence is one fill, and in QUESTIONS every field after the right answer is one wrong answer (_list_items). In a
    WORDS line without bars a run of tabs is one separator, except a spreadsheet's empty meaning before a picture.
    """
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    raw_cartridges, notes, unread = [], [], []
    current, section, group = None, None, ""

    def begin():
        # _hidden_head names the head lines (and "group" for topic lines) that hidden characters were removed from.
        return {"title": "", "ages": "", "meanings_in": "", "taught_in": "", "from": "", "_hidden_head": [],
                "cards": [], "sentences": [], "questions": []}

    def finish():
        if current and _has_content(current):
            raw_cartridges.append(current)

    for number, raw in enumerate(lines, 1):
        scrubbed, hidden = _scrub(raw, keep_tabs=True)
        # A code fence, also one with a language tag ("```text"), before the backticks are stripped with the markup.
        if _FENCE.match(scrubbed):
            continue
        line = _strip_markup(scrubbed).strip()
        if not line:
            continue
        if not _has_separator(line):
            bare = re.sub(r"\s+", " ", line)
            if bare in _END:
                finish()
                current, section, group = None, None, ""
                continue
            if bare in _START:
                finish()
                current, section, group = begin(), None, ""
                continue
        head = _head(line)
        if head and head[0] == "title" and (current is None or (current["title"] and section is not None)):
            finish()
            current, section, group = begin(), None, ""
        if current is None:
            continue
        if _note(line):
            note = clean(re.sub(r"^\s*NOTE\s*[:：]\s*", "", line, flags=re.I))[:LIMITS["note"]]
            if note and len(notes) < LIMITS["notes"]:
                notes.append(note)
            continue
        if head and section is None:
            current[head[0]] = head[1].strip()
            if hidden and head[0] not in current["_hidden_head"]:
                current["_hidden_head"].append(head[0])
            continue
        found = _section(line)
        if found:
            section, group = found[0], found[1].strip()
            if hidden and group and "group" not in current["_hidden_head"]:
                current["_hidden_head"].append("group")
            continue
        parts = _SPLIT.split(line)
        if section == "words" and "|" not in line and "｜" not in line:
            # A spreadsheet's empty meaning before a picture stays empty ("head\t\t🙂"); any other run of tabs is one
            # separator, so a list lined up with tabs keeps its meaning and picture ("cat\t\t貓\t🐱").
            cells = [cell.strip() for cell in line.split("\t")]
            if len(cells) > 2 and not cells[1] and one_emoji(cells[2]):
                parts = cells
        if section == "words" and parts[0]:
            current["cards"].append({"word": parts[0], "meaning": parts[1] if len(parts) > 1 else "",
                                     "emoji": parts[2] if len(parts) > 2 else "", "group": group, "_hidden": hidden,
                                     "_extra": len(parts) > 3})
        elif section == "sentences" and parts[0]:
            current["sentences"].append({"text": parts[0], "fills": _list_items(parts[1:]), "group": group,
                                         "_hidden": hidden})
        elif section == "questions" and len(parts) >= 2 and parts[0] and parts[1]:
            current["questions"].append({"q": parts[0], "answer": parts[1], "wrong": _list_items(parts[2:]),
                                         "_hidden": hidden})
        else:
            unread.append((number, clean(raw)[:200]))
    finish()
    cartridges, found_lists = [], []
    for item in raw_cartridges:
        found = []
        cartridges.append(normalise(item, found))
        found_lists.append(found)
    return {"cartridges": cartridges, "found": found_lists, "notes": notes, "unread": unread}


# ----- the one checked shape ------------------------------------------------------------------------------------
def _language_code(name):
    """A language's code from its code or one of its names, also with a word for "language" at the end; or None."""
    key = name.casefold()
    if key in _LANGUAGE_NAMES:
        return _LANGUAGE_NAMES[key]
    for ending in _LANGUAGE_ENDINGS:
        stem = key[:-len(ending)].strip() if key.endswith(ending) else ""
        if stem in _LANGUAGE_NAMES:
            return _LANGUAGE_NAMES[stem]
    return None


def _language(value, note, field, default=""):
    """A language code, or ``default`` (English words, no meanings) when none is given, the value is not text or the
    name is unknown. The last two are noted for the teacher; returning the default, never "", means normalising the
    result again gives the same cartridge."""
    if value is None:
        return default
    if not isinstance(value, str):
        note("title", 0, field, "bad_value")
        return default
    name = clean(value)
    if name.casefold() in _NO_LANGUAGE:
        return default
    code = _language_code(name)
    if code:
        return code
    note("title", 0, field, "unknown_language", name[:40])
    return default


def normalise(data, found=None):
    """The one checked shape: cleaned text (nothing cut), languages as codes, emoji that are pictures, unique groups.

    Problems found while cleaning (wrong types, hidden characters, words that are not pictures, unknown languages,
    lists cut to their limits) are appended to ``found`` when a list is given.
    """
    def note(where, index, field, kind, detail=""):
        if found is not None:
            found.append({"where": where, "index": index, "field": field, "kind": kind,
                          "level": "red" if kind in RED else "amber", "detail": str(detail)})

    data = data if isinstance(data, dict) else {}

    def text(value, where, index, field):
        if value is None:
            return ""
        if not isinstance(value, str):
            note(where, index, field, "bad_value")
            return ""
        cleaned, hidden = _clean(value)
        if hidden:
            note(where, index, field, "hidden_characters")
        return cleaned

    def items(value, where, index, field, limit):
        if value is None:
            return []
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            note(where, index, field, "bad_value")
            return []
        kept = [item for item in dict.fromkeys(text(item, where, index, field) for item in value) if item]
        if len(kept) > limit:
            note(where, index, field, "cut", limit)
            kept = kept[:limit]
        return kept

    out = {"format": FORMAT, "title": text(data.get("title"), "title", 0, "title"),
           "ages": text(data.get("ages"), "title", 0, "ages"),
           "taught_in": _language(data.get("taught_in"), note, "taught_in", "en"),
           "meanings_in": _language(data.get("meanings_in"), note, "meanings_in"),
           "from": text(data.get("from"), "title", 0, "from"),
           "groups": [], "cards": [], "sentences": [], "questions": []}
    # Hidden characters read_text removed from a head line or a topic line, named by that line (only read_text sets
    # this list; stored cartridges never hold it).
    hidden_head = data.get("_hidden_head")
    for field in hidden_head if isinstance(hidden_head, list) else ():
        note("title", 0, field, "hidden_characters")

    def group_of(value, where, index):
        name = text(value, where, index, "group")
        if name and name not in out["groups"]:
            out["groups"].append(name)
        return name

    def entries(key):
        value = data.get(key)
        if value is None:
            return []
        if not isinstance(value, list):
            note("title", 0, key, "bad_value")
            return []
        good = [entry for entry in value if isinstance(entry, dict)]
        if len(good) != len(value):
            note("title", 0, key, "bad_value")
        return good

    for card in entries("cards"):
        index = len(out["cards"])
        word = text(card.get("word"), "cards", index, "word")
        if not word:
            continue
        emoji_value = card.get("emoji")
        emoji = ""
        if isinstance(emoji_value, str) and emoji_value.strip():
            cleaned, hidden = _scrub(unicodedata.normalize("NFC", emoji_value))
            cleaned = cleaned.strip()
            if hidden:
                note("cards", index, "emoji", "hidden_characters")
            if one_emoji(cleaned):
                emoji = cleaned
            else:
                note("cards", index, "emoji", "not_a_picture", cleaned[:16])
        elif emoji_value is not None and not isinstance(emoji_value, str):
            note("cards", index, "emoji", "bad_value")
        out["cards"].append({"word": word, "meaning": text(card.get("meaning"), "cards", index, "meaning"),
                             "emoji": emoji, "group": group_of(card.get("group"), "cards", index)})
        if card.get("_hidden"):
            note("cards", index, "", "hidden_characters")
        if card.get("_extra"):
            note("cards", index, "", "cut", 3)
    for sentence in entries("sentences"):
        index = len(out["sentences"])
        value = text(sentence.get("text"), "sentences", index, "text")
        if not value:
            continue
        out["sentences"].append({"text": _UNDERSCORES.sub(GAP, value),
                                 "fills": items(sentence.get("fills"), "sentences", index, "fills", LIMITS["fills"]),
                                 "group": group_of(sentence.get("group"), "sentences", index)})
        if sentence.get("_hidden"):
            note("sentences", index, "", "hidden_characters")
    for question in entries("questions"):
        index = len(out["questions"])
        q, answer = text(question.get("q"), "questions", index, "q"), text(question.get("answer"), "questions", index, "answer")
        if not (q and answer):
            continue
        out["questions"].append({"q": q, "answer": answer,
                                 "wrong": items(question.get("wrong"), "questions", index, "wrong", LIMITS["wrong"])})
        if question.get("_hidden"):
            note("questions", index, "", "hidden_characters")
    return out


# ----- checks ---------------------------------------------------------------------------------------------------
_LIST_COMMA = re.compile(r"(?<!\d)[,，、]|[,，、](?!\d)")


def _words(text):
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)?", text)


def _maybe_list(items, answer=None):
    """A list of one item that may be several (the first prompt's "ears, toes"): a comma that is not inside a number
    (1,000), in an item that is not a sentence of its own ("No, it isn't."). A wrong answer shaped like its right
    ``answer``, which holds a comma too ("Yes, it is" / "No, it isn't"), is one answer; a fill is a list only with a
    、 or when every part between its commas is one word ("apples, bananas", never "Good morning, Miss Lin")."""
    if not (len(items) == 1 and _LIST_COMMA.search(items[0])
            and not items[0].endswith((".", "!", "?", "。", "！", "？"))):
        return False
    if answer is not None:
        return not _LIST_COMMA.search(answer)
    return "、" in items[0] or all(len(_words(part)) <= 1 for part in _LIST_COMMA.split(items[0]))


# Everyday words a class meets from its first lessons: never "new words" (a yes/no question's "Yes, it is." and
# "No, it isn't." would otherwise be flagged every time).
_EVERYDAY = frozenset("""
a an the i you he she it we they me him her us them my your his its our their this that these those
is am are was were be been isn't aren't wasn't weren't i'm you're he's she's it's we're they're
do does did don't doesn't didn't can can't cannot will won't would could should have has had haven't hasn't
not no yes and or but so of to in on at by for with from up down out off over under
what who where when why how which there here let's
one two three four five six seven eight nine ten
oh ok okay please thank thanks hello hi bye goodbye
""".split())


def _is_known(word, known):
    """A cartridge's own word, also in its plain plural or singular form (ear/ears, box/boxes, baby/babies), or an
    everyday word."""
    if word.replace("’", "'") in _EVERYDAY:
        return True
    forms = {word, word + "s", word + "es"}
    if word.endswith("ies"):
        forms.add(word[:-3] + "y")
    if word.endswith("es"):
        forms.add(word[:-2])
    if word.endswith("s"):
        forms.add(word[:-1])
    return bool(forms & known)


def _max_words(ages):
    numbers = [int(n) for n in re.findall(r"\d+", ages or "")]
    youngest = min(numbers) if numbers else 8
    return 6 if youngest <= 4 else 8 if youngest <= 6 else 10 if youngest <= 8 else 14


@lru_cache(maxsize=1)
def _scripts():
    """Characters only one Chinese script uses, from the portal's Traditional-to-Simplified table, kept only when
    the other script's everyday character set (Big5 / GB2312) lacks them: 后, 台, 里, 只, 干, 面, 云 and 系 are
    good Traditional too."""
    table = {}
    for line in (Path(__file__).parent / "data/t2s_chars.txt").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        trad, _, simp = line.partition("\t")
        if trad and simp and trad != simp:
            table[trad] = simp

    def fits(ch, codec):
        try:
            ch.encode(codec)
            return True
        except UnicodeEncodeError:
            return False

    to_traditional = {}
    for trad, simp in table.items():
        to_traditional.setdefault(simp, []).append(trad)
    simplified_only = {simp: "/".join(sorted(trads)) for simp, trads in to_traditional.items()
                       if simp not in table and not fits(simp, "big5") and fits(simp, "gb2312")}
    traditional_only = {trad: simp for trad, simp in table.items()
                        if trad not in to_traditional and fits(trad, "big5") and not fits(trad, "gb2312")}
    return simplified_only, traditional_only


def _fields(cartridge):
    """Every piece of teacher text: (where, index, field, value, is_list_item)."""
    for key in ("title", "ages", "from"):
        yield "title", 0, key, cartridge.get(key, ""), False
    for i, name in enumerate(cartridge.get("groups", [])):
        yield "title", 0, "group", name, False
    for i, card in enumerate(cartridge.get("cards", [])):
        yield "cards", i, "word", card["word"], False
        yield "cards", i, "meaning", card["meaning"], False
    for i, sentence in enumerate(cartridge.get("sentences", [])):
        yield "sentences", i, "text", sentence["text"], False
        for fill in sentence["fills"]:
            yield "sentences", i, "fills", fill, True
    for i, question in enumerate(cartridge.get("questions", [])):
        yield "questions", i, "q", question["q"], False
        yield "questions", i, "answer", question["answer"], False
        for wrong in question["wrong"]:
            yield "questions", i, "wrong", wrong, True


_FIELD_LIMITS = {"title": "title", "ages": "ages", "from": "from", "group": "group", "word": "word",
                 "meaning": "meaning", "text": "sentence", "fills": "fill", "q": "question", "answer": "answer",
                 "wrong": "answer"}


# Dashes, the minus sign and the long-vowel mark a Chinese or Japanese keyboard puts between digits read as "-"
# (02–2345–6789, 090ー1234ー5678), and so does 。 between digits (0912。345。678): never a decimal point, so the phone
# after the list number in "1。0912345678" is still found. 。 before a small Latin letter reads as "." (example。com,
# line。me/ti/p/abc), even after a sentence: "I go to school。to/too/two" has a short link's shape. Before a capital
# it ends an English sentence ("This is my friend。He/She is kind。", "I live in the UK。UK is cold."), and before
# Chinese text it stays, so "我去過很多地方。香港、台灣。" is never a .香港 address.
_PROBE_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—−ー", "-"))
_PROBE_STOPS = ((re.compile(r"(?<=\d)。(?=\d)"), "-"), (re.compile(r"。(?=[a-z])"), "."))


def _probe(value):
    """The copy the contact checks read: NFKC (full-width forms are plain ASCII), single spaces, dashes as "-"."""
    probe = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).translate(_PROBE_DASHES)
    for stop, mark in _PROBE_STOPS:
        probe = stop.sub(mark, probe)
    return probe


def _phone(probe):
    """A phone form's match that is not only the rest of a number after a digit and a decimal mark (_NUMBER_TAIL)."""
    for match in _PHONE.finditer(probe):
        start = match.start()
        if not (start >= 2 and _DECIMAL_MARK.fullmatch(probe, start - 2, start) and _NUMBER_TAIL.fullmatch(match.group())):
            return True
    return False


def _contact(probe):
    """A link, an e-mail address, a phone number, a messaging handle or a script address (on a _probe copy)."""
    probe = _ISBN.sub(" ", probe)
    return bool(_EMAIL.search(probe) or _phone(probe) or _HANDLE.search(probe) or _LINK.search(probe)
                or _SCHEME.search(probe))


def checks(cartridge, found=()):
    """What to look at before saving, each problem naming where it is: ``{"where", "index", "field", "kind",
    "level", "detail"}``. Red problems stop a save; amber ones are advice. ``found`` (from ``read_text`` or
    ``normalise``) comes first."""
    problems = [dict(problem) for problem in found]

    def add(where, index, field, kind, detail=""):
        problems.append({"where": where, "index": index, "field": field, "kind": kind,
                         "level": "red" if kind in RED else "amber", "detail": str(detail)})

    if not cartridge.get("title"):
        add("title", 0, "title", "no_title")
    if not (cartridge.get("cards") or cartridge.get("sentences") or cartridge.get("questions")):
        add("title", 0, "", "empty")
    for key, limit in (("cards", "cards"), ("sentences", "sentences"), ("questions", "questions"), ("groups", "groups")):
        if len(cartridge.get(key, [])) > LIMITS[limit]:
            add("title", 0, key, "too_many", LIMITS[limit])
    flagged_contact, flagged_markup, flagged_separator, flagged_semicolon = set(), set(), set(), set()
    for where, index, field, value, is_item in _fields(cartridge):
        if not value:
            continue
        limit = LIMITS[_FIELD_LIMITS[field]]
        if len(value) > limit:
            add(where, index, field, "over_limit", limit)
        probe = _probe(value)
        spot = (where, index)
        if spot not in flagged_contact and _contact(probe):
            flagged_contact.add(spot)
            add(where, index, field, "link_or_contact")
        if spot not in flagged_markup and _MARKUP.search(probe):
            flagged_markup.add(spot)
            add(where, index, field, "markup")
        separated = _has_separator(value) or bool(re.match(r"NOTE\s*[:：]", value, re.I))
        if separated and spot not in flagged_separator:
            flagged_separator.add(spot)
            add(where, index, field, "separator_in_field")
        # A semicolon inside a fill or a wrong answer: one answer, or two? It cannot stay either way, since a list in
        # one field alone is split on its semicolons when it is read (_list_items).
        if is_item and (";" in value or "；" in value) and spot not in flagged_semicolon:
            flagged_semicolon.add(spot)
            add(where, index, field, "semicolon_in_list")
    if len(canonical_json(cartridge)[0]) > MAX_BYTES:
        add("title", 0, "", "too_big", MAX_BYTES)

    limit = _max_words(cartridge.get("ages"))
    english = cartridge.get("taught_in", "en") == "en"
    known = {word.lower() for card in cartridge.get("cards", []) for word in _words(card["word"])}
    seen_questions = set()
    for i, question in enumerate(cartridge.get("questions", [])):
        if len(_words(question["q"])) > limit:
            add("questions", i, "q", "too_long", limit)
        if not question["wrong"]:
            add("questions", i, "wrong", "no_wrong_answers")
        if _maybe_list(question["wrong"], question["answer"]):
            add("questions", i, "wrong", "maybe_list")
        if _fold(question["answer"]) in {_fold(item) for item in question["wrong"]}:
            add("questions", i, "wrong", "answer_also_wrong", question["answer"])
        if english and known:
            plain = [item for item in [question["answer"]] + question["wrong"] if not _contact(_probe(item))]
            new = sorted({word for word in _words(" ".join(plain))
                          if not _is_known(word.lower(), known) and not word.isdigit() and re.fullmatch(r"[A-Za-z’']+", word)})
            if new:
                add("questions", i, "", "new_words", ", ".join(new[:6]))
        key = _fold(question["q"])
        if key in seen_questions:
            add("questions", i, "q", "duplicate")
        seen_questions.add(key)
    for i, sentence in enumerate(cartridge.get("sentences", [])):
        gaps = sentence["text"].count(GAP)
        if gaps > 1:
            add("sentences", i, "text", "more_than_one_gap")
        if gaps and not sentence["fills"]:
            add("sentences", i, "fills", "gap_without_fills")
        if sentence["fills"] and not gaps:
            add("sentences", i, "fills", "fills_without_gap")
        if _maybe_list(sentence["fills"]):
            add("sentences", i, "fills", "maybe_list")
    seen_words = set()
    for i, card in enumerate(cartridge.get("cards", [])):
        if not card["meaning"] and cartridge.get("meanings_in"):
            add("cards", i, "meaning", "no_meaning", card["word"])
        key = _fold(card["word"])
        if key in seen_words:
            add("cards", i, "word", "duplicate")
        seen_words.add(key)

    simplified_only, traditional_only = _scripts()

    def script_check(where, index, field, value, script):
        if script == "zh-TW":
            hits = [ch for ch in dict.fromkeys(value) if ch in simplified_only]
            if hits:
                add(where, index, field, "simplified", ", ".join(f"{ch}→{simplified_only[ch]}" for ch in hits[:6]))
        elif script == "zh-Hans":
            hits = [ch for ch in dict.fromkeys(value) if ch in traditional_only]
            if hits:
                add(where, index, field, "traditional", ", ".join(f"{ch}→{traditional_only[ch]}" for ch in hits[:6]))

    meanings, taught = cartridge.get("meanings_in"), cartridge.get("taught_in")
    for where, index, field, value, _ in _fields(cartridge):
        if field == "meaning" and meanings in ("zh-TW", "zh-Hans"):
            script_check(where, index, field, value, meanings)
        elif where != "title" and field != "meaning" and taught in ("zh-TW", "zh-Hans"):
            script_check(where, index, field, value, taught)
    return problems


def blocking(problems):
    """The red problems: they stop a save."""
    return [problem for problem in problems if problem.get("level") == "red" or problem["kind"] in RED]


def inspect(text):
    """Everything the Make a cartridge page shows for a pasted reply: the first cartridge, its problems, counts,
    how many cartridges the text holds, the chat tool's notes and the lines that could not be read."""
    read = read_text(text)
    first = read["cartridges"][0] if read["cartridges"] else None
    return {"cartridge": first, "problems": checks(first, read["found"][0]) if first else [],
            "summary": summary(first) if first else None, "count": len(read["cartridges"]),
            "notes": read["notes"], "unread": [list(item) for item in read["unread"]]}


def summary(cartridge):
    """Counts for the teacher's list and a small cover: the first four different pictures."""
    cards = cartridge.get("cards", [])
    return {"cards": len(cards), "cards_with_emoji": sum(1 for card in cards if card["emoji"]),
            "cards_with_meaning": sum(1 for card in cards if card["meaning"]),
            # A game that needs pictures and meanings shows only the words that have both.
            "cards_with_both": sum(1 for card in cards if card["emoji"] and card["meaning"]),
            "groups": len(cartridge.get("groups", [])),
            "sentences": len(cartridge.get("sentences", [])),
            "gap_sentences": sum(1 for sentence in cartridge.get("sentences", []) if GAP in sentence["text"]),
            "questions": len(cartridge.get("questions", [])),
            "cover": list(dict.fromkeys(card["emoji"] for card in cards if card["emoji"]))[:4]}


def canonical_json(cartridge):
    """(UTF-8 bytes, SHA-256): the stored form, the same bytes for the same cartridge."""
    data = json.dumps(cartridge, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return data, hashlib.sha256(data).hexdigest()


# ----- writing it back ------------------------------------------------------------------------------------------
def _structural(line):
    """A content line the reader would take for a marker, a header, a Title line or a NOTE."""
    seen = _strip_markup(line).strip()
    bare = re.sub(r"\s+", " ", seen)
    return (bare in _START or bare in _END or _section(seen) is not None or _head(seen) is not None
            or _note(seen))


def _content(line):
    """A content line written so that the reader gives back its text: one it would shorten by a bullet or skip as a
    code fence gets a bullet of its own ("- 3. 2. 1. Blast off!"), and one it would take for a marker, a header, a
    Title line or a NOTE gets a closing bar."""
    if _bullet(line) or _FENCE.match(line):
        line = "- " + line
    return line + " |" if _structural(line) else line


def to_text(cartridge):
    """The cartridge as text again, for a colleague, a chat tool or a .txt file; reading it gives it back. Cards and
    sentences keep their stored order, with a topic line wherever the topic changes, and every fill and every wrong
    answer stands after its own bar, so it may hold a comma."""
    out = ["GAME CARTRIDGE", f"Title: {cartridge.get('title', '')}"]
    if cartridge.get("ages"):
        out.append(f"Ages: {cartridge['ages']}")
    if cartridge.get("taught_in") and cartridge["taught_in"] != "en":
        out.append(f"Taught in: {LANGUAGES.get(cartridge['taught_in'], cartridge['taught_in'])}")
    if cartridge.get("meanings_in"):
        out.append(f"Meanings in: {LANGUAGES.get(cartridge['meanings_in'], cartridge['meanings_in'])}")
    if cartridge.get("from"):
        out.append(f"From: {cartridge['from']}")
    group = None
    for card in cartridge.get("cards", []):
        if card["group"] != group:
            group = card["group"]
            out.append(f"WORDS: {group}" if group else "WORDS")
        out.append(_content(" | ".join([card["word"], card["meaning"], card["emoji"]]).rstrip(" |")))
    group = None
    for sentence in cartridge.get("sentences", []):
        if sentence["group"] != group:
            group = sentence["group"]
            out.append(f"SENTENCES: {group}" if group else "SENTENCES")
        out.append(_content(" | ".join([sentence["text"]] + sentence["fills"])))
    if cartridge.get("questions"):
        out.append("QUESTIONS")
        for question in cartridge["questions"]:
            out.append(_content(" | ".join([question["q"], question["answer"]] + question["wrong"])))
    out.append("END CARTRIDGE")
    return "\n".join(out)


def for_games(cartridge):
    """What a game receives: never the private From note, the ages, the teacher's notes, ids or names."""
    return {key: cartridge[key] for key in ("format", "title", "taught_in", "meanings_in", "groups", "cards",
                                            "sentences", "questions") if key in cartridge}
