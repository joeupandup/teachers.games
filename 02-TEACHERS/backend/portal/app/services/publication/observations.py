"""Host condition thresholds shared by local fixtures and operator receipts."""
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path

from ...db import fetchall
from ..security import iso, parse_iso
from ..publication_inventory import DIGEST, canonical
from .files import bounded

PUBLICATION_SHARE = 105_000
ACCOUNT_CAP = 700_000


def file_count(roots):
    return sum(len(dirs) + len(files) for root in roots for _, dirs, files in os.walk(root, followlinks=False))


def budgets(paths, observations):
    entries = file_count((paths.public, paths.private, paths.control))
    conditions = set()
    if entries > PUBLICATION_SHARE * .8:
        conditions.add("publication-budget")
    if entries >= PUBLICATION_SHARE:
        conditions.add("publication-budget-limit")
    count = observations.get("account_entries")
    if type(count) is int and count > ACCOUNT_CAP * .85:
        conditions.add("account-budget")
    return conditions


def host(paths, observations, state, now):
    conditions = set()
    for item in observations.get("golden_blocks", ()):
        file = Path(item["file"])
        try:
            data = file.read_bytes()
            if "begin" in item and "end" in item:
                begin, end = item["begin"].encode(), item["end"].encode()
                start = data.index(begin)
                data = data[start:data.index(end, start + len(begin)) + len(end)]
            if hashlib.sha256(data).hexdigest() != item["sha256"]:
                conditions.add("header-drift")
        except (OSError, ValueError):
            conditions.add("header-drift")
    for name, value in observations.get("certificate_expiry", {}).items():
        expiry = parse_iso(value)
        if expiry and expiry < now + timedelta(days=14):
            conditions.add("certificate-expiry")
    if observations.get("lesson_api_status") == 503:
        state.setdefault("lesson_503_since", iso(now))
        if parse_iso(state["lesson_503_since"]) <= now - timedelta(minutes=5):
            conditions.add("lesson-api-overloaded")
    else:
        state.pop("lesson_503_since", None)
    return conditions


def reports(db, now):
    cutoff = iso(now - timedelta(days=1))
    db.execute("DELETE FROM publication_state WHERE state_key LIKE 'safety-report:%' AND issued_at<?", (cutoff,))
    for row in fetchall(db, """SELECT id,meta_json FROM audit_events WHERE action='game.report'
        AND created_at<? AND meta_json LIKE ?""", (cutoff, '%"publication_network"%')):
        try:
            meta = json.loads(row["meta_json"])
            meta.pop("publication_network")
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        db.execute("UPDATE audit_events SET meta_json=? WHERE id=?", (canonical(meta).decode(), row["id"]))
    events = {row["state_key"]: dict(row) for row in fetchall(db, """SELECT state_key,value_bytes,issued_at
        FROM publication_state WHERE state_key LIKE 'safety-report:%' AND issued_at>=?""", (cutoff,))}
    for row in fetchall(db, """SELECT entity_id,created_at,meta_json FROM audit_events
        WHERE action='game.report' AND entity_type='report' AND created_at>=?""", (cutoff,)):
        try:
            meta = json.loads(row["meta_json"])
            game, network = meta["game_id"], meta["publication_network"]
            if type(game) is not int or not DIGEST.fullmatch(network):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        key = f"safety-report:{row['entity_id']}"
        events[key] = {"state_key": key, "value_bytes": canonical({"game": game, "network": network}),
                       "issued_at": row["created_at"]}
    return sorted(events.values(), key=lambda row: (row["issued_at"], row["state_key"]))
