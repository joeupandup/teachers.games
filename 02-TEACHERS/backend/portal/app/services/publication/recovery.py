"""Local authenticated restore operations and rollback-gap reconciliation."""
from datetime import timedelta
from dataclasses import replace
import base64
import json
from pathlib import Path
import secrets
import subprocess

from ...db import fetchall, fetchone
from .. import lesson_sharing, publication_queue as queue
from ..publication_inventory import canonical, digest
from ..security import iso, parse_iso
from . import register
from .control import kill_state
from .files import PublicationError, atomic, bounded, digest_name, move_out
from .operations import read_json
from .witness import read_authenticated

# CLI uses the same database-free log writer the board tested (E12).
TOOL = Path(__file__).resolve().parents[3] / "scripts" / "cbg-kill-enforce"


def state(paths, name):
    return bounded(paths.private, "state/" + name + ".json")


def active(paths):
    return state(paths, "restore-mode").exists()


def enter(paths, cause):
    path = state(paths, "restore-mode")
    current = read_json(path, {})
    causes = set(current.get("causes", [current["cause"]] if "cause" in current else []))
    causes.add(cause)
    atomic(path, canonical({"causes": sorted(causes)}), private=True)


def leave(paths, cause):
    path = state(paths, "restore-mode")
    current = read_json(path, {})
    causes = set(current.get("causes", [current["cause"]] if "cause" in current else []))
    if remaining := causes - {cause}:
        atomic(path, canonical({"causes": sorted(remaining)}), private=True)
    else:
        path.unlink(missing_ok=True)


def write_lines(paths, lines):
    # The caller owns the publication lock. Journal only here, then the
    # ordinary tick or enforcement moves the files under the appropriate lock.
    for line in lines:
        subprocess.run([TOOL, paths.public, paths.private, paths.control,
                        "--journal-only", "--append", line], check=True, timeout=15)


def database_head(db):
    row = fetchone(db, """SELECT epoch,generation,issued_at,manifest_sha256,allocation_high_water
         FROM publication_state WHERE generation IS NOT NULL ORDER BY generation DESC LIMIT 1""")
    return dict(row) if row else None


def floor(db, kind, minimum):
    table = register.KINDS[kind][0]
    if getattr(db, "dialect_name", "sqlite") == "mysql":
        db.execute(f"ALTER TABLE {table} AUTO_INCREMENT = {int(minimum)}")
    else:
        cursor = db.execute("UPDATE sqlite_sequence SET seq=MAX(seq,?) WHERE name=?", (minimum - 1, table))
        if cursor.rowcount == 0:
            db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES (?,?)", (table, minimum - 1))


def orphan_report(paths, db, now):
    report = []
    for source in bounded(paths.private, "manifests").glob("*.json"):
        name = digest_name(source.stem)
        manifest = json.loads(source.read_bytes())
        if fetchone(db, "SELECT 1 FROM game_versions WHERE game_id=? AND version_number=?",
                    (manifest["game_id"], manifest["version_number"])):
            continue
        public = f"r/{name}"
        move_out(paths, public)
        locations = sorted(str(tree.relative_to(root)) for root in (paths.private, paths.control)
                           for tree in root.glob(f"*/**/r/{name}") if tree.is_dir())
        report.append({"release": name, "game_id": manifest["game_id"], "version": manifest["version_number"],
                       "files": manifest["files"], "held_paths": locations})
    file = bounded(paths.private, "orphans-" + iso(now).replace(":", "") + ".json")
    atomic(file, canonical(report), private=True)
    return file.name


def _withdrawals(db, IDs):
    for game_id in sorted(IDs):
        row = fetchone(db, """SELECT g.status,l.state FROM games g LEFT JOIN catalogue_listings l ON g.id=l.game_id
                               WHERE g.id=?""", (game_id,))
        if row and row["status"] == "published" and row["state"] != "blocked":
            yield f"restore game {game_id}"


def _journal_reservation(kind, hashed, now, identifier=None):
    return {"event": "reserve", "kind": kind, "name": hashed, "id": identifier, "time": iso(now)}


def _reserve_history(paths, db, history, now, docs, witness, heartbeat, head):
    rows = []
    if witness:
        rows.extend(_journal_reservation(kind, value, now) for kind, field in (
            ("game", "slug_sha256"), ("user", "handle_sha256")) for value in witness[field])
    for shard in docs.get("games", ()):
        for game in shard["records"]:
            rows += [_journal_reservation("game", register.name_hash("game", game["slug"]), now, game["game_id"]),
                     _journal_reservation("user", register.name_hash("user", game["creator"]["handle"]), now)]
    register.note(paths, rows)
    high_game = max(register.high(history + rows, "game"), (heartbeat or {}).get("max_game_id", 0),
                    (head or {}).get("allocation_high_water", 0), (witness or {}).get("max_listed_game_id", 0),
                    *(row["game_id"] for shard in docs.get("withdrawn", ()) for row in shard["entries"]))
    high_user = register.high(history, "user")
    floor(db, "game", high_game + 1001)
    floor(db, "user", high_user + 100001)
    return high_game


def _import(paths, db, now, *, docs, history, withdrawn, revoked, head, heartbeat=None, witness=None, lost=False):
    high = _reserve_history(paths, db, history, now, docs, witness, heartbeat, head)
    lines = list(_withdrawals(db, withdrawn))
    kills = kill_state(paths.control)
    for event in kills.events:
        if event.action[0] == "creator" and event.action in kills.targets and not fetchone(
                db, "SELECT 1 FROM publication_state WHERE state_key=?", ("kill-applied:" + event.id,)):
            lines.append("restore creator " + event.action[1])
    for kind, value in sorted(revoked):
        lesson_sharing.revoke(db, kind, value)
    if lines:
        write_lines(paths, sorted(set(lines)))
    name = orphan_report(paths, db, now) if not lost else None
    report = {"time": iso(now), "lines": sorted(set(lines)), "possible_portal_takedowns": sorted(withdrawn),
              "revocations": [list(pair) for pair in sorted(revoked)], "orphans": name, "high_game_id": high}
    atomic(state(paths, "restore-import-report"), canonical(report), private=True)
    return report


def self_import(paths, db, checkpoint, current, docs, now):
    evidence = checkpoint.evidence
    history = register.entries(paths)
    account = evidence["account"]
    head = evidence["db"]
    if not account:
        raise PublicationError("Missing evidence for a self-import.")
    since = (head or {}).get("issued_at") or "0000"
    cutoff = parse_iso(since) if head else None
    newest = {}
    for event in sorted(history, key=lambda row: row.get("generation", 0)):
        if event["event"] in {"listed", "withdrawn"}:
            newest[event["game_id"]] = event
    withdrawn = {game for game, event in newest.items() if event["event"] == "withdrawn"
                 and event["generation"] > (head or {}).get("generation", 0)}
    withdrawn.update(row["game_id"] for shard in docs.get("withdrawn", ()) for row in shard["entries"]
                     if newest.get(row["game_id"], {}).get("event") != "listed")
    revoked = {(row["kind"], row["id"]) for shard in docs.get("lessons-revoked", ()) for row in shard["entries"]}
    revoked.update((row["kind"], row["id"]) for row in history if row["event"] == "revoked"
                   and (cutoff is None or parse_iso(row["time"]) > cutoff))
    lost = bool(head and account["epoch"] == head["epoch"] and account["generation"] == head["generation"] + 1
                and parse_iso(account["issued_at"]) >= now - timedelta(minutes=10))
    if not lost:
        enter(paths, "R2")
    _import(paths, db, now, docs=docs, history=history, withdrawn=withdrawn, revoked=revoked,
            head=head, heartbeat=evidence["heartbeat"], lost=lost)
    atomic(state(paths, "continuity"), canonical({"epoch": account["epoch"], "floor": account["generation"]}), private=True)


def full_import(paths, db, checkpoint, bundle_path, backup_time, now, confirmed):
    if not confirmed:
        raise PublicationError("Replay the post-backup kill alerts and confirm the replay.")
    try:
        cutoff = parse_iso(backup_time) if backup_time and "T" in backup_time and backup_time.endswith("Z") else None
    except ValueError:
        cutoff = None
    if not cutoff or cutoff.tzinfo is None or cutoff > now:
        raise PublicationError("Enter the backup time in UTC ending in Z, no later than now.")
    if not (paths.control / "hold").is_file():
        raise PublicationError("Set the restore hold before importing a restored pair.")
    bundle = read_authenticated(checkpoint.signer, bundle_path)
    remote = checkpoint.read()
    own = database_head(db)
    if own:
        cutoff = min(cutoff, parse_iso(own["issued_at"]))
    # The witness polls every five minutes. Keep withdrawals near the backup
    # boundary if its observation clock is ahead of the restored host.
    cutoff -= timedelta(minutes=5)
    history = register.entries(paths)
    account = register.latest(history)
    from .producer import _current, _paused_origin

    pointer, docs = _current(paths, checkpoint.signer)
    if not pointer and (paths.control / "pause").exists():
        pointer, docs = _current(_paused_origin(paths), checkpoint.signer)
    committed = read_json(state(paths, "latest"))
    strongest = max((row for row in (pointer, remote, bundle["high_water"]) if row),
                    key=lambda row: row["generation"])
    floor_number = max(row["generation"] for row in (own, account, committed, strongest) if row)
    withdrawn = {row["game_id"] for row in bundle["withdrawn"] if parse_iso(row["first_seen"]) >= cutoff}
    revoked = {(row["kind"], row["id"]) for row in bundle["revoked_lessons"]
               if parse_iso(row["first_seen"]) >= cutoff}
    withdrawn.update(row["game_id"] for row in history if row["event"] == "withdrawn" and parse_iso(row["time"]) >= cutoff)
    revoked.update((row["kind"], row["id"]) for row in history
                   if row["event"] == "revoked" and parse_iso(row["time"]) >= cutoff)
    enter(paths, "import")
    report = _import(paths, db, now, docs=docs, history=history, withdrawn=withdrawn, revoked=revoked,
                     head=own, heartbeat=remote, witness=bundle)
    imported = {"epoch": strongest["epoch"], "floor": floor_number,
                "heartbeat_epoch": remote["epoch"] if remote else None,
                "high_game_id": report["high_game_id"],
                "witness_generation": bundle["high_water"]["generation"], "cutoff": iso(cutoff)}
    report.update(imported)
    atomic(state(paths, "restore-import-report"), canonical(report), private=True)
    db.execute("DELETE FROM publication_state WHERE state_key='restore-import'")
    db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES ('restore-import',?)", (canonical(report),))
    db.commit()
    atomic(state(paths, "imported"), canonical(imported), private=True)
    state(paths, "epoch-completed").unlink(missing_ok=True)
    bounded(paths.control, "hold").unlink()


def plan_epoch(paths):
    imported = read_json(state(paths, "imported"))
    if not imported or state(paths, "epoch-completed").exists() or (paths.control / "hold").exists():
        raise PublicationError("There is no unplanned restore import. Check --status.")
    plan = read_json(state(paths, "epoch-plan"))
    if plan is None:
        plan = dict(imported, next_epoch=secrets.token_hex(16))
        atomic(state(paths, "epoch-plan"), canonical(plan), private=True)
    return plan


def _agreement(db, paths, checkpoint, bundle_path, current, now):
    bundle = read_authenticated(checkpoint.signer, bundle_path)
    made_at = parse_iso(bundle["made_at"])
    if made_at > now or made_at < now - timedelta(minutes=15):
        raise PublicationError("Use a witness bundle observed within the last 15 minutes and not in the future.")
    head = database_head(db)
    if not head or any(head[k] != bundle["high_water"][k] for k in ("epoch", "generation", "issued_at")):
        raise PublicationError("The local generation and authenticated witness disagree.")
    # Enforcement may have parked the catalogue after a writer outage. Read it
    # in place for evidence only. The next publisher run rebuilds public state.
    from .producer import _current

    if current is None:
        parked = bounded(paths.control, "killed")
        for index in sorted(parked.glob("*/catalogue/v4/current.json"), reverse=True):
            root = index.parents[2]
            if json.loads(bounded(root, "catalogue/v4/current.json").read_bytes())["manifest_sha256"] == head["manifest_sha256"]:
                current, _ = _current(replace(paths, public=root), checkpoint.signer)
                break
    else:
        index = read_json(bounded(paths.public, "catalogue/v4/current.json"))
        if not index or index["manifest_sha256"] != head["manifest_sha256"]:
            raise PublicationError("The verified pointer and committed manifest disagree.")
    if (not current or any(head[k] != current[k] for k in ("epoch", "generation", "issued_at"))
            or digest(base64.b64decode(bundle["latest"]["manifest"], validate=True)) != head["manifest_sha256"]):
        raise PublicationError("The verified pointer and committed manifest disagree.")
    return head


def release_hold(paths, db, checkpoint, bundle_path, current):
    head = _agreement(db, paths, checkpoint, bundle_path, current, checkpoint.clock())
    remote = checkpoint.read()
    hold = bounded(paths.control, "hold")
    if (not hold.is_file() or hold.read_text().strip() != "R4" or not remote
            or any(remote[k] != head[k] for k in ("epoch", "generation", "issued_at"))):
        raise PublicationError("Release requires an R4 hold and matching signed checkpoint.")
    if signal := checkpoint.preflight(db, current or head, checkpoint.clock(), set()):
        raise PublicationError(f"Restore checks still report {signal}.")
    hold.unlink()
    leave(paths, "R4")


def reset_heartbeat(paths, db, checkpoint, bundle_path, current, reason, now):
    head = _agreement(db, paths, checkpoint, bundle_path, current, now)
    hold = bounded(paths.control, "hold")
    remote = checkpoint.read()
    if (not reason or not reason.strip() or not hold.is_file() or hold.read_text().strip() != "R3"
            or not remote or remote["epoch"] != head["epoch"]):
        raise PublicationError("An R3 hold, operator reason and authenticated comparison are required.")
    audit = read_json(state(paths, "heartbeat-reset"))
    if remote["generation"] <= head["generation"] and not audit:
        raise PublicationError("No erroneous high-water remains to reset.")
    if remote["generation"] > head["generation"]:
        audit = {"old": remote, "reason": reason, "time": iso(now), "replaced_by": head}
        atomic(state(paths, "heartbeat-reset"), canonical(audit), private=True)
        audit_path = bounded(paths.private, f"state/heartbeat-resets/{digest(canonical(audit))}.json")
        atomic(audit_path, canonical(audit), private=True)
    elif audit["replaced_by"] != head:
        raise PublicationError("The interrupted reset no longer matches the verified generation.")
    payload = checkpoint.signer.checkpoint(head, head["allocation_high_water"])
    checkpoint.replace(payload, timeout=5)
    conditions = set()
    signal = checkpoint.preflight(db, current or head, now, conditions)
    if signal:
        raise PublicationError(f"Checkpoint read back, but restore checks still report {signal}.")
    atomic(state(paths, "continuity"), canonical({"epoch": head["epoch"],
           "floor": audit["old"]["generation"]}), private=True)
    hold.unlink()
    tag = bounded(paths.control, "restore-pause")
    if tag.is_file() and tag.read_text() == "R3":
        tag.unlink()
    transitions = [event for event in kill_state(paths.control).events
                   if event.action[0] in {"pause", "resume", "malformed"}]
    if transitions and transitions[-1].line == "pause restore R3":
        write_lines(paths, ["resume false R3 verified"])
    leave(paths, "R3")


def confirm_handled(paths):
    if any((paths.control / name).exists() for name in ("hold", "restore-pause", "pause")) or state(paths, "epoch-plan").exists() or state(paths, "imported").exists():
        raise PublicationError("The restore still has a hold, pause or uncommitted epoch.")
    state(paths, "restore-mode").unlink(missing_ok=True)
    state(paths, "imported").unlink(missing_ok=True)


def reconcile_gap(paths, db, now, signer):
    from .operations import verify_checkpoint

    if not (paths.control / "writer-freeze").exists():
        raise PublicationError("Freeze writers before reconciling a triggerless gap.")
    if not (paths.control / "additions-off").exists():
        raise PublicationError("Disable additions before reconciling a triggerless gap.")
    receipt = state(paths, "acknowledged")
    if not receipt.is_file():
        raise PublicationError("The last ledger-aware heartbeat receipt is missing.")
    since = verify_checkpoint(signer, receipt.read_bytes(), now)["issued_at"]
    queue.write_lock(db)
    affected, owners = set(), set()
    for event in fetchall(db, """SELECT action,entity_type,entity_id FROM audit_events WHERE created_at>=?
        AND action IN ('game.update','game.new_version','game.rollback','admin.game_status','admin.user_status',
                       'game.quarantine','admin.quarantine')""", (since,)):
        identifier = event["entity_id"]
        if identifier.isascii() and identifier.isdecimal():
            if event["entity_type"] == "game":
                affected.add(int(identifier))
            elif event["entity_type"] == "user" and event["action"] == "admin.user_status":
                owners.add(int(identifier))
    invalidated = []
    for row in fetchall(db, """SELECT l.game_id,g.owner_id FROM catalogue_listings l JOIN games g ON g.id=l.game_id
        WHERE l.approved_sha256 IS NOT NULL OR l.listed_sha256 IS NOT NULL ORDER BY l.game_id"""):
        if row["game_id"] in affected or row["owner_id"] in owners:
            queue.withdraw(db, row["game_id"], "triggerless_gap")
            invalidated.append(row["game_id"])
    register.seed(paths, db)
    atomic(state(paths, "gap"), canonical({"time": iso(now), "heartbeat": since, "invalidated": invalidated}), private=True)
