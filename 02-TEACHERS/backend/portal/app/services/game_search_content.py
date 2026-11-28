"""Bounded static extraction and derived search text for immutable versions.

Never execute uploaded code, fetch external URLs, open source archives, or write
to game storage. Extract on version creation/publication or explicit backfill;
catalogue requests read persisted metadata and never inspect game files.
"""
from functools import lru_cache
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import stat

from ..storage_paths import StoragePathError, resolve_under_game_version
from ..db import execute, fetchall, fetchone

MAX_FILES = 256
MAX_ENTRIES = 4096
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_GAME_BYTES = 16 * 1024 * 1024
MAX_TEXT_CHARS = 100_000
INDEX_KEY = "classboard_search"
INDEX_FORMAT = 1
TEXT_EXTENSIONS = {".html", ".htm", ".js", ".mjs", ".json", ".txt", ".csv"}
_ESCAPE = re.compile(r"\\(?:u\{([0-9a-fA-F]{1,6})\}|u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|(\r?\n)|(.))", re.S)


class _Text:
    def __init__(self):
        self.parts = []
        self.seen = set()
        self.remaining = MAX_TEXT_CHARS

    def add(self, value):
        if not self.remaining:
            return
        separator = bool(self.parts)
        value = " ".join(str(value).split())[:max(0, self.remaining - separator)]
        if value and value not in self.seen:
            self.parts.append(value)
            self.seen.add(value)
            self.remaining -= len(value) + separator

    def value(self):
        return " ".join(self.parts)


def _unescape(value):
    def replace(match):
        code = match[1] or match[2] or match[3]
        if code:
            number = int(code, 16)
            return chr(number) if number <= 0x10FFFF else " "
        if match[4]:
            return ""
        return {"n": " ", "r": " ", "t": " ", "b": " ", "f": " "}.get(match[5], match[5])
    value = _ESCAPE.sub(replace, value)
    # JSON/JavaScript may encode supplementary characters as surrogate pairs.
    return value.encode("utf-16", errors="surrogatepass").decode("utf-16", errors="replace")


def _javascript(source, text):
    """Collect quoted data/UI strings, excluding identifiers and comments.

    This is static extraction, not a JavaScript interpreter. Template expression
    values, computed strings and remotely loaded data cannot be reconstructed.
    """
    i, length = 0, len(source)
    while i < length and text.remaining:
        if source.startswith("//", i):
            end = source.find("\n", i + 2)
            i = length if end < 0 else end + 1
        elif source.startswith("/*", i):
            end = source.find("*/", i + 2)
            i = length if end < 0 else end + 2
        elif source[i] in "\"'`":
            quote, start = source[i], i + 1
            i += 1
            while i < length:
                if source[i] == "\\":
                    i += 2
                elif source[i] == quote:
                    value = _unescape(source[start:i])
                    if quote == "`":
                        value = re.sub(r"\$\{[^{}]*\}", " ", value)
                    text.add(value)
                    i += 1
                    break
                else:
                    i += 1
        else:
            i += 1


def _json(source, text):
    try:
        pending = [json.loads(source)]
    except (ValueError, RecursionError):
        return
    while pending and text.remaining:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend(reversed(list(value.values())))
        elif isinstance(value, list):
            pending.extend(reversed(value))
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
            text.add(value)


class _HTML(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.text = text
        self.raw_tag = ""
        self.json_script = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "style"}:
            self.raw_tag = tag
            self.json_script = attrs.get("type", "").lower() in {"application/json", "application/ld+json", "importmap"}
            return
        for key in ("alt", "title", "aria-label", "placeholder"):
            if attrs.get(key):
                self.text.add(attrs[key])
        if tag == "input" and attrs.get("type", "text").lower() not in {"hidden", "password"}:
            self.text.add(attrs.get("value", ""))

    def handle_endtag(self, tag):
        if tag == self.raw_tag:
            self.raw_tag = ""

    def handle_data(self, data):
        if self.raw_tag == "script":
            (_json if self.json_script else _javascript)(data, self.text)
        elif self.raw_tag != "style":
            self.text.add(data)


def extract_text(source, suffix):
    """Extract text without evaluating markup, scripts, links or data."""
    text = _Text()
    visit_text(source, suffix, text)
    return text.value()


def visit_text(source, suffix, text):
    """Send each authored text occurrence to a caller-provided collector."""
    suffix = suffix.lower()
    if suffix in {".html", ".htm"}:
        parser = _HTML(text)
        parser.feed(source)
        parser.close()
    elif suffix in {".js", ".mjs"}:
        _javascript(source, text)
    elif suffix == ".json":
        _json(source, text)
    elif suffix in {".txt", ".csv"}:
        text.add(source)


def _manifest(root, entry):
    """Stable, capped inventory; directory links and non-regular files are skipped."""
    info = entry.stat(follow_symlinks=False)
    files = [(entry.relative_to(root).as_posix(), info.st_size, info.st_mtime_ns, info.st_ino)] if info.st_nlink == 1 else []
    visited = 0
    for directory, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and not (Path(directory) / name).is_symlink())
        visited += len(dirs) + len(names)
        if visited > MAX_ENTRIES:
            dirs[:] = []
            break
        for name in sorted(names):
            path = Path(directory) / name
            if path == entry or name.startswith(".") or path.suffix.lower() not in TEXT_EXTENSIONS:
                continue
            try:
                info = path.stat(follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    continue
                relative = path.relative_to(root).as_posix()
            except (OSError, ValueError):
                continue
            files.append((relative, info.st_size, info.st_mtime_ns, info.st_ino))
            if len(files) >= MAX_FILES:
                dirs[:] = []
                break
        if len(files) >= MAX_FILES:
            break
    # The entry file gets first claim on the extraction budget.
    entry_name = entry.relative_to(root).as_posix()
    return tuple(sorted(files, key=lambda item: (item[0] != entry_name, item[0])))


def _read_under(root, relative, limit):
    """Open each path component without following links, including during races."""
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, directory_flags)
    try:
        parts = Path(relative).parts
        if any(part in {"", ".", ".."} for part in parts) or Path(relative).is_absolute():
            raise StoragePathError("Invalid searchable asset path.")
        for part in parts[:-1]:
            child = os.open(part, directory_flags, dir_fd=fd)
            os.close(fd)
            fd = child
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file_fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return b""
            return handle.read(limit)
    finally:
        os.close(fd)


@lru_cache(maxsize=64)
def _cached_text(root, manifest):
    text, remaining = _Text(), MAX_GAME_BYTES
    for relative, _size, _mtime, _inode in manifest:
        if remaining <= 0 or not text.remaining:
            break
        try:
            data = _read_under(root, relative, min(MAX_FILE_BYTES, remaining))
            remaining -= len(data)
            text.add(extract_text(data.decode("utf-8-sig", errors="replace"), Path(relative).suffix))
        except (OSError, ValueError, RecursionError, AssertionError):
            continue
    return text.value()


def version_text(public_id, version, *, strict=False):
    """Extract one version at ingestion/backfill; external games skip I/O."""
    if not version or version["runtime_type"] != "hosted":
        return ""
    try:
        if not version["html_path"]:
            raise StoragePathError("Hosted version has no entry file.")
        entry = resolve_under_game_version(version["html_path"], public_id, version["version_number"])
        if entry.is_symlink() or not entry.is_file():
            raise StoragePathError("Hosted entry file is unavailable.")
        root = entry.parent
        return _cached_text(str(root), _manifest(root, entry))
    except (OSError, StoragePathError, TypeError, ValueError):
        if strict:
            raise ValueError("Search indexing requires the version's accessible original entry file.") from None
        return ""


def _validation(raw):
    value = json.loads(raw or "{}")
    if not isinstance(value, dict):
        raise ValueError("Version validation metadata must be an object.")
    return value


def stored_text(raw):
    """Return persisted text, or None when an explicit backfill is needed."""
    try:
        index = _validation(raw).get(INDEX_KEY)
        if (isinstance(index, dict) and type(index.get("format")) is int
                and index["format"] == INDEX_FORMAT and isinstance(index.get("text"), str)
                and len(index["text"]) <= MAX_TEXT_CHARS):
            return index["text"]
    except (ValueError, TypeError, RecursionError):
        pass
    return None


def indexed_validation(public_id, version, validation):
    """Add derived text without altering validation fields or uploaded bytes."""
    return {**validation, INDEX_KEY: {"format": INDEX_FORMAT,
                                    "text": version_text(public_id, version, strict=True)}}


def ensure_version_index(db, public_id, version):
    """Index a missing version within the caller's transaction; never commit."""
    raw = version["validation_json"]
    if stored_text(raw) is not None:
        return False
    metadata = indexed_validation(public_id, version, _validation(raw))
    result = execute(db, "UPDATE game_versions SET validation_json=? WHERE id=? AND validation_json=?",
                     (json.dumps(metadata), version["id"], raw))
    if result.rowcount != 1:
        raise RuntimeError("Version metadata changed during search indexing; retry after review.")
    return True


def ensure_current_index(db, game_id):
    """For legacy publication/rollback, use the same current-version fallback as play."""
    row = fetchone(db, """SELECT v.*, g.public_id FROM games g
        JOIN game_versions v ON v.game_id=g.id AND v.version_number=COALESCE(
            (SELECT cv.version_number FROM game_versions cv
             WHERE cv.game_id=g.id AND cv.version_number=g.current_version),
            (SELECT MAX(lv.version_number) FROM game_versions lv WHERE lv.game_id=g.id))
        WHERE g.id=?""", (game_id,))
    return ensure_version_index(db, row["public_id"], row) if row else False


def backfill(db, *, apply=False, game_id=None):
    """Explicit operator operation for old versions; no startup/request backfill."""
    sql = "SELECT v.*, g.public_id FROM game_versions v JOIN games g ON g.id=v.game_id"
    args = ()
    if game_id is not None:
        sql += " WHERE g.id=?"
        args = (game_id,)
    rows = fetchall(db, sql + " ORDER BY v.id", args)
    report = {"versions": len(rows), "already_indexed": 0, "missing": 0,
              "updated": 0, "extracted_characters": 0}
    for row in rows:
        if stored_text(row["validation_json"]) is not None:
            report["already_indexed"] += 1
            continue
        report["missing"] += 1
        if apply:
            report["updated"] += int(ensure_version_index(db, row["public_id"], row))
        else:
            # Validate legacy metadata before planning any write. Corrupt metadata
            # is an error, never permission to replace it with an empty object.
            metadata = indexed_validation(row["public_id"], row, _validation(row["validation_json"]))
            report["extracted_characters"] += len(metadata[INDEX_KEY]["text"])
    return report
