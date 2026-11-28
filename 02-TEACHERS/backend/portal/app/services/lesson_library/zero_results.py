"""Weekly search feedback with a three-network disclosure threshold."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import re
import unicodedata

from ...db import fetchone
from ..cartridges import _contact, _probe
from ..lesson_records.check import names
from . import concepts, endict, snorm

_KINDS = {"zero", "low", "unknown", "fixed", "pill_off", "dym"}
_LATIN = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)*")
_INDIVIDUAL_CUE = re.compile(r"\b(?:mr|mrs|ms|miss|teacher)\.?\s+[A-Za-z-]+", re.IGNORECASE)


def redact(query):
    """Keep known lesson words and categories; drop personal details before storing a digest."""
    if not isinstance(query, str):
        return None
    query = unicodedata.normalize("NFKC", query[:100])
    if _contact(_probe(query)) or re.search(r"@|https?\b|\bemail\b", query, re.IGNORECASE):
        return None
    query = _INDIVIDUAL_CUE.sub(" ", query)
    for hit in names({"title": query}):
        query = re.sub(re.escape(hit), " ", query, flags=re.IGNORECASE)
    forbidden = endict.NAMES
    tokens = snorm.ctoks(query)
    kept = []
    for token in tokens:
        if _LATIN.fullmatch(token):
            if token not in forbidden and (token in concepts.D.vocab_words or token in endict.COMMON
                                          or token in {"homework", "worksheet", "worksheets"}):
                kept.append(token)
    # Keep known complete Mandarin category words. Individual Han characters can be name fragments.
    han_runs = re.findall(r"[\u3400-\u9fff]+", snorm.normalize(query))
    for run in han_runs:
        candidate = tuple(run)
        if len(run) >= 2 and (candidate in concepts.D.forms or candidate in concepts.D.han_words):
            kept.append(run)
    return " ".join(kept) or None


def _network(address):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return str(ipaddress.ip_network((ip, 24 if ip.version == 4 else 64), strict=False))


def _hash(secret, *parts):
    return hmac.new(secret, "\0".join(parts).encode("utf-8"), hashlib.sha256).hexdigest()


def record(db, *, query, address, key, kind="zero", now=None):
    """Aggregate one network's contribution. Callers use the portal's trusted client address."""
    visible, network = redact(query), _network(address)
    if kind not in _KINDS or not visible or not network:
        return False
    now = now or datetime.now(timezone.utc)
    week = now.strftime("%G-W%V")
    key = key.encode("utf-8") if isinstance(key, str) else key
    query_hash = _hash(key, "lesson-search-query", week, kind, visible)
    net_hash = _hash(key, "lesson-search-network", week, network)
    mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
    db.execute("""INSERT OR IGNORE INTO search_zero_seen(week,query_hash,net_hash,kind)
                            VALUES (?,?,?,?)""", (week, query_hash, net_hash, kind))
    row = fetchone(db, """SELECT COUNT(*) AS count FROM search_zero_seen
                          WHERE week=? AND query_hash=? AND kind=?""", (week, query_hash, kind))
    if row["count"] < 3:
        return False
    clause = ("ON DUPLICATE KEY UPDATE nets=GREATEST(nets,VALUES(nets)),hits=hits+1" if mysql else
              "ON CONFLICT(week,query_norm,kind) DO UPDATE SET nets=MAX(nets,excluded.nets),hits=hits+1")
    db.execute("""INSERT INTO search_zero_weekly(week,query_norm,kind,nets,hits)
                  VALUES (?,?,?,?,1) """ + clause, (week, visible, kind, row["count"]))
    return True


def prune(db, *, now=None):
    now = now or datetime.now(timezone.utc)
    db.execute("DELETE FROM search_zero_seen WHERE week < ?", ((now - timedelta(days=14)).strftime("%G-W%V"),))
    db.execute("DELETE FROM search_zero_weekly WHERE week < ?", ((now - timedelta(days=90)).strftime("%G-W%V"),))
