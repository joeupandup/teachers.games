"""Published-game laurels and explicitly awarded creator distinctions."""
from ..db import execute, fetchall, fetchone
from .security import iso

LAUREL_LEVELS = [
    {"games": 0, "laurels": 2}, {"games": 5, "laurels": 4},
    {"games": 15, "laurels": 6}, {"games": 25, "laurels": 8},
    {"games": 50, "laurels": 10},
]


def laurel_progress(published_games):
    count = max(0, int(published_games))
    index = max(i for i, level in enumerate(LAUREL_LEVELS) if count >= level["games"])
    level = LAUREL_LEVELS[index]
    next_level = LAUREL_LEVELS[index + 1] if index + 1 < len(LAUREL_LEVELS) else None
    return {
        "published_games": count, "laurel_pairs": level["laurels"] // 2,
        "laurels": level["laurels"], "current_level": dict(level),
        "next_level": {**next_level, "remaining": next_level["games"] - count} if next_level else None,
    }


def public_laurel_pairs(db, owner_ids):
    if not owner_ids:
        return {}
    placeholders = ",".join("?" for _ in owner_ids)
    rows = fetchall(db, f"""SELECT owner_id, COUNT(*) AS total FROM games
                            WHERE status='published' AND creation_type='game' AND owner_id IN ({placeholders})
                            GROUP BY owner_id""", tuple(owner_ids))
    totals = {row["owner_id"]: row["total"] for row in rows}
    return {owner_id: laurel_progress(totals.get(owner_id, 0))["laurel_pairs"] for owner_id in owner_ids}


def creator_recognition(db, user_id, published_games):
    seals = [row["seal"] for row in fetchall(db, "SELECT seal FROM creator_seals WHERE user_id=? ORDER BY granted_at,seal", (user_id,))]
    return {**laurel_progress(published_games), "active": True, "seals": seals,
            "contributions": "published_games"}


def award_new_founder(db, user_id):
    """Allocate remaining founding places in a serialized registration transaction.

    Existing members were all grandfathered by migration 14. No account field,
    role or credential is changed. Profile forms cannot call this function.
    """
    suffix = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    programme = fetchone(db, "SELECT founding_limit FROM recognition_programme WHERE id=1" + suffix)
    if not programme or not fetchone(db, "SELECT id FROM users WHERE id=?", (user_id,)):
        return
    if fetchone(db, "SELECT user_id FROM creator_seals WHERE user_id=? AND seal='founding'", (user_id,)):
        return
    count = fetchone(db, "SELECT COUNT(*) AS n FROM creator_seals WHERE seal='founding'")["n"]
    # Registration order, rather than mail-delivery speed, reserves places.
    user = fetchone(db, "SELECT id,created_at FROM users WHERE id=?", (user_id,))
    rank = fetchone(db, "SELECT COUNT(*) AS n FROM users WHERE created_at<? OR (created_at=? AND id<=?)",
                    (user["created_at"], user["created_at"], user_id))["n"]
    if rank > programme["founding_limit"]:
        return
    if count < programme["founding_limit"]:
        execute(db, "INSERT INTO creator_seals(user_id,seal,granted_at,reason) VALUES (?,'founding',?,'early_registration')", (user_id, iso()))
