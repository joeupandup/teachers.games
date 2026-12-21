"""Installed root-owned. Answer one request from the backup-only SSH key."""
import os
import re
import shutil
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path("/srv/teachers-games/backups")
TRACE = Path("/var/log/teachers-games-fetch.log")
FILES = {"database.sql.gz", "data.tar.gz", "short-links.map", "SHA256SUMS"}
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{6}Z")


def serve(request, output, base=BASE, trace=TRACE):
    def record(event):
        with trace.open("a", encoding="ascii") as log:
            log.write(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ ") + event + "\n")

    if request == ["list"]:
        record("visit")
        for path in sorted(base.iterdir()):
            if STAMP.fullmatch(path.name) and stat.S_ISDIR(path.lstat().st_mode):
                names = sorted(p.name for p in path.iterdir()
                               if p.name in FILES and stat.S_ISREG(p.lstat().st_mode))
                output.write((path.name + " " + (",".join(names) or "-") + "\n").encode("ascii"))
        return
    if len(request) not in (2, 3) or not STAMP.fullmatch(request[1]):
        raise ValueError
    stamp = request[1]
    if request == ["verified", stamp]:
        record("verified " + stamp)
        return
    if len(request) != 3 or request[0] != "get" or request[2] not in FILES:
        raise ValueError
    directory = os.open(base / stamp, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(request[2], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError
            shutil.copyfileobj(source, output)
    finally:
        os.close(directory)


if __name__ == "__main__":
    try:
        serve(sys.stdin.readline(128).split(), sys.stdout.buffer)
    except (OSError, ValueError):
        sys.exit(1)
