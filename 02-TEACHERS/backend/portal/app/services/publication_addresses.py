"""Private inventory of browser address targets and source-only mentions (E22)."""
from bisect import bisect_right
from html.parser import HTMLParser
import json
from pathlib import PurePosixPath
import re
from urllib.parse import urlsplit

from .game_search_content import _unescape
from .game_validate import _decode_css_escapes, _import_map_target_urls

NAMESPACES = {"http://www.w3.org/1999/xhtml", "http://www.w3.org/1998/Math/MathML",
              "http://www.w3.org/2000/svg"}
ATTRIBUTES = {"src", "href", "srcset", "imagesrcset", "poster", "data", "action",
              "formaction", "background", "ping", "manifest", "xlink:href"}
MENTION = re.compile(r'''(?:https?|wss?|ftp)://[^\s<>"'`\\]+''', re.I)
STRING = r'''"[^"\\]*(?:\\.[^"\\]*)*"|'[^'\\]*(?:\\.[^'\\]*)*'|`[^`\\]*(?:\\.[^`\\]*)*`'''
JS_TOKEN = re.compile(r"(?P<comment>/\*[\s\S]*?(?:\*/|\Z)|//[^\r\n]*)|(?P<string>" + STRING +
                      r")|(?P<token>[\w$]+|[^\s])", re.S)
CSS_TOKEN = re.compile(r"(?P<comment>/\*[\s\S]*?(?:\*/|\Z))|(?P<string>" + STRING +
                       r")|(?P<import>@import\b)|(?P<images>(?:-webkit-)?image-set\()|(?P<url>url\(\s*(?:" + STRING + r"|[^)]*)\))|[^\s]", re.I | re.S)
REFRESH = re.compile(r'''^\s*[0-9.]+\s*[;,]\s*(?:url\s*=\s*)?(.*?)\s*$''', re.I)
SRCSET_URL = re.compile(r"(?:data:[^\s]+|[^\s,]+)(?:\s+[^,]*)?", re.I)


def origin(value):
    value = value.translate(str.maketrans("", "", "\t\r\n")).strip(
        "".join(chr(n) for n in range(33)))
    if value in NAMESPACES:
        return None
    value = value.replace("\\", "/")
    match = re.match(r"^(https?|wss?|ftp):(.*)$", value, re.I | re.S)
    if match:
        value = match[1] + "://" + match[2].lstrip("/")
    elif value.startswith("//"):
        value = "https://" + value.lstrip("/")
    else:
        return None
    try:
        parsed = urlsplit(value)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        return None
    if not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    default = {"http": 80, "https": 443, "ws": 80, "wss": 443, "ftp": 21}
    return f"{parsed.scheme}://{host}" + (f":{port}" if port and port != default[parsed.scheme] else "")


class Addresses(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.static = set()
        self.named = {}
        self.script = None
        self.style = False

    def target(self, value):
        if found := origin(value):
            self.static.add(found)

    def mention(self, value, line):
        value = value.rstrip(").,;]")
        if origin(value) and len(self.named) < 64:
            self.named.setdefault(value[:512], line)

    def names(self, text, line, *, exact=False):
        if text.lstrip().lower().startswith(("data:", "blob:")):
            return
        if exact and origin(text):
            self.mention(text, line)
        for match in MENTION.finditer(text):
            self.mention(match[0], line + text.count("\n", 0, match.start()))

    def javascript(self, source, line=1, *, module=True):
        newlines = [m.start() for m in re.finditer("\n", source)]
        previous = ""
        declaration = ""
        for match in JS_TOKEN.finditer(source):
            kind, token = match.lastgroup, match[0]
            if kind == "comment":
                self.names(token, line + bisect_right(newlines, match.start()))
                continue
            if kind == "string":
                value = _unescape(token[1:-1]) if "\\" in token else token[1:-1]
                if module and token[0] != "`" and (previous == "import" or (declaration and previous == "from")):
                    self.target(value)
                else:
                    self.names(value, line + bisect_right(newlines, match.start()), exact=True)
                declaration = ""
            elif token in {"import", "export"} and previous != ".":
                declaration = token
            elif token in {";", "("}:
                declaration = ""
            previous = token

    def css(self, source, line=1):
        source = _decode_css_escapes(source) if "\\" in source else source
        importing = False
        image_depth = 0
        for match in CSS_TOKEN.finditer(source):
            kind, token = match.lastgroup, match[0]
            if kind == "comment":
                self.names(token, line + source.count("\n", 0, match.start()))
                continue
            if kind == "url":
                self.target(token[4:-1].strip().strip("\"'"))
            elif kind == "string" and (importing or image_depth):
                self.target(token[1:-1])
            elif kind == "string":
                self.names(token[1:-1], line + source.count("\n", 0, match.start()), exact=True)
            elif kind == "images" or image_depth and token == "(":
                image_depth += 1
            elif image_depth and token == ")":
                image_depth -= 1
            importing = kind == "import"

    def import_map(self, source):
        try:
            value = json.loads(source)
        except (ValueError, RecursionError):
            return
        if isinstance(value, dict):
            for url in _import_map_target_urls(value):
                self.target(url)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        self.script = (fields.get("type") or "").strip().lower() if tag == "script" else None
        self.style = tag == "style"
        for attr, value in attrs:
            if not value:
                continue
            if attr in {"srcset", "imagesrcset"}:
                for match in SRCSET_URL.finditer(value):
                    self.target(match[0].split()[0])
            elif attr == "ping":
                for url in value.split():
                    self.target(url)
            elif attr in ATTRIBUTES:
                self.target(value)
            else:
                if attr == "style" or "url(" in value.lower():
                    self.css(value, self.getpos()[0])
                if origin(value):
                    self.mention(value, self.getpos()[0])
                elif attr.startswith("on"):
                    self.names(value, self.getpos()[0])
        if tag == "meta" and (fields.get("http-equiv") or "").strip().lower() == "refresh":
            if match := REFRESH.fullmatch(fields.get("content") or ""):
                self.target(match[1].strip("\"'"))

    def handle_endtag(self, tag):
        if tag == "script":
            self.script = None
        elif tag == "style":
            self.style = False

    def handle_data(self, data):
        line = self.getpos()[0]
        if self.style:
            self.css(data, line)
        elif self.script == "importmap":
            self.import_map(data)
        elif self.script is not None:
            self.javascript(data, line, module=self.script == "module")

    def handle_comment(self, data):
        self.names(data, self.getpos()[0])


def inspect_addresses(text, suffix, path):
    addresses = Addresses()
    if suffix in {".html", ".htm", ".svg"}:
        addresses.feed(text)
        addresses.close()
    elif suffix in {".js", ".mjs"}:
        addresses.javascript(text)
    elif suffix == ".css":
        addresses.css(text)
    elif suffix == ".json" and PurePosixPath(path).stem.lower() in {"importmap", "import-map"}:
        addresses.import_map(text)
    return addresses.static, [{"address": address, "line": line} for address, line in addresses.named.items()]
