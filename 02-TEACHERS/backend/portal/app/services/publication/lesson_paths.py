"""Bind public Lesson bytes to existing private delivery ownership receipts."""
import json
import re

from ...db import fetchall
from ..publication_inventory import digest
from .files import PublicationError, atomic, bounded

PUBLIC_LESSON = re.compile(r"(?:catalogue/v4/lessons|v/1)/[a-f0-9]{64}\.json\Z")
HANDLE = re.compile(r"[a-z][a-z0-9_]{2,29}\Z")
CODE = re.compile(r"[2-9a-hjkmnp-z]{9}\Z")
KEY = re.compile(r"l[a-f0-9]{20}\Z")


def register(paths, db, name, blob, share_id=None, *, codes=None):
    """Write the sidecar before exposing bytes from a sealed share."""
    if not PUBLIC_LESSON.fullmatch(name) or name.rsplit("/", 1)[-1] != digest(blob) + ".json":
        raise PublicationError("Invalid public Lesson path.")
    if share_id is None:
        share_id = json.loads(blob)["share"]["id"]
    owners = fetchall(db, """SELECT DISTINCT u.username,s.lesson_key,c.code FROM lesson_seal_log s
        JOIN users u ON u.id=s.owner_id LEFT JOIN lesson_codes c ON c.lesson_id=s.lesson_id
        WHERE s.share_id=? AND (c.revoked_on IS NULL OR c.code IS NULL)""", (share_id,))
    # A revoked code can coexist with an active shelf share.
    if not owners:
        owners = fetchall(db, """SELECT DISTINCT u.username,s.lesson_key,NULL AS code FROM lesson_seal_log s
            JOIN users u ON u.id=s.owner_id WHERE s.share_id=?""", (share_id,))
    rows = set()
    for row in owners:
        handle, code = row["username"].lower(), row["code"] or "-"
        if codes is not None and code not in codes:
            code = "-"
        if not HANDLE.fullmatch(handle) or (code != "-" and not CODE.fullmatch(code)):
            raise PublicationError("Invalid private Lesson ownership receipt.")
        rows.add(f"{code}\t{handle}\t{name}\n")
        if KEY.fullmatch(row["lesson_key"]):
            rows.add(f"{row['lesson_key']}\t{handle}\t{name}\n")
    if not rows:
        raise PublicationError("Public Lesson has no private ownership receipt.")
    path = bounded(paths.private, "lessons/" + digest(blob) + ".paths")
    previous = path.read_text() if path.exists() else ""
    rows.update(previous.splitlines(keepends=True))
    merged = "".join(sorted(rows))
    if merged != previous:
        atomic(path, merged.encode(), private=True)


def register_code(paths, handle, code):
    handle = handle.lower()
    if not HANDLE.fullmatch(handle) or not CODE.fullmatch(code):
        raise PublicationError("Invalid private Lesson code receipt.")
    path = bounded(paths.private, "lessons/code-" + digest(code.encode()) + ".paths")
    atomic(path, f"{code}\t{handle}\t-\n".encode(), private=True)


def matching(paths, *, handle=None, code=None):
    for sidecar in bounded(paths.private, "lessons").glob("*.paths"):
        for line in bounded(sidecar.parent, sidecar.name).read_text().splitlines():
            recorded_code, owner, public = line.split("\t")
            if PUBLIC_LESSON.fullmatch(public) and ((handle and owner == handle.lower()) or (code and recorded_code == code)):
                yield public
