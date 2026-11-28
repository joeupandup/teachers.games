"""Request admission, anonymous budgets and credentials for classroom boards."""
import fcntl
import hashlib
import ipaddress
import secrets
import unicodedata
from contextlib import contextmanager
from datetime import timedelta

from flask import current_app, request
from itsdangerous import BadData, URLSafeTimedSerializer

from ..db import execute, fetchone, get_db
from .. import config
from .lesson_records.format import strict_parse
from .rate_limit import client_ip
from .security import iso, utcnow

SYMBOLS = "23456789abcdefghjkmnpqrstuvwxyz"
BOARD_ORIGINS = ("https://classboardgames.com", "https://www.classboardgames.com")
BOARD_PREFIX = "/api/public/v1/"
BOARD_PATHS = frozenset(BOARD_PREFIX + path for path in (
    "lessons/search", "lesson-codes/lookup", "pairings", "pairings/poll", "pairings/pack",
    "pairings/end", "pairings/save-playlist",
))
_WINDOW_LOCK = "0" * 64
_TOKEN_ACTIVITY = "lesson-token-activity"
_TOKEN_IDLE = timedelta(days=1)


def is_board_request(path, base_path=""):
    if base_path and path.startswith(base_path + "/"):
        path = path[len(base_path):]
    return path in BOARD_PATHS


def board_origin():
    origin = request.headers.get("Origin")
    allowed = current_app.config.get("LESSON_BOARD_ORIGINS", BOARD_ORIGINS)
    return origin if origin in allowed else None


def response_headers(response):
    response.vary.add("Origin")
    if origin := board_origin():
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Expose-Headers"] = "Retry-After"
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    current_app.logger.info("Lesson board %s %s", request.endpoint or "unmatched", response.status_code)
    return response


@contextmanager
def board_slot():
    directory = config.STORAGE / "logs" / "lesson-board-slots"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    for index in range(4):
        with (directory / str(index)).open("a+b") as slot:
            try:
                fcntl.flock(slot, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            yield True
            return
    yield False


def parse_board_body():
    if request.query_string:
        raise ValueError("Unexpected query")
    if (
        request.mimetype != "text/plain"
        or request.mimetype_params.get("charset", "").lower() != "utf-8"
        or request.headers.get("Content-Encoding", "identity").lower() != "identity"
    ):
        raise ValueError("Unexpected content type")
    request.max_content_length = 4096
    raw = request.stream.read(4097)
    if len(raw) > 4096:
        raise ValueError("Invalid size")
    return strict_object(raw)


def strict_object(raw):
    return strict_parse(raw, limit=4096)


def checksum(prefix, salt):
    digest = hashlib.sha256((salt + prefix).encode("ascii")).digest()
    return SYMBOLS[digest[0] % len(SYMBOLS)]


def make_code(length, salt):
    prefix = "".join(secrets.choice(SYMBOLS) for _ in range(length - 1))
    return prefix + checksum(prefix, salt)


def normalize_code(value, length, salt):
    if not isinstance(value, str) or len(value) > 64:
        return None
    value = unicodedata.normalize("NFKC", value)
    value = "".join(char for char in value if not char.isspace() and char != "-")
    if not value.isascii():
        return None
    value = value.lower()
    if len(value) != length or any(char not in SYMBOLS for char in value):
        return None
    return value if checksum(value[:-1], salt) == value[-1] else None


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _token_signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="cbg-board-budget/1")


def search_network():
    return networks()[0]


def _increment(db, action, subject, bucket, now):
    if getattr(db, "dialect_name", "sqlite") == "mysql":
        update = "ON DUPLICATE KEY UPDATE hit_count=hit_count+1,updated_at=VALUES(updated_at)"
    else:
        update = ("ON CONFLICT(action,subject_hash,bucket_start) DO UPDATE "
                  "SET hit_count=hit_count+1,updated_at=excluded.updated_at")
    execute(db, f"""INSERT INTO rate_limit_buckets
        (action,subject_hash,bucket_start,hit_count,updated_at) VALUES(?,?,?,1,?) {update}""",
            (action, subject, bucket, iso(now)))


def _window(db, action, subject, cutoff):
    return fetchone(db, """SELECT COALESCE(SUM(hit_count),0) AS hits, MIN(bucket_start) AS first
        FROM rate_limit_buckets WHERE action=? AND subject_hash=? AND bucket_start>?""",
                    (action, subject, cutoff))


def rolling_budget(action, limits, *, window):
    """Reserve one hit across subjects or return the seconds until a slot opens."""
    now = utcnow()
    epoch = int(now.timestamp())
    cutoff = epoch - window
    keys = [(digest(subject), limit) for subject, limit in limits.items()]
    with get_db() as db:
        _increment(db, action, _WINDOW_LOCK, 0, now)
        execute(db, "DELETE FROM rate_limit_buckets WHERE action=? AND bucket_start BETWEEN 1 AND ?",
                (action, cutoff))
        retry = 0
        for key, limit in keys:
            counts = _window(db, action, key, cutoff)
            if int(counts["hits"]) >= limit:
                retry = max(retry, counts["first"] - cutoff)
        if retry:
            return retry
        for key, _ in keys:
            _increment(db, action, key, epoch, now)
    return 0


def _refused_issuance(network):
    now = utcnow()
    epoch = int(now.timestamp())
    with get_db() as db:
        execute(db, "DELETE FROM rate_limit_buckets WHERE action=? AND bucket_start<=?",
                ("lesson-token-refused", epoch - 3600))
        _increment(db, "lesson-token-refused", digest(network), epoch, now)


def issue_token(network):
    if rolling_budget("lesson-token-mint", {network: 30}, window=3600):
        _refused_issuance(network)
        return None
    now = utcnow()
    # Token activity has a separate action from rate windows. Its bucket groups
    # pseudonymous leases by issuing network while the primary key finds a token.
    network_bucket = (1 << 60) + int(digest(network)[:15], 16)
    token_id = secrets.token_urlsafe(16)
    with get_db() as db:
        _increment(db, _TOKEN_ACTIVITY, _WINDOW_LOCK, 0, now)
        execute(db, "DELETE FROM rate_limit_buckets WHERE action=? AND bucket_start>0 AND updated_at<=?",
                (_TOKEN_ACTIVITY, iso(now - _TOKEN_IDLE)))
        count = fetchone(db, "SELECT COUNT(*) AS n FROM rate_limit_buckets WHERE action=? AND bucket_start=?",
                         (_TOKEN_ACTIVITY, network_bucket))
        if count["n"] < 60:
            _increment(db, _TOKEN_ACTIVITY, digest(token_id), network_bucket, now)
            return _token_signer().dumps(token_id)
    _refused_issuance(network)
    return None


def read_token(value):
    if not isinstance(value, str) or len(value) > 512:
        return None
    try:
        token_id = _token_signer().loads(value)
    except BadData:
        return None
    if not isinstance(token_id, str) or len(token_id) != 22 or not token_id.isascii():
        return None
    now = utcnow()
    key = digest(token_id)
    with get_db() as db:
        still_active = iso(now - _TOKEN_IDLE)
        execute(db, """UPDATE rate_limit_buckets SET updated_at=? WHERE action=?
            AND subject_hash=? AND bucket_start>0 AND updated_at>? AND updated_at<?""",
                (iso(now), _TOKEN_ACTIVITY, key, still_active, iso(now)))
        if not fetchone(db, """SELECT 1 FROM rate_limit_buckets
            WHERE action=? AND subject_hash=? AND bucket_start>0 AND updated_at>?""",
                        (_TOKEN_ACTIVITY, key, still_active)):
            return None
    return token_id


def search_budget(network, token):
    if token is None:
        cutoff = int(utcnow().timestamp()) - 3600
        with get_db() as db:
            refused = _window(db, "lesson-token-refused", digest(network), cutoff)["hits"]
        retry = rolling_budget("lesson-search-anon", {network: min(600, 120 + 5 * int(refused))}, window=60)
    else:
        retry = (rolling_budget("lesson-search-token-minute", {token: 60}, window=60)
                 or rolling_budget("lesson-search-token-day", {token: 2000}, window=86400))
    return retry or rolling_budget("lesson-search-miss", {network: 600, "global": 1200}, window=60)


def note_lookup(network, token):
    limits = {network: 600}
    if token is not None:
        limits[token] = 60
    action = "lesson-lookup-success"
    now = utcnow()
    epoch = int(now.timestamp())
    cutoff = epoch - 60
    alert = False
    with get_db() as db:
        _increment(db, action, _WINDOW_LOCK, 0, now)
        execute(db, "DELETE FROM rate_limit_buckets WHERE action=? AND bucket_start BETWEEN 1 AND ?",
                (action, cutoff))
        for subject, limit in limits.items():
            key = digest(subject)
            _increment(db, action, key, epoch, now)
            alert |= int(_window(db, action, key, cutoff)["hits"]) == limit + 1
    if alert:
        current_app.logger.warning("Lesson board lookup success volume exceeded the monitored limit")


def networks():
    address = ipaddress.ip_address(client_ip())
    prefix = (32, 24) if address.version == 4 else (64, 56, 48)
    return tuple(str(ipaddress.ip_network(f"{address}/{bits}", strict=False)) for bits in prefix)


def budget(action, subjects, *, limit, window, count=True):
    """Count one request in a shared, fixed window across all subject buckets."""
    epoch = int(utcnow().timestamp())
    start = epoch - epoch % window
    retry_after = window - (epoch - start)
    with get_db() as db:
        execute(
            db, "DELETE FROM rate_limit_buckets WHERE action=? AND bucket_start<?",
            (action, start - 2 * window),
        )
        for subject in sorted(subjects):
            key = hashlib.sha256(subject.encode("utf-8")).hexdigest()
            if count:
                if getattr(db, "dialect_name", "sqlite") == "mysql":
                    upsert = "ON DUPLICATE KEY UPDATE hit_count=hit_count+1"
                else:
                    upsert = "ON CONFLICT(action,subject_hash,bucket_start) DO UPDATE SET hit_count=hit_count+1"
                execute(db, f"""INSERT INTO rate_limit_buckets
                    (action, subject_hash, bucket_start, hit_count, updated_at)
                    VALUES(?,?,?,1,?) {upsert}""", (action, key, start, iso(utcnow())))
            row = fetchone(db, """SELECT hit_count FROM rate_limit_buckets
                WHERE action=? AND subject_hash=? AND bucket_start=?""", (action, key, start))
            if row and row["hit_count"] >= (limit + int(count)):
                return retry_after
    return 0


def code_miss_budget(subjects):
    """Pause failed lookups for ten minutes after the twentieth miss in a rolling window."""
    now = utcnow()
    cutoff = int(now.timestamp())
    action = "lesson-code-fail"
    keys = [hashlib.sha256(subject.encode()).hexdigest() for subject in sorted(subjects)]
    with get_db() as db:
        upsert = ("ON DUPLICATE KEY UPDATE hit_count=hit_count+1"
                  if getattr(db, "dialect_name", "sqlite") == "mysql"
                  else "ON CONFLICT(action,subject_hash,bucket_start) DO UPDATE SET hit_count=hit_count+1")
        record = f"""INSERT INTO rate_limit_buckets
            (action, subject_hash, bucket_start, hit_count, updated_at) VALUES(?,?,?,1,?) {upsert}"""
        execute(db, """DELETE FROM rate_limit_buckets WHERE action=? AND bucket_start>0
                      AND bucket_start<=?""", (action, cutoff - 600))
        for key in keys:
            execute(db, record, (action, key, 0, iso(now)))
        retry_after = 0
        for key in keys:
            hold = fetchone(db, """SELECT hit_count FROM rate_limit_buckets
                WHERE action=? AND subject_hash=? AND bucket_start=-1""", (action, key))
            if hold:
                retry_after = max(retry_after, hold["hit_count"] - cutoff)
        if retry_after:
            return retry_after
        for key in keys:
            execute(db, record, (action, key, cutoff, iso(now)))
            misses = fetchone(db, """SELECT SUM(hit_count) AS count FROM rate_limit_buckets
                WHERE action=? AND subject_hash=? AND bucket_start>?""", (action, key, cutoff - 600))
            if misses["count"] < 20:
                continue
            execute(db, """DELETE FROM rate_limit_buckets WHERE action=? AND subject_hash=?
                         AND bucket_start=-1""", (action, key))
            execute(db, """INSERT INTO rate_limit_buckets
                (action, subject_hash, bucket_start, hit_count, updated_at) VALUES(?,?,-1,?,?)""",
                (action, key, cutoff + 600, iso(now)))
    return 0
