"""Filesystem operations confined to the producer's configured roots."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile

from ..publication_inventory import DIGEST, _release_path, canonical, digest
from ...storage_paths import resolve_under_game_version


class PublicationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Paths:
    public: Path
    private: Path
    control: Path

    @classmethod
    def from_settings(cls, settings, storage):
        paths = cls(*(Path(settings[name]).resolve() for name in ("public", "private", "control")))
        roots = (*vars(paths).values(), storage.resolve())
        for root in roots:
            if root == root.parent or any(root.is_relative_to(other) or other.is_relative_to(root)
                                          for other in roots if other is not root):
                raise PublicationError("Publication roots must be disjoint from one another and original storage.")
        return paths

    def prepare(self):
        for root in vars(self).values():
            root.mkdir(mode=0o700 if root != self.public else 0o755, parents=True, exist_ok=True)
        if len({root.stat().st_dev for root in vars(self).values()}) != 1:
            raise PublicationError("Publication roots must support atomic renames.")
        owner = bounded(self.private, "state/docroot.json")
        if owner.exists():
            if json.loads(owner.read_bytes()) != str(self.public):
                raise PublicationError("The private ledger names a different play origin.")
        elif any(self.public.iterdir()):
            raise PublicationError("Refusing an unregistered nonempty play origin.")
        else:
            atomic(owner, canonical(str(self.public)), private=True)


def bounded(root, relative):
    path = PurePosixPath(relative)
    if path.is_absolute() or not path.parts or str(path) != relative or ".." in path.parts:
        raise PublicationError("Invalid publication path.")
    result = root
    for part in path.parts:
        result = result / part
        if result.is_symlink():
            raise PublicationError("A publication path is a symbolic link.")
    return result


def atomic(path, data, *, private=False):
    path.parent.mkdir(mode=0o700 if private else 0o755, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            os.fchmod(output.fileno(), 0o600 if private else 0o644)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def immutable(path, data, *, private=False):
    if path.exists():
        if path.read_bytes() != data:
            raise PublicationError("An immutable publication file changed.")
    else:
        atomic(path, data, private=private)


def move_out(paths, name, *, hold=False):
    path = bounded(paths.public, name)
    if not path.exists():
        return
    root = paths.control if hold else paths.private
    destination = bounded(root, "legal-hold" if hold else "withdrawn")
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    batch = Path(tempfile.mkdtemp(prefix="move-", dir=destination))
    target = bounded(batch, name)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.rename(target)


def digest_name(value):
    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        raise PublicationError("Invalid digest in the publication ledger.")
    return value


def stage_release(paths, row, staging):
    release = digest_name(row["release_digest"])
    data = bytes(row["manifest_bytes"])
    manifest = json.loads(data)
    if (digest(data) != release or data != canonical(manifest)
            or manifest["format"] != "cbg-release-manifest/1"
            or manifest["game_id"] != row["game_id"] or manifest["version_number"] != row["version_number"]):
        raise PublicationError("The approved release manifest changed.")
    members = manifest["files"]
    names = [item["path"] for item in members]
    if (manifest["entry"] not in names or "/" in manifest["entry"] or not names
            or names != sorted(set(names), key=str.encode) or len(names) > 5000):
        raise PublicationError("The approved inventory is malformed.")
    entry = resolve_under_game_version(row["html_path"], row["public_id"], row["version_number"])
    if entry.name != manifest["entry"]:
        raise PublicationError("The frozen entry changed.")
    folder = bounded(staging, release)
    folder.mkdir()
    for item in members:
        name = item["path"]
        _release_path(name)
        source = bounded(entry.parent, name)
        known = digest_name(item["sha256"])
        if not source.is_file() or source.stat().st_size != item["bytes"]:
            raise PublicationError("An approved package file changed.")
        target = bounded(folder, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        checksum = hashlib.sha256()
        length = 0
        with source.open("rb") as opened, target.open("xb") as output:
            while chunk := opened.read(1024 * 1024):
                length += len(chunk)
                if length > item["bytes"]:
                    raise PublicationError("An approved package grew during staging.")
                output.write(chunk)
                checksum.update(chunk)
        if length != item["bytes"] or checksum.hexdigest() != known:
            raise PublicationError("An approved package file changed.")
        shutil.copystat(source, target)
    return folder


def release_present(paths, row):
    release = digest_name(row["release_digest"])
    root = bounded(paths.public, "r/" + release)
    if not root.is_dir():
        return False
    try:
        manifest = json.loads(bytes(row["manifest_bytes"]))
        expected = {member["path"]: member["bytes"] for member in manifest["files"]}
        times = json.loads(bounded(paths.private, f"manifests/{release}.times").read_bytes())
        actual = {}
        for path in root.rglob("*"):
            if path.is_symlink():
                return False
            if path.is_file():
                stat = path.stat()
                actual[path.relative_to(root).as_posix()] = stat.st_size
                if times.get(path.relative_to(root).as_posix()) != stat.st_mtime_ns:
                    return False
        return actual == expected
    except (ValueError, OSError):
        return False
