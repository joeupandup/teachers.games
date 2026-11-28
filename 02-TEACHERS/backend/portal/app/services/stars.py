"""Game stars: one tap to star a published game, one tap to take the star back.

A star is a single "I like this" mark with a count, like a GitHub star: there
is no 1-5 scale, average or breakdown. Visitors without an account and
signed-in teachers can star a game after opening it to play; creators cannot
star their own games.

Identity: opening a game to play gives the signed session a random rater
token (adopting the browser's long-lived ``cbg_rater`` cookie when present;
HttpOnly, SameSite=Lax, path "/", like the session cookie). A visitor's star is
keyed by an HMAC of the session's token and starring never creates a new one,
so dropping the cookie cannot add stars: each extra star needs a new session
that has opened the game. An account star is keyed by an HMAC of the account id
and also stores user_id.

Privacy: no IP address, name, email or browser fingerprint is stored with a
star. Rate limits reuse the existing hashed, short-lived counters. Moderators
can hide and restore visitor stars when they see manipulation; a hidden star
can be neither removed nor revived by its owner. Rows reference games.id,
never a slug or category.
"""
import hashlib
import hmac
import re
import secrets

from flask import g, request, session

from .. import config
from ..db import execute, fetchall, fetchone
from .auth_service import audit
from .rate_limit import check_rate_limit, client_ip
from .ratings import _current_row, _lock_game
from .security import iso

VISITOR_COOKIE = "cbg_rater"
VISITOR_COOKIE_DAYS = 400
PLAYED_SESSION_KEY = "_played"
RATER_SESSION_KEY = "_rater"
PLAYED_MAX = 60
# Per network per hour across all games; the network+game key gets half.
# A school behind one address can still let a whole class star a game.
STAR_LIMIT = 120
STAR_WINDOW = 3600
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
REASONS = {
    "not_published": "This game is not available.",
    "own_game": "You can't give your own game a merit.",
    "not_played": "Play the game first, then give it a merit.",
}


class StarError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _hash(kind, value):
    message = ("stars\0" + kind + "\0" + str(value)).encode("utf-8")
    return hmac.new(config.SECRET_KEY.encode("utf-8"), message, hashlib.sha256).hexdigest()


def account_key(user):
    return _hash("account", int(user["id"]))


def _valid(value):
    return isinstance(value, str) and bool(_TOKEN.fullmatch(value))


def _cookie_token():
    value = request.cookies.get(VISITOR_COOKIE, "")
    return value if _valid(value) else None


def session_rater(*, create=False):
    """The rater token bound to this signed session.

    Only created when a game is opened to play (or a comment is reported). It
    adopts the browser's long-lived cookie, so a returning browser keeps one star.
    """
    token = session.get(RATER_SESSION_KEY)
    if _valid(token):
        return token
    if not create:
        return None
    token = _cookie_token() or secrets.token_urlsafe(32)
    session[RATER_SESSION_KEY] = token
    return token


def visitor_token():
    """Identity for reading or removing a star: the session's token, else the cookie. Never minted."""
    return session_rater() or _cookie_token()


def visitor_key(token):
    return _hash("visitor", token) if token else None


def attach_visitor_cookie(response):
    token = getattr(g, "new_rater_token", None)
    if token:
        response.set_cookie(
            VISITOR_COOKIE, token, max_age=VISITOR_COOKIE_DAYS * 24 * 3600,
            # "/" so the play page (where the session adopts it) also sees it.
            path=(config.BASE_PATH or "") + "/", secure=config.SESSION_COOKIE_SECURE,
            httponly=True, samesite="Lax",
        )
    return response


def mark_played(game_id):
    """Remember, in the signed session, that this browser opened the game to play."""
    played = [item for item in session.get(PLAYED_SESSION_KEY, []) if isinstance(item, int)]
    game_id = int(game_id)
    if game_id in played:
        played.remove(game_id)
    played.append(game_id)
    session[PLAYED_SESSION_KEY] = played[-PLAYED_MAX:]
    token = session_rater(create=True)
    if _cookie_token() != token:
        # The play route's response stores the token for later visits.
        g.new_rater_token = token


def _played(db, game, user):
    if int(game["id"]) in session.get(PLAYED_SESSION_KEY, []):
        return True
    if user:
        return bool(fetchone(db, "SELECT user_id FROM game_plays WHERE user_id=? AND game_id=?",
                             (user["id"], game["id"])))
    return False


def eligibility(db, game, user):
    if not game or game["status"] != "published":
        return False, "not_published"
    if user and user["id"] == game["owner_id"]:
        return False, "own_game"
    if not _played(db, game, user):
        return False, "not_played"
    return True, None


def _refuse_unless_eligible(db, game, user):
    ok, reason = eligibility(db, game, user)
    if not ok:
        raise StarError(REASONS[reason], status=404 if reason == "not_published" else 403)


def recompute(db, game_id):
    """Caller holds the game lock. Rebuild the cached count from active stars."""
    suffix = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    count = len(fetchall(db, "SELECT id FROM game_stars WHERE game_id=? AND status='active'" + suffix, (game_id,)))
    now = iso()
    if _current_row(db, "SELECT game_id FROM game_star_totals WHERE game_id=?", (game_id,)):
        execute(db, "UPDATE game_star_totals SET star_count=?, updated_at=? WHERE game_id=?", (count, now, game_id))
    else:
        execute(db, "INSERT INTO game_star_totals(game_id,star_count,updated_at) VALUES (?,?,?)", (game_id, count, now))


def star(db, game, *, user=None):
    """Star a game. Starring twice changes nothing."""
    if user:
        voter = account_key(user)
    else:
        # Only a session that opened a game to play has a rater token; starring
        # never mints one, so discarding cookies cannot multiply stars.
        token = session_rater()
        if not token:
            raise StarError(REASONS["not_played"], status=403)
        voter = visitor_key(token)
    # Refuse before counting: a tap that could never become a star (play first, own game)
    # must not use up the hourly budget a whole school shares behind one address.
    _refuse_unless_eligible(db, game, user)
    allowed, _retry = check_rate_limit("stars.vote", key=client_ip() + "|" + str(game["id"]),
                                       limit=STAR_LIMIT, window_seconds=STAR_WINDOW)
    if not allowed:
        raise StarError("Too many merits. Please wait and try again.", status=429)
    game = _lock_game(db, game["id"])
    _refuse_unless_eligible(db, game, user)  # again, under the lock
    if not _current_row(db, "SELECT id FROM game_stars WHERE game_id=? AND voter_hash=?", (game["id"], voter)):
        now = iso()
        execute(db, """INSERT INTO game_stars(game_id,voter_kind,voter_hash,user_id,status,created_at,updated_at)
                       VALUES (?,?,?,?,'active',?,?)""",
                (game["id"], "account" if user else "visitor", voter, user["id"] if user else None, now, now))
    if user:
        # A teacher who starred before signing in keeps one star, not two.
        own_browser = visitor_key(visitor_token())
        if own_browser:
            execute(db, "DELETE FROM game_stars WHERE game_id=? AND voter_hash=? AND voter_kind='visitor'",
                    (game["id"], own_browser))
        audit(db, user["id"], "stars.star", "game", str(game["id"]), {})
    recompute(db, game["id"])
    return {"ok": True}


def unstar(db, game, *, user=None):
    """Take this viewer's star back. Removing a star that is not there changes nothing,
    so a page left open elsewhere gets the true state back instead of an error."""
    voter = account_key(user) if user else visitor_key(visitor_token())
    if not voter:
        return {"ok": True, "removed": False}
    _lock_game(db, game["id"])
    existing = _current_row(db, "SELECT id, status FROM game_stars WHERE game_id=? AND voter_hash=?",
                            (game["id"], voter))
    # A star a moderator hid stays as it is: removing it would let its owner
    # add a fresh, active star straight afterwards.
    if not existing or existing["status"] != "active":
        return {"ok": True, "removed": False}
    execute(db, "DELETE FROM game_stars WHERE id=?", (existing["id"],))
    recompute(db, game["id"])
    if user:
        audit(db, user["id"], "stars.unstar", "game", str(game["id"]), {})
    return {"ok": True, "removed": True}


def summary(db, game, *, viewer=None, include_viewer=False, current=False):
    """current=True (the write routes) uses locking reads, so MariaDB's repeatable read shows
    rows a simultaneous request committed while this one waited for the game lock."""
    read = _current_row if current else fetchone
    row = read(db, "SELECT star_count FROM game_star_totals WHERE game_id=?", (game["id"],))
    data = {"count": int(row["star_count"]) if row else 0}
    if include_viewer:
        ok, reason = eligibility(db, game, viewer)
        voter = account_key(viewer) if viewer else visitor_key(visitor_token())
        mine = read(db, "SELECT status FROM game_stars WHERE game_id=? AND voter_hash=?",
                    (game["id"], voter)) if voter else None
        data["viewer"] = {"can_star": ok, "reason": reason, "starred": bool(mine),
                          "held": bool(mine and mine["status"] != "active")}
    return data


def card_info(db, game_ids):
    """One query for a page of cards; games without stars are left out."""
    found = {}
    if not game_ids:
        return found
    marks = ",".join("?" for _ in game_ids)
    for row in fetchall(db, f"SELECT game_id, star_count FROM game_star_totals WHERE game_id IN ({marks})",
                        list(game_ids)):
        if row["star_count"] > 0:
            found[row["game_id"]] = {"count": int(row["star_count"])}
    return found


def admin_overview(db, limit=60):
    """Games with stars, newest activity first, for the moderation page."""
    return fetchall(db, f"""SELECT t.game_id, t.star_count, t.updated_at, gm.slug, gm.title,
        (SELECT COUNT(*) FROM game_stars s WHERE s.game_id=t.game_id AND s.status='hidden') AS hidden_count,
        (SELECT COUNT(*) FROM game_stars s WHERE s.game_id=t.game_id AND s.voter_kind='visitor'
            AND s.status='active') AS visitor_count
        FROM game_star_totals t LEFT JOIN games gm ON gm.id=t.game_id
        ORDER BY t.updated_at DESC LIMIT {int(limit)}""")


def moderate(db, staff, game_id, action, *, since=""):
    """Hide visitor stars for a game (optionally only those since a date) or restore them."""
    if not staff or staff.get("role") not in ("moderator", "admin"):
        raise StarError("Only a moderator can do that.", status=403)
    if action not in ("hide_visitor_votes", "restore_votes"):
        raise StarError("Check the request and try again.")
    since = str(since or "").strip()
    if since and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", since):
        raise StarError("Check the request and try again.")
    _lock_game(db, game_id)
    now = iso()
    if action == "hide_visitor_votes":
        sql = "UPDATE game_stars SET status='hidden', updated_at=? WHERE game_id=? AND voter_kind='visitor' AND status='active'"
        args = [now, game_id]
        if since:
            sql += " AND created_at>=?"
            args.append(since)
        changed = execute(db, sql, args).rowcount
    else:
        changed = execute(db, "UPDATE game_stars SET status='active', updated_at=? WHERE game_id=? AND status='hidden'",
                          (now, game_id)).rowcount
    recompute(db, game_id)
    audit(db, staff["id"], "stars.moderate", "game", str(game_id), {"action": action, "since": since, "changed": changed})
    return {"ok": True, "changed": changed}


def delete_for_game(db, game_id):
    execute(db, "DELETE FROM game_stars WHERE game_id=?", (game_id,))
    execute(db, "DELETE FROM game_star_totals WHERE game_id=?", (game_id,))
