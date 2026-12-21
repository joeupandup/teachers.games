"""One screen for the first month. Never print arbitrary log fields or subprocess diagnostics."""
import argparse
from collections import Counter, deque
from datetime import datetime, timedelta
import gzip
import json
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys

if __package__:
    from .daily_copy import UTC, STAMP, parsed, verified
else:
    from daily_copy import UTC, STAMP, parsed, verified

BASE = Path("/srv/teachers-games")
TRACE = Path("/var/log/teachers-games-fetch.log")
CERT = Path("/etc/letsencrypt/live/teachersgames.org/fullchain.pem")
SERVICES = ("teachers-games", "mariadb", "nginx", "teachers-games-backup.timer")
GIB = 1024 ** 3
HOUR = timedelta(hours=1)
ERROR_TIME = "%Y/%m/%d %H:%M:%S"
ACCESS = re.compile(r'\[([^]]+)\] "[A-Z]+ ([^ "\\]+) HTTP/[0-9.]+" 404 ')
STATIC = {"/", "/about", "/privacy", "/terms", "/community-guidelines", "/robots.txt",
          "/sitemap.xml", "/favicon.ico", "/explore", "/games", "/login", "/health/ready"}
PREFIXES = {"games", "g", "teachers", "users", "static", "api", "collections", "lessons", "sitemaps"}


def masked_path(target):
    path = target.partition("?")[0].partition("#")[0]
    if path in STATIC:
        return path
    prefix = path.split("/")[1] if path.startswith("/") else ""
    return ("/" + prefix if prefix in PREFIXES else "") + "/[hidden]"


def category(line):
    text = line.lower()
    for hint, label in (("timed out", "timeout"), ("timeout", "timeout"),
                        ("permission denied", "permission"), ("no space left", "disk full"),
                        ("connection refused", "connection refused"), ("database", "database"),
                        ("traceback", "application exception"), ("upstream", "upstream")):
        if hint in text:
            return label
    return "details hidden"


def pc_status(trace, now):
    visit = receipt = stamp = None
    try:
        with trace.open(encoding="ascii") as log:
            for row in log:
                fields = row.split()
                if len(fields) not in (2, 3):
                    continue
                try:
                    time = parsed(fields[0])
                    if time > now:
                        continue
                    if fields[1:] == ["visit"] and (not visit or time > visit):
                        visit = time
                    if len(fields) == 3 and fields[1] == "verified" and parsed(fields[2]) <= time:
                        if not receipt or time >= receipt:
                            receipt, stamp = time, fields[2]
                except ValueError:
                    continue
    except (OSError, UnicodeError):
        return None, None, None
    return visit, receipt, stamp


def report(*, now, since, backups, trace, services, free, total, expires, errors, access):
    lines, warnings = [], []
    due = now.replace(hour=19, minute=0, second=0, microsecond=0)
    if now < due + HOUR:
        due -= timedelta(days=1)
    newest = None
    try:
        newest = max((p for p in backups.iterdir() if STAMP.fullmatch(p.name)), default=None)
        at = parsed(newest.name) if newest else None
        if not at or at > now or at < due:
            warnings.append("backup")
        if newest:
            ok = verified(newest)
            if not ok:
                warnings.append("checksums")
            size = sum(p.lstat().st_size for p in newest.iterdir()) if not newest.is_symlink() and newest.is_dir() else 0
            lines.append(f"Backup {newest.name}  {size} B  checksums " + ("good" if ok else "bad or incomplete"))
        else:
            lines.append("Backup missing")
    except (ValueError, OSError):
        warnings.append("backup")
        lines.append("Backup unavailable")

    visit, receipt, stamp = pc_status(trace, now)
    if (not receipt or now - receipt >= 72 * HOUR
            or (newest and stamp != newest.name and now >= due + 2 * HOUR)):
        warnings.append("PC")
    def when(value):
        return value.strftime("%Y-%m-%dT%H%M%SZ") if value else "unknown"
    lines.append(f"PC visit {when(visit)}  verified {stamp or 'none'} at {when(receipt)}")
    known = [unit for unit in (*SERVICES, "teachers-games-pictures.timer") if unit in services]
    if not services or not all(services.values()):
        warnings.append("services")
    lines.append("Services " + ("  ".join(unit + (" up" if services[unit] else " down") for unit in known)
                                or "unknown"))
    if total <= 0 or free < 5 * GIB or free * 10 < total:
        warnings.append("disk")
    days = (expires - now).days if expires else None
    if days is None or days <= 14:
        warnings.append("certificate")
    space = f"{free/GIB:.1f} GiB ({free/total:.0%})" if total > 0 else "unknown"
    lines.append(f"Free disk {space}  Certificate " + (f"{days} days left" if expires else "unknown"))

    count, recent = 0, deque(maxlen=3)
    missing = Counter()
    try:
        for line in errors:
            try:
                at = datetime.strptime(line[:19], ERROR_TIME).replace(tzinfo=UTC)
            except ValueError:
                continue
            if since <= at <= now:
                count += 1
                recent.append(f"  {at:%m-%d %H:%M:%S} {category(line)}")
    except (OSError, ValueError, EOFError, subprocess.SubprocessError):
        warnings.append("error logs unavailable")
    if count:
        warnings.append("errors")
    lines.append(f"New errors since {since:%Y-%m-%d %H:%M} UTC  {count}")
    lines.extend(recent)
    try:
        for line in access:
            match = ACCESS.search(line)
            if match:
                try:
                    at = datetime.strptime(match[1], "%d/%b/%Y:%H:%M:%S %z")
                except ValueError:
                    continue
                if since <= at <= now:
                    missing[masked_path(match[2])] += 1
    except (OSError, ValueError, EOFError):
        warnings.append("access logs unavailable")
    lines.append("404  " + ("  ".join(f"{path} ×{n}" for path, n in missing.most_common(5)) or "none"))
    lines.append("Look at " + ", ".join(dict.fromkeys(warnings)) + "." if warnings else "All well.")
    return "\n".join(lines), int(bool(warnings))


def logs(name, since):
    path = Path("/var/log/nginx") / name
    files = [path] + sorted(path.parent.glob(name + ".[0-9]*"), key=lambda p: p.stat().st_mtime, reverse=True)
    for f in reversed(files):
        if f != path and f.stat().st_mtime < since.timestamp():
            continue
        opener = gzip.open if f.suffix == ".gz" else open
        with opener(f, "rt", encoding="utf-8", errors="replace") as stream:
            yield from stream


def error_lines(since):
    for line in logs("error.log", since):
        if not re.search(r"\[(error|crit|alert|emerg)\]", line):
            continue
        # nginx records server-local wall time, access lines carry their offset.
        at = datetime.strptime(line[:19], ERROR_TIME).astimezone(UTC)
        yield at.strftime(ERROR_TIME) + line[19:]
    command = ["journalctl", "-q", "-u", "teachers-games", "--no-pager", "--since",
               "@" + str(int(since.timestamp())), "-o", "json", "--output-fields=MESSAGE,PRIORITY"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
        for row in process.stdout:
            entry = json.loads(row)
            msg = str(entry.get("MESSAGE", ""))
            if int(entry.get("PRIORITY", 6)) <= 3 or re.search(r'\b(ERROR|CRITICAL|Traceback)\b| HTTP/[\d.]+" 5\d\d ', msg):
                at = datetime.fromtimestamp(int(entry["__REALTIME_TIMESTAMP"]) / 1e6, UTC)
                yield at.strftime(ERROR_TIME) + " " + msg
        if process.wait():
            raise OSError


def command(*args):
    try:
        return subprocess.check_output(args, timeout=10, stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    now = datetime.now(UTC)
    parser.add_argument("--since", help="UTC or offset timestamp, default 24 hours ago")
    args = parser.parse_args()
    try:
        since = datetime.fromisoformat(args.since.replace("Z", "+00:00")) if args.since else now - 24 * HOUR
        if not since.tzinfo or since > now:
            raise ValueError
    except ValueError:
        parser.error("Give a past date and time including its UTC offset.")
    services = {unit: command("systemctl", "is-active", unit) == "active" for unit in SERVICES}
    optional = "teachers-games-pictures.timer"
    if command("systemctl", "is-enabled", optional) == "enabled":
        services[optional] = command("systemctl", "is-active", optional) == "active"
    expires = None
    try:
        value = command("openssl", "x509", "-in", str(CERT), "-noout", "-enddate")
        expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(value.removeprefix("notAfter=")), UTC)
    except ValueError:
        pass
    try:
        total, _, free = shutil.disk_usage(BASE)
    except OSError:
        total = free = 0
    text, code = report(now=now, since=since.astimezone(UTC), backups=BASE / "backups", trace=TRACE,
                        services=services, free=free, total=total, expires=expires,
                        errors=error_lines(since), access=logs("access.log", since))
    print(text)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit("Look at unavailable server checks.")
