"""Dependency-free reference for the D61 consumer reds with D65 link recognition."""
from bisect import bisect_right
from hashlib import sha256
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
POLICY = json.loads((HERE / "consumer-red-policy.json").read_text(encoding="utf-8"))
UNICODE = json.loads((HERE / "consumer-red-unicode.json").read_text(encoding="utf-8"))
if POLICY["unicode"] != UNICODE["unicode"]:
    raise ValueError("consumer Unicode table version does not match the policy")

DECOMPOSE = {int(cp): tuple(map(ord, value)) for cp, value in UNICODE["decompose"].items()}
CLASSES = {int(cp): value for cp, value in UNICODE["combiningClass"].items()}
COMPOSE = {tuple(map(int, pair.split(","))): cp for pair, cp in UNICODE["compose"].items()}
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


def decomposition(cp):
    syllable = cp - 0xAC00
    if 0 <= syllable < 11172:
        lead, lower = divmod(syllable, 588)
        vowel, tail = divmod(lower, 28)
        result = (0x1100 + lead, 0x1161 + vowel)
        return (*result, 0x11A7 + tail) if tail else result
    return DECOMPOSE.get(cp, (cp,))


def composition(first, second):
    if 0x1100 <= first < 0x1113 and 0x1161 <= second < 0x1176:
        return 0xAC00 + (first - 0x1100) * 588 + (second - 0x1161) * 28
    if 0xAC00 <= first <= 0xD7A3 and (first - 0xAC00) % 28 == 0 and 0x11A7 < second < 0x11C3:
        return first + second - 0x11A7
    return COMPOSE.get((first, second))


def nfkc(text):
    """Compatibility decomposition, stable canonical order, then canonical composition."""
    ordered = []
    marks = []
    combining = lambda cp: CLASSES.get(cp, 0)
    for ch in text:
        for cp in decomposition(ord(ch)):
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


def run_vectors():
    source = json.loads((HERE / "consumer-red-vectors.json").read_text(encoding="utf-8"))
    vectors = source["vectors"]
    result = []
    for vector in vectors:
        lists = source["testWordLists"] if vector.get("testRows") else POLICY["wordLists"]
        if "lesson" in vector:
            actual = check_lesson(vector["lesson"], lists)
        elif "normal" in vector:
            actual = skeleton(vector["text"])
        else:
            actual = check_field(vector["text"], vector["language"], lists)
        want = vector["normal"] if "normal" in vector else vector["want"]
        if actual != want:
            raise AssertionError(f"{vector['name']}: wanted {want!r}, got {actual!r}")
        result.append([vector["name"], actual])
    if not all(entry["version"] == 1 and not entry["rows"] for entry in POLICY["wordLists"].values()):
        raise AssertionError("launch word lists must be empty in every supported language")
    digest = sha256(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
    return len(vectors), digest


if __name__ == "__main__":
    count, digest = run_vectors()
    print(f"Python consumer reds: {count} vectors passed, 0 failed; 10 launch word lists are empty")
    print(f"Consumer result SHA-256: {digest}")
