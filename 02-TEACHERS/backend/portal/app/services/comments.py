"""Per-game comments from signed-in teacher accounts.

Children use ClassBoard games, so comments are adult-account only and checked
before they appear (config.COMMENT_MODERATION, default "pre"). Links, email
addresses and phone numbers are refused outright, so contact details never
reach the queue. Anyone can report a visible comment and moderators see every
report, but only reports from three distinct signed-in accounts take a comment
back to the queue: anonymous browsers are too easy to multiply. Authors can
delete their own pending or visible comments, never one a moderator hid.

Comments reference games.id, so they stay with the right game when its slug,
category or folder changes. No IP address is stored; reporter identities are
HMACs used only to count each reporter once.
"""
import hashlib
import hmac
import math
import re
import unicodedata

from .. import config
from ..db import execute, fetchall, fetchone, is_duplicate_key_error
from ..i18n import LOCALES, current_locale
from .auth_service import audit
from .avatars import avatar_url
from .public_profile_urls import public_profile_url
from .rate_limit import check_rate_limit
from .security import iso
from . import stars

BODY_MAX = 1000
BODY_MIN = 2
PAGE_SIZE = 10
AUTO_HIDE_REPORTS = 3
TRUSTED_AFTER = 3
CREATE_LIMIT = 24          # per address per hour; an account gets half (12)
REPORT_LIMIT = 30          # per address per hour; a reporter gets half (15)
WINDOW = 3600
REPORT_REASONS = ("unkind", "personal", "spam", "other")
STAFF = ("moderator", "admin")

# Detection runs on an NFKC copy with spacing collapsed to single spaces, so
# full-width and spaced-out forms are caught while the stored text keeps the
# teacher's own punctuation. Each pattern avoids adjacent unbounded runs.
# Bare domains count only with unambiguous endings (.com, .tw, ...); endings that
# are also everyday words ("game.My class", "Year 3.Me and", "divertido.Es")
# count only when a path follows, and "//" only when a host follows.
_LINK = re.compile(
    r"\b(?:https?|ftp)://"
    r"|\bwww\d?\."
    r"|//[a-z0-9][a-z0-9-]*\.[a-z]{2,}"
    r"|\b[a-z0-9][a-z0-9-]{0,62}(?:\.| ?\[\.\] ?| ?\(\.\) ?| dot )"
    r"(?:com|net|org|edu|gov|io|tw|cn|hk|jp|kr|sg|uk)\b"
    r"|\b[a-z0-9][a-z0-9-]{0,62}\.(?:co|me|my|us|info|biz|app|dev|xyz|top|site|online|link|ly|gg|tv|"
    r"vn|th|ru|es|de|fr)/",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[^\s@]{1,64} ?(?:@|\(at\)|\[at\]) ?[^\s@]{1,253}\.[a-z]{2,}", re.IGNORECASE)
# Phone shapes: an international +number; a domestic number written in groups
# that starts with 0 (Taiwan 0912-345-678, (02) 2345 6789); a mainland mobile in
# its 3-4-4 shape (138 1234 5678); or any unbroken run of nine digits. Scores such
# as "160 140 120 80", dates such as "05 06 07 08" and school years such as
# 2025-2026 stay allowed.
_PHONE = re.compile(
    r"\+\d{1,3}(?:[ \-().]{0,2}\d){7,}"
    r"|(?<!\d)\(?0\d{1,3}\)?[ \-]?\d{3,4}[ \-]?\d{3,4}(?!\d)"
    r"|(?<!\d)1[3-9]\d[ \-]?\d{4}[ \-]?\d{4}(?!\d)"
    r"|\d{9,}"
)
_HANDLE = re.compile(r"(?:line ?id|wechat|weixin|whatsapp|telegram|kakao(?:talk)?|instagram|discord) ?[:]", re.IGNORECASE)


class CommentError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def clean_body(value):
    """Keep line breaks, drop control/format characters, collapse spacing."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text if ch == "\n" or not unicodedata.category(ch).startswith("C"))
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < BODY_MIN:
        raise CommentError("Write a little more before posting.")
    if len(text) > BODY_MAX:
        raise CommentError("A comment can be 1,000 characters or fewer.")
    probe = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text))
    # Contact details first: an email address also contains a domain name.
    if _EMAIL.search(probe) or _PHONE.search(probe) or _HANDLE.search(probe):
        raise CommentError("Please remove contact details such as email addresses or phone numbers.")
    if _LINK.search(probe):
        raise CommentError("Links can't be posted in comments.")
    return text


def _lang():
    lang = current_locale() or "en"
    return lang if lang in LOCALES else "en"


def eligibility(user, game):
    if not game or game["status"] != "published":
        return False, "not_published"
    if not user:
        return False, "signed_out"
    return True, None


def _first_status(db, user):
    if user.get("role") in STAFF:
        return "visible", ""
    if config.COMMENT_MODERATION == "trusted":
        counts = fetchone(db, """SELECT
            COALESCE(SUM(CASE WHEN status='visible' THEN 1 ELSE 0 END),0) AS shown,
            COALESCE(SUM(CASE WHEN status='hidden' THEN 1 ELSE 0 END),0) AS hidden
            FROM game_comments WHERE user_id=?""", (user["id"],))
        if counts["shown"] >= TRUSTED_AFTER and counts["hidden"] == 0:
            return "visible", ""
    return "pending", "new"


def create(db, user, game, body):
    ok, reason = eligibility(user, game)
    if not ok:
        raise CommentError("Sign in to comment." if reason == "signed_out" else "This game is not available.",
                           status=401 if reason == "signed_out" else 404)
    text = clean_body(body)
    allowed, _retry = check_rate_limit("comments.create", key=str(user["id"]), limit=CREATE_LIMIT,
                                       window_seconds=WINDOW)
    if not allowed:
        raise CommentError("Too many comments. Please wait and try again.", status=429)
    status, held = _first_status(db, user)
    now = iso()
    cursor = execute(db, """INSERT INTO game_comments
        (game_id,user_id,body,lang,status,held_reason,report_count,created_at,updated_at)
        VALUES (?,?,?,?,?,?,0,?,?)""", (game["id"], user["id"], text, _lang(), status, held, now, now))
    audit(db, user["id"], "comment.create", "game_comment", str(cursor.lastrowid),
          {"game_id": game["id"], "status": status})
    return {"ok": True, "id": cursor.lastrowid, "status": status}


def delete_own(db, user, comment_id):
    # A comment a moderator hid stays on record: deleting it would also reset
    # the account's history that the "trusted" moderation mode relies on.
    row = fetchone(db, """SELECT id, game_id FROM game_comments
                          WHERE id=? AND user_id=? AND status IN ('pending','visible')""", (comment_id, user["id"]))
    if not row:
        return None
    execute(db, "DELETE FROM game_comment_reports WHERE comment_id=?", (comment_id,))
    execute(db, "DELETE FROM game_comments WHERE id=? AND user_id=?", (comment_id, user["id"]))
    audit(db, user["id"], "comment.delete", "game_comment", str(comment_id), {"game_id": row["game_id"]})
    return {"ok": True}


def _reporter(user):
    if user:
        return stars.account_key(user)
    return hmac.new(config.SECRET_KEY.encode("utf-8"),
                    ("comments\0visitor\0" + stars.session_rater(create=True)).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _lock_comment(db, comment_id):
    """Serialise reports on one comment so the account count is current."""
    mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
    if not mysql and not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    return fetchone(db, """SELECT c.status, gm.status AS game_status FROM game_comments c
                           JOIN games gm ON gm.id=c.game_id WHERE c.id=?""" + (" FOR UPDATE" if mysql else ""),
                    (comment_id,))


def report(db, user, comment_id, reason):
    reason = str(reason or "").strip()
    if reason not in REPORT_REASONS:
        raise CommentError("Choose a reason for your report.")
    row = fetchone(db, """SELECT c.*, gm.status AS game_status FROM game_comments c
                          JOIN games gm ON gm.id=c.game_id WHERE c.id=?""", (comment_id,))
    if not row or row["status"] != "visible" or row["game_status"] != "published":
        raise CommentError("This comment was not found.", status=404)
    reporter, kind = _reporter(user), "account" if user else "visitor"
    # The separate rate-limit transaction must finish before the SQLite write lock.
    allowed, _retry = check_rate_limit("comments.report", key=reporter, limit=REPORT_LIMIT, window_seconds=WINDOW)
    if not allowed:
        raise CommentError("Too many reports. Please try again later.", status=429)
    current = _lock_comment(db, comment_id)
    if not current or current["status"] != "visible" or current["game_status"] != "published":
        raise CommentError("This comment was not found.", status=404)
    if fetchone(db, "SELECT comment_id FROM game_comment_reports WHERE comment_id=? AND reporter_hash=?",
                (comment_id, reporter)):
        return {"ok": True, "already": True}
    now = iso()
    try:
        execute(db, """INSERT INTO game_comment_reports(comment_id,reporter_hash,reporter_kind,reason,created_at)
                       VALUES (?,?,?,?,?)""", (comment_id, reporter, kind, reason, now))
    except Exception as error:  # a simultaneous identical report won the insert
        if is_duplicate_key_error(error):
            return {"ok": True, "already": True}
        raise
    counts = fetchone(db, """SELECT COUNT(*) AS n,
        COALESCE(SUM(CASE WHEN reporter_kind='account' THEN 1 ELSE 0 END),0) AS accounts
        FROM game_comment_reports WHERE comment_id=?""", (comment_id,))
    # MariaDB returns the SUM() as a Decimal (SQLite an int); both counts are whole numbers.
    reports, account_reports = int(counts["n"]), int(counts["accounts"])
    if account_reports >= AUTO_HIDE_REPORTS:
        execute(db, """UPDATE game_comments SET report_count=?, status='pending', held_reason='reported', updated_at=?
                       WHERE id=? AND status='visible'""", (reports, now, comment_id))
    else:
        execute(db, "UPDATE game_comments SET report_count=? WHERE id=?", (reports, comment_id))
    audit(db, user["id"] if user else None, "comment.report", "game_comment", str(comment_id),
          {"reason": reason, "reports": reports, "account_reports": account_reports})
    return {"ok": True}


def _absolute(value):
    if value and value.startswith("/"):
        return config.PUBLIC_BASE_URL.rstrip("/") + value[len(config.BASE_PATH):]
    return value or ""


def _serialize(row, game, viewer):
    return {
        "id": row["id"], "text": row["body"], "lang": row["lang"] or "en",
        "date": (row["created_at"] or "")[:10], "status": row["status"],
        "display_name": row["display_name"] or row["username"], "username": row["username"],
        "profile_url": public_profile_url(row["username"]),
        "avatar_url": _absolute(avatar_url(row)),
        "is_creator": row["user_id"] == game["owner_id"],
        "mine": bool(viewer and viewer["id"] == row["user_id"]),
    }


_SELECT = """SELECT c.*, u.username, u.display_name, u.avatar_key, u.avatar_path
             FROM game_comments c JOIN users u ON u.id=c.user_id"""


def listing(db, game, *, viewer=None, page=1, public_only=True):
    """Visible comments, newest first, plus the viewer's own pending comments."""
    total = fetchone(db, """SELECT COUNT(*) AS n FROM game_comments c JOIN users u ON u.id=c.user_id
                            WHERE c.game_id=? AND c.status='visible' AND u.status='active'""", (game["id"],))["n"]
    pages = max(1, math.ceil(total / PAGE_SIZE))
    try:
        page = min(max(1, int(page)), pages)
    except (TypeError, ValueError):
        page = 1
    rows = fetchall(db, _SELECT + """ WHERE c.game_id=? AND c.status='visible' AND u.status='active'
                    ORDER BY c.created_at DESC, c.id DESC LIMIT ? OFFSET ?""",
                    (game["id"], PAGE_SIZE, (page - 1) * PAGE_SIZE))
    data = {"total": total, "page": page, "pages": pages,
            "comments": [_serialize(row, game, None if public_only else viewer) for row in rows]}
    if not public_only:
        ok, reason = eligibility(viewer, game)
        waiting = []
        if viewer:
            waiting = [_serialize(row, game, viewer) for row in fetchall(db, _SELECT + """
                WHERE c.game_id=? AND c.user_id=? AND c.status='pending' ORDER BY c.created_at DESC, c.id DESC LIMIT 5""",
                (game["id"], viewer["id"]))]
        data["viewer"] = {"can_comment": ok, "reason": reason, "pending": waiting,
                          "moderation": config.COMMENT_MODERATION, "max": BODY_MAX}
    return data


def queue(db, status, limit=80):
    if status not in ("pending", "visible", "hidden"):
        raise CommentError("Check the comment and try again.")
    return fetchall(db, f"""SELECT c.*, u.username, u.display_name, gm.slug AS game_slug, gm.title AS game_title
        FROM game_comments c JOIN users u ON u.id=c.user_id LEFT JOIN games gm ON gm.id=c.game_id
        WHERE c.status=? ORDER BY c.report_count DESC, c.updated_at DESC, c.id DESC LIMIT {int(limit)}""", (status,))


def moderate(db, staff, comment_id, action):
    if not staff or staff.get("role") not in STAFF:
        raise CommentError("Only a moderator can do that.", status=403)
    if action not in ("approve", "hide", "delete"):
        raise CommentError("Check the comment and try again.")
    row = fetchone(db, "SELECT id, game_id FROM game_comments WHERE id=?", (comment_id,))
    if not row:
        return None
    now = iso()
    if action == "approve":
        execute(db, "DELETE FROM game_comment_reports WHERE comment_id=?", (comment_id,))
        execute(db, """UPDATE game_comments SET status='visible', held_reason='', report_count=0,
                       moderated_at=?, moderated_by=?, updated_at=? WHERE id=?""", (now, staff["id"], now, comment_id))
    elif action == "hide":
        execute(db, """UPDATE game_comments SET status='hidden', moderated_at=?, moderated_by=?, updated_at=?
                       WHERE id=?""", (now, staff["id"], now, comment_id))
    else:
        execute(db, "DELETE FROM game_comment_reports WHERE comment_id=?", (comment_id,))
        execute(db, "DELETE FROM game_comments WHERE id=?", (comment_id,))
    audit(db, staff["id"], "comment.moderate", "game_comment", str(comment_id),
          {"action": action, "game_id": row["game_id"]})
    return {"ok": True}


def counts(db):
    return {row["status"]: row["n"] for row in fetchall(db, "SELECT status, COUNT(*) AS n FROM game_comments GROUP BY status")}


def delete_for_game(db, game_id):
    ids = [row["id"] for row in fetchall(db, "SELECT id FROM game_comments WHERE game_id=?", (game_id,))]
    if ids:
        marks = ",".join("?" for _ in ids)
        execute(db, f"DELETE FROM game_comment_reports WHERE comment_id IN ({marks})", ids)
    execute(db, "DELETE FROM game_comments WHERE game_id=?", (game_id,))
