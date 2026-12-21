"""Statically validate teacher-uploaded browser games without executing them.

Creators may publish one HTML document or a browser-ready ZIP.  Archives are
treated strictly as data: no dependency installation, build command, server
runtime, or uploaded program is ever executed by ClassBoard Games.
"""
from ..i18n import t
from hashlib import sha256
import functools
import io
import itertools
import json
import os
import re
import stat
import struct
import unicodedata
import zipfile
from html import unescape as html_unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

from .. import config
from ..storage_paths import StoragePathError, _ALLOWED_KINDS, set_storage_mode
from .upload_limits import GamePackageTooLarge

ALLOWED_STATIC_EXT = {
    ".html", ".htm", ".css", ".js", ".mjs", ".json", ".txt", ".md",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico",
    ".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".mp4", ".webm",
    ".woff", ".woff2", ".ttf", ".otf", ".wasm", ".bin", ".glb", ".gltf",
    ".map", ".csv", ".webmanifest", ".glsl", ".vert", ".frag",
}
# Retain helper source with the creator's package without treating it as browser
# code. These files are never imported, executed, or served by the asset route.
SOURCE_ONLY_EXT = {".py"}
DANGEROUS_NAMES = {
    ".htaccess", ".htpasswd", "web.config", ".env", ".env.local",
    ".user.ini", "php.ini", "passenger_wsgi.py", "wsgi.py",
    "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock",
    "tsconfig.json", "vite.config.js", "vite.config.ts", "webpack.config.js",
    "rollup.config.js", "wrangler.toml", "dockerfile", "docker-compose.yml",
    "requirements.txt", "pyproject.toml", "composer.json",
    "id_rsa", "id_rsa.pub", "credentials.json",
}
FORBIDDEN_ARCHIVE_PARTS = {
    ".git", ".svn", "__macosx", "__pycache__", "node_modules", "source.zip",
    "_preview_session",
}
_UNSAFE_NAME_CATEGORIES = frozenset({"Cc", "Cf", "Cs"})
def _forbidden_tag_re(name: str):
    return re.compile(rf"<(?:[\w.-]+:)?{name}(?=[\t\n\f\r />]|$)", re.I)


FORBIDDEN_HTML = (
    (_forbidden_tag_re("iframe"), "Embedded <iframe> elements are not allowed."),
    (_forbidden_tag_re("object"), "Embedded <object> elements are not allowed."),
    (_forbidden_tag_re("embed"), "Embedded <embed> elements are not allowed."),
    (_forbidden_tag_re("base"), "<base> tags are not allowed."),
    (_forbidden_tag_re("frame"), "Embedded <frame> elements are not allowed."),
    (_forbidden_tag_re("frameset"), "Embedded <frameset> elements are not allowed."),
    (_forbidden_tag_re("fencedframe"), "Embedded <fencedframe> elements are not allowed."),
    (_forbidden_tag_re("portal"), "Embedded <portal> elements are not allowed."),
    (
        re.compile(r"<\s*meta\b[^>]*http-equiv\s*=\s*[\"']?\s*refresh\b", re.I),
        "Automatic page redirects are not allowed.",
    ),
)
FORBIDDEN_EMBED_TAGS = {
    "iframe", "object", "embed", "base", "frame", "frameset", "fencedframe", "portal",
}
EMBED_ERROR = {
    "iframe": "Embedded <iframe> elements are not allowed.",
    "object": "Embedded <object> elements are not allowed.",
    "embed": "Embedded <embed> elements are not allowed.",
    "base": "<base> tags are not allowed.",
    "frame": "Embedded <frame> elements are not allowed.",
    "frameset": "Embedded <frameset> elements are not allowed.",
    "fencedframe": "Embedded <fencedframe> elements are not allowed.",
    "portal": "Embedded <portal> elements are not allowed.",
}
HTTP_REMOTE_MSG = (
    "Remote dependencies must use explicit HTTPS URLs; HTTP and protocol-relative URLs are not allowed."
)
ROOT_ABSOLUTE_MSG = (
    "Game-package assets must use relative paths; rebuild the game with a relative base path."
)
NETWORK_CALL_MSG = (
    "Remote API and live-data requests are not supported in the classroom player. Include required data in the game package."
)
REFRESH_MSG = "Automatic page redirects are not allowed."
JS_PROTOCOL_MSG = "javascript: URLs are not allowed."
DATA_HTML_MSG = "data:text/html URLs are not allowed."
DATA_EXEC_MSG = "Executable data: URLs are not allowed."
FORM_SCHEME_MSG = (
    "Form action URLs must be relative or HTTPS; other schemes are not allowed."
)
URL_ATTRS = {
    "href", "src", "poster", "action", "formaction", "cite", "data",
    "xlink:href", "srcset", "imagesrcset", "ping", "to", "values", "codebase",
    "background", "dynsrc", "lowsrc", "archive", "code", "icon", "longdesc",
    "usemap", "pluginspage", "manifest", "xml:base",
}
NAVIGABLE_URL_ATTRS = {
    "href", "action", "formaction", "xlink:href", "cite", "ping", "to", "values",
    "xml:base",
}
SRCSET_ATTRS = {"srcset", "imagesrcset"}
COMMA_URL_LIST_ATTRS = SRCSET_ATTRS | {"archive"}
SPACE_URL_LIST_ATTRS = {"ping"}
FORM_URL_ATTRS = {"action", "formaction"}
_FOLD_STRIP_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Mn", "Me"})
_FORM_SCHEME_RE = re.compile(r"^([a-z][a-z0-9+.-]*):", re.I)
_IMAGE_SET_RE = re.compile(r"(?:-webkit-)?image-set\s*\(", re.I)

SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.I),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
)

REMOTE_HTTPS_REFERENCE = (
    re.compile(r"\b(?:src|href|poster|xml:base|action|formaction)\s*=\s*(?:[\"']\s*)?https://", re.I),
    re.compile(r"\b(?:image)?srcset\s*=\s*(?:[\"'][^\"']*)?https://", re.I),
    re.compile(r"(?:url\s*\(|@import\s+)(?:\s*[\"'])?\s*https://", re.I),
    re.compile(r"\bimport\s*\(\s*[\"'`]\s*https://", re.I),
    re.compile(r"\bimport(?:\s+[\s\S]*?\s+from)?\s*[\"'`]\s*https://", re.I),
)
INSECURE_REMOTE_REFERENCE = (
    re.compile(r"\b(?:src|href|poster|xml:base|action|formaction)\s*=\s*(?:[\"']\s*)?(?:http:)?//", re.I),
    # Do not treat the "//" in "https://" as protocol-relative (colon precedes it).
    re.compile(r"\b(?:image)?srcset\s*=\s*(?:[\"'][^\"']*)?(?:http://|(?<![:\w])//)", re.I),
    re.compile(r"(?:url\s*\(|@import\s+)(?:\s*[\"'])?\s*(?:http:)?//", re.I),
    re.compile(r"\bimport\s*\(\s*[\"'`]\s*(?:http:)?//", re.I),
    re.compile(r"\bimport(?:\s+[\s\S]*?\s+from)?\s*[\"'`]\s*(?:http:)?//", re.I),
    re.compile(r"\blocation(?:\s*\.\s*href)?\s*=\s*[\"'`]\s*(?:http://|//)", re.I),
)
ROOT_ABSOLUTE_REFERENCE = (
    re.compile(r"\b(?:src|href|poster|xml:base|action|formaction)\s*=\s*[\"']\s*/(?!/)", re.I),
    re.compile(r"\b(?:image)?srcset\s*=\s*[\"'][^\"']*(?:^|[\s,])/(?!/)", re.I),
    re.compile(r"(?:url\s*\(|@import\s+)(?:\s*[\"'])?\s*/(?!/)", re.I),
    re.compile(r"\bimport\s*\(\s*[\"'`]\s*/(?!/)", re.I),
    re.compile(r"\bimport(?:\s+[\s\S]*?\s+from)?\s*[\"'`]\s*/(?!/)", re.I),
)
_IMPORT_WORD_RE = re.compile(r"\bimport", re.I)
_FROM_WORD_RE = re.compile(r"\bfrom\b", re.I)
_IMPORT_FROM_KIND = {
    REMOTE_HTTPS_REFERENCE[4]: "https",
    INSECURE_REMOTE_REFERENCE[4]: "insecure",
    ROOT_ABSOLUTE_REFERENCE[4]: "root",
}


def _quoted_start(text: str, index: int):
    """Where the quoted text begins when a quote follows `index` after any spaces, else None."""
    length = len(text)
    while index < length and text[index].isspace():
        index += 1
    if index >= length or text[index] not in "\"'`":
        return None
    index += 1
    while index < length and text[index].isspace():
        index += 1
    return index


def _import_addresses(text):
    """Where each quoted address begins that an import-from rule can read: after the word `import`, and after a
    ` from` that has an `import` and a space anywhere before it. `text` may be a _Scan.

    The plain rule tries every later `from` again for each `import`, and a run of spaces again for each `from`. This
    reads each word once, and its answer serves all three rules. A name like `importer` also starts with `import`,
    but only an `import` with a space after it can have a `from`.
    """
    raw = text.text if isinstance(text, _Scan) else text
    places = []
    first = None
    for match in _finditer(_IMPORT_WORD_RE, text):
        end = match.end()
        places.append(_quoted_start(raw, end))
        if first is None and end < len(raw) and raw[end].isspace():
            first = end
    if first is not None:
        places.extend(_quoted_start(raw, match.end()) for match in _finditer(_FROM_WORD_RE, text)
                      if match.start() > first and raw[match.start() - 1].isspace())
    return [place for place in places if place is not None]


def _has_import_url(text, kind: str) -> bool:
    """Same hits as the import-from rule of this kind, plus `import from "..."` with one space, which is no valid
    import. `text` may be a _Scan, which keeps the places for the other two rules."""
    if isinstance(text, _Scan):
        text, places = text.text, text.import_addresses()
    else:
        places = _import_addresses(text)
    if kind == "https":
        return any(text[place:place + 8].lower() == "https://" for place in places)
    if kind == "insecure":
        return any(text[place:place + 7].lower() == "http://" or text.startswith("//", place) for place in places)
    return any(text.startswith("/", place) and not text.startswith("//", place) for place in places)


REMOTE_NETWORK_CALL = (
    re.compile(r"\bnew\s+(?:WebSocket|EventSource)\s*\(", re.I),
    re.compile(r"\b(?:webkit)?RTCPeerConnection\b", re.I),
    re.compile(r"\bWebTransport\b", re.I),
    re.compile(r"\bnavigator\s*\.\s*sendBeacon\s*\(", re.I),

)
TEXT_SCAN_EXT = {
    ".html", ".htm", ".css", ".js", ".mjs", ".json", ".txt", ".md",
    ".csv", ".webmanifest", ".svg", ".map", ".gltf", ".glsl",
    ".vert", ".frag",
}

MAX_ARCHIVE_PATH_BYTES = 768
MAX_ARCHIVE_COMPONENT_BYTES = 255
MAX_ARCHIVE_PATH_DEPTH = 24
SCRIPT_PROTOCOL_RE = re.compile(
    r"(?:javascript|vbscript|livescript)\s*(?:&#(?:x0*3a|0*58);?|&colon;|:)",
    re.I,
)
DATA_HTML_RE = re.compile(r"data\s*:\s*text\s*/\s*html", re.I)
DATA_JS_RE = re.compile(
    r"data\s*:\s*(?:text|application)\s*/\s*(?:x-)?(?:javascript(?:1\.\d)?|ecmascript|livescript|vbscript|jscript)\b",
    re.I,
)
DATA_SCRIPTABLE_RE = re.compile(
    r"data\s*:\s*(?:image\s*/\s*svg\s*\+\s*xml|application\s*/\s*xhtml\s*\+\s*xml|"
    r"text\s*/\s*xml|application\s*/\s*xml|text\s*/\s*xsl)\b",
    re.I,
)
_CSS_ESCAPE_RE = re.compile(
    r"\\([0-9a-fA-F]{1,6})(?:\r\n|[ \t\r\n\f])?|\\([^\n\r\f])"
)
_META_TAG_RE = re.compile(r"<\s*meta\b[^>]*>", re.I)
_META_OPEN_RE = re.compile(r"<\s*meta\b", re.I)
_REFRESH_ATTR_RE = re.compile(r"http-equiv\s*=\s*[\"']?\s*refresh\b", re.I)
_URL_ATTR_RE = re.compile(
    r"""\b(src|href|poster|action|formaction|cite|data|imagesrcset|srcset|ping|xlink:href|xml:base|to|values|background|codebase|archive|dynsrc|lowsrc)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.I,
)
WINDOWS_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{number}" for number in range(1, 10)),
    *(f"lpt{number}" for number in range(1, 10)),
}
NESTED_ARCHIVE_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
NATIVE_EXECUTABLE_MAGIC = (
    b"\x7fELF",
    b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
)
MAX_ZIP_CENTRAL_DIRECTORY_BYTES = 5 * 1024 * 1024
ALLOWED_ZIP_COMPRESSION = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
ZIP64_LOCATOR_SIGNATURE = b"PK\x06\x07"
ZIP64_END_SIGNATURE = b"PK\x06\x06"
_LOCAL_HEADER_STRUCT = struct.Struct("<4s2B4HL2L2H")
_DATA_DESCRIPTOR_SIGNATURE = b"PK\x07\x08"


def _zip_directory_preflight(data: bytes):
    """Reject oversized/ZIP64 central directories before ZipInfo allocation."""
    # EOCD is at least 22 bytes and may be followed by a 65,535-byte comment.
    search_start = max(0, len(data) - (22 + 65_535))
    offset = data.rfind(b"PK\x05\x06", search_start)
    if offset < 0 or offset + 22 > len(data):
        return None
    try:
        (
            _signature,
            disk_number,
            central_disk,
            disk_entries,
            total_entries,
            central_size,
            central_offset,
            comment_size,
        ) = struct.unpack_from("<4s4H2LH", data, offset)
    except (struct.error, ValueError):
        return "Not a valid ZIP archive."
    if offset + 22 + comment_size != len(data):
        return "Not a valid ZIP archive."
    if disk_number or central_disk or disk_entries != total_entries:
        return "Multi-disk ZIP archives are not supported."
    if (
        total_entries == 0xFFFF
        or central_size == 0xFFFFFFFF
        or central_offset == 0xFFFFFFFF
        or (offset >= 20 and data[offset - 20:offset - 16] == ZIP64_LOCATOR_SIGNATURE)
        or (offset >= 76 and data[offset - 76:offset - 72] == ZIP64_END_SIGNATURE)
    ):
        return t('val.zip.zip64')
    if total_entries > config.MAX_EXTRACTED_GAME_FILES:
        return "Archive contains too many files."
    if central_size > MAX_ZIP_CENTRAL_DIRECTORY_BYTES:
        return "ZIP central directory is too large."
    # Python zipfile always inspects the 20 bytes before EOCD for a ZIP64
    # locator, even when the classic record has no 0xFFFF sentinels. A gap
    # here is how that overlay is smuggled past the sentinel check.
    if central_offset + central_size != offset:
        return "Not a valid ZIP archive."
    return None


def _decoded_markup(text: str) -> str:
    """Undo a bounded number of HTML-entity encodings used to hide protocols."""
    current = text
    for _ in range(3):
        nxt = html_unescape(current)
        if nxt == current:
            break
        current = nxt
    return current.replace("\x00", "")


def _fold_rule(ch: str, *, spaces: bool) -> bool:
    """True when folding removes this character (the reviewed per-character rule)."""
    return (spaces and ch.isspace()) or unicodedata.category(ch) in _FOLD_STRIP_CATEGORIES


# Folding once joined a Python generator over every character: about 4 s and
# +360 MB per pass on a 50 MiB page. These tables come from _fold_rule itself,
# applied to every code point, so the result is identical. ASCII text (most
# large pages) uses str.translate; other text uses one BMP character class and
# a rare pass over characters outside the BMP.
_ASTRAL_RE = re.compile("[\U00010000-\U0010FFFF]")
_FOLD_TABLES = None


def _fold_class(codepoints):
    ranges = []
    for cp in codepoints:
        if ranges and ranges[-1][1] == cp - 1:
            ranges[-1][1] = cp
        else:
            ranges.append([cp, cp])
    body = "".join(
        f"\\U{low:08x}" if low == high else f"\\U{low:08x}-\\U{high:08x}"
        for low, high in ranges
    )
    return re.compile(f"[{body}]+")


def _fold_tables():
    global _FOLD_TABLES
    if _FOLD_TABLES is None:
        marks = []
        spaces_only = []
        for cp in range(0x110000):
            ch = chr(cp)
            if _fold_rule(ch, spaces=False):
                marks.append(cp)
            elif _fold_rule(ch, spaces=True):
                spaces_only.append(cp)
        tables = {}
        for spaces, removed in ((False, marks), (True, sorted(marks + spaces_only))):
            tables[spaces] = (
                {cp: None for cp in removed if cp < 0x80},
                _fold_class([cp for cp in removed if cp < 0x10000]),
                frozenset(cp for cp in removed if cp >= 0x10000),
            )
        _FOLD_TABLES = tables
    return _FOLD_TABLES


# Large non-ASCII text is handled in pieces of this many characters. CPython
# builds big temporary buffers for it (str.lower: 12 bytes per character, about
# 0.4 GB for a 30 MiB page); pieces keep those small.
_PIECE_CHARS = 1 << 20


def _pieces(text: str):
    return [text[start:start + _PIECE_CHARS] for start in range(0, len(text), _PIECE_CHARS)]


def _strip_fold_chars(text: str, *, spaces: bool) -> str:
    ascii_table, bmp_class, astral = _fold_tables()[spaces]
    if text.isascii():
        return text.translate(ascii_table)
    if len(text) > _PIECE_CHARS:
        # Folding removes characters one by one, so pieces give the same text.
        return "".join([_strip_fold_chars(piece, spaces=spaces) for piece in _pieces(text)])
    text = bmp_class.sub("", text)
    if _ASTRAL_RE.search(text) is None:
        return text
    return _ASTRAL_RE.sub(lambda m: "" if ord(m.group()) in astral else m.group(), text)


def _compact_scheme_text(text: str) -> str:
    """Strip whitespace and format/mark/surrogate controls used to split schemes."""
    return _strip_fold_chars(text, spaces=True)


_ASCII_PAIR_RE = re.compile(r"[\x00-\x7f](?=[\x00-\x7f])")


def _nfkc_in_pieces(text: str) -> str:
    """NFKC of large text, cut only between two ASCII characters.

    An ASCII character is a starter that never composes with the character
    before it and never takes a combining mark from across a starter, so NFKC
    of the two sides joined equals the two NFKC results joined.
    """
    out = []
    start = 0
    while start < len(text):
        end = start + _PIECE_CHARS
        if end < len(text):
            pair = _ASCII_PAIR_RE.search(text, end - 1)
            end = pair.start() + 1 if pair is not None else len(text)
        out.append(unicodedata.normalize("NFKC", text[start:end]))
        start = end
    return "".join(out)


def _nfkc_safe(text: str) -> str:
    try:
        if len(text) > _PIECE_CHARS and not text.isascii():
            try:
                return _nfkc_in_pieces(text)
            except (ValueError, UnicodeError):
                pass
        return unicodedata.normalize("NFKC", text)
    except (ValueError, UnicodeError):
        try:
            return text.encode("utf-8", "replace").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return ""


def _folded_policy_text(text: str) -> str:
    """NFKC + strip spaces/Cf/Cs/Mn so compatibility homoglyphs cannot skip policy."""
    if not text:
        return ""
    if len(text) <= _CACHED_TEXT_CHARS:
        return _folded_policy_short(text)
    return _nfkc_safe(_compact_scheme_text(_decoded_markup(text)))


# Tag names, attribute names and short attribute values repeat thousands of
# times in a large page. Results are pure functions of the text; only short
# texts are cached, so the cache stays small.
_CACHED_TEXT_CHARS = 256


@functools.lru_cache(maxsize=16384)
def _folded_policy_short(text: str) -> str:
    return _nfkc_safe(_compact_scheme_text(_decoded_markup(text)))


def _folded_markup_text(text: str) -> str:
    """NFKC whole-document fold; keep ASCII whitespace so tags stay tokenized."""
    if not text:
        return ""
    return _nfkc_safe(_strip_fold_chars(_decoded_markup(text), spaces=False))


def _decode_css_escapes(text: str) -> str:
    def _repl(match):
        hexpart = match.group(1)
        if hexpart:
            try:
                codepoint = int(hexpart, 16)
            except ValueError:
                return ""
            if codepoint == 0 or codepoint > 0x10FFFF:
                return "\ufffd"
            return chr(codepoint)
        return match.group(2) or ""
    return _CSS_ESCAPE_RE.sub(_repl, text)


def _script_protocol_errors(text: str):
    """Reject active URL schemes, including entity-encoded colons and letters."""
    if _plain_ascii(text):
        return []
    decoded = _decoded_markup(text)
    folded = _folded_policy_text(text)
    return _protocol_errors_in((text, decoded, folded))


def _plain_ascii(text: str) -> bool:
    """ASCII without ":" or "&": no URL scheme can appear in it or in any of its
    decoded or folded forms (decoding needs "&"; for ASCII, folding only removes
    characters), so no active-scheme or data: rule can match."""
    return text.isascii() and ":" not in text and "&" not in text


def _protocol_errors_in(texts):
    """The first applicable active-scheme message for any of these texts.

    Each item is a str or a _Scan of one. The order of the three rules is the
    reviewed order of _script_protocol_errors.
    """
    for pattern, message in (
        (SCRIPT_PROTOCOL_RE, JS_PROTOCOL_MSG),
        (DATA_HTML_RE, DATA_HTML_MSG),
        (DATA_JS_RE, DATA_EXEC_MSG),
    ):
        if any(_search(pattern, item) for item in texts):
            return [message]
    return []


def _form_action_errors(value: str):
    """Reject mailto/file/blob/data/javascript form URLs; HTTPS and relative stay."""
    folded = _folded_policy_text(value).strip()
    if not folded or folded.startswith(("#", "?")):
        return []
    match = _FORM_SCHEME_RE.match(folded)
    if not match:
        return []
    scheme = match.group(1).lower()
    if scheme in {"https", "http"}:
        return []
    return [FORM_SCHEME_MSG]


def _url_list_tokens(name: str, value: str):
    """Split srcset/imagesrcset/archive/ping the way HTML fetches those lists."""
    lname = (name or "").lower()
    decoded = _decoded_markup(value)
    if lname in SPACE_URL_LIST_ATTRS:
        return [token for token in decoded.split() if token]
    if lname in COMMA_URL_LIST_ATTRS:
        tokens = []
        for part in decoded.split(","):
            part = part.strip()
            if not part:
                continue
            if lname in SRCSET_ATTRS:
                tokens.append(part.split(None, 1)[0])
            else:
                tokens.append(part)
        return tokens
    return [value]


def _decoded_url_errors(value: str, *, navigable: bool):
    """Policy checks on one already-extracted URL attribute/CSS url() value."""
    if not value:
        return []
    if _plain_ascii(value):
        # Same result as below: the decoded, compact and folded forms are all
        # the compact form, none can hold a scheme, so only the "//" and "/"
        # prefix rules can apply.
        lower = _compact_scheme_text(value).lower()
        if lower.startswith("//"):
            return [HTTP_REMOTE_MSG]
        if lower.startswith("/"):
            return [ROOT_ABSOLUTE_MSG]
        return []
    errors = []
    decoded = _decoded_markup(value)
    compact = _compact_scheme_text(decoded)
    folded = _folded_policy_text(value)
    errors.extend(_script_protocol_errors(value))
    errors.extend(_script_protocol_errors(compact))
    errors.extend(_script_protocol_errors(folded))
    if any(_search(DATA_HTML_RE, item) for item in (decoded, compact, folded)):
        errors.append(DATA_HTML_MSG)
    if any(_search(DATA_JS_RE, item) for item in (decoded, compact, folded)):
        errors.append(DATA_EXEC_MSG)
    if navigable and any(_search(DATA_SCRIPTABLE_RE, item) for item in (decoded, compact, folded)):
        errors.append(DATA_EXEC_MSG)
    lower = folded.lower() or compact.lower()
    if lower.startswith("https:"):
        pass
    elif lower.startswith("http:") or lower.startswith("//"):
        errors.append(HTTP_REMOTE_MSG)
    elif lower.startswith("/") and not lower.startswith("//"):
        errors.append(ROOT_ABSOLUTE_MSG)
    return errors


def _css_paren_inner(text: str, open_end: int):
    """Return the substring inside a (...) group starting after the '('."""
    depth = 1
    index = open_end
    while index < len(text):
        char = text[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return text[open_end:index]
        index += 1
    return text[open_end:]


def _css_image_set_errors(css: str):
    """image-set()/ -webkit-image-set() string and src() URLs (srcset leftover)."""
    errors = []
    for match in _IMAGE_SET_RE.finditer(css):
        inner = _css_paren_inner(css, match.end())
        for str_m in re.finditer(r"""["']([^"']+)["']""", inner):
            errors.extend(_decoded_url_errors(str_m.group(1), navigable=False))
        for src_m in re.finditer(r"""(?:src|url)\s*\(\s*["']?([^"')\s]+)""", inner, re.I):
            errors.extend(_decoded_url_errors(src_m.group(1), navigable=False))
        for bare in re.finditer(r"(?:https?:)?//[^\s,)]+", inner, re.I):
            errors.extend(_decoded_url_errors(bare.group(0), navigable=False))
    return errors


def _css_active_errors(css: str):
    """javascript:/remote URLs hidden behind CSS escapes or HTML entities in CSS."""
    decoded = _decode_css_escapes(_decoded_markup(css))
    folded = _decode_css_escapes(_folded_markup_text(css))
    errors = list(_script_protocol_errors(decoded))
    errors.extend(_script_protocol_errors(folded))
    for match in re.finditer(r"url\s*\(\s*[\"']?([^)\"'\s]+)", decoded, re.I):
        errors.extend(_decoded_url_errors(match.group(1), navigable=False))
    for match in re.finditer(r"url\s*\(\s*[\"']?([^)\"'\s]+)", folded, re.I):
        errors.extend(_decoded_url_errors(match.group(1), navigable=False))
    for match in re.finditer(r"@import\s+[\"']([^\"']+)", decoded, re.I):
        errors.extend(_decoded_url_errors(match.group(1), navigable=False))
    errors.extend(_css_image_set_errors(decoded))
    errors.extend(_css_image_set_errors(folded))
    remote_errors, _warnings = _remote_findings(decoded)
    errors.extend(remote_errors)
    folded_remote, _folded_warnings = _remote_findings(folded)
    errors.extend(folded_remote)
    return errors


def _import_map_target_urls(parsed):
    """Specifier keys and scope prefixes are not fetch URLs; values/integrity keys are."""
    urls = []
    imports = parsed.get("imports")
    if isinstance(imports, dict):
        urls.extend(value for value in imports.values() if isinstance(value, str))
    scopes = parsed.get("scopes")
    if isinstance(scopes, dict):
        for nested in scopes.values():
            if isinstance(nested, dict):
                urls.extend(value for value in nested.values() if isinstance(value, str))
    integrity = parsed.get("integrity")
    if isinstance(integrity, dict):
        urls.extend(key for key in integrity.keys() if isinstance(key, str))
    return urls


def _import_map_errors(text: str):
    errors = []
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError, ValueError):
        parsed = None
    if isinstance(parsed, dict):
        for item in _import_map_target_urls(parsed):
            errors.extend(_decoded_url_errors(item, navigable=True))
        return errors
    if re.search(r"""['"]\s*https?://""", text, re.I) or re.search(r"""['"]\s*//""", text):
        errors.append(HTTP_REMOTE_MSG)
    return errors


def _json_import_map_errors(text: str):
    try:
        parsed = json.loads(text)
    except RecursionError:
        return ["archive member could not be read safely."]
    except (json.JSONDecodeError, TypeError, ValueError):
        return []
    if not isinstance(parsed, dict):
        return []
    if not ({"imports", "scopes", "integrity"} & parsed.keys()):
        return []
    return _import_map_errors(text)


def _iter_meta_chunks(text: str):
    """Each `<meta` tag, including a final unclosed one.

    A search that restarts `[^>]*` at every `<meta` walks the rest of the page
    each time. This walk advances past each `>` and reads an unclosed tail once.
    """
    pos = 0
    length = len(text)
    while pos < length:
        match = _META_OPEN_RE.search(text, pos)
        if match is None:
            return
        end = text.find(">", match.end())
        if end < 0:
            yield text[match.start():]
            return
        yield text[match.start():end + 1]
        pos = end + 1


def _chunk_refreshes(chunk: str) -> bool:
    decoded = _decoded_markup(chunk)
    compact = _compact_scheme_text(decoded)
    if _REFRESH_ATTR_RE.search(decoded) or _REFRESH_ATTR_RE.search(compact):
        return True
    if re.search(r"http-equiv[^=]*=\s*[\"']?\s*refresh\b", decoded, re.I):
        return True
    return bool(not chunk.endswith(">") and _REFRESH_ATTR_RE.search(chunk))


def _meta_refresh_errors(text: str):
    for chunk in _iter_meta_chunks(text):
        if _chunk_refreshes(chunk):
            return [REFRESH_MSG]
    return []


def _attr_policy_errors(name: str, value: str, *, icon=False):
    """URL / form / srcset-family checks for one attribute."""
    errors = []
    lname = _folded_policy_text(name or "").lower()
    navigable = (
        lname in NAVIGABLE_URL_ATTRS
        or lname.endswith(":href")
        or lname.endswith(":base")
    ) and not icon
    if lname in COMMA_URL_LIST_ATTRS or lname in SPACE_URL_LIST_ATTRS:
        for token in _url_list_tokens(lname, value):
            errors.extend(_decoded_url_errors(token, navigable=navigable))
    elif lname in URL_ATTRS or lname.endswith(":href") or lname.endswith(":base"):
        errors.extend(_decoded_url_errors(value, navigable=navigable))
    if lname in FORM_URL_ATTRS:
        errors.extend(_form_action_errors(value))
    return errors


_LINK_TOKEN = re.compile(r'''[\t\r\n\f ]+([^\s<>"'=`/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s<>"'=`]+)))?''')
_ICON_END = re.compile(r'[\t\r\n\f ]*/?>')


def _svg_icon(rel, href):
    return (rel.strip().lower().split() in (["icon"], ["shortcut", "icon"], ["apple-touch-icon"])
            and href.lstrip().lower().startswith("data:image/svg+xml")
            and href.lstrip()[len("data:image/svg+xml"):len("data:image/svg+xml")+1] in {";", ","})


def _raw_icon_href(text, match, value):
    if match[1].lower() != "href" or not value.lstrip().lower().startswith("data:image/svg+xml"):
        return False
    start = text.rfind("<", 0, match.start())
    if start < 0 or text[start:start + 5].lower() != "<link":
        return False
    position = start + 5
    attributes = {}
    href_at = None
    while attr := _LINK_TOKEN.match(text, position):
        name = attr[1].lower()
        if name in attributes:
            return False
        attributes[name] = next((item for item in attr.groups()[1:] if item is not None), "")
        if name == "href":
            href_at = attr.start(1)
        position = attr.end()
    return (href_at == match.start(1) and _ICON_END.match(text, position) is not None
            and _svg_icon(attributes.get("rel", ""), value))


def _raw_url_attr_errors(text):
    """Catch entity-encoded URL attributes even if html.parser skips a quirk."""
    errors = []
    for match in _finditer(_URL_ATTR_RE, text):
        name = match.group(1).lower()
        value = match.group(2) if match.group(2) is not None else (
            match.group(3) if match.group(3) is not None else match.group(4) or ""
        )
        raw = text.text if isinstance(text, _Scan) else text
        errors.extend(_attr_policy_errors(name, value, icon=_raw_icon_href(raw, match, value)))
    return errors


class _MarkupPolicyParser(HTMLParser):
    """html.parser stand-in for attribute decoding. Not Chromium."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.errors = []
        self._mode = None
        self._buf = []

    def close(self):
        self._flush()
        super().close()

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_starttag(self, tag, attrs):
        local = _folded_policy_text(tag or "").lower().rsplit(":", 1)[-1]
        attrs_d = {
            _attribute_key(key or ""): (value or "")
            for key, value in attrs
        }
        if local in FORBIDDEN_EMBED_TAGS:
            self.errors.append(EMBED_ERROR[local])
        if local == "meta":
            equiv = _folded_policy_text(attrs_d.get("http-equiv", "")).lower()
            if equiv == "refresh":
                self.errors.append(REFRESH_MSG)
            content = attrs_d.get("content", "")
            if content:
                self.errors.extend(_decoded_url_errors(content.split("url=", 1)[-1], navigable=True) if "url=" in content.lower() else [])
        if local == "script" and attrs_d.get("type", "").strip().lower() == "importmap":
            self._mode = "importmap"
            self._buf = []
        elif local == "style":
            self._mode = "style"
            self._buf = []
        else:
            self._mode = None
        icon = (local == "link" and sum(key.lower() == "rel" for key, _ in attrs) == 1
                and sum(key.lower() == "href" for key, _ in attrs) == 1
                and _svg_icon(attrs_d.get("rel", ""), attrs_d.get("href", "")))
        for name, value in attrs_d.items():
            if name == "href" and icon:
                self.errors.extend(_attr_policy_errors(name, value, icon=True))
            else:
                self.errors.extend(_attribute_errors(name, value))

    def handle_data(self, data):
        if self._mode:
            self._buf.append(data)

    def handle_endtag(self, tag):
        self._flush(expected=(tag or "").lower().rsplit(":", 1)[-1])

    def _flush(self, expected=None):
        payload = _collapse_base64("".join(self._buf))
        self._buf = []
        mode, self._mode = self._mode, None
        if not payload:
            return
        if mode == "importmap" and expected in (None, "script"):
            self.errors.extend(_import_map_errors(payload))
        elif mode == "style" and expected in (None, "style"):
            self.errors.extend(_css_active_errors(payload))
        elif mode == "importmap":
            self.errors.extend(_import_map_errors(payload))
        elif mode == "style":
            self.errors.extend(_css_active_errors(payload))


def _parsed_markup_errors(text: str):
    parser = _MarkupPolicyParser()
    try:
        parser.feed(text)
        parser.close()
    except Exception:
        parser.errors.append(t('val.htmlParse'))
    return parser.errors


def _attribute_key(key: str) -> str:
    return _folded_policy_text(key).lower()


# A value of only ASCII letters, digits, spaces, "_" and "-" (class names, ids,
# numbers) holds no URL, scheme, entity, bracket or dot, and folding only drops
# its spaces. The only rules that can match it are the three bare network words,
# so when those are absent too it has no finding whatever the attribute is.
# Style values keep the full CSS checks.
_PLAIN_VALUE_RE = re.compile(r"[A-Za-z0-9 _\-]*")
_NETWORK_WORD_RE = re.compile(r"rtcpeerconnection|webtransport", re.I)


def _attribute_errors(name: str, value: str):
    """Messages for one parsed attribute, checked as the parser always has."""
    if (name != "style" and _PLAIN_VALUE_RE.fullmatch(value)
            and _NETWORK_WORD_RE.search(value.replace(" ", "")) is None):
        return ()
    if len(value) <= _CACHED_TEXT_CHARS and len(name) <= _CACHED_TEXT_CHARS:
        return _attribute_errors_short(name, value)
    return _attribute_errors_checked(name, _collapse_base64(value))


@functools.lru_cache(maxsize=16384)
def _attribute_errors_short(name: str, value: str):
    return _attribute_errors_checked(name, value)


def _attribute_errors_checked(name: str, value: str):
    errors = []
    if name == "style":
        errors.extend(_css_active_errors(value))
        remote_errors, _warnings = _remote_findings(value)
        errors.extend(remote_errors)
        return tuple(errors)
    errors.extend(_attr_policy_errors(name, value))
    remote_errors, _warnings = _remote_findings(value)
    errors.extend(remote_errors)
    folded_value = _folded_policy_text(value)
    remote_folded, _fw = _remote_findings(folded_value)
    errors.extend(remote_folded)
    if _network_possible(value) or _network_possible(folded_value):
        for pattern in REMOTE_NETWORK_CALL:
            if pattern.search(value) or pattern.search(folded_value):
                errors.append(NETWORK_CALL_MSG)
                break
    return tuple(errors)


def _active_markup_errors(text: str):
    """Forbidden tags plus active URL schemes. Applied to HTML and SVG."""
    return _DocumentCheck(text).active_markup_errors()


def _remote_findings(text):
    """Remote, root-absolute and network findings for one text (or its _Scan)."""
    if isinstance(text, _Scan):
        scan = text
    elif len(text) >= _SCAN_MIN_CHARS:
        scan = _Scan(text)
    else:
        return _remote_findings_short(text)
    if scan.remote is None:
        errors = []
        warnings = []
        if any(scan.search(pattern) for pattern in INSECURE_REMOTE_REFERENCE):
            errors.append(HTTP_REMOTE_MSG)
        if any(scan.search(pattern) for pattern in ROOT_ABSOLUTE_REFERENCE):
            errors.append(ROOT_ABSOLUTE_MSG)
        if any(scan.search(pattern) for pattern in REMOTE_NETWORK_CALL):
            errors.append(NETWORK_CALL_MSG)
        if any(scan.search(pattern) for pattern in REMOTE_HTTPS_REFERENCE):
            warnings.append(
                t('val.warn.httpsDeps')
            )
        scan.remote = (tuple(errors), tuple(warnings))
    errors, warnings = scan.remote
    return list(errors), list(warnings)


# Every rule in a group needs what its group check looks for, so a group whose
# check fails cannot match. Attribute values are mostly short and plain; this
# saves 24 regex calls for each. The network rules without punctuation need
# their own word, which re.I finds in every spelling the rule itself accepts.
_NETWORK_POSSIBLE_RE = re.compile(r"[(.]|rtcpeerconnection|webtransport", re.I)


def _network_possible(text: str) -> bool:
    return _NETWORK_POSSIBLE_RE.search(text) is not None


def _rule_hits(pattern, text: str) -> bool:
    kind = _IMPORT_FROM_KIND.get(pattern)
    if kind is not None:
        return _has_import_url(text, kind)
    return pattern.search(text) is not None


def _remote_findings_short(text: str):
    errors = []
    warnings = []
    if "//" in text and any(_rule_hits(pattern, text) for pattern in INSECURE_REMOTE_REFERENCE):
        errors.append(HTTP_REMOTE_MSG)
    if "/" in text and any(_rule_hits(pattern, text) for pattern in ROOT_ABSOLUTE_REFERENCE):
        errors.append(ROOT_ABSOLUTE_MSG)
    if _network_possible(text) and any(pattern.search(text) for pattern in REMOTE_NETWORK_CALL):
        errors.append(NETWORK_CALL_MSG)
    if "://" in text and any(_rule_hits(pattern, text) for pattern in REMOTE_HTTPS_REFERENCE):
        warnings.append(
            t('val.warn.httpsDeps')
        )
    return errors, warnings


# --- the same rules, read faster ------------------------------------------------
# Nothing below changes a rule or the text a rule reads. A 50 MiB page used to
# cost about 80 whole-page regex passes of 0.3-0.9 s each: most rules start with
# a word under re.IGNORECASE, so Python's regex engine tries them at every
# character. Two exact shortcuts:
#   * _NEEDS lists characters a rule cannot match without (an insecure URL
#     needs "//"). If none is present, the rule cannot match.
#   * _ANCHORS lists the words every match starts with, and what must follow
#     a word (an attribute name needs "=" after it). _Scan finds them in a
#     same-length case-folded copy of the text, then runs the unchanged rule at
#     each place with pattern.match, which sees the whole text, so \b and
#     look-behind behave as before. When the places are very many it runs the
#     plain regex instead.
# tests/test_upload_speed.py checks every entry against pattern.search and
# pattern.finditer.
_SCAN_MIN_CHARS = 65_536
_ANCHOR_DENSITY = 64
_CASE_SPELLINGS = {"\u0130": "i", "\u0131": "i", "\u017f": "s"}
_CASE_SPELLING_RE = re.compile("[\u0130\u0131\u017f]")
_WARN_POPUP_RE = re.compile(r"\b(?:window\.)?open\s*\(", re.I)
_WARN_NAVIGATION_RE = re.compile(
    r"\b(?:top|parent)\s*\.\s*location\b|target\s*=\s*[\"']?_(?:top|parent)", re.I
)
_WARN_NETWORK_RE = re.compile(
    r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource)\b|"
    r"\baxios\s*(?:\.|\()|(?:\$|jQuery)\s*\.\s*(?:ajax|get|getJSON|post)\s*\(", re.I
)


def _forbidden_any_re():
    """One pass that matches wherever any FORBIDDEN_HTML rule matches.

    The tag rules differ only in the tag name, so they share one prefix; any
    other rule is its own alternative. re.I can only widen a rule, so this is
    never stricter than needed to decide whether the per-rule loop must run.
    """
    tag_rules = {_forbidden_tag_re(name).pattern: name for name in FORBIDDEN_EMBED_TAGS}
    # The meta-refresh rule is a `[^>]*` walk. _meta_refresh_errors reads it in
    # one pass. Leaving it in this alternation makes every `<meta` rescan the page.
    meta_refresh = FORBIDDEN_HTML[-1][0]
    names = [tag_rules[pattern.pattern] for pattern, _message in FORBIDDEN_HTML
             if pattern.pattern in tag_rules]
    parts = [f"(?:{pattern.pattern})" for pattern, _message in FORBIDDEN_HTML
             if pattern.pattern not in tag_rules and pattern is not meta_refresh]
    if names:
        parts.insert(0, r"<(?:[\w.-]+:)?(?:" + "|".join(names) + r")(?=[\t\n\f\r />]|$)")
    return re.compile("|".join(parts), re.I)


# One pass that finds any forbidden tag; the per-tag rules run only after a hit.
_FORBIDDEN_ANY_RE = _forbidden_any_re()


def _needs_table():
    needs = {}
    for pattern in INSECURE_REMOTE_REFERENCE:
        needs[pattern] = ("//",)
    for pattern in ROOT_ABSOLUTE_REFERENCE:
        needs[pattern] = ("/",)
    for pattern in REMOTE_HTTPS_REFERENCE:
        needs[pattern] = ("://",)
    for index in (0, 3):
        needs[REMOTE_NETWORK_CALL[index]] = ("(",)
    needs[SCRIPT_PROTOCOL_RE] = (":", "&")
    needs[DATA_HTML_RE] = (":",)
    needs[DATA_JS_RE] = (":",)
    needs[DATA_SCRIPTABLE_RE] = (":",)
    needs[_URL_ATTR_RE] = ("=",)
    needs[SECRET_PATTERNS[0]] = ("-----",)
    needs[SECRET_PATTERNS[3]] = ("-",)
    needs[_WARN_POPUP_RE] = ("(",)
    needs[_WARN_NAVIGATION_RE] = (".", "=")
    for pattern, _message in FORBIDDEN_HTML:
        needs[pattern] = ("<",)
    needs[_FORBIDDEN_ANY_RE] = ("<",)
    needs[_META_TAG_RE] = ("<",)
    return needs


def _anchor(word, follow=None):
    """A place where a rule can start: `word` in the case-folded copy, with
    `follow` (a regex) right after it. Letters in `follow` are lower case."""
    if follow is None:
        return (word, None)
    return (word, re.compile(re.escape(word) + f"(?={follow})"))


def _anchors_table():
    def after(follow, *words):
        return tuple(_anchor(word, follow) for word in words)

    url_start = after(r"\s*=", "src", "href", "poster", "xml:base", "action", "formaction")
    anchors = {}
    for group in (INSECURE_REMOTE_REFERENCE, ROOT_ABSOLUTE_REFERENCE, REMOTE_HTTPS_REFERENCE):
        anchors[group[0]] = url_start
        anchors[group[1]] = after(r"\s*=", "imagesrcset", "srcset")
        anchors[group[2]] = after(r"\s*\(", "url") + after(r"\s", "@import")
        anchors[group[3]] = after(r"\s*\(", "import")
    # The import-from rules (group[4]) are read by _import_addresses, from these two words.
    anchors[_IMPORT_WORD_RE] = after(None, "import")
    anchors[_FROM_WORD_RE] = after(None, "from")
    anchors[INSECURE_REMOTE_REFERENCE[5]] = after(r"\s*[.=]", "location")
    for pattern, words in zip(REMOTE_NETWORK_CALL, (
        after(r"\s", "new"),
        after(None, "webkitrtcpeerconnection", "rtcpeerconnection"), after(None, "webtransport"),
        after(r"\s*\.", "navigator"),
    )):
        anchors[pattern] = words
    anchors[SCRIPT_PROTOCOL_RE] = after(r"\s*[:&]", "javascript", "vbscript", "livescript")
    anchors[DATA_HTML_RE] = after(r"\s*:", "data")
    anchors[DATA_JS_RE] = after(r"\s*:", "data")
    anchors[_URL_ATTR_RE] = after(
        r"\s*=", "src", "href", "poster", "action", "formaction", "cite", "data", "imagesrcset",
        "srcset", "ping", "xlink:href", "xml:base", "to", "values", "background",
        "codebase", "archive", "dynsrc", "lowsrc",
    )
    for pattern, word in zip(SECRET_PATTERNS[1:], ("akia", "aiza", "sk-")):
        anchors[pattern] = after(None, word)
    anchors[_WARN_POPUP_RE] = after(r"\.", "window") + after(r"\s*\(", "open")
    anchors[_WARN_NAVIGATION_RE] = after(r"\s*\.", "top", "parent") + after(r"\s*=", "target")
    anchors[_WARN_NETWORK_RE] = after(None, "fetch", "xmlhttprequest", "websocket", "eventsource", "axios", "$", "jquery")
    return anchors


_NEEDS = _needs_table()
_ANCHORS = _anchors_table()


def _lowered(text: str) -> str:
    """text.lower() as these checks use it, in pieces for large non-ASCII text.

    Pieces give the same characters, except that a Greek capital sigma at a
    piece edge may become the other small sigma. That never changes an ASCII
    letter or the length, which is all the checks here look at.
    """
    if text.isascii() or len(text) <= _PIECE_CHARS:
        return text.lower()
    return "".join([piece.lower() for piece in _pieces(text)])


def _anchor_case(text: str):
    """Same-length lower-case copy where every re.I spelling of an ASCII letter
    is that letter, or None. re.I also matches U+0130 and U+0131 as i, U+017F as
    s and U+212A as k; lower() already turns U+212A into k."""
    if not text.isascii():
        text = _CASE_SPELLING_RE.sub(lambda m: _CASE_SPELLINGS[m.group()], text)
    folded = _lowered(text)
    return folded if len(folded) == len(text) else None


class _Scan:
    """One large text plus the places where each rule can start in it."""

    __slots__ = ("text", "remote", "_case", "_present", "_starts", "_imports")

    def __init__(self, text: str, case=None):
        self.text = text
        self.remote = None
        self._case = case
        self._present = {}
        self._starts = {}
        self._imports = None

    def _has(self, literal: str) -> bool:
        present = self._present.get(literal)
        if present is None:
            present = self._present[literal] = literal in self.text
        return present

    def _needs_met(self, pattern) -> bool:
        needs = _NEEDS.get(pattern)
        return needs is None or any(self._has(item) for item in needs)

    def _start_lists(self, pattern):
        anchors = _ANCHORS.get(pattern)
        if anchors is None or len(self.text) < _SCAN_MIN_CHARS:
            return None
        if self._case is None:
            self._case = _anchor_case(self.text) or False
        if self._case is False:
            return None
        budget = len(self.text) // _ANCHOR_DENSITY
        lists = []
        total = 0
        for anchor in anchors:
            starts = self._starts.get(anchor)
            if starts is None:
                starts = self._starts[anchor] = self._places(anchor, budget)
            total += len(starts)
            if total > budget:
                return None
            lists.append(starts)
        return lists

    def _places(self, anchor, budget):
        """Start offsets of one anchor, stopping once there are over `budget`."""
        word, followed = anchor
        if followed is not None:
            # A follow never starts with a letter, so two places cannot
            # overlap and the non-overlapping finditer sees every one.
            return [found.start() for found in itertools.islice(followed.finditer(self._case), budget + 1)]
        starts = []
        find = self._case.find
        index = find(word)
        while index >= 0 and len(starts) <= budget:
            starts.append(index)
            index = find(word, index + 1)
        return starts

    def import_addresses(self):
        """_import_addresses of this text, read once for the three import-from rules."""
        if self._imports is None:
            self._imports = _import_addresses(self)
        return self._imports

    def search(self, pattern) -> bool:
        if not self._needs_met(pattern):
            return False
        kind = _IMPORT_FROM_KIND.get(pattern)
        if kind is not None:
            return _has_import_url(self, kind)
        lists = self._start_lists(pattern)
        if lists is None:
            return pattern.search(self.text) is not None
        match, text = pattern.match, self.text
        return any(match(text, start) is not None for starts in lists for start in starts)

    def finditer(self, pattern):
        if not self._needs_met(pattern):
            return iter(())
        lists = self._start_lists(pattern)
        if lists is None:
            return pattern.finditer(self.text)
        return self._matches_at(pattern, sorted(set().union(*lists)))

    def _matches_at(self, pattern, starts):
        match, text, resume = pattern.match, self.text, 0
        for start in starts:
            if start < resume:
                continue
            found = match(text, start)
            if found is not None:
                yield found
                resume = max(found.end(), start + 1)


def _search(pattern, text) -> bool:
    """Exactly ``pattern.search(text) is not None``; text may be a _Scan."""
    if isinstance(text, _Scan):
        return text.search(pattern)
    needs = _NEEDS.get(pattern)
    if needs is not None and not any(item in text for item in needs):
        return False
    return pattern.search(text) is not None


def _finditer(pattern, text):
    """Exactly ``pattern.finditer(text)``; text may be a _Scan."""
    if isinstance(text, _Scan):
        return text.finditer(pattern)
    needs = _NEEDS.get(pattern)
    if needs is not None and not any(item in text for item in needs):
        return iter(())
    return pattern.finditer(text)


def _has_secret(text) -> bool:
    if isinstance(text, str) and len(text) >= _SCAN_MIN_CHARS:
        text = _Scan(text)
    return any(_search(pattern, text) for pattern in SECRET_PATTERNS)


# --- inline base64 payloads -------------------------------------------------------
# Pictures, sounds and fonts inlined in a page are long base64 runs after
# ";base64,". A run holds only A-Z a-z 0-9 + /: no markup, quote, colon,
# bracket, "=", "&" or whitespace. Inside a run a rule can match only a bare
# word (XMLHttpRequest, RTCPeerConnection, WebTransport and the network-warning
# words) or "//" (an srcset or image-set URL ending or starting there).
# Everything else a rule can match reaches a run only at its two ends. So the
# middle of a long run is replaced by a placeholder no rule can match, keeping
# both ends and the surroundings of every such word and "//". Every rule gives
# the same result on the shorter text; tests compare the two. The secret
# patterns can match inside base64, so they always read the original text.
_BASE64_RUN_RE = re.compile(r";[Bb][Aa][Ss][Ee]64,([A-Za-z0-9+/]{1024,})")
_BASE64_INNER_RE = re.compile(
    "xmlhttprequest|rtcpeerconnection|webtransport|fetch|websocket|eventsource|//"
)
_BASE64_EDGE = 128
_BASE64_NEAR = 32
_BASE64_PLACEHOLDER = "A" * 16


def _collapse_base64(text: str) -> str:
    pieces = []
    last = 0
    for run in _BASE64_RUN_RE.finditer(text):
        start, end = run.span(1)
        keep = [(start, start + _BASE64_EDGE), (end - _BASE64_EDGE, end)]
        for word in _BASE64_INNER_RE.finditer(text[start:end].lower()):
            keep.append((start + word.start() - _BASE64_NEAR, start + word.end() + _BASE64_NEAR))
        keep.sort()
        pieces.append(text[last:start])
        cursor = start
        for low, high in keep:
            low, high = max(low, start), min(high, end)
            if high <= cursor:
                continue
            if low > cursor:
                if low - cursor > len(_BASE64_PLACEHOLDER):
                    pieces.append(_BASE64_PLACEHOLDER)
                else:
                    pieces.append(text[cursor:low])
                cursor = low
            pieces.append(text[cursor:high])
            cursor = high
        last = end
    if not pieces:
        return text
    pieces.append(text[last:])
    return "".join(pieces)


class _DocumentCheck:
    """Whole-document rules for one HTML or SVG text, each derived text built once.

    The rules, the texts they read and the order of their messages are those
    of _active_markup_errors and validate_html_document before 5 Nov 2026.
    """

    def __init__(self, text: str, *, original=None):
        self.text = text
        work = _collapse_base64(text)
        if original is not None and work is text:
            self.work = original
        else:
            self.work = _Scan(work)
        decoded = _decoded_markup(work)
        self.decoded = self.work if decoded == work else _Scan(decoded)

    def active_markup_errors(self):
        work, decoded = self.work, self.decoded
        # Each derived copy of the page is built, read and released in turn, so
        # only one is in memory at a time. The messages are put together below
        # in the reviewed order.
        policy = _Scan(_nfkc_safe(_compact_scheme_text(decoded.text)))
        protocol = _protocol_errors_in((work, policy) if decoded is work else (work, decoded, policy))
        del policy
        folded_text = _nfkc_safe(_strip_fold_chars(decoded.text, spaces=False))
        folded = work if folded_text == work.text else _Scan(folded_text)
        del folded_text
        forbidden = []
        if _search(_FORBIDDEN_ANY_RE, work) or _search(_FORBIDDEN_ANY_RE, folded):
            for pattern, message in FORBIDDEN_HTML:
                if pattern is FORBIDDEN_HTML[-1][0]:
                    continue
                scanned = work if _search(pattern, work) else folded
                if _search(pattern, scanned):
                    forbidden.append(message)
                    if pattern != FORBIDDEN_HTML[-1][0]:
                        match = pattern.search(scanned.text)
                        line = scanned.text.count("\n", 0, match.start()) + 1
                        tag = re.search(r"<[\w.:-]+", match[0])[0] + ">"
                        forbidden.append(f"Found {tag} in the HTML at line {line}.")
        folded_meta = _meta_refresh_errors(folded.text)
        folded_urls = _raw_url_attr_errors(folded)
        folded_remote = _remote_findings(folded)[0] if folded is not work else []
        del folded
        errors = forbidden
        errors.extend(_meta_refresh_errors(work.text))
        errors.extend(folded_meta)
        errors.extend(protocol)
        errors.extend(_raw_url_attr_errors(work))
        errors.extend(folded_urls)
        errors.extend(_parsed_markup_errors(self.text))
        if decoded is not work:
            errors.extend(_remote_findings(decoded)[0])
        errors.extend(folded_remote)
        return errors


def _package_too_large(byte_size: int):
    return {
        "ok": False,
        "errors": [str(GamePackageTooLarge(actual_bytes=byte_size))],
        "warnings": [],
        "bytes": byte_size,
    }


def validate_html_document(html: str):
    if not html or html.isspace():
        return {"ok": False, "errors": [t('val.pasteHtml')], "warnings": []}
    if html.isascii():
        byte_size = len(html)
    else:
        try:
            byte_size = len(html.encode("utf-8"))
        except UnicodeEncodeError:
            return {
                "ok": False,
                "errors": [t('val.htmlUnicode')],
                "warnings": [],
            }
    return _validate_html_text(html, byte_size)


def validate_html_upload(data: bytes):
    """Check one HTML file exactly as the teacher chose it.

    The 50 MiB limit counts these bytes, and nothing else is read when they
    are over it. The rules read the text the player serves: the bytes decoded
    as UTF-8, with any invalid sequence shown as U+FFFD.
    """
    byte_size = len(data)
    if byte_size > config.GAME_PACKAGE_LIMIT.max_bytes:
        return _package_too_large(byte_size)
    html = data.decode("utf-8", errors="replace")
    if not html or html.isspace():
        return {"ok": False, "errors": [t('val.pasteHtml')], "warnings": [], "bytes": byte_size}
    return _validate_html_text(html, byte_size)


def _validate_html_text(html: str, byte_size: int):
    if byte_size > config.GAME_PACKAGE_LIMIT.max_bytes:
        # A page over the limit is rejected whatever else it contains, so the
        # other checks would only spend time and memory on it.
        return _package_too_large(byte_size)
    errors = []
    warnings = []
    if "\x00" in html:
        errors.append(t('val.htmlNull'))
    lower = _lowered(html)
    if "<html" not in lower and "<!doctype" not in lower:
        errors.append(t('val.htmlComplete'))
    if "<script" not in lower and "onclick" not in lower:
        warnings.append(t('val.warn.noScripts'))
    # Without the three letters lower() maps differently, this lower-case copy
    # is also the anchor copy (_anchor_case); keep one copy, not two.
    reuse = html.isascii() or (len(lower) == len(html) and _CASE_SPELLING_RE.search(html) is None)
    original = _Scan(html, lower if reuse else None)
    del lower
    # Secrets are matched on the original text (see _collapse_base64); the
    # message keeps its place in the list below.
    has_secret = _has_secret(original)
    document = _DocumentCheck(html, original=original)
    del original
    errors.extend(document.active_markup_errors())
    remote_errors, remote_warnings = _remote_findings(document.work)
    decoded_errors, decoded_warnings = _remote_findings(document.decoded)
    errors.extend(remote_errors)
    errors.extend(decoded_errors)
    warnings.extend(remote_warnings)
    warnings.extend(decoded_warnings)
    if has_secret:
        errors.append(t('val.htmlSecret'))
    if _search(_WARN_POPUP_RE, document.work):
        warnings.append(t('val.warn.popups'))
    if _search(_WARN_NAVIGATION_RE, document.work):
        warnings.append(t('val.warn.navigation'))
    if _search(_WARN_NETWORK_RE, document.work) or _search(_WARN_NETWORK_RE, document.decoded):
        warnings.append(t('val.warn.network'))
    errors = list(dict.fromkeys(errors))
    warnings = list(dict.fromkeys(warnings))
    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings, "bytes": byte_size}


def _zip_extra_has_zip64(extra: bytes) -> bool:
    """True when extra bytes include ZIP64 (0x0001) or a truncated extra field."""
    extra = extra or b""
    offset = 0
    while offset + 4 <= len(extra):
        tag, length = struct.unpack_from("<HH", extra, offset)
        offset += 4
        if length < 0 or offset + length > len(extra):
            return True
        if tag == 0x0001:
            return True
        offset += length
    return offset != len(extra)


def _parse_local_header(data: bytes, header_offset: int):
    """Return local-header fields or None when the record is truncated/corrupt."""
    size = _LOCAL_HEADER_STRUCT.size
    if header_offset < 0 or header_offset + size > len(data):
        return None
    sig, _ver_a, _ver_b, flags, method, _time, _date, crc, csize, fsize, name_len, extra_len = (
        _LOCAL_HEADER_STRUCT.unpack_from(data, header_offset)
    )
    if sig != b"PK\x03\x04" or name_len < 0 or extra_len < 0:
        return None
    extra_at = header_offset + size + name_len
    payload_at = extra_at + extra_len
    if payload_at > len(data):
        return None
    return flags, method, crc, csize, fsize, data[extra_at:payload_at], payload_at


def _zip_local_layout_error(data: bytes, members):
    """Reject local/CD size lies, local ZIP64 extra, and unread inter-member tails."""
    search_start = max(0, len(data) - (22 + 65_535))
    eocd = data.rfind(b"PK\x05\x06", search_start)
    if eocd < 0 or eocd + 22 > len(data):
        return "Not a valid ZIP archive."
    _disk, _cdisk, _de, _tot, _csz, cd_off, _com = struct.unpack_from("<4H2LH", data, eocd + 4)
    if not members:
        return None if cd_off == 0 else "Not a valid ZIP archive."
    spans = []
    for info in members:
        parsed = _parse_local_header(data, info.header_offset)
        if parsed is None:
            return "Not a valid ZIP archive."
        flags, method, crc, csize, fsize, extra, payload_at = parsed
        if _zip_extra_has_zip64(extra):
            return t('val.zip.zip64')
        if method != getattr(info, "compress_type", zipfile.ZIP_STORED):
            return t('val.zip.compression', filename=(info.filename))
        uses_descriptor = bool((flags | info.flag_bits) & 0x8)
        if not uses_descriptor and (
            csize != info.compress_size or fsize != info.file_size or crc != info.CRC
        ):
            return f"Archive member size metadata does not match the payload: {info.filename}"
        end = payload_at + info.compress_size
        if end > len(data) or end < payload_at:
            return f"Archive member size metadata does not match the payload: {info.filename}"
        if uses_descriptor:
            if data[end:end + 4] == _DATA_DESCRIPTOR_SIGNATURE:
                end += 16
            else:
                end += 12
            if end > len(data):
                return f"Archive member size metadata does not match the payload: {info.filename}"
        spans.append((info.header_offset, end, info.filename))
    spans.sort()
    cursor = 0
    for start, end, name in spans:
        if start != cursor or end < start:
            return f"Archive member size metadata does not match the payload: {name}"
        cursor = end
    if cursor != cd_off:
        return "Archive member size metadata does not match the payload: archive"
    return None


def _read_inspected_member(zf, info):
    """Read one member, detecting a payload longer than the claimed file size.

    ZipExtFile silently truncates to ``ZipInfo.file_size``. A STORED or DEFLATE
    member can therefore carry an uninspected tail whose CRC matches only the
    prefix. Raising the cap by one byte makes that tail fail CRC or length.
    """
    with zf.open(info) as member:
        if hasattr(member, "_left"):
            member._left = info.file_size + 1
        # Passing no bound makes ZipExtFile ask zlib for up to MAX_N bytes
        # before truncating to _left. A forged tiny file_size could therefore
        # allocate hundreds of MiB before the length/CRC rejection below.
        payload = member.read(info.file_size + 1)
        unused = getattr(member, "_compress_left", 0)
        decompressor = getattr(member, "_decompressor", None)
        trailing = getattr(decompressor, "unused_data", b"")
        complete = getattr(decompressor, "eof", True)
    if unused or trailing or not complete or len(payload) != info.file_size:
        return None
    return payload


def _bytes_as_markup_text(blob) -> str:
    if not blob:
        return ""
    if isinstance(blob, str):
        return blob
    try:
        return bytes(blob).decode("utf-8", errors="replace")
    except (TypeError, ValueError, UnicodeDecodeError):
        return ""


def _unread_zip_blob_errors(blob, prefix: str):
    """Apply HTML policy to ZIP extra/comment bytes the payload reader skips."""
    text = _bytes_as_markup_text(blob)
    if not text or not any(ord(ch) >= 32 and ch.isascii() for ch in text):
        return []
    return [f"{prefix}{item}" if prefix else item for item in _active_markup_errors(text)]


def _local_extra_bytes(data: bytes, info) -> bytes:
    off = getattr(info, "header_offset", None)
    if off is None or off < 0 or off + 30 > len(data):
        return b""
    try:
        sig, _ver, _flag, _method, _time, _date, _crc, _csize, _fsize, nlen, elen = struct.unpack_from(
            "<4sHHHHHLLLHH", data, off
        )
    except (struct.error, ValueError):
        return b""
    if sig != b"PK\x03\x04" or elen <= 0 or nlen < 0:
        return b""
    start = off + 30 + nlen
    end = start + elen
    if start < 0 or end > len(data):
        return b""
    return data[start:end]


def _name_policy_forms(part: str):
    """ASCII, entity, percent, Mn-stripped, NFKD, and NFKC forms of one component."""
    forms = [part]
    stripped = "".join(
        ch for ch in part if unicodedata.category(ch) not in _UNSAFE_NAME_CATEGORIES
    )
    forms.append(stripped)
    forms.append(_decoded_markup(part))
    current = part
    for _ in range(3):
        nxt = unquote(current)
        if nxt == current:
            break
        current = nxt
        forms.append(current)
        forms.append(_decoded_markup(current))
    seen = []
    for form in forms:
        no_marks = "".join(ch for ch in form if unicodedata.category(ch) != "Mn")
        nfkd_no_marks = "".join(
            ch for ch in unicodedata.normalize("NFKD", form)
            if unicodedata.category(ch) != "Mn"
        )
        for candidate in (
            form,
            no_marks,
            nfkd_no_marks,
            unicodedata.normalize("NFKC", form),
            unicodedata.normalize("NFKC", no_marks),
            unicodedata.normalize("NFKC", nfkd_no_marks),
        ):
            if candidate not in seen:
                seen.append(candidate)
    return seen


def _part_hides_parent_or_separator(part: str) -> bool:
    """Reject controls, compatibility slashes, and encoded `.` / `..` forms."""
    if any(unicodedata.category(ch) in _UNSAFE_NAME_CATEGORIES for ch in part):
        return True
    for form in _name_policy_forms(part):
        if form in {"", ".", ".."} or form.strip() in {"", ".", ".."}:
            return True
        if "/" in form or "\\" in form:
            return True
        if any(
            piece in {"", ".", ".."} or piece.strip() in {"", ".", ".."}
            for piece in form.replace("\\", "/").split("/")
        ):
            return True
    return False


def _part_is_forbidden(part: str) -> bool:
    """Reserved, dangerous, and Windows-device names, including NFKC/Mn forms."""
    nfkc_part = unicodedata.normalize("NFKC", part)
    if not nfkc_part.strip() or nfkc_part.strip() != nfkc_part or nfkc_part.endswith((".", " ")):
        return True
    for form in _name_policy_forms(part):
        folded = form.casefold()
        if (
            folded in FORBIDDEN_ARCHIVE_PARTS
            or folded in DANGEROUS_NAMES
            or folded.startswith(".env")
        ):
            return True
        if folded.split(".", 1)[0] in WINDOWS_RESERVED_NAMES:
            return True
    return False


def _collision_key(canonical: str) -> str:
    return unicodedata.normalize("NFKC", canonical).casefold()


def _finder_note_name(name: str) -> bool:
    return name.startswith("__MACOSX/") and name.rsplit("/", 1)[-1].startswith("._")


def _safe_member(name: str, *, from_zip=False):
    if not isinstance(name, str) or not name or "\\" in name:
        return None
    is_directory = name.endswith("/")
    canonical = name[:-1] if is_directory else name
    parts = canonical.split("/")
    try:
        canonical_size = len(canonical.encode("utf-8"))
        part_sizes = [len(part.encode("utf-8")) for part in parts]
    except UnicodeEncodeError:
        return None
    if (
        not canonical
        or "\x00" in canonical
        or name.startswith("/")
        or any(part in {"", ".", ".."} for part in parts)
        or any(_part_hides_parent_or_separator(part) for part in parts)
        or any(re.search(r"[\x00-\x1f\x7f:]", part) for part in parts)
        or len(parts) > MAX_ARCHIVE_PATH_DEPTH
        or canonical_size > MAX_ARCHIVE_PATH_BYTES
    ):
        return None
    # Only Finder's exact top-level folder is exempt from the reserved-name rule, and only for
    # a potential note or for a folder entry: the Mac's ditto writes those too, and nothing unpacks them.
    # All other components still pass the usual checks. Verify the bytes later.
    if from_zip and (_finder_note_name(name) or (is_directory and name.startswith("__MACOSX/"))):
        parts, part_sizes = parts[1:], part_sizes[1:]
    if any(
        size > MAX_ARCHIVE_COMPONENT_BYTES
        or part.endswith((".", " "))
        or _part_is_forbidden(part)
        for part, size in zip(parts, part_sizes)
    ):
        return None
    return canonical + ("/" if is_directory else "")


def _is_desktop_metadata(safe: str) -> bool:
    """A Finder file already checked by _safe_member. Keep it only in the original upload."""
    return safe.rsplit("/", 1)[-1] == ".DS_Store" or _finder_note_name(safe)


def validate_zip_bytes(data: bytes, mode: str = "static_zip"):
    if mode != "static_zip":
        return {
            "ok": False,
            "errors": ["Unsupported archive validation mode."],
            "warnings": [],
            "files": [],
        }
    errors = []
    warnings = []
    try:
        config.GAME_PACKAGE_LIMIT.validate(data)
    except GamePackageTooLarge as exc:
        return {"ok": False, "errors": [str(exc)], "warnings": [], "files": []}
    directory_error = _zip_directory_preflight(data)
    if directory_error:
        return {"ok": False, "errors": [directory_error], "warnings": [], "files": []}
    zf = None
    try:
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
            members = zf.infolist()
        except Exception:
            return {"ok": False, "errors": ["Not a valid ZIP archive."], "warnings": [], "files": []}
        if len(members) > config.MAX_EXTRACTED_GAME_FILES:
            return {
                "ok": False,
                "errors": ["Archive contains too many files."],
                "warnings": [],
                "files": [],
            }
        try:
            layout_error = _zip_local_layout_error(data, members)
        except Exception:
            layout_error = "Not a valid ZIP archive."
        if layout_error:
            return {"ok": False, "errors": [layout_error], "warnings": [], "files": []}

        files = []
        metadata_members = []
        member_by_name = {}
        seen_names = set()
        seen_files = set()
        seen_directories = set()
        total = 0
        has_index = False
        allowed = ALLOWED_STATIC_EXT | SOURCE_ONLY_EXT

        compressed_total = 0
        for info in members:
            safe = _safe_member(info.filename, from_zip=True)
            if safe is None:
                errors.append(t('val.zip.unsafePath', filename=(info.filename)))
                continue
            canonical = safe[:-1] if safe.endswith("/") else safe
            collision_key = _collision_key(canonical)
            parent_keys = {
                _collision_key("/".join(canonical.split("/")[:index]))
                for index in range(1, len(canonical.split("/")))
            }
            if collision_key in seen_names:
                errors.append(t('val.zip.duplicate', path=(safe)))
                continue
            if parent_keys & seen_files or (
                not info.is_dir() and collision_key in seen_directories
            ):
                errors.append(t('val.zip.collision', path=(safe)))
                continue
            seen_names.add(collision_key)
            # Directories must not skip extra/size/method checks (hidden tails, ZIP64).
            if info.flag_bits & 0x1:
                errors.append(t('val.zip.encrypted', filename=(info.filename)))
                continue
            if getattr(info, "compress_type", zipfile.ZIP_STORED) not in ALLOWED_ZIP_COMPRESSION:
                errors.append(t('val.zip.compression', filename=(info.filename)))
                continue
            if _zip_extra_has_zip64(getattr(info, "extra", b"") or b""):
                errors.append(t('val.zip.zip64'))
                continue
            if (
                getattr(info, "compress_type", zipfile.ZIP_STORED) == zipfile.ZIP_STORED
                and info.compress_size != info.file_size
            ):
                errors.append(
                    f"Archive member size metadata does not match the payload: {info.filename}"
                )
                continue
            if info.is_dir():
                if info.file_size or info.compress_size:
                    errors.append(f"Directory entry contains data: {info.filename}")
                seen_directories.add(collision_key)
                continue
            seen_files.add(collision_key)
            seen_directories.update(parent_keys)
            mode_bits = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode_bits):
                errors.append(f"Symbolic links are not allowed: {info.filename}")
                continue
            entry_type = stat.S_IFMT(mode_bits)
            if entry_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                errors.append(f"Special archive entries are not allowed: {info.filename}")
                continue
            if (info.is_dir() and entry_type == stat.S_IFREG) or (
                not info.is_dir() and entry_type == stat.S_IFDIR
            ):
                errors.append(f"Archive entry type is inconsistent: {info.filename}")
                continue
            if info.file_size < 0 or info.compress_size < 0:
                errors.append(f"Archive member has an invalid size: {info.filename}")
                continue
            if info.file_size > config.MAX_INDIVIDUAL_GAME_FILE_BYTES:
                errors.append(f"File too large inside ZIP: {info.filename}")
                continue
            total += info.file_size
            compressed_total += info.compress_size
            if total > config.MAX_EXTRACTED_GAME_BYTES:
                errors.append(t('val.zip.tooLargeUncompressed'))
                break
            if info.file_size and (
                info.compress_size == 0
                or info.file_size / info.compress_size > config.MAX_GAME_COMPRESSION_RATIO
            ):
                errors.append(f"Suspicious compression ratio: {info.filename}")
                continue
            if _is_desktop_metadata(safe):
                # Apply path, entry-type and resource limits before ignoring
                # Finder metadata. Keep the original source ZIP byte-for-byte,
                # but omit these files from entry discovery and playable storage.
                metadata_members.append(info)
                continue
            ext = Path(safe).suffix.lower()
            if ext not in allowed:
                errors.append(t('val.zip.fileType', path=(safe)))
                continue
            files.append(safe)
            member_by_name[safe] = info

        if total and (
            compressed_total == 0
            or total / compressed_total > config.MAX_GAME_COMPRESSION_RATIO
        ):
            errors.append(t('val.zip.suspiciousRatio'))

        # index.html is the start page, even when the creator also keeps an HTML
        # export or helper source beside it. Preserve those files in the source
        # package; their presence does not make the start page ambiguous.
        playable_entry = "index.html"
        root_index = next((item for item in files if item.casefold() == "index.html"), None)
        if root_index:
            playable_entry = root_index
            has_index = True
        elif files:
            top_roots = {item.split("/", 1)[0] for item in files}
            if len(top_roots) == 1:
                root = next(iter(top_roots))
                wrapped_index = next((item for item in files
                                      if item.casefold() == f"{root.casefold()}/index.html"), None)
                if wrapped_index:
                    playable_entry = wrapped_index
                    has_index = True

        if mode == "static_zip" and not has_index:
            errors.append(
                t('val.zip.needIndex')
            )

        if not errors:
            try:
                corrupt_member = zf.testzip()
            except Exception:
                corrupt_member = "unknown"
            if corrupt_member:
                errors.append(t('val.zip.integrity'))

        if not errors:
            for info in metadata_members:
                try:
                    member_data = _read_inspected_member(zf, info)
                    if member_data is None:
                        errors.append(f"Archive member size metadata does not match the payload: {info.filename}")
                    elif info.filename.startswith("__MACOSX/") and (
                        info.orig_filename != info.filename or not member_data.startswith(b"\x00\x05\x16\x07")
                    ):
                        errors.append(t('val.zip.unsafePath', filename=info.filename))
                except Exception:
                    errors.append(f"{info.filename}: archive member could not be read safely.")

        checked_pages = {}
        # Inspect text after structural limits have passed.  Reading is bounded by
        # the per-file and total expanded-size checks above.
        if not errors:
            if getattr(zf, "comment", None):
                errors.extend(_unread_zip_blob_errors(zf.comment, "archive comment: "))
            for safe in files:
                info = member_by_name.get(safe)
                if info is None:
                    continue
                errors.extend(_unread_zip_blob_errors(_local_extra_bytes(data, info), f"{safe}: "))
                errors.extend(_unread_zip_blob_errors(getattr(info, "extra", b"") or b"", f"{safe}: "))
                errors.extend(_unread_zip_blob_errors(getattr(info, "comment", b"") or b"", f"{safe}: "))
                try:
                    member_data = _read_inspected_member(zf, info)
                except Exception:
                    errors.append(f"{safe}: archive member could not be read safely.")
                    continue
                if member_data is None:
                    errors.append(
                        f"Archive member size metadata does not match the payload: {safe}"
                    )
                    continue
                header = member_data[:64]
                try:
                    nested_zip = zipfile.is_zipfile(io.BytesIO(member_data))
                except (OSError, RuntimeError, ValueError):
                    nested_zip = True
                if header.startswith(NESTED_ARCHIVE_MAGIC) or nested_zip:
                    errors.append(t('val.zip.nested', path=(safe)))
                    continue
                if header.startswith(NATIVE_EXECUTABLE_MAGIC) or (
                    header.startswith(b"MZ") and len(header) >= 64
                ):
                    errors.append(t('val.zip.executable', path=(safe)))
                    continue
                suffix = Path(safe).suffix.lower()
                source_only = suffix in SOURCE_ONLY_EXT or (
                    suffix in {".html", ".htm"} and safe != playable_entry
                )
                if suffix not in TEXT_SCAN_EXT and not source_only:
                    continue
                text = member_data.decode("utf-8", errors="replace")
                if source_only:
                    # Retain source and unfinished pages byte for byte. A checked
                    # alternate document can navigate under the exact package route.
                    if _has_secret(text):
                        errors.append(t('val.zip.secretInFile', path=safe))
                    elif suffix in {".html", ".htm"} and validate_html_document(text)["ok"]:
                        checked_pages[safe] = sha256(member_data).hexdigest()
                    continue
                if suffix in {".html", ".htm"}:
                    result = validate_html_document(text)
                    if result["ok"]:
                        checked_pages[safe] = sha256(member_data).hexdigest()
                    errors.extend(f"{safe}: {item}" for item in result.get("errors", []))
                    # Warnings are flashed into Flask's signed session after a
                    # successful publish. Keep them category-only so a package
                    # cannot amplify one safe warning into thousands of cookie
                    # entries by repeating it across filenames.
                    warnings.extend(result.get("warnings", []))
                else:
                    scan_text = text
                    if suffix == ".svg":
                        errors.extend(f"{safe}: {item}" for item in _active_markup_errors(text))
                    elif suffix == ".css":
                        scan_text = _decode_css_escapes(text)
                        errors.extend(f"{safe}: {item}" for item in _script_protocol_errors(text))
                        errors.extend(f"{safe}: {item}" for item in _css_active_errors(text))
                    elif suffix == ".json":
                        errors.extend(f"{safe}: {item}" for item in _json_import_map_errors(text))
                    remote_errors, remote_warnings = _remote_findings(scan_text)
                    errors.extend(f"{safe}: {item}" for item in remote_errors)
                    warnings.extend(remote_warnings)
                    if suffix in {".js", ".mjs"} and _search(_WARN_NETWORK_RE, _Scan(_collapse_base64(text))):
                        warnings.append(t('val.warn.network'))
                    if _has_secret(text):
                        errors.append(t('val.zip.secretInFile', path=(safe)))

        # Node must never execute
        errors = list(dict.fromkeys(errors))
        warnings = list(dict.fromkeys(warnings))
        return {
            "ok": len(errors) == 0 and has_index,
            "errors": errors,
            "warnings": warnings,
            "files": files,
            "playable_entry": playable_entry,
            "checked_pages": checked_pages,
            "file_count": len(files),
            "byte_size": len(data),
        }
    finally:
        if zf is not None:
            try:
                zf.close()
            except Exception:
                pass


# --- thumbnail validation ---------------------------------------------------
# Magic-byte checks only (no Pillow dependency on shared hosting).
THUMB_MAX_BYTES = 2_000_000
_THUMB_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
)


def validate_thumbnail(data: bytes, filename: str = ""):
    """Return {ok, ext, error} for an uploaded card image.

    Accepts PNG, JPEG, WebP, GIF. Trusts magic bytes, never the filename.
    """
    if not data:
        return {"ok": False, "ext": None, "error": t('val.thumb.empty')}
    if len(data) > THUMB_MAX_BYTES:
        return {
            "ok": False,
            "ext": None,
            "error": t('val.thumb.tooLarge', max_mb=(THUMB_MAX_BYTES // 1000000)),
        }
    for sig, ext in _THUMB_SIGNATURES:
        if data.startswith(sig):
            return {"ok": True, "ext": ext, "error": None}
    # WebP: RIFF....WEBP
    if len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return {"ok": True, "ext": ".webp", "error": None}
    return {
        "ok": False,
        "ext": None,
        "error": t('val.thumb.type'),
    }


_EXTRACT_KIND_NAMES = frozenset(item.casefold() for item in _ALLOWED_KINDS)
_EXTRACT_VERSION_DIR_RE = re.compile(r"^v[0-9]+$", re.I)


def _reject_extract_dest_location(dest: Path) -> None:
    """Refuse STORAGE, kind dirs, kind-owner roots, and live vN trees."""
    dest = Path(dest)
    if dest.name.casefold() in _EXTRACT_KIND_NAMES:
        raise ValueError("Archive destination cannot be a storage kind directory.")
    if dest.parent.name.casefold() in _EXTRACT_KIND_NAMES:
        raise ValueError("Archive destination cannot be a game storage root.")
    if (
        dest.parent.parent.name.casefold() in _EXTRACT_KIND_NAMES
        and _EXTRACT_VERSION_DIR_RE.fullmatch(dest.name)
    ):
        raise ValueError("Archive destination cannot be a published version directory.")
    try:
        storage = Path(config.STORAGE).resolve()
        dest_abs = dest.resolve()
    except OSError as exc:
        raise ValueError("Archive destination could not be inspected.") from exc
    if dest_abs == storage:
        raise ValueError("Archive destination cannot be the storage root.")
    try:
        rel_parts = dest_abs.relative_to(storage).parts
    except ValueError:
        return
    folded = tuple(part.casefold() for part in rel_parts)
    if not folded:
        raise ValueError("Archive destination cannot be the storage root.")
    if len(folded) == 1 and folded[0] in _EXTRACT_KIND_NAMES:
        raise ValueError("Archive destination cannot be a storage kind directory.")
    if len(folded) == 2 and folded[0] in _EXTRACT_KIND_NAMES:
        raise ValueError("Archive destination cannot be a game storage root.")
    if (
        len(folded) == 3
        and folded[0] in _EXTRACT_KIND_NAMES
        and _EXTRACT_VERSION_DIR_RE.fullmatch(folded[2])
    ):
        raise ValueError("Archive destination cannot be a published version directory.")


def _prepare_extract_dest(dest: Path) -> Path:
    """Create an empty dest that is not STORAGE, a kind dir, or games/<id>/vN."""
    dest = Path(os.path.abspath(os.path.normpath(str(Path(dest)))))
    try:
        if dest.is_symlink():
            raise ValueError("Archive destination cannot be a symbolic link.")
    except OSError as exc:
        raise ValueError("Archive destination could not be inspected.") from exc
    _reject_extract_dest_location(dest)
    if dest.exists():
        if not dest.is_dir():
            raise ValueError("Archive destination must be a directory.")
        try:
            if any(dest.iterdir()):
                raise ValueError("Archive destination must be empty.")
        except ValueError:
            raise
        except OSError as exc:
            raise ValueError("Archive destination could not be inspected.") from exc
    else:
        try:
            dest.mkdir(parents=True, exist_ok=False)
        except FileExistsError as exc:
            raise ValueError("Archive destination must be empty.") from exc
        if dest.is_symlink():
            raise ValueError("Archive destination cannot be a symbolic link.")
    return dest.resolve()


def extract_zip_to(data: bytes, dest: Path):
    try:
        validation = validate_zip_bytes(data)
    except Exception as exc:
        raise ValueError("Archive failed security validation and was not extracted.") from exc
    if not validation["ok"]:
        raise ValueError("Archive failed security validation and was not extracted.")
    dest = Path(dest)
    resolved_dest = _prepare_extract_dest(dest)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            safe = _safe_member(info.filename, from_zip=True)
            if safe is None or info.is_dir() or _is_desktop_metadata(safe):
                continue
            target = dest.joinpath(*Path(safe).parts)
            if target.is_symlink():
                raise ValueError("Archive member cannot be a symbolic link.")
            target = target.resolve()
            try:
                target.relative_to(resolved_dest)
            except ValueError as exc:
                raise ValueError("Archive member escapes the assigned directory.") from exc
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                payload = _read_inspected_member(zf, info)
                if payload is None:
                    raise ValueError("Archive member size metadata does not match the payload.")
                with open(target, "wb") as out:
                    out.write(payload)
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError("Archive member could not be read safely.") from exc
            if target.is_symlink():
                raise ValueError("Archive member cannot be a symbolic link.")
            try:
                set_storage_mode(target)
            except StoragePathError as exc:
                raise ValueError("Archive member could not be stored safely.") from exc
    written = set()
    try:
        set_storage_mode(dest)
        for child in resolved_dest.rglob("*"):
            if child.is_symlink():
                raise ValueError("Archive member cannot be a symbolic link.")
            if child.is_file():
                written.add(child.relative_to(resolved_dest).as_posix())
            if child.is_dir() or child.is_file():
                set_storage_mode(child)
    except StoragePathError as exc:
        raise ValueError("Archive member could not be stored safely.") from exc
    if written != set(validation["files"]):
        raise ValueError("Archive extract did not match the validated member list.")
    return dest
