"""Static E9 candidate extraction for the listing queue and the corpus proposal."""
from collections import Counter
from html.parser import HTMLParser
import re
import unicodedata
from functools import lru_cache

from .game_search_content import _unescape
from .search_text import normalize

HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af]+")
CSS_NAME = re.compile(r"[.#]([\w-]+)")
ADDRESS = re.compile(
    r"(?i)(?:\b(?:[a-z][a-z0-9+.-]*:/{2}|(?:mailto|data|blob|tel):)|(?<!\w)(?://|\.{1,2}/|/))[^\s<>]+"
    r"|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b"
    r"|\b[\w.-]+(?:/[\w.%+-]+)+\b"
    r"|\b[\w.-]+\.(?:com|net|org|edu|gov|test|io|html?|css|m?js|png|svg|jpe?g|webp|mp[34]|ogg|wav|json)\b")
SCRIPT = {"", "module", "text/javascript", "application/javascript", "text/ecmascript", "application/ecmascript"}
SPEECH_LABELS = ("alt", "title", "aria-label", "placeholder")
# Match tokens without interpreting authored code. A regex literal may start
# where an expression can start, including after assignment and return.
TOKEN = re.compile(r"""(?P<skip>\s+|//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z))
    |(?P<quote>["'])|(?P<template>`)|(?P<name>[^\W\d][\w$]*|\$[\w$]+)
    |(?P<number>\d[\w.]*)
    |(?P<punct>.)""", re.X)
REGEX = re.compile(r"/(?:\\[^\r\n]|\[(?:\\.|[^\]\\\r\n])*\]|[^/\[\\\r\n])+/[a-z]*")
QUOTES = {quote: re.compile(rf"(?:\\[\s\S]|[^{quote}\\])*{quote}") for quote in ("'", '"')}
TEMPLATE_PART = re.compile(r"(?:\\[\s\S]|[^\\`$]|\$(?!\{))*(`|\$\{)")
FOLLOWING = re.compile(r"\s*([^\s]?)")
CSS_COMMENT = re.compile(r"/\*[\s\S]*?\*/")
SOURCE_STRING = re.compile(r"(?im)^[ \t]*(?:#(?:include|define|if)|(?:uniform|varying|precision)\s|[\w-]{1,80}\s*:[^{}\n]+;)")


def _parts(token):
    for han in HAN.findall(token):
        yield from (han[index:index + 2] for index in range(len(han) - 1))
    yield from (part for part in HAN.split(token) if 2 <= len(part) <= 32)


def normalized_words(text):
    for token in normalize(text).split():
        yield from _parts(token)


@lru_cache(maxsize=8192)
def _name_words(value):
    return tuple(candidate_words(value))


def candidate_words(text):
    for token in normalize(text).split():
        if not token.isalpha():
            continue
        for word in _parts(token):
            if len(word) >= 3 or not any("LATIN" in unicodedata.name(char, "") for char in word):
                yield word


class ContentTerms:
    def __init__(self):
        self.counts = Counter()
        self.names = set()

    def text(self, value):
        self.counts.update(candidate_words(ADDRESS.sub(" ", value)))

    def names_in(self, value):
        self.names.update(_name_words(value) if len(value) <= 100 else candidate_words(value))

    def css(self, source):
        # Only the selector portion contributes code names.
        for selector in re.findall(r"(?:\A|(?<=[{};]))([^{};]+)\{", CSS_COMMENT.sub("", source)):
            for name in CSS_NAME.findall(selector):
                self.names_in(name)

    def visit(self, source, suffix, *, entry=False):
        if suffix in {".html", ".htm"}:
            parser = Entry(self, entry)
            parser.feed(source)
            parser.close()
        elif suffix in {".js", ".mjs"}:
            self.script(source)
        elif suffix == ".css":
            self.css(source)

    def result(self):
        return Counter({word: count for word, count in self.counts.items() if word not in self.names})

    def literal(self, value, previous="", following=""):
        value = _unescape(value)
        if ((previous == "member" and following == "]") or (previous in {"{", ","} and following == ":")
                or previous in {"getElementById", "getElementsByClassName", "querySelector", "querySelectorAll"}):
            self.names_in(value)
        elif value.strip().startswith("<"):
            self.visit(value, ".html", entry=True)
        elif re.fullmatch(r"\s*#[a-fA-F0-9]{3,8}\s*", value):
            return
        elif SOURCE_STRING.search(value):
            self.css(value)
        else:
            self.text(value)

    def script(self, source):
        offset = 0
        frames = []
        previous = ""
        call = ""
        member_base = False
        while offset < len(source):
            if frames and frames[-1] is None:
                part = TEMPLATE_PART.match(source, offset)
                if not part:
                    break
                self.literal(source[offset:part.start(1)])
                offset = part.end()
                if part[1] == "`":
                    frames.pop()
                    previous = "literal"
                else:
                    frames[-1] = 0
                    previous = "{"
                continue
            match = TOKEN.match(source, offset)
            if not match:
                break
            offset = match.end()
            if match.lastgroup == "skip":
                continue
            value = match[0]
            if match.lastgroup == "quote":
                quoted = QUOTES[value].match(source, offset)
                if not quoted:
                    break
                self.literal(source[offset:quoted.end() - 1], call or previous, FOLLOWING.match(source, quoted.end())[1])
                offset = quoted.end()
                value = "literal"
            elif match.lastgroup == "template":
                frames.append(None)
            elif match.lastgroup == "name":
                self.names_in(value)
            elif value == "/" and previous in {"", "=", "(", "[", "{", ",", ":", "return", "!", "?", "=>"}:
                expression = REGEX.match(source, match.start())
                if expression:
                    offset = expression.end()
                    value = "literal"
            elif frames and value == "{":
                frames[-1] += 1
            elif frames and value == "}":
                frames[-1] = frames[-1] - 1 if frames[-1] else None
            if value == "(":
                call = previous
            elif value == "[" and member_base:
                call = "member"
            else:
                call = ""
            member_base = ((match.lastgroup == "name" and value not in {"return", "yield", "throw", "of", "in"})
                           or value in {"]", ")", "literal"})
            previous = value


class Entry(HTMLParser):
    def __init__(self, terms, readable):
        super().__init__(convert_charrefs=True)
        self.terms = terms
        self.readable = readable
        self.raw = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for attr in ("id", "class"):
            self.terms.names_in(attrs.get(attr) or "")
        if attrs.get("style"):
            self.terms.css(attrs["style"])
        if tag == "style":
            self.raw = "css"
        elif tag == "script":
            self.raw = "js" if (attrs.get("type") or "").strip().lower() in SCRIPT else "skip"
        elif self.readable:
            for attr in SPEECH_LABELS:
                if attrs.get(attr):
                    self.terms.text(attrs[attr])

    def handle_endtag(self, tag):
        if tag in {"style", "script"}:
            self.raw = None

    def handle_data(self, data):
        if self.raw == "js":
            self.terms.script(data)
        elif self.raw == "css":
            self.terms.css(data)
        elif self.raw is None and self.readable:
            self.terms.text(data)
