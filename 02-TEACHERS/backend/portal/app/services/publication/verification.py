"""Rotate through public bytes without holding the publication lock while hashing."""
import hashlib
import json
import re
from time import monotonic

from .. import publication_queue as queue
from ..publication_inventory import canonical
from ..security import iso, utcnow
from .files import atomic, bounded, digest_name, move_out
from .locks import LockBusy, file_lock, publication_lock
from .operations import read_json

HASH_FILE = re.compile(r"[a-f0-9]{64}\.(?:webp|json)\Z")


def inventory(paths):
    for file in sorted(bounded(paths.private, "manifests").glob("*.json")):
        root = "r/" + digest_name(file.stem)
        if bounded(paths.public, root).is_dir():
            manifest = json.loads(file.read_bytes())
            for member in manifest["files"]:
                yield root + "/" + member["path"], member["sha256"], root, manifest["game_id"]
    for directory in ("c", "a", "v/1", "catalogue/v4/lessons"):
        root = bounded(paths.public, directory)
        for file in root.rglob("*"):
            if HASH_FILE.fullmatch(file.name):
                name = file.relative_to(paths.public).as_posix()
                game_id = int(file.parent.name) if directory == "c" and file.parent.name.isdecimal() else None
                yield name, file.stem, name, game_id


def identity(path):
    try:
        stat = path.stat(follow_symlinks=False)
        return (stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_size)
    except FileNotFoundError:
        return None


def hash_file(path, end, timer):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(256 * 1024), b""):
            if timer() >= end:
                return None
            sha.update(block)
    return sha.hexdigest()


def run(paths, *, seconds=20, clock=utcnow, timer=monotonic):
    paths.prepare()
    with file_lock(bounded(paths.control, "verify.lock"), 0):
        end = timer() + seconds
        checkpoint = bounded(paths.control, "verify.json")
        state = read_json(checkpoint, {"cursor": "", "last_full_pass": None, "mismatch": None})
        cursor = state["cursor"]
        state["mismatch"] = None
        targets = sorted(inventory(paths))
        for name, expected, root, game_id in targets:
            if name <= cursor:
                continue
            if timer() >= end:
                break
            path = bounded(paths.public, name)
            previous = identity(path)
            try:
                actual = hash_file(path, end, timer)
            except FileNotFoundError:
                actual = ""
            if actual is None:
                break
            if actual != expected:
                try:
                    with publication_lock(paths, "verify") as db:
                        if identity(path) == previous and bounded(paths.public, root).exists():
                            queue.write_lock(db)
                            if game_id is not None:
                                # Public pointers move on the next producer tick.
                                queue.withdraw(db, game_id, "verify_mismatch")
                            move_out(paths, root)
                            db.commit()
                            state["mismatch"] = {"path": name, "at": iso(clock())}
                except LockBusy:
                    break
            state["cursor"] = name
        else:
            state.update(cursor="", last_full_pass=iso(clock()))
        atomic(checkpoint, canonical(state), private=True)
        return state
