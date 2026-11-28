"""Read private versions and construct the exact bytes shown at listing review."""
import hashlib
from html import unescape
from io import BytesIO
import json
from pathlib import PurePosixPath
import re
import stat

from PIL import Image, ImageOps

from .upload_limits import (EXTRACTED_GAME_MAX_BYTES, EXTRACTED_GAME_MAX_FILES,
                            GAME_PACKAGE_MAX_BYTES, INDIVIDUAL_FILE_MAX_BYTES)
from ..storage_paths import StoragePathError, resolve_storage_path, resolve_under_game_version
from .publication_addresses import inspect_addresses
from .publication_terms import ContentTerms, normalized_words as _terms
from .game_validate import TEXT_SCAN_EXT, validate_html_document
from .search_text import STOP_WORDS

# D75 makes this a release decision, independent of deployment settings.
CONTENT_EXTRACTION_ENABLED = False

SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9 ._()+,=@-]*\Z")
EXECUTABLE = re.compile(r"(?:php\d*|phtml|pht|phar|phps|cgi|fcgi|pl|py|rb|sh|shtml|asp|aspx|jsp)\Z", re.I)
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
TEXT = TEXT_SCAN_EXT | {".tsv", ".license", ".licence"}
OMIT = {".csv", ".tsv", ".txt", ".md", ".map"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico"}
RTC = re.compile(r"\b(?:(?:webkit|moz)?RTCPeerConnection|RTC(?:DataChannel|SessionDescription|IceCandidate|IceTransport|DtlsTransport|SctpTransport|RtpSender|RtpReceiver|RtpTransceiver|StatsReport|EncodedAudioFrame|EncodedVideoFrame|TrackEvent|DataChannelEvent|PeerConnectionIceEvent)|MediaStreamTrackGenerator)\b", re.I)
EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", re.I)
PHONE = re.compile(r"(?<!\w)\+?\d[\d ().-]{7,}\d(?!\w)")
NAME_LIST = re.compile(r'''(?i)(?:^|[,{\n])\s*["']?(?:student.?name|first.?name|last.?name|full.?name|pupil.?name|name|姓名)["']?\s*(?=[:,\n])''')
BASE = re.compile(r"<\s*base(?:[\s/>])", re.I)


CONTACT_PATTERNS = (("email", "Possible email address", EMAIL), ("phone", "Possible phone number", PHONE))
_CONTACT_BOUNDARY = frozenset(" \t\r\n\"'`()[]{}<>:=;,.!?")


def _packed_contact_shape(text, start, end, domain):
    if any(char.islower() for char in domain) and any(char.isupper() for char in domain):
        return True
    before, after = text[max(0, start - 1):start], text[end:end + 1]
    if any(char not in _CONTACT_BOUNDARY for char in before + after):
        return True
    if before == after and before in {"'", '"', "`"}:
        return False
    # Packed text can contain realistic punctuation in isolated positions
    # and still have no surrounding prose or code words. Check only a short
    # window so reviewing a large standalone bundle stays bounded per match.
    context = text[max(0, start - 128):start] + text[end:end + 128]
    return len(context) == 256 and not any(char.isspace() for char in context)


def contact_inventory(text):
    evidence = {}
    for kind, _, pattern in CONTACT_PATTERNS:
        details = {"count": 0, "packed": 0, "first": []}
        for match in pattern.finditer(text):
            start, end = match.span()
            value = match.group()
            domain = value.rpartition("@")[2] if kind == "email" else ""
            if _packed_contact_shape(text, start, end, domain):
                details["packed"] += 1
                continue
            details["count"] += 1
            if len(details["first"]) < 3:
                previous_break = text.rfind("\n", 0, start)
                window_start = max(0, previous_break + 1, start - 24)
                window_end = min(end + 24, start + 144)
                next_break = text.find("\n", start, window_end)
                details["first"].append({
                    "line": text.count("\n", 0, start) + 1, "column": start - previous_break,
                    "value": value[:120],
                    "surroundings": text[window_start:window_end if next_break < 0 else next_break],
                })
        if details["count"] or details["packed"]:
            evidence[kind] = details
    return evidence


def contact_review_files(evidence):
    # An older inventory with a contact flag also requires a fresh acknowledgement.
    flags = {flag for _, flag, _ in CONTACT_PATTERNS}
    return sorted(item["path"] for item in evidence["files"]
                  if item["included"] and (item.get("contacts") or flags.intersection(item["flags"])))


class InventoryError(ValueError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def image_derivative(path, avatar=False):
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert("RGBA")
        if avatar:
            image = ImageOps.fit(image, (256, 256))
        else:
            image.thumbnail((1280, 720))
        output = BytesIO()
        image.save(output, "WEBP", quality=85)
        data = output.getvalue()
        if len(data) > 2_000_000:
            raise InventoryError("Picture exceeds the derivative budget.")
        return data


def _release_path(path):
    parts = PurePosixPath(path).parts
    if (len(parts) > 24 or len(path) > 768
            or any(not SEGMENT.fullmatch(part) or len(part) > 255 for part in parts)
            or any(EXECUTABLE.fullmatch(piece)
                   for part in parts[:-1] for piece in part.split("."))
            or any(EXECUTABLE.fullmatch(piece) for piece in parts[-1].split(".")[1:-1])):
        raise InventoryError("Unsupported release path.")


def _files(root, parent=""):
    for item in root.iterdir():
        mode = item.lstat().st_mode
        if stat.S_ISDIR(mode):
            relative = f"{parent}/{item.name}" if parent else item.name
            _release_path(relative)
            yield from _files(item, relative)
        elif stat.S_ISREG(mode):
            yield item
        else:
            raise InventoryError("Release contains a symbolic link or special file.")


def _image_flags(path):
    if path.suffix.lower() not in IMAGE - {".svg"}:
        return []
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            return ["Image location or device metadata"] if any(tag in exif for tag in (271, 272, 34853, 34665)) else []
    except (OSError, Image.DecompressionBombError):
        return ["Image could not be read"]


def empty_terms(game_id):
    return canonical({"format": "cbg-search-terms/1", "game_id": game_id, "terms": []})


def inspect(game, version, blocked, asset_extensions):
    version_number = version["version_number"]
    entry_path = resolve_under_game_version(version["html_path"], game["public_id"], version_number)
    root = entry_path.parent
    entry = entry_path.name
    source = version["source_zip_path"]
    try:
        source_path = resolve_storage_path(source) if source else None
    except StoragePathError:
        # Legacy uploads can keep their source archive outside the playable tree.
        source_path = None
    files = []
    inventory = []
    remote = set()
    collector = ContentTerms() if CONTENT_EXTRACTION_ENABLED else None
    invalid = set()
    byte_count = 0
    member_count = 0
    for path in _files(root):
        if path == source_path:
            inventory.append({"path": path.relative_to(root).as_posix(), "included": False,
                              "flags": ["Source archive"]})
            continue
        relative = path.relative_to(root).as_posix()
        _release_path(relative)
        suffix = path.suffix.lower()
        size = path.stat().st_size
        byte_count += size
        member_count += 1
        if (member_count > EXTRACTED_GAME_MAX_FILES or byte_count > EXTRACTED_GAME_MAX_BYTES or
                size > GAME_PACKAGE_MAX_BYTES):
            raise InventoryError("Release exceeds the package limits.")
        included = ((suffix in asset_extensions and suffix not in OMIT)
                    or (not suffix and path.name.lower() in {"license", "licence", "readme"}))
        data = path.read_bytes()
        if len(data) != size:
            raise InventoryError("Release file changed during inspection.")
        row = {"path": relative, "bytes": len(data), "sha256": digest(data), "included": included,
               "flags": _image_flags(path)}
        inventory.append(row)
        if row["sha256"] in blocked:
            row["flags"].append("Matches a blocked file")
        if suffix == ".map":
            row["flags"].append("Source map")
        if suffix in TEXT or not suffix:
            text = data.decode("utf-8", errors="replace")
            contacts = contact_inventory(text)
            if contacts:
                row["contacts"] = contacts
                row["flags"].extend(flag for kind, flag, _ in CONTACT_PATTERNS if contacts.get(kind, {}).get("count"))
            if suffix in {".csv", ".tsv", ".json"} and NAME_LIST.search(text):
                row["flags"].append("Possible name list")
            if included:
                origins, named = inspect_addresses(text, suffix, relative)
                if origins:
                    row["flags"].append("Remote references")
                    remote.update(origins)
                if named:
                    row["named_addresses"] = named
                scanned = unescape(text)
                if RTC.search(scanned):
                    row["flags"].append("WebRTC interface")
                    invalid.add("WebRTC interface")
                if suffix in {".html", ".htm"} and (BASE.search(text) or not validate_html_document(text)["ok"]):
                    row["flags"].append("Document validation failed")
                    invalid.add("Document validation failed")
                if collector is not None:
                    collector.visit(text, suffix, entry=relative == entry)
        if included:
            files.append({key: row[key] for key in ("path", "bytes", "sha256")})
    if not any(row["path"] == entry for row in files) or entry_path.suffix.lower() not in {".html", ".htm"}:
        raise InventoryError("The release has no publishable entry.")
    if member_count > 1 and any(row["bytes"] > INDIVIDUAL_FILE_MAX_BYTES for row in files):
        raise InventoryError("Release exceeds the per-file limit.")
    if remote:
        invalid.add("Remote references")
    # Check entry references without retaining a second copy of the whole tree.
    entry_text = entry_path.read_text(encoding="utf-8", errors="replace")
    for row in inventory:
        if row["path"] != entry and PurePosixPath(row["path"]).name not in entry_text:
            row["flags"].append("No direct entry reference")
    terms = []
    if collector is not None:
        counts = collector.result()
        ranked = sorted(counts.keys() - STOP_WORDS, key=lambda token: (-counts[token], token.encode()))
        terms = sorted(ranked[:32], key=str.encode)
    manifest = {"format": "cbg-release-manifest/1", "game_id": game["id"],
                "version_number": version_number, "entry": entry,
                "files": sorted(files, key=lambda row: row["path"].encode())}
    return manifest, sorted(inventory, key=lambda row: row["path"].encode()), terms, sorted(remote), sorted(invalid)
