"""Authoritative public board visibility and pinned public share resolution."""
from ...db import fetchall, fetchone
from .. import lesson_sharing as shares
from ..cartridge_store import CartridgeError
from ..lesson_records import format

_BOARD_QUERY = """SELECT l.*,e.projection_hash FROM lesson_library l
    JOIN game_cartridges c ON c.id=l.lesson_id AND c.owner_id=l.owner_id AND c.status='active'
    JOIN users u ON u.id=l.owner_id AND u.status='active'
    JOIN game_cartridge_versions v ON v.cartridge_id=l.lesson_id AND v.version_number=l.version_number
      AND v.content_sha256=l.content_sha256
    JOIN lesson_search_eligibility e ON e.public_id=l.public_id AND e.version_number=l.version_number
      AND e.board_visible=1 AND e.portal_visible=1 AND e.projection_hash=l.content_sha256
    WHERE l.state='listed' AND l.board_ok=1 AND l.public_share_id IS NOT NULL
      AND l.licence='platform-terms' AND l.made_from NOT IN ('book-pages','book-rewritten','unknown')
      AND NOT EXISTS (SELECT 1 FROM lesson_line_holds h
                      WHERE h.lesson_id=l.lesson_id AND h.version_number=l.version_number)
      AND NOT EXISTS (SELECT 1 FROM lesson_reports h
                      WHERE h.lesson_id=l.lesson_id AND h.version_number=l.version_number
                        AND h.caused_hold=1 AND h.state IN ('author','editor'))
      AND NOT EXISTS (SELECT 1 FROM lesson_revocations r
                      WHERE (r.kind='key' AND r.target_id=l.lesson_key)
                         OR (r.kind='share' AND r.target_id=l.public_share_id))"""


def facts(db):
    rows = fetchall(db, _BOARD_QUERY)
    return rows if rows and shares.public_signer_ready(db) else []


def resolve(db, share_id):
    """Read the current reviewed projection again immediately before opening it."""
    listing = fetchone(db, _BOARD_QUERY + " AND l.public_share_id=?", (share_id,))
    if not listing or not shares.public_signer_ready(db):
        return None
    row = fetchone(db, "SELECT * FROM game_cartridges WHERE id=?", (listing["lesson_id"],))
    if not row:
        return None
    try:
        lesson = shares.checked_version(db, row, listing["version_number"], public=True)
    except CartridgeError:
        return None
    if lesson["meta"]["version"] != listing["version_number"] or format.lesson_key(lesson) != listing["lesson_key"]:
        return None
    return row, lesson, {"version_number": listing["version_number"], "share_id": share_id,
                         "lesson_key": listing["lesson_key"]}
