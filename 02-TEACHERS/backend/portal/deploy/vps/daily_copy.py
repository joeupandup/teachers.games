"""Fetch the site's completed backups. Python 3.9+, standard library and OpenSSH."""
import argparse
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

FORMAT = "%Y-%m-%dT%H%M%SZ"
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{6}Z")
REQUIRED = {"database.sql.gz", "data.tar.gz"}
FILES = REQUIRED | {"short-links.map"}
SUMS = "SHA256SUMS"
UTC = timezone.utc
FAIL = (OSError, ValueError, subprocess.SubprocessError)


def parsed(stamp):
    if not STAMP.fullmatch(stamp):
        raise ValueError
    return datetime.strptime(stamp, FORMAT).replace(tzinfo=UTC)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verified(folder):
    try:
        if not stat.S_ISDIR(folder.lstat().st_mode):
            return False
        actual = set()
        for p in folder.iterdir():
            if not stat.S_ISREG(p.lstat().st_mode) or p.stat().st_size == 0:
                return False
            actual.add(p.name)
        sums = folder / SUMS
        if sums.stat().st_size > 512:
            return False
        wanted = {}
        for line in sums.read_text("ascii").splitlines():
            match = re.fullmatch(r"([a-f0-9]{64})  ([a-z.-]+)", line)
            if not match or match[2] not in FILES or match[2] in wanted:
                return False
            wanted[match[2]] = match[1]
        return (REQUIRED <= wanted.keys() and actual == set(wanted) | {SUMS}
                and all(digest(folder / name) == value for name, value in wanted.items()))
    except FAIL:
        return False


def private(path):
    if path.resolve() != path.absolute() or any(
            word in part.lower() for part in path.parts
            for word in ("onedrive", "dropbox", "icloud", "google drive", "cloudstorage", "mobile documents")):
        raise ValueError
    path.mkdir(mode=0o700, exist_ok=True)
    if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise ValueError
    return path


class SSH:
    def __init__(self, host, root):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host):
            raise ValueError
        self.command = ["ssh", "-T", "-F", "/dev/null", "-i", str(root / "pc"),
                        "-oBatchMode=yes", "-oIdentitiesOnly=yes", "-oStrictHostKeyChecking=yes",
                        "-oServerAliveInterval=30", "-oServerAliveCountMax=3", "-oConnectTimeout=20",
                        "tg-copy@" + host]

    def request(self, line, output=subprocess.PIPE):
        return subprocess.run(self.command, input=(line + "\n").encode("ascii"), stdout=output,
                              stderr=subprocess.DEVNULL, timeout=3600, check=True).stdout


def notify():
    text = "Teachers.games has no verified backup from the last three days. Check the PC copy log."
    if sys.platform == "darwin":
        subprocess.run(["osascript", "-e", 'display notification "' + text + '" with title "Teachers.games"'],
                       check=True)
    else:
        subprocess.run(["notify-send", "-u", "critical", "Teachers.games", text], check=True)


def fetch(root, remote, now, alert=notify):
    good, failed, added = [], [], 0
    for folder in sorted(root.iterdir()):
        if STAMP.fullmatch(folder.name):
            try:
                if parsed(folder.name) <= now and verified(folder):
                    good.append(folder.name)
                    continue
            except ValueError:
                pass
            failed.append("local-" + folder.name)
    try:
        rows = remote.request("list").decode("ascii").splitlines()
        if not rows:
            failed.append("empty")
        for row in rows:
            stamp, names = row.split()
            if parsed(stamp) > now:
                raise ValueError
            if stamp in good:
                continue
            try:
                files = set(names.split(","))
                stage = Path(tempfile.mkdtemp(prefix="aside-" + stamp + "-", dir=root))
                if not REQUIRED | {SUMS} <= files <= FILES | {SUMS}:
                    raise ValueError
                for name in sorted(files):
                    with (stage / name).open("xb") as out:
                        remote.request("get " + stamp + " " + name, out)
                if not verified(stage):
                    raise ValueError
                dest = root / stamp
                if dest.exists() or dest.is_symlink():
                    dest.rename(stage.with_name("damaged-" + stage.name))
                stage.rename(dest)
                good.append(stamp)
                added += 1
            except FAIL:
                failed.append(stamp)
        good.sort()
        if good:
            remote.request("verified " + good[-1])
        if not failed:
            for old in good[:-30]:
                shutil.rmtree(root / old)
            good = good[-30:]
    except FAIL:
        failed.append("connection")
    newest = max(good, default=None)
    stale = not newest or now - parsed(newest) > timedelta(days=3)
    if stale:
        failed.append("stale")
        marker = root / "last-alert"
        day = now.astimezone().date().isoformat()
        try:
            if not marker.exists() or marker.read_text() != day:
                alert()
                marker.write_text(day)
        except FAIL:
            failed.append("notification")
    status = ",".join(failed) or "ok"
    with (root / "copy.log").open("a", encoding="ascii") as log:
        log.write(f"{now:{FORMAT}} added={added} good={len(good)} newest={newest or '-'} {status}\n")
    return dict(added=added, good=len(good), failed=bool(failed), alert=stale)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        root = private(Path.home() / "TeachersGamesBackups")
        with (root / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return int(fetch(root, SSH(args.server, root), datetime.now(UTC))["failed"])
    except FAIL:
        print("Check the private PC folder, server name and running jobs.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
