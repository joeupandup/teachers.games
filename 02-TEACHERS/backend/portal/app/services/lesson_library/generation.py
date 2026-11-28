"""Verified immutable public search generations and bounded row hydration."""
from array import array
from collections import Counter
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
import fcntl
from hashlib import file_digest, sha256
import json
import mmap
import os
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Lock

from . import lexicon, snorm
from .engine import Library, MAX_CANDIDATES
from .postings import Postings
from .profile import Profile
from .search_index import SearchIndex

FORMAT = "cbg-lesson-search-index/1"
MAX_ROW = 160 * 1024
MAX_ROWS = 250_000
MAX_MANIFEST = 64 * 1024 * 1024
NAMES = ("rows.bin", "postings.bin")
SET_FIELDS = ("grades", "levels", "fits", "native_games", "lines")
SCALARS = ("title", "subject", "taught_in", "meanings_in", "fits_count", "item_count", "chip_types",
           "signals", "align", "owner", "owner_kind", "proven", "dl", "title_variety", "tf")
CARD_FIELDS = ("summary", "declared", "reviewed", "board_counts")


class SearchUnavailable(RuntimeError):
    """No complete generation could be opened."""


@dataclass(frozen=True)
class Generation:
    sequence: int
    epoch: int
    library: Library
    versions: dict
    projections: dict


def _write(stream, value):
    stream.write(_json(value))


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _file_info(path):
    with path.open("rb") as source:
        return {"bytes": os.fstat(source.fileno()).st_size, "sha256": file_digest(source, "sha256").hexdigest()}


def _flush(stream):
    stream.flush()
    os.fsync(stream.fileno())


def _sync_directory(path):
    directory = os.open(path, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _tuple_key(node):
    return tuple(_tuple_key(member) if isinstance(member, list) else member for member in node)


def _profile_record(profile):
    value = {key: getattr(profile, key) for key in SCALARS}
    value.update({key: sorted(getattr(profile, key)) for key in SET_FIELDS if key != "lines"})
    value["lines"] = sorted(sha256(line.encode()).hexdigest() for line in profile.lines)
    value["facets"] = [[key, strength] for key, strength in profile.facets.items()]
    value["title_concepts"] = sorted(profile.title_concepts)
    value["card"] = {key: profile.chip[key] for key in CARD_FIELDS if key in profile.chip}
    return value


class _Records(Mapping):
    def __init__(self, directory, data, *, cached=False):
        self.directory = directory
        self.data = data
        self.cache = {} if cached else None

    def __len__(self):
        return len(self.directory)

    def __iter__(self):
        return iter(self.directory)

    def __getitem__(self, key):
        if self.cache is not None and key in self.cache:
            return self.cache[key]
        offset, size = self.directory[key]
        value = json.loads(self.data[offset:offset + size])
        profile = Profile.__new__(Profile)
        profile.id = key
        profile.chip = value["card"]
        profile.facets = {tuple(facet): tuple(strength) for facet, strength in value["facets"]}
        profile.title_concepts = set(map(tuple, value["title_concepts"]))
        for field in SCALARS:
            setattr(profile, field, value[field])
        for field in SET_FIELDS:
            setattr(profile, field, set(value[field]))
        profile.cols = {field: set(terms) for field, terms in profile.tf.items()}
        if self.cache is not None and len(self.cache) < MAX_CANDIDATES:
            self.cache[key] = profile
        return profile

    def for_request(self):
        return _Records(self.directory, self.data, cached=True)


class _Masks(Mapping):
    def __init__(self, directory, data):
        self.directory = directory
        self.data = data

    def __len__(self):
        return len(self.directory)

    def __iter__(self):
        return iter(self.directory)

    def __getitem__(self, key):
        kind, offset, size = self.directory[key]
        encoded = self.data[offset:offset + size]
        if kind == "dense":
            return int.from_bytes(encoded, "little")
        mask = array("I")
        mask.frombytes(encoded)
        if sys.byteorder != "little":
            mask.byteswap()
        return mask


def _write_rows(path, rows, library):
    directory = []
    with path.open("wb") as stream:
        for row in rows:
            key = row["id"]
            start = stream.tell()
            _write(stream, _profile_record(library.by_id[key]))
            size = stream.tell() - start
            if size > MAX_ROW:
                raise ValueError("A projected lesson exceeds the search row limit.")
            projection = row.get("projection_hash") or sha256(_json(row["content"])).hexdigest()
            directory.append([key, row["version"], projection, start, size])
        _flush(stream)
    return directory


def _write_masks(path, masks):
    directory = []
    with path.open("wb") as stream:
        for key, posting in masks.items():
            if isinstance(posting, array):
                kind = "sparse"
                if sys.byteorder != "little":
                    posting = posting[:]
                    posting.byteswap()
                payload = posting.tobytes()
            else:
                kind = "dense"
                payload = posting.to_bytes((posting.bit_length() + 7) // 8, "little")
            directory.append([key, kind, stream.tell(), len(payload)])
            stream.write(payload)
        _flush(stream)
    return directory


def _open_data(path, expected):
    with path.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        if size != expected["bytes"] or size < 0:
            raise ValueError("Search file length changed.")
        data = mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) if size else b""
    if sha256(data).hexdigest() != expected["sha256"]:
        if isinstance(data, mmap.mmap):
            data.close()
        raise ValueError("Search file digest changed.")
    return data


def _bounded_slice(offset, size, previous, bound):
    if type(offset) is not int or type(size) is not int or offset != previous or size < 1 or offset + size > bound:
        raise ValueError("Invalid search file slice.")
    return offset + size


def _read(directory, *, expected_sequence=None, expected_digest=None):
    with (directory / "manifest.json").open("rb") as source:
        raw = source.read(MAX_MANIFEST + 1)
    if len(raw) > MAX_MANIFEST or expected_digest and sha256(raw).hexdigest() != expected_digest:
        raise ValueError("Search manifest could not be verified.")
    manifest = json.loads(raw)
    if manifest["format"] != FORMAT or (expected_sequence is not None and manifest["sequence"] != expected_sequence):
        raise ValueError("Unknown search generation.")
    versions, hashes, rows, masks = {}, {}, {}, {}
    if len(manifest["rows"]) > MAX_ROWS or set(manifest["files"]) != set(NAMES):
        raise ValueError("Invalid search generation limits.")
    rows_file = _open_data(directory / NAMES[0], manifest["files"][NAMES[0]])
    posts_file = _open_data(directory / NAMES[1], manifest["files"][NAMES[1]])
    prior_id, end = "", 0
    for key, version, digest, offset, size in manifest["rows"]:
        if not isinstance(key, str) or key <= prior_id or type(version) is not int or version < 1 or size > MAX_ROW:
            raise ValueError("Invalid search row directory.")
        end = _bounded_slice(offset, size, end, len(rows_file))
        rows[key], versions[key], hashes[key], prior_id = (offset, size), version, digest, key
    if end != len(rows_file):
        raise ValueError("Unclaimed search row bytes.")
    end = 0
    for key, kind, offset, size in manifest["postings"]:
        end = _bounded_slice(offset, size, end, len(posts_file))
        key = _tuple_key(key)
        if not key or not isinstance(key[0], str) or key in masks or kind not in {"dense", "sparse"}:
            raise ValueError("Invalid search posting directory.")
        if kind == "sparse":
            values = array("I")
            values.frombytes(posts_file[offset:end])
            if sys.byteorder != "little":
                values.byteswap()
            if values[-1] >= len(rows) or any(left >= right for left, right in zip(values, values[1:])):
                raise ValueError("Invalid sparse ordinal.")
        elif size > (len(rows) + 7) // 8 or (size - 1) * 8 + posts_file[end - 1].bit_length() > len(rows):
            raise ValueError("Invalid dense ordinal.")
        masks[key] = kind, offset, size
    if end != len(posts_file):
        raise ValueError("Unclaimed search posting bytes.")
    library = Library.__new__(Library)
    library.by_id = _Records(rows, rows_file)
    library.search_index = SearchIndex(library, saved_postings=Postings(_Masks(masks, posts_file)))
    library.today = date.fromisoformat(manifest["as_of"])
    library.max_candidates = library.indexed_threshold = MAX_CANDIDATES
    library.n_docs = max(1, len(rows))
    for name in ("avgdl", "max_merits", "max_plays", "vocab"):
        setattr(library, name, manifest[name])
    library.df = Counter(manifest["df"])
    library.speller = snorm.Speller(library.vocab)
    return Generation(manifest["sequence"], manifest["epoch"], library, versions, hashes)


class GenerationStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / "active"
        self._lock = Lock()
        self._snapshot = self._identity = None

    def open(self, sequence=None, digest=None):
        """Open the database-selected generation. The file selector supports standalone replay."""
        try:
            if sequence is None:
                sequence, digest = self.path.read_text(encoding="ascii").split()
                sequence = int(sequence)
            if type(sequence) is not int or sequence < 1:
                raise ValueError("Invalid search generation number.")
            with self._lock:
                if self._identity != (sequence, digest):
                    snapshot = _read(self.directory / str(sequence), expected_sequence=sequence, expected_digest=digest)
                    self._snapshot, self._identity = snapshot, (sequence, digest)
                return self._snapshot
        except (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError) as error:
            raise SearchUnavailable("The lesson library is refreshing.") from error

    def info(self, sequence):
        directory = self.directory / str(sequence)
        digest = _file_info(directory / "manifest.json")
        return digest["sha256"], digest["bytes"] + sum((directory / name).stat().st_size for name in NAMES)

    def publish(self, projections, *, sequence, epoch, as_of=None, select=True):
        if type(sequence) is not int or sequence < 1 or type(epoch) is not int or epoch < 0:
            raise ValueError("Invalid search generation number.")
        as_of = as_of or date.today()
        rows = sorted((row for row in projections if row["library"]["listed"] is True), key=lambda row: row["id"])
        if len(rows) > MAX_ROWS or len({row["id"] for row in rows}) != len(rows):
            raise ValueError("Invalid public lesson directory.")
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        pending = Path(tempfile.mkdtemp(prefix=".lesson-search-", dir=self.directory))
        try:
            library = Library({"chips": rows}, today=as_of)
            manifest = {"format": FORMAT, "sequence": sequence, "epoch": epoch, "as_of": as_of.isoformat(),
                        "taxonomy": sha256(_json(lexicon.TAX)).hexdigest(), "normalizer": "cbg-search-norm/3",
                        **{name: getattr(library, name) for name in ("avgdl", "max_merits", "max_plays", "df", "vocab")}}
            manifest["rows"] = _write_rows(pending / NAMES[0], rows, library)
            manifest["postings"] = _write_masks(pending / NAMES[1], library.search_index.post.masks)
            manifest["files"] = {name: _file_info(pending / name) for name in NAMES}
            with (pending / "manifest.json").open("wb") as stream:
                _write(stream, manifest)
                _flush(stream)
            _sync_directory(pending)
            _read(pending, expected_sequence=sequence)
            with (self.directory / "publish.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                target = self.directory / str(sequence)
                if target.exists():
                    return False
                if select:
                    try:
                        old = self.open()
                        if (old.epoch, old.sequence) >= (epoch, sequence):
                            return False
                    except SearchUnavailable:
                        pass
                os.replace(pending, target)
                _sync_directory(self.directory)
                if select:
                    self.select(sequence)
                return True
        finally:
            if pending.exists():
                shutil.rmtree(pending)

    def select(self, sequence):
        """Record the verified selection for the standalone gate."""
        digest, _ = self.info(sequence)
        with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=self.directory, delete=False) as pointer:
            path = Path(pointer.name)
            pointer.write(f"{sequence} {digest}\n")
            _flush(pointer)
        try:
            os.replace(path, self.path)
            _sync_directory(self.directory)
        finally:
            path.unlink(missing_ok=True)
