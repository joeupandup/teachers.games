"""Deterministic Lessons text reader and writer, with no third-party imports."""
from bisect import bisect_right
from decimal import Decimal
from functools import lru_cache
import json
from pathlib import Path
import re

DATA = json.loads(Path(__file__).with_name("lesson-text-data.json").read_text(encoding="utf-8"))
POLICY = DATA["policy"]
UNICODE = DATA["unicode"]

# The pinned D61 checker and Unicode algorithms, with an NFC decomposition table for text import.
if POLICY["unicode"] != UNICODE["unicode"]:
    raise ValueError("consumer Unicode table version does not match the policy")

DECOMPOSE = {int(cp): tuple(map(ord, value)) for cp, value in UNICODE["decompose"].items()}
CLASSES = {int(cp): value for cp, value in UNICODE["combiningClass"].items()}
COMPOSE = {tuple(map(int, pair.split(","))): cp for pair, cp in UNICODE["compose"].items()}
CANONICAL_DECOMPOSE = {int(cp): tuple(map(ord, value)) for cp, value in UNICODE["canonicalDecompose"].items()}
CASEFOLD = {int(cp): value for cp, value in UNICODE["casefold"].items()}
WORD_STARTS = [low for low, _ in UNICODE["wordRanges"]]
WORD_ENDS = [high for _, high in UNICODE["wordRanges"]]
PATTERNS = {name: re.compile(pattern) for name, pattern in POLICY["patterns"].items()}
CONFUSABLES = str.maketrans(POLICY["confusables"])
LINK_CONFUSABLES = {cp: value for cp, value in CONFUSABLES.items() if cp != ord("。")}
PLAIN_WEB_ENDINGS = frozenset(POLICY["plainWebEndings"])
WORD_WEB_ENDINGS = frozenset(POLICY["wordWebEndings"])
PUNCTUATION_STARTS = [low for low, _ in POLICY["linkPunctuationRanges"]]
PUNCTUATION_ENDS = [high for _, high in POLICY["linkPunctuationRanges"]]
ASCII_SPACE = " \t\r\n\f\v"
LINK_SPACE = ASCII_SPACE + "\u0085\u1680\u2028\u2029"
HOST_NEIGHBOURS = "abcdefghijklmnopqrstuvwxyz0123456789.-_"
SCHEME_NEIGHBOURS = HOST_NEIGHBOURS + "+"


def word(cp):
    if cp is None:
        return False
    index = bisect_right(WORD_STARTS, cp) - 1
    return index >= 0 and cp <= WORD_ENDS[index]


def decomposition(cp, canonical):
    syllable = cp - 0xAC00
    if 0 <= syllable < 11172:
        lead, lower = divmod(syllable, 588)
        vowel, tail = divmod(lower, 28)
        result = (0x1100 + lead, 0x1161 + vowel)
        return (*result, 0x11A7 + tail) if tail else result
    return (CANONICAL_DECOMPOSE if canonical else DECOMPOSE).get(cp, (cp,))


def composition(first, second):
    if 0x1100 <= first < 0x1113 and 0x1161 <= second < 0x1176:
        return 0xAC00 + (first - 0x1100) * 588 + (second - 0x1161) * 28
    if 0xAC00 <= first <= 0xD7A3 and (first - 0xAC00) % 28 == 0 and 0x11A7 < second < 0x11C3:
        return first + second - 0x11A7
    return COMPOSE.get((first, second))


def nfkc(text, canonical=False):
    """Compatibility decomposition, stable canonical order, then canonical composition."""
    ordered = []
    marks = []
    combining = lambda cp: CLASSES.get(cp, 0)
    for ch in text:
        for cp in decomposition(ord(ch), canonical):
            if combining(cp):
                marks.append(cp)
            else:
                ordered.extend(sorted(marks, key=combining))
                marks.clear()
                ordered.append(cp)
    ordered.extend(sorted(marks, key=combining))

    result = []
    starter = None
    previous_class = 0
    for cp in ordered:
        current_class = combining(cp)
        if starter is not None and (previous_class == 0 or previous_class < current_class):
            combined = composition(result[starter], cp)
            if combined is not None:
                result[starter] = combined
                continue
        if not current_class:
            starter = len(result)
        result.append(cp)
        previous_class = current_class
    return "".join(map(chr, result))


def skeleton(text, *, keep_ideographic_stop=False):
    folded = "".join(CASEFOLD.get(ord(ch), ch) for ch in nfkc(text))
    table = LINK_CONFUSABLES if keep_ideographic_stop else CONFUSABLES
    return folded.translate(table).strip(ASCII_SPACE)


def word_edge(text, index):
    return not (0 <= index < len(text) and word(ord(text[index])))


def matches_word(text, row):
    term = skeleton(row["text"])
    if not term:
        raise ValueError("empty consumer word row")
    if row["mode"] == "whole":
        return text == term
    if row["mode"] != "word":
        raise ValueError("unknown consumer word row mode")
    start = text.find(term)
    while start != -1:
        if word_edge(text, start - 1) and word_edge(text, start + len(term)):
            return True
        start = text.find(term, start + 1)
    return False


def link_start(text, start):
    return start == 0 or text[start - 1] not in HOST_NEIGHBOURS


def link_end(text, end):
    if end == len(text) or ord(text[end]) > 127 or text[end] in LINK_SPACE:
        return True
    cp = ord(text[end])
    index = bisect_right(PUNCTUATION_STARTS, cp) - 1
    return index >= 0 and cp <= PUNCTUATION_ENDS[index]


def bare_ending(ending, text, end):
    if ending in PLAIN_WEB_ENDINGS:
        return link_end(text, end)
    return ending in WORD_WEB_ENDINGS and text.startswith("/", end)


def ipv6_host(address):
    # The prefix pattern has already restricted the alphabet to hex digits, colons and dots.
    halves = address.split("::")
    if len(halves) > 2:
        return False
    groups = [group for half in halves if half for group in half.split(":")]
    if groups and "." in groups[-1]:
        octets = groups[-1].split(".")
        if not address.endswith(groups[-1]) or len(octets) != 4 or not all(
            1 <= len(octet) <= 3 and octet.isdecimal() and (len(octet) == 1 or octet[0] != "0")
            and int(octet) <= 255 for octet in octets
        ):
            return False
        groups[-1:] = ("0", "0")
    if not all(1 <= len(group) <= 4 and "." not in group for group in groups):
        return False
    return len(groups) < 8 if len(halves) == 2 else len(groups) == 8


def has_link(value, contact, emails):
    def outside_email(start, end):
        return not any(left < end and start < right for left, right in emails)

    for match in PATTERNS["linkPrefix"].finditer(contact):
        start, end = match.span()
        if match[0].startswith("www."):
            if link_start(value, start) and word_edge(value, end) and outside_email(start, end):
                return True
        elif ((start == 0 or value[start - 1] not in SCHEME_NEIGHBOURS) and word_edge(value, end)
              and (match[1] is None or ipv6_host(match[1]))):
            return True

    for match in PATTERNS["asciiHost"].finditer(contact):
        start, end = match.span()
        if not link_start(value, start):
            continue
        if bare_ending(match[2], value, end) and outside_email(start, end):
            return True
        last = PATTERNS["ideographicEnding"].match(contact, end)
        if last and bare_ending(last[1], value, last.end()) and outside_email(start, last.end()):
            return True
    return False


def check_field(text, language, word_lists=POLICY["wordLists"]):
    link_value = skeleton(text, keep_ideographic_stop=True)
    value = link_value.replace("。", POLICY["confusables"]["。"])
    reds = set()
    rows = word_lists.get(language, {}).get("rows", []) if isinstance(language, str) else []
    if any(matches_word(value, row) for row in rows):
        reds.add("blocked-word")

    # Each scalar occupies one contact-scan unit in both engines.
    contact = "".join(ch if ord(ch) <= 127 or ch == "。" else ("\uffff" if word(ord(ch)) else "\ufffe")
                      for ch in link_value)
    email_contact = contact.replace("。", POLICY["confusables"]["。"])
    emails = []
    if "@" in email_contact:
        emails = [match.span() for match in PATTERNS["email"].finditer(email_contact)
                  if word_edge(value, match.start() - 1) and word_edge(value, match.end())]
    if emails or PATTERNS["mailto"].search(email_contact):
        reds.add("email")
    if has_link(link_value, contact, emails):
        reds.add("link")
    return sorted(reds)


def select(value, segments, path=""):
    if not segments:
        yield path, value
        return
    head, *tail = segments
    if head == "*" and isinstance(value, list):
        for index, child in enumerate(value):
            yield from select(child, tail, f"{path}/{index}")
    elif isinstance(value, dict) and head in value:
        yield from select(value[head], tail, f"{path}/{head}")


def check_lesson(lesson, word_lists=POLICY["wordLists"]):
    """Return red IDs by JSON pointer, with virtual /joined leaves for tile arrays."""
    taught = lesson.get("taught_in", "")
    findings = {}
    for selector in (*POLICY["fields"], *POLICY["joins"]):
        for path, value in select(lesson, selector[1:].split("/")):
            language = (lesson.get("meanings_in") or taught) if selector == POLICY["meaningField"] else taught
            if selector in POLICY["joins"] and isinstance(value, list) and all(isinstance(tile, str) for tile in value):
                path += "/joined"
                value = "".join(value)
            if isinstance(value, str):
                reds = check_field(value, language, word_lists)
                if reds:
                    findings[path] = reds
    return dict(sorted(findings.items()))

MAX_TEXT_POINTS = 100_000
MAX_TEXT_LINES = 3_000
MAX_NOTES = 30
MAX_NOTE_POINTS = 240
MAX_TEXT_BYTES = 256 * 1024
MAX_GAME_BYTES = 65_536
SCHEMA = DATA["schema"]
CORE = {"cards", "sentences", "questions"}
PRIVATE_HEADERS = {"ages", "from", "level", "subject"}
NO_SPACE = {"zh-TW", "zh-Hans", "ja", "th"}
TILE = " / "
SPACE_PATTERN = r"[ \u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]"
ASCII_SEPARATORS = "|｜\t"
PICTURES = re.compile(DATA["defs"]["lessonText"]["not"]["pattern"])
INVISIBLE = re.compile(DATA["defs"]["text"]["not"]["pattern"].split("|", 1)[0])
PICTURE_WORD = re.compile(r"(^|[^A-Za-z0-9])drawn:(?:clock:(?:[1-9]|1[0-2]):[0-5][0-9]|shape:(?:circle|square|triangle|rectangle|star|heart|oval|diamond|pentagon|hexagon)|place:(?:in|on|under|next-to|behind|in-front-of|between)|diagram:(?:plant|face|body|house))(?![A-Za-z0-9-])")
KEYCAP = re.compile(r"[0-9#*]\ufe0f?\u20e3")
PICTURE_MARKUP = re.compile(r"!\[[^\]\n]*\]\([^\)\n]*\)|<[Ii][Mm][Gg](?:[ \t][^>\n]*)?>")
SPACING = re.compile(SPACE_PATTERN + "+")
BULLET = re.compile(r"^(?:#{1,6}|[-*])" + SPACE_PATTERN + r"+|^(?:[•·・▪◦]|[0-9０-９]{1,3}[.)．、）])(?:"
                    + SPACE_PATTERN + r"|\t)+|^[（(][0-9０-９]{1,3}[)）](?:" + SPACE_PATTERN + r"|\t)*")
SETTING = re.compile(r"[ ]*(?:\(([^()（）]+)\)|（([^()（）]+)）)[ ]*\Z")
COLON = re.compile("[:：]")
SPLIT = re.compile("[|｜\t]")
ESCAPED = re.compile(r"\\([\\|])")
FLAGS = {"no voice": False, "不發音": False, "不发音": False, "voice": True}
NO_LANGUAGE = {"", "none", "no meanings", "-", "—", "無", "无", "不寫意思", "不写意思"}
LANGUAGE_ENDINGS = (" language", "語言", "语言", "語", "语", "文")


def folding(value):
    return "".join(CASEFOLD.get(ord(ch), ch) for ch in nfkc(value)).strip(" ")


def names(key, transform=lambda x: x, include_key=False):
    return {transform(label): field for field, spellings in DATA[key].items()
            for label in ([field, *spellings] if include_key else spellings)}


SECTIONS = names("sections")
HEADERS = names("headers", folding)
LANGUAGES = names("languages", folding, True)
LABELS = names("labels", folding)


def blank():
    return {"format": "cbg-lesson/1", "format_revision": 0, "title": "", "taught_in": "en",
            "meanings_in": "", "groups": [], "cards": [], "sentences": [], "questions": []}


def split_colon(value):
    parts = COLON.split(value, maxsplit=1)
    return (parts[0].strip(" "), parts[1].strip(" ")) if len(parts) == 2 else (value, None)


def unescape(value):
    return ESCAPED.sub(r"\1", value)


def escape(value):
    return value.replace("\\", "\\\\").replace("|", r"\|")


def split_fields(line):
    """Split only at unescaped delimiters, keeping empty outside fields."""
    if "\\" not in line:
        return SPLIT.split(line)
    cells, field = [], []
    index = 0
    while index < len(line):
        char = line[index]
        if char == "\\" and line[index + 1:index + 2] in ("\\", "|"):
            index += 1
            field.append(line[index])
        elif char in ASCII_SEPARATORS:
            cells.append("".join(field))
            field = []
        else:
            field.append(char)
        index += 1
    return [*cells, "".join(field)]


def table_cells(line):
    cells = [piece.strip(" ") for piece in split_fields(line)]
    if len(cells) > 1 and line.startswith(("|", "｜")) and cells[0] == "":
        cells.pop(0)
    if len(cells) > 1 and line.endswith(("|", "｜")) and cells[-1] == "":
        cells.pop()
    return cells


def strip_markup(value):
    value = value.lstrip(" \t")
    match = BULLET.match(value)
    if match and match.end() < len(value) and value[match.end()] not in ASCII_SEPARATORS:
        value = value[match.end():]
    return value.replace("**", "").replace("`", "")


def tidy_source(value):
    value, keycap_count = KEYCAP.subn("", value)
    value, markup_count = PICTURE_MARKUP.subn("", value)
    value, named_count = PICTURE_WORD.subn(r"\1", value)
    value, picture_count = PICTURES.subn("", value)
    value = "\t".join(INVISIBLE.sub("", field) for field in value.split("\t"))
    return nfkc(SPACING.sub(" ", value).strip(" "), canonical=True), bool(keycap_count + markup_count + named_count + picture_count)


def section_header(line, legacy):
    if len(split_fields(line)) > 1:
        return None
    label, rest = split_colon(unescape(line))
    if rest is None:
        match = SETTING.search(label)
        if match:
            label, rest = label[:match.start()].strip(" "), match[0].strip(" ")
    if label not in SECTIONS and legacy and label.upper() in ("WORDS", "SENTENCES", "QUESTIONS"):
        label = label.upper()
    section = SECTIONS.get(label)
    if section is None or (not label.isascii() and rest is None and not legacy):
        return None
    title, settings = read_settings(section, rest or "")
    return section, title, settings


def read_settings(section, title):
    setting = SETTING.search(title)
    if not setting:
        return title, {}
    settings = {}
    for raw in (setting[1] or setting[2]).split(";"):
        value = raw.strip(" ")
        flag = FLAGS.get(folding(value))
        labels = [label.strip(" ") for label in value.split(TILE)]
        if flag is not None and "read_aloud" not in settings:
            settings["read_aloud"] = flag
        elif section == "true_false" and len(labels) == 2 and all(labels) and "labels" not in settings:
            settings["labels"] = dict(zip(("true", "false"), labels))
        elif section == "opinions" and 2 <= len(labels) <= 4 and all(labels) and "baskets" not in settings:
            settings["baskets"] = [{"name": label} for label in labels]
        elif section == "values" and value and "unit" not in settings:
            settings["unit"] = value
        else:
            return title, {}
    return title[:setting.start()].strip(" "), settings


def language(value, default):
    key = folding(value)
    if key in NO_LANGUAGE:
        return default
    if key in LANGUAGES:
        return LANGUAGES[key]
    for ending in LANGUAGE_ENDINGS:
        if key.endswith(ending) and (stem := key[:-len(ending)].strip(" ")) in LANGUAGES:
            return LANGUAGES[stem]
    raise ValueError("language")


def list_items(fields):
    items = [field for field in fields if field]
    if len(items) == 1:
        return [part.strip(" ") for part in re.split("[;；]", items[0]) if part.strip(" ")]
    return items


def labelled(parts, item, allowed):
    remaining = []
    for part in filter(None, parts):
        label, value = split_colon(part)
        name = LABELS.get(folding(label))
        if name not in allowed or value is None:
            remaining.append(part)
        elif name in item or not value:
            raise ValueError("label")
        else:
            item[name] = value
    return remaining


def tiled(text, taught):
    if TILE not in text or taught not in NO_SPACE:
        return text, None
    tiles = text.split(TILE)
    return "".join(tiles), tiles


def core_item(section, cells, taught, group):
    text, *rest = cells
    if not text:
        raise ValueError("empty row")
    if section == "cards":
        item = {"word": text, "meaning": rest[0] if rest else "", "group": group}
        if len(rest) > 1 and rest[1]:
            raise ValueError("picture field")
        if len(rest) > 2 and rest[2]:
            item["clue"] = rest[2]
        if other := list(filter(None, rest[3:])):
            item["also"] = other
        return item
    text, tiles = tiled(text, taught)
    if rest and rest[-1].startswith("Tiles: "):
        if tiles is not None:
            raise ValueError("repeated tiles")
        tiles = rest.pop()[len("Tiles: "):].split(TILE)
    if section == "sentences":
        text = re.sub(r"_{2,}|＿+", "___", text)
        item = {"text": text, "fills": list_items(rest), "group": group}
    else:
        if not rest or not rest[0]:
            raise ValueError("missing answer")
        item = {"q": text, "answer": rest[0], "wrong": []}
        if group:
            item["group"] = group
        answers = list_items(labelled(rest[1:], item, {"starter", "key"}))
        item["wrong"] = [answer for answer in answers if not answer.startswith("+ ")]
        if other := [answer[2:] for answer in answers if answer.startswith("+ ")]:
            item["also_right"] = other
    if tiles is not None:
        item["tiles"] = tiles
    return item


def read_value(raw, taught):
    match = re.fullmatch(r"([+\-−]?[0-9０-９][0-9０-９.,，． ]*)(?: +(.+))?", raw)
    if not match:
        raise ValueError("number")
    number = nfkc(match[1].strip(" ")).replace("−", "-")
    first = "," if taught in {"es", "vi", "ru"} else "."
    for decimal in (first, "." if first == "," else ","):
        other = "." if decimal == "," else ","
        esc = re.escape(decimal)
        grouped = re.escape(other)
        if re.fullmatch(rf"[+-]?(?:[0-9]+|[0-9]{{1,3}}(?:{grouped}[0-9]{{3}})+|[0-9]{{1,3}}(?: [0-9]{{3}})+)(?:{esc}[0-9]{{1,2}}0*)?", number):
            number = Decimal(number.replace(" ", "").replace(other, "").replace(decimal, "."))
            if not -1_000_000_000 <= number <= 1_000_000_000:
                raise ValueError("number range")
            return (int(number) if number == int(number) else float(number), match[2], decimal != first)
    raise ValueError("number")


def shape_type(value, kind):
    return {
        "object": lambda: isinstance(value, dict),
        "array": lambda: isinstance(value, list),
        "string": lambda: isinstance(value, str),
        "boolean": lambda: isinstance(value, bool),
        "integer": lambda: type(value) == int,
        "number": lambda: type(value) in (int, float),
    }[kind]()


@lru_cache(maxsize=32)
def pattern(expression):
    return re.compile(expression.replace(r"\/", "/"))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def bounded(value, rule, path=""):
    """Check bounds first so the pattern pass never examines an oversized record."""
    if "$ref" in rule:
        yield from bounded(value, DATA["defs"][rule["$ref"].split("/")[-1]], path)
    if isinstance(value, str) and (len(value) > rule.get("maxLength", MAX_TEXT_POINTS)):
        yield path
    if isinstance(value, list) and len(value) > rule.get("maxItems", 256 * 1024):
        yield path
    if isinstance(value, dict):
        for key, child in rule.get("properties", {}).items():
            if key in value:
                yield from bounded(value[key], child, path + "/" + key)
    if isinstance(value, list) and "items" in rule:
        for index, item in enumerate(value):
            yield from bounded(item, rule["items"], path + "/" + str(index))
    for branch in rule.get("allOf", ()):
        if "if" not in branch:
            yield from bounded(value, branch, path)


def violations(value, rule, path=""):
    if "$ref" in rule:
        yield from violations(value, DATA["defs"][rule["$ref"].split("/")[-1]], path)
    if "type" in rule and not shape_type(value, rule["type"]):
        yield "format", path
        return
    if "const" in rule and value != rule["const"] or "enum" in rule and value not in rule["enum"]:
        yield "format", path
    if type(value) in (int, float) and not rule.get("minimum", value) <= value <= rule.get("maximum", value):
        yield "limit", path
    if isinstance(value, str):
        if not rule.get("minLength", 0) <= len(value) <= rule.get("maxLength", len(value)):
            yield "limit", path
        if "pattern" in rule and not pattern(rule["pattern"]).search(value):
            yield "format", path
    if isinstance(value, list):
        if not rule.get("minItems", 0) <= len(value) <= rule.get("maxItems", len(value)):
            yield "limit", path
        if rule.get("uniqueItems") and len({canonical(item) for item in value}) != len(value):
            yield "duplicate-items", path
        if "items" in rule:
            for index, item in enumerate(value):
                yield from violations(item, rule["items"], path + "/" + str(index))
    if isinstance(value, dict):
        for key in rule.get("required", ()):
            if key not in value:
                yield "format", path + "/" + key
        for key, child in rule.get("properties", {}).items():
            if key in value:
                yield from violations(value[key], child, path + "/" + key)
    if "if" in rule:
        branch = "else" if any(violations(value, rule["if"])) else "then"
        yield from violations(value, rule.get(branch, {}), path)
    for branch in rule.get("allOf", ()):
        yield from violations(value, branch, path)
    if "not" in rule and not any(violations(value, rule["not"])):
        yield "format", path
    if "anyOf" in rule and all(any(violations(value, branch)) for branch in rule["anyOf"]):
        yield "format", path
    if "oneOf" in rule and sum(not any(violations(value, branch)) for branch in rule["oneOf"]) != 1:
        yield "format", path


def semantic(record):
    for section, maximum in (("true_false", 200), ("pairs", 200), ("prompts", 200)):
        sets = record.get(section, ())
        if sum(len(group["items"]) for group in sets) > maximum:
            yield "limit", "/" + section
    for index, group in enumerate(record.get("sorts", ())):
        if sum(len(bin_["items"]) for bin_ in group["bins"]) > 120:
            yield "limit", f"/sorts/{index}"
    for index, group in enumerate(record.get("true_false", ())):
        if len(group["items"]) >= 2 and len({item["truth"] for item in group["items"]}) < 2:
            yield "bad-value", f"/true_false/{index}"
    for index, item in enumerate(record["questions"]):
        right = {folding(answer) for answer in [item["answer"], *item.get("also_right", ())]}
        if right.intersection(map(folding, item["wrong"])):
            yield "answer-also-wrong", f"/questions/{index}"
    for index, group in enumerate(record.get("stories", ())):
        for num, page in enumerate(group["pages"]):
            if len(re.findall(r"\[[^\[\]]+\]", page)) > 12:
                yield "limit", f"/stories/{index}/pages/{num}"


def table_width(line):
    line = line.strip(" ")
    return len(table_cells(line)) if len(split_fields(line)) > 1 else 0


def alignment_width(line):
    width = table_width(line)
    return width if width and all(re.fullmatch(r":?-{3,}:?", cell) for cell in table_cells(line.strip(" "))) else 0


def read_text(text):
    """Read a string. Keep every draft and its diagnostics with one-based source lines."""
    result = {"lessons": [], "notes": [], "problems": [], "lessonSources": [],
              "notesLeftOut": 0, "notesShortened": 0}
    notes, problems = result["notes"], result["problems"]

    def problem(id_, line, path="", severity="red"):
        problems.append({"id": id_, "severity": severity, "line": line, "path": path})

    try:
        if not isinstance(text, str):
            raise ValueError("text input required")
        over_bytes = len(text.encode("utf-8")) > MAX_TEXT_BYTES
    except ValueError:
        problem("unreadable", 1)
        return result
    if len(text) > MAX_TEXT_POINTS or over_bytes:
        problem("limit", 1)
        return result
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()
    if len(lines) > MAX_TEXT_LINES:
        problem("limit", 1)
        return result
    framing = set()
    for index, line in enumerate(lines[1:], 1):
        if (width := alignment_width(line)) and table_width(lines[index - 1]) == width:
            framing.update((index - 1, index))
    current, locations, group, section, set_, set_path = None, {}, "", None, None, ""
    first, legacy, seen, had_picture, had_diagram = 1, False, False, False, False
    lesson_content = set(DATA["sections"]) - {"diagrams"}
    known_topics, known_bins = {}, {}
    note_start = problem_start = left_out_start = shortened_start = 0

    def note(id_, number, value):
        if len(notes) >= MAX_NOTES:
            result["notesLeftOut"] += 1
            return
        if len(value) > MAX_NOTE_POINTS:
            result["notesShortened"] += 1
        notes.append({"id": id_, "line": number, "text": value[:MAX_NOTE_POINTS]})

    def start(number, old=False):
        nonlocal current, locations, group, section, set_, set_path, first, legacy, seen, had_picture, had_diagram, known_topics, known_bins
        nonlocal note_start, problem_start, left_out_start, shortened_start
        current, locations, group, section, set_, set_path = blank(), {}, "", None, None, ""
        first, legacy, seen, had_picture, had_diagram = number, old, False, False, False
        known_topics, known_bins = {}, {}
        note_start, problem_start = len(notes), len(problems)
        left_out_start, shortened_start = result["notesLeftOut"], result["notesShortened"]

    def check_current():
        def where(path):
            while path:
                if path in locations:
                    return locations[path]
                path = path.rsplit("/", 1)[0]
            return locations.get("/title", first)

        if not current["title"]:
            problem("no-title", where("/title"), "/title")
        if not any(current.get(key) for key in lesson_content):
            problem("nothing-to-ask", where(""))
        if len(canonical(current).encode("utf-8")) > MAX_GAME_BYTES:
            problem("limit", where(""))
        large = sorted(set(bounded(current, SCHEMA)))
        if large:
            for path in large:
                problem("limit", where(path), path)
            return
        contacts = check_lesson(current)
        marks = set()
        for mark, path in violations(current, SCHEMA):
            if path == "/title" and not current["title"] or mark == "format" and path in contacts:
                continue
            marks.add((mark, path))
        marks.update(semantic(current))
        for path, ids in contacts.items():
            marks.update((mark, path) for mark in ids)
        for mark, path in sorted(marks, key=lambda pair: (where(pair[1]), pair[1], pair[0])):
            problem(mark, where(path), path)

    def finish():
        if current is None:
            return
        check_current()
        result["lessons"].append(current)
        result["lessonSources"].append({
            "startLine": first,
            "notes": notes[note_start:],
            "problems": sorted(problems[problem_start:], key=lambda entry: entry["line"]),
            "notesLeftOut": result["notesLeftOut"] - left_out_start,
            "notesShortened": result["notesShortened"] - shortened_start,
        })

    def topic(value, number):
        if not value:
            return ""
        folded = folding(value)
        if folded in known_topics:
            old = known_topics[folded]
            if old != value:
                problem("topics-merged", number, "/groups", "amber")
                note("topics-merged", number, f"{value} → {old}")
            return old
        known_topics[folded] = value
        locations.setdefault("/groups", number)
        locations["/groups/" + str(len(current["groups"]))] = number
        current["groups"].append(value)
        return value

    def picture_mark(pictures, number):
        nonlocal had_picture
        if pictures and current is not None and not had_picture:
            problem("pictures-left-out", number, "", "amber")
            had_picture = True

    for index, raw in enumerate(lines):
        number = index + 1
        if index in framing or re.match(r"^ *(?:`{3,}|~{3,})", raw):
            continue
        line, pictures = tidy_source(strip_markup(raw))
        if not line.strip(" \t"):
            picture_mark(pictures, number)
            if current is not None and "\u2800" in raw and not pictures:
                problem("empty", number)
            continue
        if line in DATA["starts"]:
            finish()
            start(number, line in DATA["starts"][5:])
            picture_mark(pictures, number)
            continue
        if line in DATA["ends"]:
            picture_mark(pictures, number)
            finish()
            current = None
            continue
        label, value = split_colon(line)
        head = HEADERS.get(folding(label)) if value is not None else None
        has_separator = len(split_fields(line)) > 1
        if head != "groups" and has_separator:
            head = None
        if head == "title" and (current is None or seen or section is not None):
            finish()
            start(number, legacy if current is not None else False)
        picture_mark(pictures, number)
        if value is not None and folding(label) == "note" and not has_separator:
            note("note", number, unescape(value))
            continue
        if current is None:
            note("chatter", number, unescape(line))
            continue
        if head and section is None:
            try:
                if head in PRIVATE_HEADERS:
                    note(head, number, unescape(value))
                elif head == "title":
                    current[head], seen = unescape(value), True
                elif head in {"taught_in", "meanings_in"}:
                    current[head] = language(value, "en" if head == "taught_in" else "")
                elif head == "groups":
                    for name in split_fields(value):
                        topic(name.strip(" "), number)
                elif head == "sort_by_topic":
                    val = folding(value)
                    if val not in DATA["truth"] + DATA["false"]:
                        raise ValueError("topic flag")
                    current[head] = val in DATA["truth"]
                else:
                    modes = [mode.strip(" ") for mode in value.split(",")]
                    if not all(re.fullmatch("(?:words|sentences|questions)=(?:yes|no)", mode) for mode in modes):
                        raise ValueError("read aloud")
                    current[head] = {mode.split("=")[0]: mode.endswith("=yes") for mode in modes}
                locations.setdefault("/" + head, number)
            except ValueError:
                problem("bad-value", number, "/" + head)
            continue
        header = section_header(line, legacy)
        if header is not None:
            section, title, settings = header
            if section == "diagrams":
                if not had_diagram:
                    problem("diagram-left-out", number, "", "amber")
                    had_diagram = True
            elif section in CORE:
                group = topic(title, number)
                locations.setdefault("/" + section, number)
                if "read_aloud" in settings:
                    flag = "words" if section == "cards" else section
                    current.setdefault("read_aloud", {})[flag] = settings["read_aloud"]
            else:
                set_ = settings
                known_bins = {}
                if title:
                    set_["title"] = title
                list_key = {"sorts": "bins", "stories": "pages", "magnets": "tiles"}.get(section, "items")
                set_[list_key] = []
                if section == "values":
                    set_.setdefault("unit", "")
                if section == "opinions":
                    set_.setdefault("baskets", [{"name": "I like it"}, {"name": "I don’t like it"}])
                sets = current.setdefault(section, [])
                set_path = f"/{section}/{len(sets)}"
                sets.append(set_)
                locations.setdefault("/" + section, number)
                locations[set_path] = number
            continue
        if section == "diagrams":
            continue
        cells = table_cells(line)
        text_cell = cells[0] if cells else ""
        rest = [part for part in cells[1:] if part]
        if pictures and not text_cell:
            continue
        taught = current["taught_in"]
        try:
            if not text_cell or section is None:
                raise ValueError("missing content")
            if section in CORE:
                records = current[section]
                key = f"/{section}/{len(records)}"
                records.append(core_item(section, cells, taught, group))
                locations[key] = number
                continue
            if section == "magnets":
                first_tile = len(set_["tiles"])
                locations.setdefault(set_path + "/tiles/joined", number)
                set_["tiles"].extend([text_cell, *rest])
                for offset in range(len(rest) + 1):
                    locations[f"{set_path}/tiles/{first_tile + offset}"] = number
                continue
            if section == "stories":
                if rest and "[" not in text_cell:
                    extra = [*rest] if text_cell == "Extra:" else [text_cell, *rest]
                    previous = len(set_.get("extra", ()))
                    set_.setdefault("extra", []).extend(extra)
                    locations.update({f"{set_path}/extra/{previous + n}": number for n in range(len(extra))})
                elif not rest:
                    locations[f"{set_path}/pages/{len(set_['pages'])}"] = number
                    set_["pages"].append(text_cell)
                else:
                    raise ValueError("story")
                continue
            if section == "sorts":
                if not rest:
                    raise ValueError("sort")
                bins = set_["bins"]
                folded = folding(text_cell)
                shared = known_bins.get(folded)
                if shared is None:
                    shared = len(bins)
                    known_bins[folded] = shared
                    bins.append({"name": text_cell, "items": []})
                    locations[f"{set_path}/bins/{shared}"] = number
                existing = bins[shared]["items"]
                for name in rest:
                    locations[f"{set_path}/bins/{shared}/items/{len(existing)}"] = number
                    existing.append({"text": name})
                continue
            item = {"text": text_cell}
            key = f"{set_path}/items/{len(set_['items'])}"
            if section == "true_false" and len(rest) == 1:
                val = folding(rest[0])
                labels = set_.get("labels", {})
                if val in [folding(x) for x in DATA["truth"]] or val == folding(labels.get("true", "")):
                    item["truth"] = True
                elif val in [folding(x) for x in DATA["false"]] or val == folding(labels.get("false", "")):
                    item["truth"] = False
                else:
                    raise ValueError("truth")
            elif section == "pairs" and len(rest) == 1:
                item = {"left": text_cell, "right": {"text": rest[0]}}
            elif section in {"orders", "opinions"} and not rest:
                pass
            elif section == "prompts" and not labelled(rest, item, {"starter", "answer", "key"}):
                item["text"], tiles = tiled(text_cell, taught)
                if tiles is not None:
                    item["tiles"] = tiles
            elif section == "values" and len(rest) == 1:
                item["value"], unit, alternate = read_value(rest[0], taught)
                if unit and set_["unit"] and folding(unit) != folding(set_["unit"]):
                    raise ValueError("unit")
                if unit:
                    set_["unit"] = unit
                    locations.setdefault(set_path + "/unit", number)
                note("number-read", number, str(item["value"]))
                if alternate:
                    problem("number-read-other-way", number, key + "/value", "amber")
            else:
                raise ValueError("row")
            set_["items"].append(item)
            locations[key] = number
        except (ValueError, ArithmeticError):
            problem("unreadable-line", number)
    finish()
    if not result["lessons"]:
        problem("nothing-to-ask", 1)
    problems.sort(key=lambda entry: entry["line"])
    return result


def _write_line(*cells):
    line = " | ".join(map(escape, cells))
    if (strip_markup(line) != line and BULLET.match(line)) or re.match(r"^(?:`{3,}|~{3,})", line):
        line = "- " + line
    if (line in DATA["starts"] or line in DATA["ends"] or section_header(line, False)
            or (split_colon(line)[1] is not None and folding(split_colon(line)[0]) in {"note", *HEADERS})):
        line += " |"
    return line


def _write_settings(name, group):
    settings = []
    if "read_aloud" in group:
        settings.append("voice" if group["read_aloud"] else "no voice")
    if "labels" in group:
        settings.append(TILE.join(group["labels"][key] for key in ("true", "false")))
    if "baskets" in group:
        settings.append(TILE.join(basket["name"] for basket in group["baskets"]))
    if group.get("unit"):
        settings.append(group["unit"])
    title = ": " + group["title"] if group.get("title") else ""
    return name + escape(title) + (" (" + "; ".join(map(escape, settings)) + ")" if settings else "")


def _write_labels(item, names_):
    return [f"{name}: {item[name]}" for name in names_ if name in item]


def _write_tiles(item, key, taught):
    if "tiles" not in item:
        return item[key], []
    joined = TILE.join(item["tiles"])
    if taught in NO_SPACE and "".join(item["tiles"]) == item[key]:
        return joined, []
    return item[key], ["Tiles: " + joined]


def to_text(lesson):
    """Write one checked text-expressible view. Refuse if the grammar would change content."""
    taught = lesson["taught_in"]
    lines = ["LESSON", "Title: " + escape(lesson["title"]), "Taught in: " + taught,
             "Meanings in: " + (lesson["meanings_in"] or "none")]
    if "sort_by_topic" in lesson:
        lines.append("Sort by topic: " + ("yes" if lesson["sort_by_topic"] else "no"))
    if lesson.get("read_aloud"):
        order = ("words", "sentences", "questions")
        modes = (f"{k}={'yes' if lesson['read_aloud'][k] else 'no'}" for k in order if k in lesson["read_aloud"])
        lines.append("Read aloud: " + ", ".join(modes))
    if lesson["groups"]:
        lines.append("Topics: " + " | ".join(map(escape, lesson["groups"])))
    for section, spellings in DATA["sections"].items():
        name = spellings[0]
        if section in CORE:
            group = None
            for item in lesson.get(section, ()):
                topic = item.get("group", "")
                if topic != group:
                    lines.append(name + (": " + escape(topic) if topic else ""))
                    group = topic
                if section == "cards":
                    other = [item["meaning"], "", item.get("clue", ""), *item.get("also", ())]
                    while other and not other[-1]:
                        other.pop()
                    cells = [item["word"], *other]
                elif section == "sentences":
                    text, tiles = _write_tiles(item, "text", taught)
                    cells = [text, *item["fills"], *tiles]
                else:
                    text, tiles = _write_tiles(item, "q", taught)
                    cells = [text, item["answer"], *("+ " + alt for alt in item.get("also_right", ())),
                             *item["wrong"], *_write_labels(item, ("starter", "key")), *tiles]
                lines.append(_write_line(*cells))
            continue
        for group in lesson.get(section, ()):
            if section == "diagrams":
                raise ValueError("diagram is outside the teacher text form")
            lines.append(_write_settings(name, group))
            if section == "sorts":
                lines.extend(_write_line(b["name"], *(item["text"] for item in b["items"])) for b in group["bins"])
            elif section == "stories":
                lines.extend(_write_line(page) for page in group["pages"])
                if group.get("extra"):
                    lines.append(_write_line("Extra:", *group["extra"]))
            elif section == "magnets":
                lines.append(_write_line(*group["tiles"]))
            else:
                for item in group["items"]:
                    if section == "pairs":
                        cells = [item["left"], item["right"]["text"]]
                    elif section == "true_false":
                        cells = [item["text"], "true" if item["truth"] else "false"]
                    elif section == "values":
                        value = str(item["value"])
                        cells = [item["text"], value.replace(".", ",") if taught in {"es", "vi", "ru"} else value]
                    elif section == "prompts":
                        text, tiles = _write_tiles(item, "text", taught)
                        if tiles:
                            raise ValueError("these prompt tiles are outside the teacher text form")
                        cells = [text, *_write_labels(item, ("starter", "answer", "key"))]
                    else:
                        cells = [item["text"]]
                    lines.append(_write_line(*cells))
    written = "\n".join([*lines, "END LESSON", ""])
    checked = read_text(written)
    if checked["lessons"] != [lesson] or any(p["severity"] == "red" for p in checked["problems"]):
        raise ValueError("this lesson cannot be written without changing its checked content")
    return written
