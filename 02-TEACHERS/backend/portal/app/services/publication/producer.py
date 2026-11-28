"""Run a bounded publication tick and the post-commit inline withdrawal path."""
from base64 import b64decode
from collections import defaultdict
from dataclasses import replace
from datetime import timedelta
import hmac
import json
import re
import secrets
import shutil
import subprocess
from time import monotonic
from pathlib import Path
from tempfile import TemporaryDirectory

from ...db import fetchall, fetchone, get_db
from .. import publication_queue as queue
from ..publication_inventory import canonical, digest, empty_terms
from ..lesson_records.format import lesson_key
from ..security import iso, utcnow
from .control import kill_state
from .operations import apply_kills, read_json
from . import lesson_paths, recovery, register, voice_packs
from .files import (PublicationError, atomic, bounded, digest_name, immutable, move_out,
                    release_present, stage_release)
from .lesson_key_rotation import SealRotationDeferred, active_kid, successor
from .locks import deadline, file_lock, publication_lock
from .schemas import validate
from .records import InvalidListing

BASE = "catalogue/v4/"
ROLES = ("games", "withdrawn", "categories", "creators", "signals", "lesson-shelves", "lessons-revoked", "search")
PENDING = """SELECT * FROM publication_outbox WHERE processed_at IS NULL ORDER BY id"""
ACCOUNT = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,29}\Z")


def _put(db, key, value):
    db.execute("DELETE FROM publication_state WHERE state_key=?", (key,))
    db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)", (key, canonical(value)))


def _value(db, key):
    row = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?", (key,))
    return json.loads(row["value_bytes"]) if row else None


def _held(db, release):
    return release is not None and _value(db, "legal-hold:" + digest_name(release)) is not None


def _paused_origin(paths):
    return replace(paths, public=bounded(paths.control, "killed/paused"))


def _move_all_origins(paths, name, *, hold=False):
    for root in (paths, _paused_origin(paths)):
        move_out(root, name, hold=hold)


def _remove_game(paths, db, game_id, releases):
    held = False
    for release in releases:
        hold = _held(db, release)
        _move_all_origins(paths, f"r/{digest_name(release)}", hold=hold)
        held |= hold
    _move_all_origins(paths, f"c/{int(game_id)}", hold=held)


def lineage_exclusions(db):
    rows = fetchall(db, """SELECT g.id,g.title,p.value_bytes FROM publication_state p
        JOIN games g ON g.id=CAST(SUBSTR(p.state_key,9) AS INTEGER)
        WHERE p.state_key LIKE 'lineage:%' ORDER BY g.id""".replace(
            "AS INTEGER", "AS UNSIGNED" if getattr(db, "dialect_name", "sqlite") == "mysql" else "AS INTEGER"))
    return [dict(game_id=row["id"], title=row["title"], reason=json.loads(row["value_bytes"])) for row in rows]


def _parent(row):
    return json.loads(row["metadata_bytes"])["remix_of_game_id"]


def _lineage(rows):
    children = defaultdict(list)
    eligible = []
    for game_id, row in rows.items():
        parent = _parent(row)
        if parent is None:
            eligible.append(game_id)
        else:
            children[parent].append(game_id)
    for game_id in eligible:
        eligible.extend(children[game_id])
    return rows.keys() - set(eligible)


def _lineage_withdraw(db, ids):
    for game_id in sorted(ids):
        _put(db, f"lineage:{game_id}", "parent_withdrawn")
        queue.withdraw(db, game_id, "remix_parent_withdrawn")


def _cascade(db, events):
    removed = {int(row["target_id"]) for row in events if row["kind"] in {"withdraw", "purge"}}
    if not removed:
        return False
    children = defaultdict(list)
    for row in fetchall(db, """SELECT l.game_id,r.metadata_bytes FROM catalogue_listings l
            JOIN publication_revisions r ON r.revision_sha256=l.listed_sha256"""):
        children[_parent(row)].append(row["game_id"])
    remaining = list(removed)
    direct_count = len(remaining)
    for game_id in remaining:
        for child in children[game_id]:
            if child not in removed:
                remaining.append(child)
                removed.add(child)
    descendants = remaining[direct_count:]
    _lineage_withdraw(db, descendants)
    return bool(descendants)


def _outcomes(paths, db, events, until=None):
    for event in events:
        if until is not None and monotonic() > until:
            raise TimeoutError("Inline publication budget exceeded.")
        target, release = event["target_id"], event["release_digest"]
        if event["kind"] in {"withdraw", "purge"}:
            # Include any superseded copy whose private manifest names the game.
            releases = {release} if release else set()
            directory = bounded(paths.private, "manifests")
            for manifest in directory.glob("*.json"):
                if json.loads(bounded(directory, manifest.name).read_bytes())["game_id"] == int(target):
                    releases.add(manifest.stem)
            _remove_game(paths, db, target, releases)
        elif event["kind"] == "creator_card":
            owner = fetchone(db, "SELECT username FROM users WHERE id=?", (int(target),))
            if owner and ACCOUNT.fullmatch(owner["username"]):
                _move_all_origins(paths, "a/" + owner["username"])
                if event["reason"] in {"owner_status", "operator_creator", "operator_restore"}:
                    for name in lesson_paths.matching(paths, handle=owner["username"]):
                        _move_all_origins(paths, name)


def inline(paths, event_ids, *, lessons=False):
    """The outbox survives any failed inline rename or lock attempt."""
    if not event_ids and not lessons:
        return
    until = monotonic() + 10
    paths.prepare()
    with publication_lock(paths, "inline") as db:
        events = [row for row in fetchall(db, PENDING) if row["id"] in event_ids]
        if _cascade(db, events):
            events = fetchall(db, PENDING)
        _outcomes(paths, db, events, until)
        if lessons:
            _withdraw_shelves(paths, db, until)
        voice_packs.reconcile(paths, db, utcnow(), _move_all_origins, safety_only=True, deadline=until)
        db.commit()


def _candidates(db, *, reconcile=False, lock_rows=False, game_id=None):
    rows = fetchall(db, """SELECT l.*,g.status,g.status_serial,g.owner_id,g.public_id,
        g.published_at,g.featured,g.remix_count,u.status AS owner_status,
        u.status_serial AS owner_serial,u.username
        FROM catalogue_listings l JOIN games g ON g.id=l.game_id JOIN users u ON u.id=g.owner_id
        """ + (" WHERE l.game_id=?" if game_id is not None else "") +
        " ORDER BY l.game_id" + (" FOR UPDATE" if lock_rows else ""),
        (game_id,) if game_id is not None else ())
    deny = {int(row["target_id"]) for row in fetchall(db, PENDING) if row["kind"] in {"withdraw", "purge"}}
    candidates = {}
    for listing in rows:
        game_id = listing["game_id"]
        if listing["state"] == "blocked" or game_id in deny:
            continue
        if (listing["status"] != "published" or listing["owner_status"] != "active"
                or (listing["game_status_serial"], listing["owner_status_serial"]) !=
                (listing["status_serial"], listing["owner_serial"])
                or fetchone(db, "SELECT 1 FROM game_carousel WHERE game_id=?", (game_id,))
                or not queue.trusted(db, listing["owner_id"])):
            if reconcile and (listing["approved_sha256"] or listing["listed_sha256"]):
                queue.withdraw(db, game_id, "eligibility")
            continue
        approved = listing["approved_sha256"]
        previous = listing["listed_sha256"]
        for key in dict.fromkeys([previous, approved]):
            if not key:
                continue
            revision = fetchone(db, """SELECT r.*, v.html_path, v.runtime_type, v.id version_id, v.validation_json
                FROM publication_revisions r JOIN game_versions v
                ON v.game_id=r.game_id AND v.version_number=r.version_number
                WHERE r.revision_sha256=? AND r.game_id=?""", (key, game_id))
            if not revision or not revision["html_path"] or revision["runtime_type"] in {"external_launch", "external_embed"}:
                continue
            row = dict(listing)
            row.update(dict(revision))
            manifest = bytes(row["manifest_bytes"])
            meta = bytes(row["metadata_bytes"])
            evidence = json.loads(row["inventory_bytes"])
            terms = empty_terms(game_id)
            if bytes(row["terms_bytes"]) != terms or row["search_terms_sha256"] != digest(terms):
                if reconcile:
                    queue.withdraw(db, game_id, "content_terms_policy")
                    break
                continue
            if (digest(manifest) != row["release_digest"] or digest(meta) != row["metadata_sha256"]
                    or json.loads(meta)["creation_type"] != "game" or evidence["flags"] or evidence["static_origins"]
                    or _held(db, row["release_digest"])):
                continue
            row["render_proof"] = _value(db, f"render-proof:{key}")
            row["was_listed"] = key == previous
            proof = row["render_proof"]
            row["ready"] = bool(proof and not proof["remote_origins"] and (
                row["was_listed"] or (listing["render_status"] == "passed"
                                      and proof.get("approved_at") == listing["approved_at"])))
            if row["ready"]:
                row["approved_at"] = row["render_proof"].get("approved_at") or row["approved_at"]
            candidates[(game_id, key)] = row
    return candidates


def _identity(db, rows, events):
    return ([(key, row["status_serial"], row["owner_serial"], row["ready"], row["was_listed"])
             for key, row in rows.items()], [event["id"] for event in events],
            [tuple(row[key] for key in ("kind", "target_id", "revoked_on")) for row in
             fetchall(db, "SELECT kind,target_id,revoked_on FROM lesson_revocations ORDER BY kind,target_id")])


def _install(paths, row, folder):
    release = row["release_digest"]
    target = bounded(paths.public, "r/" + release)
    if not ACCOUNT.fullmatch(row["username"]):
        raise PublicationError("Invalid creator handle.")
    if not target.exists():
        manifest_name = f"manifests/{release}"
        immutable(bounded(paths.private, manifest_name + ".json"), bytes(row["manifest_bytes"]), private=True)
        immutable(bounded(paths.private, manifest_name + ".owner"),
                  canonical(row["username"]), private=True)
        manifest = json.loads(row["manifest_bytes"])
        immutable(bounded(paths.private, manifest_name + ".paths"),
                  f"{row['game_id']}\t{row['username'].lower()}\n".encode(), private=True)
        immutable(bounded(paths.private, manifest_name + ".sizes"),
                  "".join(f"{item['bytes']}\t{item['path']}\n" for item in manifest["files"]).encode(),
                  private=True)
        times = {file.relative_to(folder).as_posix(): file.stat().st_mtime_ns
                 for file in folder.rglob("*") if file.is_file()}
        atomic(bounded(paths.private, manifest_name + ".times"), canonical(times), private=True)
        target.parent.mkdir(exist_ok=True)
        folder.rename(target)


def _media(paths, row):
    if row["picture_bytes"] is not None:
        payload = bytes(row["picture_bytes"])
        key = digest_name(row["card_image_sha256"])
        if digest(payload) != key:
            raise PublicationError("Frozen picture changed.")
        immutable(bounded(paths.public, f"c/{row['game_id']}/{key}.webp"), payload)


def _creator_avatars(paths, db, receipts):
    retained = set()
    for owner, receipt in receipts.items():
        handle = receipt["card"]["handle"]
        if not ACCOUNT.fullmatch(handle):
            raise PublicationError("Invalid creator handle.")
        sha = receipt["card"]["avatar_sha256"]
        if sha is not None:
            name = f"a/{handle}/{digest_name(sha)}.webp"
            payload = b64decode(receipt["avatar"], validate=True)
            if digest(payload) != sha:
                raise PublicationError("Approved avatar changed.")
            immutable(bounded(paths.public, name), payload)
            retained.add(name)
        _put(db, f"public-card:{owner}", receipt)
    for file in bounded(paths.public, "a").glob("*/*.webp"):
        name = file.relative_to(paths.public).as_posix()
        if name not in retained:
            _move_all_origins(paths, name)


def _current(paths, signer):
    return _read_catalogue(paths, signer.verify_manifest)


def _read_catalogue(paths, verify):
    pointer = bounded(paths.public, BASE + "current.json")
    if not pointer.exists():
        return None, {}
    index = json.loads(pointer.read_bytes())
    validate("cataloguePointer", index)
    name = f"e/{index['epoch']}/g/{index['generation']}/manifest.json"
    if name != index["manifest"] or not re.fullmatch(r"[0-9a-f]{32}", index["epoch"]):
        raise PublicationError("Invalid catalogue pointer.")
    data = bounded(paths.public, BASE + name).read_bytes()
    signature = bounded(paths.public, BASE + name.removesuffix(".json") + ".sig").read_bytes()
    proof = json.loads(signature)
    validate("catalogueSignature", proof)
    if digest(data) != index["manifest_sha256"] or (verify is not None and not verify(data, proof)):
        raise PublicationError("Last catalogue did not verify.")
    manifest = json.loads(data)
    validate("catalogueManifest", manifest)
    if any(manifest[key] != index[key] for key in ("epoch", "generation", "issued_at")):
        raise PublicationError("Catalogue pointer and manifest disagree.")
    docs = {}
    for item in manifest["files"]:
        sha = digest_name(item["sha256"])
        if item["path"] != f"blobs/{sha}.json":
            raise PublicationError("Invalid catalogue blob path.")
        blob = bounded(paths.public, BASE + item["path"]).read_bytes()
        if digest(blob) != sha or len(blob) != item["bytes"]:
            raise PublicationError("Last catalogue blob did not verify.")
        docs.setdefault(item["role"], []).append(json.loads(blob))
    return manifest, docs


def _coverage(docs, now):
    old = {record["game_id"]: record for record in docs.get("games", [{"records": []}])[0]["records"]}
    removals = {item["game_id"]: item["withdrawn_on"]
                for item in docs.get("withdrawn", [{"entries": []}])[0]["entries"]
                if item["withdrawn_on"] > (now - timedelta(days=14)).date().isoformat()}
    return old, removals


def _published_purge(paths, db, events):
    """Purge local derived bytes under the lock. The consumer receipt is separate."""
    if recovery.active(paths):
        return
    for item in events:
        if item["kind"] != "purge" or _value(db, f"purged:{item['id']}"):
            continue
        game_id = int(item["target_id"])
        release = digest_name(item["release_digest"])
        if _held(db, release):
            continue
        request = fetchone(db, """SELECT actor_id FROM audit_events
            WHERE action='publication.purge' AND entity_id=? AND actor_id IS NOT NULL
            ORDER BY id DESC LIMIT 1""", (release,))
        if not request:
            raise PublicationError("A purge request has no recorded administrator.")
        for directory in ((paths.private, "withdrawn"), (paths.private, "staging"), (paths.control, "killed")):
            root = bounded(*directory)
            for tree in root.glob(f"*/r/{release}"):
                safe = bounded(root, tree.relative_to(root).as_posix())
                shutil.rmtree(safe)
            for tree in root.glob(f"*/c/{game_id}"):
                safe = bounded(root, tree.relative_to(root).as_posix())
                shutil.rmtree(safe)
        for suffix in (".json", ".owner", ".times", ".paths", ".sizes"):
            bounded(paths.private, f"manifests/{release}{suffix}").unlink(missing_ok=True)
        rows = fetchall(db, "SELECT revision_sha256 FROM publication_revisions WHERE game_id=? AND release_digest=?",
                        (game_id, release))
        for row in rows:
            db.execute("DELETE FROM publication_state WHERE state_key=?", ("render-proof:" + row["revision_sha256"],))
        db.execute("DELETE FROM publication_revisions WHERE game_id=? AND release_digest=?", (game_id, release))
        log = bounded(paths.private, f"purge/{item['id']}.json")
        receipt = (json.loads(log.read_bytes()) if log.exists()
                   else {"release_digest": release, "at": iso(), "actor": request["actor_id"]})
        if receipt["release_digest"] != release:
            raise PublicationError("A purge receipt names another release.")
        immutable(log, canonical(receipt), private=True)
        _put(db, f"purged:{item['id']}", receipt)


def _acknowledge(db, events, selected, now):
    for event in events:
        if event["kind"] == "purge" and not _value(db, f"purged:{event['id']}"):
            continue
        if event["kind"] == "render" and int(event["target_id"]) not in selected:
            continue
        db.execute("UPDATE publication_outbox SET processed_at=? WHERE id=?", (iso(now), event["id"]))


def _withdraw_shelves(paths, db, until=None):
    revoked = {(row["kind"], row["target_id"]) for row in fetchall(db,
               "SELECT kind,target_id FROM lesson_revocations WHERE kind IN ('key','share','kid')")}
    if not revoked:
        return
    for origin in (paths, _paused_origin(paths)):
        directory = bounded(origin.public, BASE + "lessons")
        for file in directory.glob("*.json"):
            if until is not None and monotonic() > until:
                raise TimeoutError("Inline Lesson withdrawal budget exceeded.")
            sealed = json.loads(bounded(directory, file.name).read_bytes())
            if revoked.intersection({("share", sealed["share"]["id"]), ("key", lesson_key(sealed)),
                                     ("kid", sealed["seal"]["kid"])}):
                _move_all_origins(paths, BASE + "lessons/" + file.name)


def _prune(paths, latest, withdrawn, revoked, now):
    """Retain three recent generations and remove any that expose a withdrawn record."""
    catalogue = bounded(paths.public, BASE.rstrip("/"))
    candidates = []
    for path in catalogue.glob("e/*/g/*/manifest.json"):
        path = bounded(catalogue, path.relative_to(catalogue).as_posix())
        old = json.loads(path.read_bytes())
        candidates.append((old["issued_at"], old["generation"], path, old))
    retained = set()
    for index, (_, _, path, old) in enumerate(sorted(candidates, reverse=True)):
        docs = {item["role"]: item for item in old["files"]}
        games = json.loads(bounded(catalogue, docs["games"]["path"]).read_bytes())["records"]
        shelves = json.loads(bounded(catalogue, docs["lesson-shelves"]["path"]).read_bytes())["shelves"]
        stale = any(record["game_id"] in withdrawn for record in games)
        stale |= any(entry.get("key") in revoked for shelf in shelves for entry in shelf["entries"])
        stale |= any(not bounded(catalogue, entry["lesson"]["path"]).is_file()
                     for shelf in shelves for entry in shelf["entries"] if "lesson" in entry)
        expired = index >= 3 and old["issued_at"] < iso(now - timedelta(minutes=10))
        if old != latest and (stale or expired):
            shutil.rmtree(path.parent)
        else:
            retained.update(item["path"] for item in old["files"])
            retained.update(entry["lesson"]["path"].split("/")[-1]
                            for shelf in shelves for entry in shelf["entries"] if "lesson" in entry)
    for folder in ("blobs", "lessons"):
        for path in bounded(catalogue, folder).glob("*.json"):
            if path.relative_to(catalogue).as_posix() not in retained and path.name not in retained:
                bounded(catalogue, path.relative_to(catalogue).as_posix()).unlink()


class Publisher:
    def __init__(self, paths, signer, builder, *, checkpoint=None, additions=False,
                 clock=utcnow, checkpoint_timeout=5, enforce_control=False, checks=None):
        self.paths, self.signer, self.builder = paths, signer, builder
        self.checkpoint, self.additions, self.clock = checkpoint, additions, clock
        self.checkpoint_timeout = checkpoint_timeout
        self.enforce_control = enforce_control
        self.checks = checks
        self.conditions = set()

    def run(self):
        self.paths.prepare()
        self.conditions.clear()
        with file_lock(bounded(self.paths.control, "publisher.run.lock"), 0), deadline(900):
            if self.checks:
                self.conditions.update(self.checks())
            with get_db() as db:
                if not successor(db, active_kid(db)):
                    self.conditions.add("lesson-successor-unavailable")
            result = self._preflight()
            if result:
                if result == "R3":
                    subprocess.run([recovery.TOOL, self.paths.public, self.paths.private, self.paths.control],
                                   check=True, timeout=20)
                return result
            staging_root = bounded(self.paths.private, "staging")
            staging_root.mkdir(mode=0o700, exist_ok=True)
            with TemporaryDirectory(dir=staging_root) as name:
                result = self._tick(Path(name))
                if result in {"published", "unchanged"}:
                    with get_db() as db:
                        if not fetchone(db, """SELECT 1 FROM publication_outbox WHERE processed_at IS NULL
                            AND kind IN ('withdraw','purge','creator_card') LIMIT 1"""):
                            bounded(self.paths.control, "inline-pending").unlink(missing_ok=True)
                    atomic(bounded(self.paths.control, "publisher-success"),
                           str(int(self.clock().timestamp())).encode(), private=True)
                return result

    def _preflight(self):
        paths = self.paths
        if not hasattr(self.checkpoint, "preflight"):
            return None
        with publication_lock(paths, "restore-check") as db:
            current, docs = _current(paths, self.signer)
            plan = read_json(recovery.state(paths, "epoch-plan"))
            held = bounded(paths.control, "hold").exists()
            if plan and not held:
                remote = self.checkpoint.read()
                heartbeat_epoch = plan.get("heartbeat_epoch") or plan["epoch"]
                if remote and (remote["epoch"] not in {heartbeat_epoch, plan["next_epoch"]} or
                        (remote["epoch"] == heartbeat_epoch and remote["generation"] > plan["floor"])):
                    raise PublicationError("The signed high-water changed after restore import.")
                self.checkpoint.rotation = (heartbeat_epoch, plan["next_epoch"])
                return None
            self.checkpoint.rotation = None
            if held:
                signal = "restore-held"
                cause = bounded(paths.control, "hold").read_text().strip()
                if cause in {"R3", "R4"}:
                    # Re-evaluate automatic holds for status and the necessary
                    # pause, while keeping ordinary generation writes gated.
                    observed = self.checkpoint.preflight(db, current, self.clock(), self.conditions)
                    if observed in {"R3", "R4"}:
                        signal = observed
            elif recovery.state(paths, "imported").exists():
                signal = "restore-planning"
            else:
                signal = self.checkpoint.preflight(db, current, self.clock(), self.conditions)
            atomic(recovery.state(paths, "restore-signal"),
                   canonical({"signal": signal or next(iter(sorted(self.conditions & {"restore-R1", "restore-R5"})), None)}),
                   private=True)
            if signal == "R2":
                queue.write_lock(db)
                recovery.self_import(paths, db, self.checkpoint, current, docs, self.clock())
                db.commit()
                return None
            if signal:
                if signal == "R3" and not kill_state(paths.control).pause:
                    recovery.write_lines(paths, ["pause restore R3"])
                queue.write_lock(db)
                apply_kills(db, kill_state(paths.control))
                _candidates(db, reconcile=True)
                events = fetchall(db, PENDING)
                if _cascade(db, events):
                    events = fetchall(db, PENDING)
                _outcomes(paths, db, events)
                db.commit()
            return signal

    def _hold_additions(self, kills, paused):
        root = self.paths.control
        return (self.conditions.intersection({"canary", "header-drift", "publication-budget-limit", "account-budget"}) or paused or recovery.active(self.paths) or (root / "additions-off").exists() or (root / "hold").exists() or (root / "restore-pause").exists()
                or (self.enforce_control and (
                    not kills.readable or not (root / "kill-list.txt").is_file()
                    or (root / "kill-input-error").exists())))

    @staticmethod
    def _allowed(kills, row):
        handle = row["username"].lower()
        game_id = str(row["game_id"])
        return not kills.targets.intersection({("game", game_id), ("creator", handle),
                                               ("restore-game", game_id), ("restore-creator", handle)})

    def _tick(self, staging):
        paths, now = self.paths, self.clock()
        kills = kill_state(paths.control)
        paused = bounded(paths.control, "pause").exists() or kills.pause or bounded(paths.control, "restore-pause").exists()
        enabled = self.additions and self.checkpoint and not self._hold_additions(kills, paused)
        with get_db() as db:
            initial = _candidates(db)
        staged = {}
        rebuilding = not paused and not (paths.public / BASE / "current.json").exists()
        if enabled or rebuilding:
            by_release = {}
            for key, row in initial.items():
                if not enabled and not row["was_listed"]:
                    continue
                if not bounded(paths.public, "r/" + digest_name(row["release_digest"])).exists():
                    try:
                        release = row["release_digest"]
                        if release not in by_release:
                            by_release[release] = stage_release(paths, row, staging)
                        staged[key] = by_release[release]
                    except (PublicationError, OSError, ValueError):
                        # E1 records a changed approved package as a withdrawal.
                        staged[key] = None
        with publication_lock(paths, "publisher") as db:
            current, docs = _current(paths, self.signer)
            old, removals = _coverage(docs, now)
            previous_removals = set(removals)
            lock_rows = bool(queue.write_lock(db))
            kills = kill_state(paths.control)
            apply_kills(db, kills)
            rows = _candidates(db, reconcile=True, lock_rows=lock_rows)
            events = fetchall(db, PENDING)
            denied = {int(event["target_id"]) for event in events if event["kind"] in {"withdraw", "purge"}}
            rows = {key: row for key, row in rows.items() if key[0] not in denied}
            if _cascade(db, events):
                rows = _candidates(db, lock_rows=lock_rows)
                events = fetchall(db, PENDING)
            _outcomes(paths, db, events)
            _withdraw_shelves(paths, db)
            new = []
            selected = {}
            paused = bounded(paths.control, "pause").exists() or kills.pause or bounded(paths.control, "restore-pause").exists()
            enabled = self.additions and self.checkpoint and not self._hold_additions(kills, paused)
            physically_paused = bounded(paths.control, "pause").exists()
            tree_origin = _paused_origin(paths) if physically_paused else paths
            if paused:
                _put(db, "publication-pause", True)
            else:
                db.execute("DELETE FROM publication_state WHERE state_key='publication-pause'")
            for expiry in fetchall(db, "SELECT state_key,value_bytes FROM publication_state WHERE state_key LIKE 'grace:%'"):
                old_tree = json.loads(expiry["value_bytes"])
                if old_tree["until"] <= iso(now):
                    in_use = any(row["release_digest"] == old_tree["release"] and row["ready"]
                                 and (row["was_listed"] or enabled) for row in rows.values())
                    if not in_use:
                        _move_all_origins(paths, "r/" + digest_name(old_tree["release"]), hold=_held(db, old_tree["release"]))
                    db.execute("DELETE FROM publication_state WHERE state_key=?", (expiry["state_key"],))
            possible = {
                row["game_id"]: row for key, row in rows.items()
                if row["ready"] and (
                    row["was_listed"] or enabled)
                and self._allowed(kills, row)
                and (staged.get(key) is not None or release_present(tree_origin, row))
            }
            excluded = _lineage(possible)
            for game_id in sorted(excluded):
                _put(db, f"lineage:{game_id}", "parent_not_listed")
            for key, row in rows.items():
                game_id = row["game_id"]
                active = row["was_listed"] or enabled
                if not active or game_id in excluded or not self._allowed(kills, row):
                    continue
                if key in staged and ((not row["was_listed"] and enabled) or (rebuilding and row["was_listed"])):
                    folder = staged[key]
                    if folder is None:
                        queue.withdraw(db, game_id, "tree_mismatch")
                        _remove_game(paths, db, game_id, {row["release_digest"]})
                        selected.pop(game_id, None)
                        continue
                    if folder.exists():
                        _install(paths, row, folder)
                        new.append((game_id, row["release_digest"]))
                if release_present(tree_origin, row):
                    if row["ready"]:
                        selected[game_id] = row
                elif row["was_listed"] or bounded(paths.public, "r/" + row["release_digest"]).exists():
                    queue.withdraw(db, game_id, "tree_mismatch")
                    _remove_game(paths, db, game_id, {row["release_digest"]})
                    selected.pop(game_id, None)
            missing = _lineage(selected)
            reapproval = (excluded | missing) & old.keys()
            _lineage_withdraw(db, reapproval)
            for game_id in sorted(missing | excluded):
                row = selected.pop(game_id, None) or possible[game_id]
                if game_id not in (reapproval | excluded):
                    _put(db, f"lineage:{game_id}", "parent_not_listed")
                _remove_game(paths, db, game_id, {row["release_digest"]})
            # MariaDB starts the read after the installed trees and withdrawal events.
            # SQLite retains its single write transaction across E1 and E2.
            if lock_rows:
                db.commit()
                db.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            rows = _candidates(db)
            events = fetchall(db, PENDING)
            selected = {game_id: row for game_id, row in selected.items()
                        if (game_id, row["revision_sha256"]) in rows}
            late_missing = _lineage(selected)
            if late_missing:
                _lineage_withdraw(db, late_missing & old.keys())
                for game_id in sorted(late_missing):
                    row = selected.pop(game_id)
                    if game_id not in old:
                        _put(db, f"lineage:{game_id}", "parent_not_listed")
                    _remove_game(paths, db, game_id, {row["release_digest"]})
                rows = _candidates(db)
                events = fetchall(db, PENDING)
            recent = current and current["issued_at"] > iso(now - timedelta(seconds=30))
            plan = read_json(recovery.state(paths, "epoch-plan"))
            continuity = read_json(recovery.state(paths, "continuity"))
            allow_rotation = bool(self.checkpoint and (not recent or plan or continuity))
            while True:
                for game_id in old.keys() - selected.keys():
                    removals[game_id] = now.date().isoformat()
                for game_id in selected:
                    removals.pop(game_id, None)
                try:
                    documents, shelf_files = self.builder(db, selected, removals, docs, now, allow_rotation=allow_rotation)
                    break
                except SealRotationDeferred:
                    db.commit()
                    return "unchanged" if self.checkpoint else "checkpoint-unavailable"
                except InvalidListing as error:
                    game_id = error.game_id
                    row = selected.pop(game_id)
                    queue.withdraw(db, game_id, "record_validation_failure")
                    _put(db, f"lineage:{game_id}", "record_validation_failure")
                    self.conditions.update({"record-validation-failure", f"record-validation-failure:{game_id}"})
                    _remove_game(paths, db, game_id, {row["release_digest"]})
                    excluded_children = _lineage(selected)
                    _lineage_withdraw(db, excluded_children & old.keys())
                    for child in excluded_children:
                        row = selected.pop(child)
                        if child not in old:
                            _put(db, f"lineage:{child}", "parent_not_listed")
                        _remove_game(paths, db, child, {row["release_digest"]})
                    rows = _candidates(db)
                    events = fetchall(db, PENDING)
                finally:
                    self.conditions.update(getattr(self.builder, "revocation_conditions", ()))
            if self.conditions & {"lesson-revocations-compacted", "lesson-seal-key-rotated", "lesson-seal-key-withdrawn"}:
                _withdraw_shelves(paths, db)
            if paused and "lesson-shelves" in documents:
                shelf_files = {name: payload for name, payload in shelf_files.items()
                               if bounded(tree_origin.public, name[1:]).is_file()}
                for document in documents["lesson-shelves"]:
                    for shelf in document["shelves"]:
                        shelf["entries"] = [entry for entry in shelf["entries"] if "lesson" not in entry
                                            or ("/" + BASE + entry["lesson"]["path"]) in shelf_files]
                    document["shelves"] = [shelf for shelf in document["shelves"] if shelf["entries"]]
            voice = getattr(self.builder, "voice_packs", None)
            lesson_exports = list(voice.exports(db, shelf_files)) if voice else []
            voice_packs.reconcile(paths, db, now, _move_all_origins,
                                  keep={pack["pack"] for _, pack, _ in lesson_exports if pack})
            files = {}
            for role in ROLES:
                for document in documents[role]:
                    data = canonical(document)
                    sha = digest(data)
                    files[(role, sha)] = data
            previous_roles = [(file["role"], file["sha256"]) for file in current["files"]] if current else []
            unchanged = list(files) == previous_roles
            recent_heartbeat = current and current["issued_at"] > iso(now - timedelta(minutes=15))
            if (current and not (plan or continuity) and (recent or (unchanged and recent_heartbeat))) or not self.checkpoint:
                if current and unchanged:
                    # The current signed view already reflects these outcomes.
                    _published_purge(paths, db, events)
                    _acknowledge(db, events, selected, now)
                db.commit()
                return "unchanged" if self.checkpoint else "checkpoint-unavailable"

            last = fetchone(db, """SELECT epoch,generation,allocation_high_water FROM publication_state
                WHERE generation IS NOT NULL ORDER BY generation DESC LIMIT 1""")
            if current and not (continuity or plan) and (not last or last["generation"] < current["generation"] or last["epoch"] != current["epoch"]):
                raise PublicationError("Catalogue state requires restore reconciliation.")
            previous_epoch = plan["epoch"] if plan else None
            epoch = plan["next_epoch"] if plan else continuity["epoch"] if continuity else last["epoch"] if last else secrets.token_hex(16)
            generation = 1 + max(last["generation"] if last else 0, (plan or continuity or {}).get("floor", 0))
            previous_number = 0 if plan else current["generation"] if current else generation - 1
            kind = "epoch_start" if plan or not previous_number else "heartbeat" if current and unchanged else "change"
            manifest = {"format": "cbg-catalogue/4", "format_revision": 1,
                        "issuer": "https://teachers.games", "audience": "https://classboardgames.com",
                        "epoch": epoch, "previous_epoch": previous_epoch, "generation": generation,
                        "previous_generation": previous_number,
                        "kind": kind,
                        "issued_at": iso(now), "fresh_until": iso(now + timedelta(hours=1)),
                        "record_format": "cbg-published-game/4", "deprecation": None,
                        "counts": {"listed": len(documents["games"][0]["records"]), "withdrawn": len(removals),
                                   "shelf_lessons": len(shelf_files),
                                   "revoked_lessons": len(documents["lessons-revoked"][0]["entries"])},
                        "files": [{"role": role, "path": f"blobs/{sha}.json", "bytes": len(data), "sha256": sha}
                                  for (role, sha), data in files.items()]}
            validate("catalogueManifest", manifest)
            data = canonical(manifest)
            sha = digest(data)
            if last is None:
                register.seed(paths, db)
            _, reservations = register.receipts(paths)
            remote = getattr(self.checkpoint, "evidence", {}).get("heartbeat") or {}
            high = max(last["allocation_high_water"] if last else 0, reservations.get("game", 0),
                       remote.get("max_game_id", 0), (plan or {}).get("high_game_id", 0),
                       fetchone(db, "SELECT MAX(id) AS high FROM games")["high"] or 0,
                       fetchone(db, "SELECT MAX(game_id) AS high FROM game_delete_tombstones")["high"] or 0)
            db.execute("""INSERT INTO publication_state(state_key,epoch,generation,manifest_sha256,
                issued_at,max_game_id,allocation_high_water) VALUES (?,?,?,?,?,?,?)""",
                       (f"generation:{generation}", epoch, generation, sha, iso(now), high, high))
            identity = _identity(db, rows, events)
            db.commit()
            register.note(paths, [{"event": "checkpoint", "epoch": epoch, "generation": generation,
                                   "previous_epoch": previous_epoch, "issued_at": iso(now), "time": iso(now),
                                   "max_game_id": high, "manifest_sha256": sha}])
            atomic(bounded(paths.private, "state/latest.json"),
                   canonical({"epoch": epoch, "generation": generation, "manifest_sha256": sha,
                              "issued_at": iso(now)}), private=True)
            expected = self.signer.checkpoint(manifest, high)
        signed = self.signer.manifest(data)
        validate("catalogueSignature", signed)
        signature = canonical(signed)
        for filename, blob in (("manifest.json", data), ("manifest.sig", signature)):
            atomic(bounded(staging, filename), blob, private=True)
        for (_, blob_hash), blob in files.items():
            atomic(bounded(staging, f"blobs/{blob_hash}.json"), blob, private=True)
        verified = False
        try:
            received = self.checkpoint(expected, timeout=self.checkpoint_timeout)
            verified = isinstance(received, bytes) and hmac.compare_digest(received, expected)
        except (OSError, ValueError, TimeoutError, PublicationError):
            verified = False
        with publication_lock(paths, "publisher") as db:
            lock_rows = bool(queue.write_lock(db))
            if (not verified or _identity(db, _candidates(db, lock_rows=lock_rows), fetchall(db, PENDING)) != identity
                    or any(not release_present(tree_origin, row) for row in selected.values())
                    or (not paused and any(not voice_packs.export_allowed(db, ref)
                                           for ref, _, _ in lesson_exports))
                    or kill_state(paths.control) != kills
                    or bounded(paths.control, "pause").exists() != physically_paused
                    or (enabled and self._hold_additions(kills, paused))):
                for game_id, release in new:
                    move_out(paths, "r/" + release, hold=_held(db, release))
                db.commit()
                return "checkpoint-rejected" if not verified else "changed-during-checkpoint"
            _published_purge(paths, db, events)
            if not paused:
                for row in selected.values():
                    _media(paths, row)
                if hasattr(self.builder, "card_receipts"):
                    _creator_avatars(paths, db, self.builder.card_receipts)
                for ref, pack, payload in lesson_exports:
                    if pack:
                        voice_packs.install(paths, db, ref, pack, payload)
            for (role, blob_hash), blob in files.items():
                immutable(bounded(paths.public, BASE + f"blobs/{blob_hash}.json"), blob)
            for name, blob in shelf_files.items():
                prefix = "/" + BASE + "lessons/"
                if not name.startswith(prefix) or name != prefix + digest(blob) + ".json":
                    raise PublicationError("Invalid shelf lesson path.")
                if not paused:
                    lesson_paths.register(paths, db, name[1:], blob)
                    immutable(bounded(paths.public, name[1:]), blob)
            name = f"e/{epoch}/g/{generation}/manifest"
            immutable(bounded(paths.public, BASE + name + ".json"), data)
            immutable(bounded(paths.public, BASE + name + ".sig"), signature)
            pointer = {"format": "cbg-catalogue-pointer/4", "epoch": epoch, "generation": generation,
                       "manifest": name + ".json", "manifest_sha256": sha, "issued_at": iso(now)}
            validate("cataloguePointer", pointer)
            if kill_state(paths.control) != kills or bounded(paths.control, "pause").exists() != physically_paused:
                for _, release in new:
                    _move_all_origins(paths, "r/" + release, hold=_held(db, release))
                db.commit()
                return "changed-during-checkpoint"
            trail = {"epoch": epoch, "generation": generation, "time": iso(now)}
            previous_revocations = {(entry["kind"], entry["id"], entry["revoked_on"])
                                    for shard in docs.get("lessons-revoked", ()) for entry in shard["entries"]}
            register.note(paths, [
                *[dict(trail, event="withdrawn", game_id=game) for game in sorted(removals.keys() - previous_removals)],
                *[dict(trail, event="listed", game_id=game, release_digest=row["release_digest"])
                  for game, row in sorted(selected.items())
                  if game not in old or old[game]["release"]["release_digest"] != row["release_digest"]],
                *[dict(trail, event="revoked", kind=row["kind"], id=row["id"])
                  for row in documents["lessons-revoked"][0]["entries"]
                  if (row["kind"], row["id"], row["revoked_on"]) not in previous_revocations],
            ])
            atomic(bounded(paths.public, BASE + "current.json"), canonical(pointer))
            path_lines = []
            for game_id, row in sorted(selected.items()):
                release = row["release_digest"]
                handle = row["username"]
                path_lines.append(f"{game_id}\t{handle.lower()}\tr/{release}\tc/{game_id}\ta/{handle}\n")
            atomic(bounded(paths.control, "published-paths.tsv"), "".join(path_lines).encode(), private=True)
            for game_id, row in selected.items():
                db.execute("DELETE FROM publication_state WHERE state_key=?", (f"lineage:{game_id}",))
                if game_id not in old or old[game_id]["release"]["release_digest"] != row["release_digest"]:
                    _put(db, f"listed-at:{game_id}", iso(now))
                previous = old.get(game_id)
                if previous and previous["release"]["release_digest"] != row["release_digest"]:
                    old_digest = previous["release"]["release_digest"]
                    grace = f"grace:{game_id}"
                    prior = _value(db, grace)
                    if prior and prior["release"] not in {old_digest, row["release_digest"]}:
                        move_out(paths, "r/" + digest_name(prior["release"]), hold=_held(db, prior["release"]))
                    if row["remove_previous"]:
                        move_out(paths, "r/" + digest_name(old_digest), hold=_held(db, old_digest))
                    _put(db, grace, {"release": old_digest, "until": iso(now + timedelta(
                        hours=0 if row["remove_previous"] else 24))})
                db.execute("UPDATE catalogue_listings SET listed_sha256=? WHERE game_id=?",
                           (row["revision_sha256"], game_id))
            revoked = {row["id"] for row in documents["lessons-revoked"][0]["entries"] if row["kind"] == "key"}
            if not recovery.active(paths):
                _prune(paths, manifest, removals.keys(), revoked, now)
            recovery.state(paths, "continuity").unlink(missing_ok=True)
            if plan:
                atomic(recovery.state(paths, "epoch-completed"), canonical({"epoch": epoch, "generation": generation}), private=True)
                recovery.state(paths, "epoch-plan").unlink(missing_ok=True)
                recovery.state(paths, "imported").unlink(missing_ok=True)
                tag = bounded(paths.control, "restore-pause")
                if tag.is_file() and tag.read_text() == "R3":
                    tag.unlink()
            _acknowledge(db, events, selected, now)
            db.commit()
        return "published"
