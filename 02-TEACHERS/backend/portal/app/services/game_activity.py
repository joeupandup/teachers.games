"""First-party, coarse activity totals. A start is intent, not classroom use.

No uploaded game is instrumented. Daily HMAC receipts limit repeats without
storing IP addresses, user agents or browser identifiers. Counts remain after
receipt expiry; only public, active creators' games qualify for the chart.
"""
from datetime import timedelta
import hashlib
import hmac
import ipaddress
import re
import secrets

from flask import session

from .. import config
from ..db import fetchall, fetchone
from .security import iso, utcnow

EVENTS = ("play_start", "share_click")
ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
NETWORK_DAILY_LIMIT = 10


def short_code(game_id):
    number = int(game_id)
    if number < 1:
        raise ValueError("Expected a public game identifier")
    encoded = ""
    while number:
        number, digit = divmod(number, len(ALPHABET))
        encoded = ALPHABET[digit] + encoded
    encoded = encoded.rjust(3, ALPHABET[0])
    return encoded + ALPHABET[hashlib.sha256(encoded.encode()).digest()[0] % len(ALPHABET)]


def decode_short_code(code):
    code = str(code).lower()
    if not re.fullmatch("[" + ALPHABET + "]{4,15}", code):
        return None
    value = 0
    for letter in code[:-1]:
        value = value * len(ALPHABET) + ALPHABET.index(letter)
    return value if 0 < value <= 2**63-1 and short_code(value) == code else None


def visitor_key(user=None):
    if user:
        return "account:" + str(user["id"])
    if "_activity_nonce" not in session:
        session["_activity_nonce"] = secrets.token_urlsafe(24)
    return "browser:" + session["_activity_nonce"]


def network_prefix(address):
    """Coarsen the trusted client address before making daily HMAC receipts."""
    try:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return str(ipaddress.ip_network(f"{ip}/{24 if ip.version == 4 else 64}", strict=False))
    except ValueError:
        return "unknown"


def record(db, game, event, visitor, *, network=None, now=None):
    """Caller holds the game's row lock (or SQLite write transaction)."""
    if event not in EVENTS:
        raise ValueError("Unknown activity")
    now = now or utcnow()
    day = now.date().isoformat()
    receipt = hmac.new(config.SECRET_KEY.encode(),
        (day + "\0" + str(game["id"]) + "\0" + event + "\0" + visitor).encode(), hashlib.sha256).hexdigest()
    if fetchone(db, "SELECT 1 AS found FROM game_activity_receipts WHERE game_id=? AND event=? AND day=? AND receipt=?",
                (game["id"], event, day, receipt)):
        return False
    if network is not None:
        # Slots reuse the existing receipt table: no raw address, network prefix
        # or extra identifier is stored. The caller's game lock serializes them.
        slots = [hmac.new(config.SECRET_KEY.encode(),
            (day + "\0" + str(game["id"]) + "\0" + event + "\0network:" + network + ":" + str(n)).encode(),
            hashlib.sha256).hexdigest() for n in range(NETWORK_DAILY_LIMIT)]
        used = {row["receipt"] for row in fetchall(db,
            "SELECT receipt FROM game_activity_receipts WHERE game_id=? AND event=? AND day=? AND receipt IN (" +
            ",".join("?" for _ in slots) + ")", (game["id"], event, day, *slots))}
        available = next((slot for slot in slots if slot not in used), None)
        if available is None:
            return False
        db.execute("INSERT INTO game_activity_receipts(game_id,event,day,receipt) VALUES (?,?,?,?)",
                   (game["id"], event, day, available))
    db.execute("INSERT INTO game_activity_receipts(game_id,event,day,receipt) VALUES (?,?,?,?)",
               (game["id"], event, day, receipt))
    if getattr(db, "dialect_name", "sqlite") == "mysql":
        sql = """INSERT INTO game_activity_daily(game_id,event,day,total) VALUES (?,?,?,1)
                 ON DUPLICATE KEY UPDATE total=total+1"""
    else:
        sql = """INSERT INTO game_activity_daily(game_id,event,day,total) VALUES (?,?,?,1)
                 ON CONFLICT(game_id,event,day) DO UPDATE SET total=total+1"""
    db.execute(sql, (game["id"], event, day))
    db.execute("DELETE FROM game_activity_receipts WHERE day<?", ((now.date() - timedelta(days=8)).isoformat(),))
    return True


def record_publication(db, game_id, *, already_public=False):
    """Count a real publish transition once per game since tracking began."""
    if already_public:
        return
    game = fetchone(db, "SELECT id,owner_id,status,published_at FROM games WHERE id=?", (game_id,))
    if not game or game["status"] != "published":
        return
    if fetchone(db, "SELECT game_id FROM game_publish_successes WHERE game_id=?", (game_id,)):
        return
    returning = bool(fetchone(db, "SELECT id FROM games WHERE owner_id=? AND id<>? AND status='published' LIMIT 1",
                              (game["owner_id"], game_id)))
    db.execute("INSERT INTO game_publish_successes(game_id,owner_id,published_at,returning_creator) VALUES (?,?,?,?)",
               (game_id, game["owner_id"], game["published_at"] or iso(), int(returning)))


def popular(db, select, *, now=None):
    now = now or utcnow()
    since = (now.date() - timedelta(days=6)).isoformat()
    today = now.date().isoformat()
    return fetchall(db, select + """ JOIN (
        SELECT game_id,SUM(total) AS recent_starts FROM game_activity_daily
        WHERE event='play_start' AND day>=? AND day<=? GROUP BY game_id
    ) chart ON chart.game_id=gm.id
    WHERE gm.status='published' AND gm.creation_type='game' AND u.status='active'
    AND NOT EXISTS (SELECT 1 FROM copyright_checks cq WHERE cq.game_id=gm.id AND cq.state='open')
    ORDER BY chart.recent_starts DESC,gm.published_at DESC,gm.id ASC LIMIT 10""", (since, today))


def totals(db, owner_id=None):
    clause, args = ("", ()) if owner_id is None else (" JOIN games gm ON gm.id=a.game_id WHERE gm.owner_id=?", (owner_id,))
    counts = {row["event"]: row["n"] for row in fetchall(db,
        "SELECT a.event,SUM(a.total) AS n FROM game_activity_daily a" + clause + " GROUP BY a.event", args)}
    where = "" if owner_id is None else " WHERE owner_id=?"
    published = fetchone(db, "SELECT COUNT(*) AS n FROM game_publish_successes" + where, args)["n"]
    repeats = fetchone(db, "SELECT COUNT(*) AS n FROM (SELECT owner_id FROM game_publish_successes" + where +
        " GROUP BY owner_id HAVING COUNT(*)>1 OR MAX(returning_creator)=1) AS returning_creators", args)["n"]
    return {"play_starts": counts.get("play_start", 0), "share_clicks": counts.get("share_click", 0),
            "successful_publishing": published, "returning_creators": repeats}
