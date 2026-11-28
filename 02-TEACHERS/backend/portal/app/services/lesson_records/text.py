"""Forgiving LESSON text reader and writer. Checked records contain only known fields."""
from decimal import Decimal, InvalidOperation
import re

from .. import cartridges as legacy
from .format import FORMAT, fold, scrub_text

MAX_TEXT = 100_000
MAX_LINES = 3_000
_START = legacy._START | {"LESSON", "LESSON CHIP", "CHIP", "教學晶片", "教学芯片"}
_END = legacy._END | {"END LESSON", "END LESSON CHIP", "END CHIP"}
_HEADERS = {
    "WORDS": ("cards", "WORD", "VOCABULARY", "單字", "单词", "詞彙", "词汇"),
    "SENTENCES": ("sentences", "SENTENCE", "句子", "例句"),
    "QUESTIONS": ("questions", "QUESTION", "問題", "问题", "題目", "题目"),
    "TRUE OR FALSE": ("true_false", "是非題", "是非题", "對錯", "对错"),
    "PAIRS": ("pairs", "配對", "配对"),
    "SORT": ("sorts", "GROUPS", "分類", "分类"),
    "ORDER": ("orders", "順序", "顺序", "排序"),
    "VALUES": ("values", "數值", "数值"),
    "OPINIONS": ("opinions", "意見", "意见"),
    "STORY": ("stories", "CLOZE", "短文", "克漏字"),
    "MAGNETS": ("magnets", "磁鐵字卡", "磁铁字卡"),
    "PROMPTS": ("prompts", "ASK", "SPEAKING", "SPEAKING QUESTIONS", "TALK", "口說", "口说",
                "說說看", "说说看", "口說問題", "口说问题"),
    "DIAGRAM": ("diagrams", "圖解", "图解"),
}
_SECTION = {label: names[0] for name, names in _HEADERS.items() for label in (name, *names[1:])}
_HEAD = {**legacy._HEADS, "LEVEL": "level", "程度": "level", "級別": "level", "级别": "level",
         "SUBJECT": "subject", "科目": "subject", "学科": "subject", "學科": "subject",
         "SORT BY TOPIC": "sort_by_topic", "按主題分類": "sort_by_topic", "按主题分类": "sort_by_topic",
         "TOPICS": "groups", "READ ALOUD": "read_aloud"}
_CORE = {"cards", "sentences", "questions"}
_NO_SPACE = {"zh-TW", "zh-Hans", "ja", "th"}
_TRUTH = {"true", "yes", "correct", "right", "對", "是", "正確", "正确", "对", "○", "o", "✔"}
_FALSE = {"false", "no", "incorrect", "wrong", "錯", "否", "錯誤", "错误", "错", "×", "x", "✖"}
_LABELS = {"starter": "starter", "句型": "starter", "answer": "answer", "答案": "answer",
           "key": "key", "關鍵字": "key", "关键字": "key"}
_FLAGS = {"no voice": False, "不發音": False, "不发音": False, "voice": True}
_SPLIT = re.compile(r" *[|｜\t] *")
_SETTINGS = re.compile(r"\s*[(（]([^()（）]+)[)）]\s*\Z")
_TITLE = re.compile(r"^([^:：]{1,22})[:：]\s*(.*)$")
_VALUE = re.compile(r"([+-]?(?:\d[\d., ]*\d|\d))(?:\s+(.+))?\Z")
_TILE = " / "


def blank():
    return {"format": FORMAT, "format_revision": 0, "title": "", "taught_in": "en", "meanings_in": "",
            "groups": [], "cards": [], "sentences": [], "questions": []}


def problem(kind, message, *, line=None, path=(), severity="red", detail=""):
    where = str(path[0]) if path else "title"
    index = path[1] if len(path) > 1 and isinstance(path[1], int) else 0
    field = str(path[-1]) if path else ""
    return {"id": kind, "severity": severity, "line": line, "path": list(path), "text": message, "detail": detail,
            "kind": kind.replace("-", "_"), "level": severity, "where": where, "index": index, "field": field}


def _header(line):
    match = _TITLE.match(line)
    if match and (key := _HEAD.get(match[1].strip().upper())):
        if key != "groups" and legacy._has_separator(line):
            return None
        return key, match[2]
    return None


def _settings(section, body):
    match = _SETTINGS.search(body)
    result = {}
    if not match:
        return body, result
    for value in match[1].split(";"):
        value = value.strip()
        if fold(value) in _FLAGS:
            result["read_aloud"] = _FLAGS[fold(value)]
        elif section in {"true_false", "opinions"} and _TILE in value:
            labels = value.split(_TILE)
            if section == "true_false" and len(labels) == 2 and all(labels):
                result["labels"] = dict(zip(("true", "false"), labels))
            elif section == "opinions" and 2 <= len(labels) <= 4 and all(labels):
                result["baskets"] = [{"name": label} for label in labels]
            else:
                return body, {}
        elif section == "values" and "unit" not in result:
            result["unit"] = value
        else:
            return body, {}
    return body[:match.start()].strip(), result


def _section(line):
    if legacy._has_separator(line):
        return None
    start, colon, rest = line.partition("：" if "：" in line and ":" not in line else ":")
    label = start.strip()
    if not colon:
        label = _SETTINGS.sub("", label).strip()
        rest = line[len(label):].strip()
    if label not in _SECTION or (not label.isascii() and not colon):
        return None
    section = _SECTION[label]
    title, settings = _settings(section, rest.strip())
    return section, title, settings


def _topic(lesson, value, warnings, line):
    if not value:
        return ""
    for old in lesson["groups"]:
        if fold(old) == fold(value):
            if old != value:
                warnings.append(problem("topics-merged", "Topics with matching names were combined.", severity="amber",
                                        line=line, detail=value))
            return old
    lesson["groups"].append(value)
    return value


def _new_set(section, title, settings):
    item = dict(settings)
    if title:
        item["title"] = title
    key = {"sorts": "bins", "stories": "pages", "magnets": "tiles"}.get(section, "items")
    item[key] = []
    if section == "values":
        item.setdefault("unit", "")
    elif section == "opinions":
        item.setdefault("baskets", [{"name": "I like it"}, {"name": "I don’t like it"}])
    return item


def _tile_text(text, taught):
    if _TILE in text:
        tiles = text.split(_TILE)
        return ("".join(tiles) if taught in _NO_SPACE else " ".join(tiles)), tiles
    return text, None


def _labelled(parts, item, allowed):
    unlabelled = []
    for part in parts:
        match = _TITLE.match(part)
        name = _LABELS.get(fold(match[1])) if match else None
        if name in allowed:
            if name in item or not match[2].strip():
                raise ValueError
            item[name] = match[2].strip()
        elif part:
            unlabelled.append(part)
    return unlabelled


def _core_item(section, cells, taught, group):
    text, *rest = cells
    if not text:
        raise ValueError
    if section == "cards":
        word = {"word": text, "meaning": rest[0] if rest else "", "group": group}
        if len(rest) > 2 and rest[2]:
            word["clue"] = rest[2]
        if also := [piece for piece in rest[3:] if piece]:
            word["also"] = also
        if len(rest) > 1 and rest[1]:
            raise ValueError
        return word
    text, tiles = _tile_text(text, taught)
    if section == "sentences":
        if rest and rest[-1].startswith("Tiles: "):
            if tiles:
                raise ValueError
            tiles = rest.pop().removeprefix("Tiles: ").split(_TILE)
        item = {"text": text, "fills": legacy._list_items(rest), "group": group}
    else:
        if not rest or not rest[0]:
            raise ValueError
        item = {"q": text, "answer": rest[0], "wrong": []}
        if group:
            item["group"] = group
        answers = legacy._list_items(_labelled(rest[1:], item, {"starter", "key"}))
        item["wrong"] = [answer for answer in answers if not answer.startswith("+ ")]
        if other := [answer[2:] for answer in answers if answer.startswith("+ ")]:
            item["also_right"] = other
    if tiles:
        item["tiles"] = tiles
    return item


def _value(raw, taught):
    match = _VALUE.fullmatch(raw)
    if not match:
        raise ValueError
    comma_decimal = taught in {"es", "vi", "ru"}
    number, unit = match.groups()
    number = number.replace(" ", "")
    decimal = "," if comma_decimal else "."
    separator = "." if comma_decimal else ","
    grouped = rf"[+-]?\d{{1,3}}(?:{re.escape(separator)}\d{{3}})+(?:{re.escape(decimal)}\d+)?"
    plain = rf"[+-]?\d+(?:{re.escape(decimal)}\d+)?"
    if not re.fullmatch(rf"(?:{grouped}|{plain})", number):
        decimal, separator = separator, decimal
    number = Decimal(number.replace(separator, "").replace(decimal, "."))
    if not number.is_finite() or abs(number) > 1_000_000_000 or number != round(number, 2):
        raise ValueError
    return (int(number) if number == int(number) else float(number)), unit


def _extended_item(section, state, cells, taught):
    text, *rest = cells
    rest = [part for part in rest if part]
    if not text:
        raise ValueError
    if section == "true_false":
        if len(rest) != 1:
            raise ValueError
        truth = fold(rest[0])
        labels = state.get("labels", {})
        if truth in _TRUTH or truth == fold(labels.get("true", "")):
            value = True
        elif truth in _FALSE or truth == fold(labels.get("false", "")):
            value = False
        else:
            raise ValueError
        state["items"].append({"text": text, "truth": value})
    elif section == "pairs":
        if len(rest) != 1:
            raise ValueError
        state["items"].append({"left": text, "right": {"text": rest[0]}})
    elif section == "sorts":
        if not rest:
            raise ValueError
        bin_ = next((bin_ for bin_ in state["bins"] if fold(bin_["name"]) == fold(text)), None)
        if bin_ is None:
            bin_ = {"name": text, "items": []}
            state["bins"].append(bin_)
        bin_["items"].extend({"text": part} for part in rest)
    elif section in {"orders", "opinions"}:
        if rest:
            raise ValueError
        state["items"].append({"text": text})
    elif section == "values":
        if len(rest) != 1:
            raise ValueError
        number, unit = _value(rest[0], taught)
        if unit and state["unit"] and fold(unit) != fold(state["unit"]):
            raise ValueError
        if unit:
            state["unit"] = unit
        state["items"].append({"text": text, "value": number})
    elif section == "stories":
        if rest and "[" not in text:
            state.setdefault("extra", []).extend(cells if text != "Extra:" else rest)
        elif not rest:
            state["pages"].append(text)
        else:
            raise ValueError
    elif section == "magnets":
        state["tiles"].extend([text, *rest])
    elif section == "prompts":
        text, tiles = _tile_text(text, taught)
        item = {"text": text}
        if _labelled(rest, item, {"starter", "answer", "key"}):
            raise ValueError
        if tiles:
            item["tiles"] = tiles
        state["items"].append(item)


def _assign_head(lesson, meta, key, value, warnings, line):
    if key in {"taught_in", "meanings_in"}:
        lesson[key] = legacy._language(value, lambda *_: warnings.append(
            problem("bad-value", "Choose a language from the list.", line=line)), key, "en" if key == "taught_in" else "")
    elif key == "sort_by_topic":
        if fold(value) in _TRUTH or fold(value) in _FALSE:
            lesson[key] = fold(value) in _TRUTH
        else:
            warnings.append(problem("bad-value", "Use yes or no for Sort by topic.", line=line))
    elif key == "groups":
        for topic in _SPLIT.split(value):
            _topic(lesson, topic, warnings, line)
    elif key == "read_aloud":
        modes = [mode.strip() for mode in value.split(",")]
        if all(re.fullmatch(r"(?:words|sentences|questions)=(?:yes|no)", mode) for mode in modes):
            lesson[key] = {mode.split("=")[0]: mode.endswith("=yes") for mode in modes}
        else:
            warnings.append(problem("bad-value", "Check the sections under Read aloud.", line=line))
    elif key == "title":
        lesson["title"] = value
    else:
        meta[key] = value


def read_text(text):
    """Read notes, any complete lessons and each line that needs attention."""
    if not isinstance(text, str) or len(text) > MAX_TEXT or len(text.splitlines()) > MAX_LINES:
        return {"lessons": [], "notes": [], "unread": [], "limit": True}
    found, notes, unread = [], [], []
    current = None
    section = state = None
    group = ""

    def begin():
        return {"lesson": blank(), "meta": {}, "problems": [], "locations": {}, "pictures": 0, "diagram": False}

    def finish():
        if current is None:
            return
        if current["pictures"]:
            current["problems"].append(problem("pictures-left-out", "Pictures were left out. Lessons use text.",
                                               severity="amber", detail=str(current["pictures"])))
        if current["diagram"]:
            current["problems"].append(problem("diagram-left-out", "The diagram was left out.", severity="amber"))
        if current["lesson"]["title"] or any(current["lesson"].get(key) for key in _SECTION.values()) or current["problems"]:
            found.append(current)

    for number, raw in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        if legacy._FENCE.match(raw):
            continue
        trimmed = raw.lstrip()
        if trimmed.startswith(("- ", "* ")) and len(trimmed) > 2:
            raw = raw[:len(raw) - len(trimmed)] + trimmed[2:]
        else:
            raw = raw[legacy._bullet(raw):]
        raw = raw.replace("**", "").replace("`", "")
        line, pictures, hidden = scrub_text(raw, keep_tabs=True)
        if current is not None:
            current["pictures"] += pictures
        if not line:
            if current is not None and hidden and not pictures and "\u2800" in raw:
                current["problems"].append(problem("empty", "This line is empty after checking its text.", line=number))
            continue
        if line in _END or line in _START:
            finish()
            current = begin() if line in _START else None
            section = state = None
            continue
        head = _header(line)
        if head and head[0] == "title" and (current is None or (section and current["lesson"]["title"])):
            finish()
            current, section, state = begin(), None, None
        if current is None:
            continue
        lesson, warnings = current["lesson"], current["problems"]
        if legacy._note(line):
            if len(notes) < 30:
                notes.append(line.split("：" if "：" in line[:5] else ":", 1)[1].strip()[:240])
            continue
        if head and section is None:
            _assign_head(lesson, current["meta"], *head, warnings, number)
            current["locations"][(head[0],)] = number
            continue
        header = _section(line)
        if header:
            section, title, settings = header
            if section == "diagrams":
                current["diagram"] = True
            elif section in _CORE:
                group = _topic(lesson, title, warnings, number)
                if "read_aloud" in settings:
                    root_flag = "words" if section == "cards" else section
                    lesson.setdefault("read_aloud", {})[root_flag] = settings["read_aloud"]
            else:
                state = _new_set(section, title, settings)
                lesson.setdefault(section, []).append(state)
                current["locations"][(section, len(lesson[section]) - 1)] = number
            continue
        if section == "diagrams":
            continue
        cells = [part.strip() for part in _SPLIT.split(line)]
        if pictures and not cells[0]:
            continue
        try:
            if section in _CORE:
                current["locations"][(section, len(lesson[section]))] = number
                lesson[section].append(_core_item(section, cells, lesson["taught_in"], group))
            elif section:
                list_key = {"sorts": "bins", "stories": "pages", "magnets": "tiles"}.get(section, "items")
                current["locations"][(section, len(lesson[section]) - 1, list_key, len(state[list_key]))] = number
                _extended_item(section, state, cells, lesson["taught_in"])
            else:
                raise ValueError
        except (ValueError, InvalidOperation):
            unread.append([number, line[:200]])
            warnings.append(problem("unreadable-line", "This line could not be read. Check its format.", line=number))
    finish()
    return {"lessons": found, "notes": notes, "unread": unread, "limit": False}


def _write_line(*cells):
    line = " | ".join(cells)
    if legacy._bullet(line) or legacy._FENCE.match(line):
        line = "- " + line
    if line in _START or line in _END or _header(line) or _section(line) or legacy._note(line):
        line += " |"
    return line


def _setting_header(name, group):
    details = []
    if "read_aloud" in group:
        details.append("voice" if group["read_aloud"] else "no voice")
    if "labels" in group:
        details.append(_TILE.join(group["labels"][key] for key in ("true", "false")))
    if "baskets" in group:
        details.append(_TILE.join(basket["name"] for basket in group["baskets"]))
    if group.get("unit"):
        details.append(group["unit"])
    title = ": " + group["title"] if group.get("title") else ""
    return f"{name}{title}" + (" (" + "; ".join(details) + ")" if details else "")


def _labels(item, fields):
    return [f"{field}: {item[field]}" for field in fields if field in item]


def _with_tiles(item, field):
    return _TILE.join(item["tiles"]) if item.get("tiles") else item[field]


def _extended_lines(section, group, taught):
    if section == "sorts":
        return [_write_line(bin_["name"], *(item["text"] for item in bin_["items"])) for bin_ in group["bins"]]
    if section == "stories":
        return [_write_line(page) for page in group["pages"]] + (
            [_write_line("Extra:", *group["extra"])] if group.get("extra") else [])
    if section == "magnets":
        return [_write_line(*group["tiles"])]
    lines = []
    for item in group["items"]:
        if section == "pairs":
            fields = [item["left"], item["right"]["text"]]
        elif section == "true_false":
            fields = [item["text"], "true" if item["truth"] else "false"]
        elif section == "values":
            value = str(item["value"])
            fields = [item["text"], value.replace(".", ",") if taught in {"es", "vi", "ru"} else value]
        elif section == "prompts":
            fields = [_with_tiles(item, "text"), *_labels(item, ("starter", "answer", "key"))]
        else:
            fields = [item["text"]]
        lines.append(_write_line(*fields))
    return lines


def to_text(lesson):
    """Write the editable content and private class headers, never share or seal fields."""
    lines = ["LESSON", f"Title: {lesson['title']}"]
    meta = lesson.get("meta", {})
    if ages := meta.get("ages"):
        lines.append(f"Ages: {ages['min']}-{ages['max']}")
    for label, key in (("Level", "level"), ("Subject", "subject"), ("From", "from")):
        if meta.get(key):
            lines.append(f"{label}: {meta[key]}")
    lines.extend((f"Taught in: {lesson['taught_in']}", f"Meanings in: {lesson['meanings_in'] or 'none'}"))
    if "sort_by_topic" in lesson:
        lines.append("Sort by topic: " + ("yes" if lesson["sort_by_topic"] else "no"))
    if lesson.get("read_aloud"):
        lines.append("Read aloud: " + ", ".join(f"{key}={'yes' if value else 'no'}"
                                               for key, value in lesson["read_aloud"].items()))
    if lesson["groups"]:
        lines.append("Topics: " + " | ".join(lesson["groups"]))
    for name, names in _HEADERS.items():
        section = names[0]
        if section in _CORE:
            topic = None
            for item in lesson.get(section, []):
                group = item.get("group", "")
                if group != topic:
                    lines.append(f"{name}: {group}" if group else name)
                    topic = group
                if section == "cards":
                    rest = [item["meaning"], "", item.get("clue", ""), *item.get("also", [])]
                    while rest and not rest[-1]:
                        rest.pop()
                    line = _write_line(item["word"], *rest)
                elif section == "sentences":
                    tiles = item.get("tiles")
                    if tiles and _tile_text(_TILE.join(tiles), lesson["taught_in"])[0] != item["text"]:
                        line = _write_line(item["text"], *item["fills"], "Tiles: " + _TILE.join(tiles))
                    else:
                        line = _write_line(_with_tiles(item, "text"), *item["fills"])
                else:
                    line = _write_line(_with_tiles(item, "q"), item["answer"],
                                       *("+ " + answer for answer in item.get("also_right", ())),
                                       *item["wrong"], *_labels(item, ("starter", "key")))
                lines.append(line)
        elif section != "diagrams":
            for group in lesson.get(section, []):
                lines.append(_setting_header(name, group))
                lines.extend(_extended_lines(section, group, lesson["taught_in"]))
    return "\n".join([*lines, "END LESSON"])
