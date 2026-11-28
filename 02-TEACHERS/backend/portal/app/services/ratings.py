"""Teacher recommendations for published games.

One rating per teacher per game. Counts stay hidden until three active ratings.
Comments stay pending until a moderator approves them. No existing table changes.
"""
import math
import re
import unicodedata

from ..db import execute, fetchall, fetchone
from ..i18n import LOCALES, current_locale
from .auth_service import audit
from .rate_limit import check_rate_limit
from .security import iso

TAGS = (
    "pupils_loved", "easy_board", "clear_rules", "teams", "revision",
    "text_small", "too_hard", "too_easy", "unclear", "broken",
)
AGE_BANDS = ("3-5", "5-7", "7-9", "9-11", "11-14", "14-18", "adults")
MIN_SHOWN = 3
COMMENT_MAX = 300
# check_rate_limit caps an account key at half the IP limit, so 40 yields 20 saves per teacher.
SAVE_LIMIT = 40
SAVE_WINDOW = 3600
REASONS = {
    "signed_out": "Sign in to rate this game.",
    "not_published": "This game is not available.",
    "own_game": "Teachers will rate your game here.",
    "not_played": "Play it first, then tell other teachers how it went.",
}


class RatingError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _current_row(db, sql, args):
    # A locking read sees the latest committed row under MariaDB's default
    # repeatable-read isolation, even after the route's permission preflight.
    suffix = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    return fetchone(db, sql + suffix, args)


def _lock_game(db, game_id):
    # Serialize saves, removals and moderation for one game's cached totals.
    # SQLite starts this only AFTER the separate rate-limit transaction ends.
    if getattr(db, "dialect_name", "sqlite") != "mysql" and not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    game = _current_row(db, "SELECT * FROM games WHERE id=?", (game_id,))
    if not game:
        raise RatingError(REASONS["not_published"], status=404)
    return game


def wilson_lower_bound(positive, total, z=1.96):
    """Lower bound of the Wilson score interval. Zero when nobody has rated."""
    total = int(total or 0)
    if total <= 0:
        return 0.0
    positive = max(0, min(int(positive or 0), total))
    phat = positive / total
    z2 = z * z
    centre = phat + z2 / (2 * total)
    margin = z * math.sqrt((phat * (1 - phat) + z2 / (4 * total)) / total)
    return (centre - margin) / (1 + z2 / total)


def clean_comment(value):
    text = "".join(ch for ch in str(value or "") if not unicodedata.category(ch).startswith("C"))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > COMMENT_MAX:
        raise RatingError("A comment can be 300 characters or fewer.")
    return text


def _listed(form, key):
    if hasattr(form, "getlist"):
        values = form.getlist(key)
    else:
        raw = form.get(key, [])
        values = raw if isinstance(raw, (list, tuple)) else ([] if raw in (None, "") else [raw])
    seen = []
    for value in values:
        item = str(value).strip()
        if item and item not in seen:
            seen.append(item)
    return seen


def _checked(form):
    recommend = str(form.get("recommend", "")).strip()
    if recommend not in ("0", "1"):
        raise RatingError("Check the rating and try again.")
    tags = _listed(form, "tags")
    if any(tag not in TAGS for tag in tags):
        raise RatingError("Check the rating and try again.")
    age = str(form.get("age_band", "") or "").strip()
    if age and age not in AGE_BANDS:
        raise RatingError("Check the rating and try again.")
    return int(recommend), tags, age, clean_comment(form.get("comment", ""))


def can_rate(db, user, game):
    if not user:
        return False, "signed_out"
    if not game or game["status"] != "published":
        return False, "not_published"
    if user["id"] == game["owner_id"]:
        return False, "own_game"
    played = fetchone(db, "SELECT user_id FROM game_plays WHERE user_id=? AND game_id=?", (user["id"], game["id"]))
    if not played:
        return False, "not_played"
    return True, None


def record_play(db, user_id, game_id, version_id):
    """Select, then insert or update. Portable across SQLite and MariaDB."""
    now = iso()
    # The play route already holds the game row's write lock while incrementing
    # play_count, so concurrent first opens cannot both insert this identity.
    existing = _current_row(db, "SELECT user_id FROM game_plays WHERE user_id=? AND game_id=?", (user_id, game_id))
    if existing:
        execute(db, "UPDATE game_plays SET last_played_at=?, version_id=? WHERE user_id=? AND game_id=?",
                (now, version_id, user_id, game_id))
    else:
        execute(db, """INSERT INTO game_plays(user_id,game_id,version_id,first_played_at,last_played_at)
                       VALUES (?,?,?,?,?)""", (user_id, game_id, version_id, now, now))


def recompute_totals(db, game_id):
    # The caller holds the game lock. Read current rating rows rather than an
    # older MariaDB transaction snapshot when another teacher has just saved.
    suffix = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    rows = fetchall(db, "SELECT recommend FROM game_ratings WHERE game_id=? AND status='active'" + suffix, (game_id,))
    count, positive = len(rows), sum(row["recommend"] for row in rows)
    now = iso()
    existing = _current_row(db, "SELECT game_id FROM game_rating_totals WHERE game_id=?", (game_id,))
    if existing:
        execute(db, "UPDATE game_rating_totals SET rating_count=?, recommend_count=?, updated_at=? WHERE game_id=?",
                (count, positive, now, game_id))
    else:
        execute(db, """INSERT INTO game_rating_totals(game_id,rating_count,recommend_count,updated_at)
                       VALUES (?,?,?,?)""", (game_id, count, positive, now))


def _replace_tags(db, rating_id, tags):
    execute(db, "DELETE FROM game_rating_tags WHERE rating_id=?", (rating_id,))
    for tag in tags:
        execute(db, "INSERT INTO game_rating_tags(rating_id,tag) VALUES (?,?)", (rating_id, tag))


def _comment_lang():
    lang = current_locale() or "en"
    return lang if lang in LOCALES else "en"


def save_rating(db, user, game, form):
    recommend, tags, age, comment = _checked(form)
    allowed, _retry = check_rate_limit("rating.save", key=str(user["id"]), limit=SAVE_LIMIT, window_seconds=SAVE_WINDOW)
    if not allowed:
        raise RatingError("Too many ratings. Please wait and try again.", status=429)
    game = _lock_game(db, game["id"])
    ok, reason = can_rate(db, user, game)
    if not ok:
        raise RatingError(REASONS[reason], status=404 if reason == "not_published" else 403)
    now = iso()
    play = _current_row(db, "SELECT version_id FROM game_plays WHERE user_id=? AND game_id=?", (user["id"], game["id"]))
    version_id = play["version_id"] if play else None
    existing = _current_row(db, "SELECT * FROM game_ratings WHERE game_id=? AND user_id=?", (game["id"], user["id"]))
    if existing and comment == existing["comment"]:
        comment_status = existing["comment_status"]
    elif not comment:
        comment_status = "none"
    else:
        comment_status = "pending"
    if existing:
        execute(db, """UPDATE game_ratings SET version_id=?, recommend=?, age_band=?, comment=?,
                       comment_lang=?, comment_status=?, updated_at=? WHERE id=?""",
                (version_id, recommend, age, comment, _comment_lang() if comment else existing["comment_lang"],
                 comment_status, now, existing["id"]))
        rating_id = existing["id"]
    else:
        cursor = execute(db, """INSERT INTO game_ratings
            (game_id,user_id,version_id,recommend,stars,age_band,comment,comment_lang,comment_status,
             status,creator_reply,created_at,updated_at)
            VALUES (?,?,?,?,NULL,?,?,?,?,'active','',?,?)""",
            (game["id"], user["id"], version_id, recommend, age, comment,
             _comment_lang() if comment else "", comment_status, now, now))
        rating_id = cursor.lastrowid
    _replace_tags(db, rating_id, tags)
    recompute_totals(db, game["id"])
    audit(db, user["id"], "rating.save", "game_rating", str(rating_id), {"game_id": game["id"]})
    return {"ok": True, "id": rating_id, "comment_status": comment_status}


def delete_rating(db, user, game):
    _lock_game(db, game["id"])
    existing = _current_row(db, "SELECT id FROM game_ratings WHERE game_id=? AND user_id=?", (game["id"], user["id"]))
    if not existing:
        return None
    execute(db, "DELETE FROM game_rating_tags WHERE rating_id=?", (existing["id"],))
    execute(db, "DELETE FROM game_ratings WHERE id=? AND user_id=?", (existing["id"], user["id"]))
    recompute_totals(db, game["id"])
    audit(db, user["id"], "rating.delete", "game_rating", str(existing["id"]), {"game_id": game["id"]})
    return {"ok": True}


def _tag_rows(db, game_id):
    return fetchall(db, """SELECT t.tag, COUNT(*) AS n FROM game_rating_tags t
                           JOIN game_ratings r ON r.id=t.rating_id
                           WHERE r.game_id=? AND r.status='active'
                           GROUP BY t.tag""", (game_id,))


def _top_age(db, game_id):
    rows = fetchall(db, """SELECT age_band, COUNT(*) AS n FROM game_ratings
                           WHERE game_id=? AND status='active' AND age_band<>''
                           GROUP BY age_band""", (game_id,))
    if not rows:
        return ""
    order = {band: index for index, band in enumerate(AGE_BANDS)}
    best = sorted(rows, key=lambda row: (-row["n"], order.get(row["age_band"], 99)))[0]
    return best["age_band"]


def _comments(db, game_id):
    rows = fetchall(db, """SELECT r.comment, r.comment_lang, r.updated_at, u.display_name, u.username
                           FROM game_ratings r JOIN users u ON u.id=r.user_id
                           WHERE r.game_id=? AND r.status='active' AND r.comment_status='visible' AND r.comment<>''
                           ORDER BY r.updated_at DESC, r.id DESC LIMIT 20""", (game_id,))
    return [{"display_name": row["display_name"], "username": row["username"],
             "date": (row["updated_at"] or "")[:10], "text": row["comment"], "lang": row["comment_lang"]}
            for row in rows]


def _my_rating(db, game_id, user_id):
    row = fetchone(db, "SELECT * FROM game_ratings WHERE game_id=? AND user_id=?", (game_id, user_id))
    if not row:
        return None
    tags = [item["tag"] for item in fetchall(db, "SELECT tag FROM game_rating_tags WHERE rating_id=? ORDER BY tag", (row["id"],))]
    return {"recommend": row["recommend"], "tags": tags, "age_band": row["age_band"],
            "comment": row["comment"], "comment_status": row["comment_status"]}


def owner_views(db, game_ids):
    """Full counts for the creator, including games with fewer than three ratings."""
    views = {game_id: {"count": 0, "recommend_count": 0, "tags": [], "by_version": []} for game_id in game_ids}
    if not game_ids:
        return views
    marks = ",".join("?" for _ in game_ids)
    for row in fetchall(db, f"""SELECT game_id, version_id, COUNT(*) AS n, COALESCE(SUM(recommend),0) AS yes
                                FROM game_ratings WHERE status='active' AND game_id IN ({marks})
                                GROUP BY game_id, version_id""", game_ids):
        views[row["game_id"]]["by_version"].append({
            "version_id": row["version_id"], "version_number": None,
            "count": row["n"], "recommend_count": row["yes"], "tags": [],
        })
        views[row["game_id"]]["count"] += row["n"]
        views[row["game_id"]]["recommend_count"] += row["yes"]
    version_ids = [item["version_id"] for view in views.values() for item in view["by_version"] if item["version_id"]]
    numbers = {}
    if version_ids:
        marks = ",".join("?" for _ in version_ids)
        numbers = {row["id"]: row["version_number"] for row in fetchall(
            db, f"SELECT id, version_number FROM game_versions WHERE id IN ({marks})", version_ids)}
    tag_rows = fetchall(db, f"""SELECT r.game_id, r.version_id, t.tag, COUNT(*) AS n
                                FROM game_rating_tags t JOIN game_ratings r ON r.id=t.rating_id
                                WHERE r.status='active' AND r.game_id IN ({",".join("?" for _ in game_ids)})
                                GROUP BY r.game_id, r.version_id, t.tag""", game_ids)
    overall = {game_id: {} for game_id in game_ids}
    for row in tag_rows:
        overall[row["game_id"]][row["tag"]] = overall[row["game_id"]].get(row["tag"], 0) + row["n"]
        for item in views[row["game_id"]]["by_version"]:
            if item["version_id"] == row["version_id"]:
                item["tags"].append({"tag": row["tag"], "count": row["n"]})
    for game_id, view in views.items():
        view["tags"] = [{"tag": tag, "count": count} for tag, count in sorted(overall[game_id].items(), key=lambda item: (-item[1], item[0]))]
        for item in view["by_version"]:
            item["version_number"] = numbers.get(item["version_id"])
            item["tags"].sort(key=lambda tag: (-tag["count"], tag["tag"]))
    return views


def summary(db, game, viewer=None, public_only=True):
    active = fetchone(db, """SELECT COUNT(*) AS n, COALESCE(SUM(recommend),0) AS yes
                             FROM game_ratings WHERE game_id=? AND status='active'""", (game["id"],))
    count = active["n"]
    tags = _tag_rows(db, game["id"])
    if count < MIN_SHOWN:
        data = {"state": "new", "tags": [row["tag"] for row in sorted(tags, key=lambda row: TAGS.index(row["tag"]) if row["tag"] in TAGS else 99)]}
    else:
        data = {
            "state": "rated",
            "count": count,
            "recommend_count": active["yes"],
            "tags": [{"tag": row["tag"], "count": row["n"]} for row in sorted(tags, key=lambda row: (-row["n"], row["tag"]))],
            "comments": _comments(db, game["id"]),
        }
        age = _top_age(db, game["id"])
        if age:
            data["top_age_band"] = age
    if not public_only:
        user = viewer
        ok, reason = can_rate(db, user, game)
        data["viewer"] = {
            "can_rate": ok,
            "reason": reason,
            "my_rating": _my_rating(db, game["id"], user["id"]) if user else None,
        }
        if user and user["id"] == game["owner_id"]:
            data["owner_view"] = owner_views(db, [game["id"]])[game["id"]]
    return data


def card_ratings(db, game_ids):
    """One query for a page of cards. Fewer than three ratings carry no numbers."""
    found = {game_id: {"state": "new"} for game_id in game_ids}
    if not game_ids:
        return found
    marks = ",".join("?" for _ in game_ids)
    rows = fetchall(db, f"""SELECT game_id, rating_count, recommend_count FROM game_rating_totals
                            WHERE game_id IN ({marks})""", game_ids)
    for row in rows:
        if row["rating_count"] >= MIN_SHOWN:
            found[row["game_id"]] = {
                "state": "rated",
                "count": row["rating_count"],
                "recommend_count": row["recommend_count"],
            }
    return found


def totals_map(db, game_ids):
    """Wilson keys for sorting. Games under three ratings are left out."""
    if not game_ids:
        return {}
    marks = ",".join("?" for _ in game_ids)
    rows = fetchall(db, f"""SELECT game_id, rating_count, recommend_count FROM game_rating_totals
                            WHERE game_id IN ({marks})""", game_ids)
    result = {}
    for row in rows:
        if row["rating_count"] >= MIN_SHOWN:
            result[row["game_id"]] = {
                "rating_count": row["rating_count"],
                "recommend_count": row["recommend_count"],
                "wilson": wilson_lower_bound(row["recommend_count"], row["rating_count"]),
            }
    return result


def moderate(db, staff, rating_id, action):
    if not staff or staff.get("role") not in ("moderator", "admin"):
        raise RatingError("Only a moderator can do that.", status=403)
    if action not in ("approve_comment", "hide_comment", "hide_rating", "restore_rating"):
        raise RatingError("Check the rating and try again.")
    row = fetchone(db, "SELECT * FROM game_ratings WHERE id=?", (rating_id,))
    if not row:
        return None
    _lock_game(db, row["game_id"])
    row = _current_row(db, "SELECT * FROM game_ratings WHERE id=?", (rating_id,))
    if not row:
        return None
    now = iso()
    status_changed = False
    if action == "approve_comment":
        if row["comment"] and row["comment_status"] == "pending":
            execute(db, "UPDATE game_ratings SET comment_status='visible', updated_at=? WHERE id=?", (now, rating_id))
    elif action == "hide_comment":
        if row["comment"]:
            execute(db, "UPDATE game_ratings SET comment_status='hidden', updated_at=? WHERE id=?", (now, rating_id))
    elif action == "hide_rating":
        if row["status"] != "hidden":
            execute(db, "UPDATE game_ratings SET status='hidden', updated_at=? WHERE id=?", (now, rating_id))
            status_changed = True
    elif action == "restore_rating":
        if row["status"] != "active":
            execute(db, "UPDATE game_ratings SET status='active', updated_at=? WHERE id=?", (now, rating_id))
            status_changed = True
    if status_changed:
        recompute_totals(db, row["game_id"])
    audit(db, staff["id"], "rating.moderate", "game_rating", str(rating_id), {"action": action})
    return {"ok": True}
