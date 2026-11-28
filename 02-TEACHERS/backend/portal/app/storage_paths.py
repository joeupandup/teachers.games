"""Portable local-storage keys for game files.

Older releases stored absolute server paths in database rows.  v3.2 must keep
reading those rows, while new writes should store keys relative to STORAGE.
Relative keys survive a cPanel account move and can later map to Cloudflare R2
object keys without a database rewrite.

Route integration is deliberately explicit: call ``path_for_database`` before
an html/source/thumbnail path is inserted, and ``resolve_storage_path`` when it
is read.  No filesystem operation in this module follows or creates symlinks.
"""

import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

from . import config


class StoragePathError(ValueError):
    """A stored key is empty, absolute where forbidden, or escapes STORAGE."""


_ALLOWED_KINDS = frozenset({"games", "sources", "uploads", "logs", "backups"})
# Lowercase only: mixed-case ids alias on APFS/HFS and split on Linux.
_PUBLIC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,127}$")
_MAX_KEY_COMPONENT_BYTES = 255
FILE_MODE = 0o644
DIR_MODE = 0o755


def _looks_absolute(value: str) -> bool:
    return Path(value).is_absolute() or PureWindowsPath(value).is_absolute()


def _usable_legacy_root(path: Path) -> bool:
    """Reject roots that would make arbitrary absolute paths look like legacy storage."""
    resolved = Path(path).resolve()
    if len(resolved.parts) < 3:
        return False
    # If /etc/passwd sits under the configured root, the root is the filesystem
    # (or /etc itself, including macOS /etc -> /private/etc) and is unusable.
    for sentinel in (Path("/etc/passwd"), Path("/etc"), Path("/bin/sh")):
        try:
            sentinel.resolve().relative_to(resolved)
            return False
        except (ValueError, OSError):
            continue
    return True


def _allowed_roots(root, legacy_roots=None):
    roots = [Path(root or config.STORAGE).resolve()]
    configured = config.LEGACY_STORAGE_ROOTS if legacy_roots is None else legacy_roots
    roots.extend(Path(item).resolve() for item in configured if _usable_legacy_root(item))
    return tuple(dict.fromkeys(roots))


def _relative_to_any(path: Path, roots):
    for allowed in roots:
        try:
            path.relative_to(allowed)
            return True
        except ValueError:
            continue
    return False


def _reject_symlink(path: Path) -> None:
    try:
        if path.is_symlink():
            raise StoragePathError("Storage path cannot include a symbolic link.")
    except OSError as exc:
        raise StoragePathError("Storage path could not be inspected.") from exc


def _join_under(root: Path, parts) -> Path:
    current = Path(root)
    _reject_symlink(current)
    for part in parts:
        text = str(part)
        if (
            not text
            or text in {".", ".."}
            or "/" in text
            or "\\" in text
            or "%" in text
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in text)
            or len(text.encode("utf-8")) > _MAX_KEY_COMPONENT_BYTES
        ):
            raise StoragePathError("Storage path components cannot traverse.")
        current = current / text
        _reject_symlink(current)
    return current


def _reject_casefold_collision(parent: Path, name: str) -> None:
    """Refuse a sibling whose case-folded name matches (APFS alias / Linux split)."""
    parent = Path(parent)
    try:
        if not parent.is_dir() or parent.is_symlink():
            return
        names = os.listdir(parent)
    except OSError as exc:
        raise StoragePathError("Storage path could not be inspected.") from exc
    folded = name.casefold()
    for existing in names:
        if existing != name and existing.casefold() == folded:
            raise StoragePathError("Game public_id collides with an existing storage name.")


def _require_exact_dirent(path: Path) -> None:
    """Require the final component to appear verbatim in its parent listing."""
    path = Path(path)
    try:
        if not path.exists() and not path.is_symlink():
            return
        parent = path.parent
        if parent.is_symlink():
            raise StoragePathError("Storage path cannot include a symbolic link.")
        if path.name not in os.listdir(parent):
            raise StoragePathError("Storage path does not match the on-disk name.")
    except StoragePathError:
        raise
    except OSError as exc:
        raise StoragePathError("Storage path could not be inspected.") from exc


def _relative_key_has_exact_prefix(key: str, expected: tuple) -> bool:
    """True when *key* components start with *expected* exactly (not a substring)."""
    parts = PurePosixPath(key).parts
    return len(parts) > len(expected) and parts[: len(expected)] == expected


def set_storage_mode(path: Path) -> None:
    """Force 0644 files / 0755 directories so a 000 umask cannot leave world-writable objects."""
    path = Path(path)
    _reject_symlink(path)
    if path.is_dir():
        os.chmod(path, DIR_MODE)
    elif path.is_file():
        os.chmod(path, FILE_MODE)


def normalize_storage_key(value) -> str:
    """Validate and normalize a relative object key to POSIX separators."""
    original = str(value or "")
    raw = original.strip()
    if not raw:
        raise StoragePathError("Storage key cannot be empty.")
    if original != raw:
        raise StoragePathError("Storage key cannot contain leading or trailing whitespace.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise StoragePathError("Storage key cannot contain control characters.")
    if "%" in raw:
        raise StoragePathError("Storage key cannot contain percent-encoding.")
    if "\\" in raw:
        raise StoragePathError("Storage keys must use forward slashes.")
    if _looks_absolute(raw):
        raise StoragePathError("Storage key must be relative.")
    raw_parts = raw.split("/")
    if any(part == ".." for part in raw_parts):
        raise StoragePathError("Storage key cannot traverse outside STORAGE.")
    if raw.endswith("/") or any(part == "" for part in raw_parts):
        raise StoragePathError("Storage key cannot contain empty path components.")
    if any(part == "." for part in raw_parts):
        raise StoragePathError("Storage key cannot contain '.' path components.")
    key = PurePosixPath(raw)
    if not key.parts or str(key) in ("", "."):
        raise StoragePathError("Storage key cannot be empty.")
    if key.as_posix() != raw:
        raise StoragePathError("Storage key cannot collapse onto another path.")
    return key.as_posix()


def path_for_database(
    path, *, root=None, preserve_legacy_absolute=True, legacy_roots=None
) -> str:
    """Return a relative DB key for a file inside STORAGE.

    An old absolute path outside the current STORAGE root can be retained only
    when it is under an explicitly configured legacy root and
    ``preserve_legacy_absolute`` is true. New code should pass false so an
    accidental external path fails closed instead of becoming legacy data.
    """
    root_path = Path(root or config.STORAGE).resolve()
    allowed_roots = _allowed_roots(root_path, legacy_roots)
    candidate = Path(path)
    if not candidate.is_absolute():
        return normalize_storage_key(candidate.as_posix())
    _reject_symlink(candidate)
    resolved = candidate.resolve(strict=False)
    try:
        return resolved.relative_to(root_path).as_posix()
    except ValueError:
        if preserve_legacy_absolute and _relative_to_any(resolved, allowed_roots[1:]):
            return str(candidate)
        raise StoragePathError("New storage paths must be inside STORAGE.")


def resolve_storage_path(stored_value, *, root=None, legacy_roots=None) -> Path:
    """Resolve a relative key, while preserving readable legacy absolute rows."""
    raw = str(stored_value or "")
    if raw.strip() != raw:
        raise StoragePathError("Stored path cannot contain leading or trailing whitespace.")
    if not raw:
        raise StoragePathError("Stored path cannot be empty.")
    if "\x00" in raw:
        raise StoragePathError("Storage key cannot contain a NUL byte.")
    root_path = Path(root or config.STORAGE).resolve()
    if _looks_absolute(raw):
        # Compatibility only, bounded to the current/explicit former storage
        # roots so a tampered database cannot turn a download into arbitrary
        # server-file access. Symlinks are refused so a legacy row cannot
        # retarget at /etc/passwd or another STORAGE object.
        candidate = Path(raw)
        _reject_symlink(candidate)
        resolved = candidate.resolve(strict=False)
        if not _relative_to_any(resolved, _allowed_roots(root_path, legacy_roots)):
            raise StoragePathError("Legacy absolute path is outside allowed storage roots.")
        return resolved
    key = normalize_storage_key(raw)
    joined = _join_under(root_path, PurePosixPath(key).parts)
    try:
        joined.resolve(strict=False).relative_to(root_path)
    except ValueError as exc:  # protects against a root/path resolution edge
        raise StoragePathError("Stored path escapes STORAGE.") from exc
    return joined


def build_storage_key(kind: str, public_id: str, version, filename: str) -> str:
    """Build a conventional key without accepting path-bearing components."""
    kind_name = str(kind or "")
    if kind_name not in _ALLOWED_KINDS:
        raise StoragePathError("Storage kind is not an allowed Portal directory.")
    owner = safe_public_id(public_id)
    version_number = int(version)
    if version_number < 1:
        raise StoragePathError("Storage version must be at least 1.")
    components = (kind_name, owner, f"v{version_number}", filename)
    for part in components:
        text = str(part)
        if not text or text in (".", "..") or "/" in text or "\\" in text or "%" in text:
            raise StoragePathError("Storage key components cannot contain paths.")
    return normalize_storage_key("/".join(str(part) for part in components))


def safe_public_id(public_id) -> str:
    """Reject path fragments so public_id can never be used as a traversal prefix."""
    text = str(public_id or "")
    if not _PUBLIC_ID_RE.fullmatch(text) or text != text.lower():
        raise StoragePathError("Game public_id is not a valid storage component.")
    if Path(text).name != text:
        raise StoragePathError("Game public_id is not a valid storage component.")
    return text


def kind_dir(kind: str, public_id: str, *, root=None) -> Path:
    """Return STORAGE/<kind>/<public_id> after jailing both components."""
    kind_name = str(kind or "")
    if kind_name not in _ALLOWED_KINDS:
        raise StoragePathError("Storage kind is not an allowed Portal directory.")
    owner = safe_public_id(public_id)
    root_path = Path(root or config.STORAGE).resolve()
    base = (root_path / kind_name).resolve()
    try:
        base.relative_to(root_path)
    except ValueError as exc:
        raise StoragePathError("Storage kind escapes STORAGE.") from exc
    _reject_casefold_collision(base, owner)
    parent = base / owner
    _reject_symlink(parent)
    resolved = parent.resolve(strict=False)
    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise StoragePathError("Game storage path escapes its kind directory.") from exc
    if resolved == base:
        raise StoragePathError("Game storage path escapes its kind directory.")
    _require_exact_dirent(parent)
    return resolved


def game_dir(public_id: str, *, root=None) -> Path:
    return kind_dir("games", public_id, root=root)


def game_version_root(public_id: str, version, *, root=None) -> Path:
    version_number = int(version)
    if version_number < 1:
        raise StoragePathError("Storage version must be at least 1.")
    parent = game_dir(public_id, root=root)
    label = f"v{version_number}"
    _reject_casefold_collision(parent, label)
    version_dir = parent / label
    _reject_symlink(version_dir)
    resolved = version_dir.resolve(strict=False)
    try:
        resolved.relative_to(parent)
    except ValueError as exc:
        raise StoragePathError("Game version path escapes the game directory.") from exc
    _require_exact_dirent(version_dir)
    return resolved


def resolve_under_game_version(
    stored_value, public_id: str, version, *, root=None, legacy_roots=None
) -> Path:
    """Resolve a DB key and require it to sit under games/<public_id>/vN/."""
    owner = safe_public_id(public_id)
    version_number = int(version)
    if version_number < 1:
        raise StoragePathError("Storage version must be at least 1.")
    raw = str(stored_value or "")
    if not _looks_absolute(raw):
        key = normalize_storage_key(raw)
        expected = ("games", owner, f"v{version_number}")
        if not _relative_key_has_exact_prefix(key, expected):
            raise StoragePathError("Stored path is outside this game version.")
    version_root = game_version_root(owner, version_number, root=root)
    path = resolve_storage_path(stored_value, root=root, legacy_roots=legacy_roots)
    _reject_symlink(path)
    try:
        path.resolve(strict=False).relative_to(version_root.resolve())
    except ValueError as exc:
        raise StoragePathError("Stored path is outside this game version.") from exc
    return path


def resolve_under_game(
    stored_value, public_id: str, *, root=None, legacy_roots=None
) -> Path:
    """Resolve a DB key and require it to sit under games/<public_id>/."""
    owner = safe_public_id(public_id)
    raw = str(stored_value or "")
    if not _looks_absolute(raw):
        key = normalize_storage_key(raw)
        expected = ("games", owner)
        if not _relative_key_has_exact_prefix(key, expected):
            raise StoragePathError("Stored path is outside this game directory.")
    parent = game_dir(owner, root=root)
    path = resolve_storage_path(stored_value, root=root, legacy_roots=legacy_roots)
    _reject_symlink(path)
    try:
        path.resolve(strict=False).relative_to(parent.resolve())
    except ValueError as exc:
        raise StoragePathError("Stored path is outside this game directory.") from exc
    return path
