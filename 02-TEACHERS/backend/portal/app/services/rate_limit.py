"""Persistent database rate limiting (IP + optional account/email key).

Client IP selection:
- Default: request.remote_addr only (ignores client-controlled headers).
- Optional: when TRUST_PROXY=1 AND REMOTE_ADDR is in TRUSTED_PROXY_IPS
  (IP or CIDR allowlist), walk X-Forwarded-For from the trusted edge inward
  and use the nearest untrusted hop.

Do not set TRUST_PROXY=1 merely because the app runs under Passenger.
"""
import ipaddress
import hashlib
from ..db import get_db, fetchone, execute
from .security import iso, utcnow
from .. import config


def _addr_is_trusted_proxy(remote: str) -> bool:
    if not remote or not config.TRUSTED_PROXY_NETWORKS:
        return False
    try:
        addr = ipaddress.ip_address(remote)
    except ValueError:
        return False
    for item in config.TRUSTED_PROXY_NETWORKS:
        if isinstance(item, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
            if addr in item:
                return True
        else:
            if addr == item:
                return True
    return False


def client_ip() -> str:
    """Return client IP used for rate limiting."""
    from flask import request

    remote = (request.remote_addr or "0.0.0.0").strip()
    if not config.TRUST_PROXY:
        return remote
    if not _addr_is_trusted_proxy(remote):
        return remote

    xff = (request.headers.get("X-Forwarded-For") or "").strip()
    if not xff:
        return remote

    # A trusted reverse proxy normally appends the address it received the
    # request from. Walking from right to left prevents a visitor from choosing
    # an arbitrary left-most value in a pre-existing XFF header. Stop at the
    # first address that is not one of our explicitly trusted proxy networks.
    chain = []
    for raw in xff.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            chain.append(str(ipaddress.ip_address(raw)))
        except ValueError:
            # A malformed forwarding chain is not trustworthy.
            return remote

    for hop in reversed(chain):
        if not _addr_is_trusted_proxy(hop):
            return hop
    return remote


def check_rate_limit(action: str, *, key: str = "", limit: int = 10, window_seconds: int = None,
                     key_limit: int = None):
    """
    Returns (allowed: bool, retry_after_seconds: int).
    Atomically counts fixed-window buckets for (action, ip) and optionally
    (action, key). Subject values are hashed before storage.
    The address may make ``limit`` tries and the key ``key_limit``, by default
    half as many (at least 3). A caller whose keys share addresses (a school's
    teachers behind one connection) passes its own per-key number with a
    larger address limit, so one address can serve several keys. For such a
    caller the key is counted first, and a try its key refuses never reaches
    the address counter: one teacher's refused tries cannot use up the room
    her colleagues share. Without ``key_limit`` (sign-in and the rest) every
    try counts against the address, refused or not, as before.
    """
    window = max(
        1,
        int(window_seconds if window_seconds is not None else config.RATE_WINDOW_SECONDS),
    )
    limit = max(1, int(limit))
    action = str(action)[:64]
    ip = client_ip()
    now = utcnow()
    epoch = int(now.timestamp())
    bucket_start = epoch - (epoch % window)
    # Do not retain raw IP addresses, emails, or usernames in counters. A
    # type prefix prevents the same text from aliasing across subject classes.
    ip_subject = hashlib.sha256(f"ip\0{ip}".encode("utf-8")).hexdigest()
    key_value = str(key).strip().lower()
    key_subject = (
        hashlib.sha256(f"key\0{key_value}".encode("utf-8")).hexdigest()
        if key_value else ""
    )

    def increment(db, subject_hash):
        if getattr(db, "dialect_name", "sqlite") == "mysql":
            execute(
                db,
                """INSERT INTO rate_limit_buckets(action,subject_hash,bucket_start,hit_count,updated_at)
                   VALUES (?,?,?,?,?)
                   ON DUPLICATE KEY UPDATE
                     hit_count = hit_count + 1, updated_at = VALUES(updated_at)""",
                (action, subject_hash, bucket_start, 1, iso(now)),
            )
        else:
            execute(
                db,
                """INSERT INTO rate_limit_buckets(action,subject_hash,bucket_start,hit_count,updated_at)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(action,subject_hash,bucket_start) DO UPDATE SET
                     hit_count = rate_limit_buckets.hit_count + 1,
                     updated_at = excluded.updated_at""",
                (action, subject_hash, bucket_start, 1, iso(now)),
            )
        return fetchone(
            db,
            """SELECT hit_count FROM rate_limit_buckets
               WHERE action = ? AND subject_hash = ? AND bucket_start = ?""",
            (action, subject_hash, bucket_start),
        )["hit_count"]

    own_key_limit = key_limit is not None
    key_limit = max(3, limit // 2) if key_limit is None else max(1, int(key_limit))
    with get_db() as db:
        # Indexed pruning keeps the bounded counter table from growing forever.
        execute(
            db,
            "DELETE FROM rate_limit_buckets WHERE action = ? AND bucket_start < ?",
            (action, bucket_start - (window * 2)),
        )
        if own_key_limit and key_subject:
            key_count = increment(db, key_subject)
            # Over its own number: refused here, and the shared address is not charged.
            ip_count = increment(db, ip_subject) if key_count <= key_limit else 0
        else:
            ip_count = increment(db, ip_subject)
            key_count = increment(db, key_subject) if key_subject else 0

    allowed = ip_count <= limit and (not key_subject or key_count <= key_limit)
    return allowed, 0 if allowed else max(1, window - (epoch % window))
