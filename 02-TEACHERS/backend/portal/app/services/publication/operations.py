"""Private producer monitoring, with local transports for release receipts."""
from datetime import timedelta
import hmac
import json
from secrets import token_hex
from pathlib import Path

from ...db import fetchall, fetchone, get_db
from .. import publication_queue as queue
from ..publication_inventory import canonical, digest
from ..security import iso, parse_iso, utcnow
from .control import kill_state
from . import lesson_paths, observations, register
from .files import PublicationError, atomic, bounded
from .locks import file_lock
from .schemas import validate

URGENT = frozenset({"canary", "header-drift", "inline-withdrawal", "outbox-overdue",
                    "heartbeat-invalid", "kill-input", "kill-log", "pause", "kill-unconfirmed",
                    "lock-overdue", "restore-R2", "restore-R3", "restore-R4", "verify-mismatch",
                    "lesson-revocations-pressure", "lesson-revocations-compacted", "lesson-seal-key-withdrawn", "lesson-seal-key-rotated", "lesson-successor-unavailable"})


def read_json(path, default=None):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return default


def verify_checkpoint(signer, payload, now):
    try:
        if len(payload) > 4096:
            raise ValueError("Oversized checkpoint.")
        record = json.loads(payload)
        validate("heartbeatRecord", record)
        signed = {key: value for key, value in record.items() if key != "sig"}
        expected = signer.mac("cbg-heartbeat-record/2", canonical(signed), record["kid"])
        if (payload != canonical(record) or not hmac.compare_digest(expected, record["sig"])
                or parse_iso(record["issued_at"]) > now + timedelta(minutes=5)):
            raise ValueError("Invalid checkpoint signature or time.")
        return record
    except (ValueError, TypeError, KeyError, PublicationError) as exc:
        raise PublicationError("The off-account heartbeat record is invalid.") from exc


class LocalMonitor:
    """A stand-in with independent read, write, liveness and acceptance operations."""
    def __init__(self, root):
        self.root = Path(root)

    def read(self, *, timeout):
        path = bounded(self.root, "checkpoint.json")
        return path.read_bytes() if path.exists() else None

    def write(self, payload, *, timeout):
        atomic(bounded(self.root, "checkpoint.json"), payload, private=True)

    def ping(self, now):
        atomic(bounded(self.root, "liveness"), iso(now).encode(), private=True)

    def deliver(self, event_id, message, now):
        path = bounded(self.root, f"accepted/{event_id}.json")
        receipt = read_json(path)
        if receipt is None:
            receipt = {"message_id": event_id, "accepted_at": iso(now), "message": message, "status": 202}
            atomic(path, canonical(receipt), private=True)
        return receipt


class Checkpoints:
    def __init__(self, paths, signer, monitor, *, initialize=False, clock=utcnow):
        self.paths, self.signer, self.monitor = paths, signer, monitor
        self.initialize, self.clock = initialize, clock
        self.rotation = None
        self.evidence = {}

    def read(self, *, timeout=5):
        received = self.monitor.read(timeout=timeout)
        if received is None:
            return None
        return verify_checkpoint(self.signer, received, self.clock())

    def __call__(self, payload, *, timeout):
        outgoing = verify_checkpoint(self.signer, payload, self.clock())
        previous = self.read(timeout=timeout)
        if previous:
            permitted_epoch = (previous["epoch"] == outgoing["epoch"] or self.rotation ==
                               (previous["epoch"], outgoing["epoch"]))
            if (not permitted_epoch or previous["generation"] >= outgoing["generation"]
                    or previous["max_game_id"] > outgoing["max_game_id"]):
                raise PublicationError("A higher or unrelated heartbeat already exists.")
        elif self.rotation is None and (not self.initialize or outgoing["generation"] != 1):
            raise PublicationError("Explicit first initialization is required.")
        return self.replace(payload, timeout=timeout)

    def replace(self, payload, *, timeout):
        self.monitor.write(payload, timeout=timeout)
        back = self.monitor.read(timeout=timeout)
        if back is None or not hmac.compare_digest(back, payload):
            raise PublicationError("Heartbeat read-back differs from the signed write.")
        verify_checkpoint(self.signer, back, self.clock())
        atomic(bounded(self.paths.private, "state/acknowledged.json"), payload, private=True)
        return back

    def preflight(self, db, pointer, now, conditions):
        """Return the restore signal that blocks ordinary pointer writes, if any."""
        db_row = fetchone(db, """SELECT epoch,generation,issued_at,manifest_sha256,allocation_high_water FROM publication_state
            WHERE generation IS NOT NULL ORDER BY generation DESC LIMIT 1""")
        db_latest = dict(db_row) if db_row else None
        statefile = bounded(self.paths.private, "state/latest.json")
        own = read_json(statefile)
        history, _ = register.receipts(self.paths)
        journal = register.latest(history)
        witness_path = bounded(self.paths.control, "witness-bundle.json")
        witness = None
        if witness_path.exists():
            from .witness import read_authenticated

            try:
                witness = read_authenticated(self.signer, witness_path)["high_water"]
            except (OSError, ValueError, KeyError, PublicationError):
                conditions.add("witness-invalid")
        try:
            heartbeat = self.read()
            acknowledged = read_json(bounded(self.paths.private, "state/acknowledged.json"))
            if not heartbeat and (db_latest or pointer or not self.initialize):
                raise PublicationError("Previous heartbeat is missing.")
            if acknowledged and heartbeat and (heartbeat["generation"] < acknowledged["generation"] or
                (heartbeat["generation"] == acknowledged["generation"] and heartbeat["epoch"] != acknowledged["epoch"])):
                raise PublicationError("Heartbeat moved behind an acknowledged checkpoint.")
        except (OSError, ValueError, PublicationError):
            heartbeat = None
            conditions.add("heartbeat-invalid")
        sources = [row for row in (db_latest, own, pointer, journal, heartbeat, witness) if row]
        db_generation = db_latest["generation"] if db_latest else 0
        account_record = max((row for row in (own, pointer, journal) if row),
                             default=None, key=lambda row: row["generation"])
        account = account_record["generation"] if account_record else 0
        self.evidence = {"db": db_latest, "account": account_record, "heartbeat": heartbeat, "witness": witness}
        # The publisher writes a new epoch only after an authenticated import.
        # An older witness and retained pointer are then legitimate ancestors.
        links = {row.get("epoch"): row["previous_epoch"] for row in (*history, pointer or {})
                 if row.get("previous_epoch")}
        epochs = sorted(sources, key=lambda row: row["generation"], reverse=True)
        chain = set()
        cursor = epochs[0]["epoch"] if epochs else None
        while cursor and cursor not in chain:
            chain.add(cursor)
            cursor = links.get(cursor)
        incompatible = any(row["epoch"] not in chain for row in sources)
        if heartbeat and heartbeat["generation"] > max(db_generation, account):
            signal = "R3"
            if incompatible:
                conditions.add("restore-R4")
        elif incompatible or (witness and witness["generation"] > max(db_generation, account)):
            signal = "R4"
        elif account > db_generation:
            signal = "R2"
        else:
            if db_latest and (not own or own["generation"] < db_generation):
                atomic(statefile, canonical(db_latest), private=True)
                conditions.add("restore-R1")
            latest = max((row["issued_at"] for row in sources if row.get("issued_at")), default=None)
            if latest and parse_iso(latest) <= now - timedelta(hours=1):
                conditions.add("restore-R5")
            return next((issue for issue in ("heartbeat-invalid", "witness-invalid") if issue in conditions), None)
        conditions.add("restore-" + signal)
        if signal in {"R3", "R4"}:
            root = self.paths.control
            if not (root / "hold").exists():
                atomic(bounded(root, "hold"), signal.encode(), private=True)
            from .recovery import enter
            enter(self.paths, signal)
            if signal == "R3":
                atomic(bounded(root, "restore-pause"), signal.encode(), private=True)
        return signal


class Alerts:
    def __init__(self, paths, alert_channel=None, *, clock=utcnow, emit=print):
        self.paths, self.channel, self.clock, self.emit = paths, alert_channel, clock, emit

    def update(self, conditions=(), *, collect=True):
        root = self.paths.control
        now = self.clock()
        current = set(conditions)
        kills = kill_state(root)
        if (root / "kill-input-error").exists():
            current.add("kill-input")
        if not kills.readable:
            current.add("kill-log")
        if (root / "inline-pending").exists():
            current.add("inline-withdrawal")
        if (root / "pause").exists() or kills.pause:
            current.add("pause")
        sample = read_json(bounded(root, "observations.json"), {})
        report_events = self._collect(current, now) if collect else ()
        if collect:
            current.update(observations.budgets(self.paths, sample))
        with file_lock(bounded(root, "alerts.lock"), 5):
            path = bounded(root, "alerts.json")
            state = read_json(path, {"conditions": [], "kills": {}, "digest": None, "busy": 0})
            if collect:
                current.update(observations.host(self.paths, sample, state, now))
                self._reports(state, report_events, now)
            state["busy"] = state["busy"] + 1 if "run-lock-busy" in current else 0
            if state["busy"] >= 3:
                current.add("run-lock-busy-repeated")
            current.discard("run-lock-busy")
            unconfirmed = False
            for event in kills.events:
                pending = state["kills"].setdefault(event.id, {})
                if pending.get("message_id"):
                    continue
                if not pending or parse_iso(pending["attempted"]) <= now - timedelta(minutes=1):
                    pending["attempted"] = iso(now)
                    receipt = self._deliver(event.id, event.line, now)
                    if receipt:
                        pending.update(receipt)
                unconfirmed |= not pending.get("message_id")
            if unconfirmed:
                current.add("kill-unconfirmed")
            previous = set(state["conditions"])
            repeated = {condition for condition in conditions if condition == "lesson-successor-unavailable"
                        or condition.startswith("lesson-revocations-trimmed:")}
            for condition in sorted((current - previous) | repeated):
                base, _, count = condition.partition(":")
                message = f"{count} older Lesson revocations left out of the catalogue" if count and base == "lesson-revocations-trimmed" else condition
                self.emit("CBG urgent " + message if condition in repeated else "CBG alert started " + message)
                if base in URGENT or condition in repeated:
                    receipt_key = [condition, iso(now)]
                    if condition in repeated:
                        receipt_key.append(token_hex(8))
                    self._deliver(digest(canonical(receipt_key)), message, now)
            for condition in sorted(previous - current):
                self.emit("CBG alert ended " + condition)
            date = now.date().isoformat()
            if now.hour >= 8 and state["digest"] != date:
                later = state.get("report_digest", 0)
                if later:
                    state["report_digest"] = 0
                payload = sorted(current) + ([f"{later} additional safety reports"] if later else [])
                self.emit("CBG daily digest " + (", ".join(payload) or "clear"))
                state["digest"] = date
            state["conditions"] = sorted(current)
            atomic(path, canonical(state), private=True)
            return current

    def _deliver(self, event, message, now):
        if self.channel is None:
            return None
        try:
            receipt = self.channel.deliver(event, message, now)
            if (isinstance(receipt.get("message_id"), str) and receipt["message_id"]
                    and parse_iso(receipt.get("accepted_at", "")) and 200 <= receipt.get("status", 0) < 300):
                return {key: receipt[key] for key in ("message_id", "accepted_at", "status")}
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        return None

    def _reports(self, state, events, now):
        cutoff = iso(now - timedelta(days=1))
        last_games = {game: at for game, at in state.get("report_games", {}).items() if at > cutoff}
        seen = {key: at for key, at in state.get("report_seen", {}).items() if at > cutoff}
        networks = {key: at for key, at in state.get("report_networks", {}).items() if at > cutoff}
        hourly = [at for at in state.get("report_urgent", []) if at > iso(now - timedelta(hours=1))]
        pending = {game: receipt for game, receipt in state.get("report_pending", {}).items()
                   if receipt["issued_at"] > cutoff}
        for event in events:
            key = event["state_key"]
            if key in seen:
                continue
            value = json.loads(event["value_bytes"])
            game = str(value["game"])
            network = game + ":" + value["network"]
            seen[key] = event["issued_at"]
            if network in networks:
                continue
            networks[network] = iso(now)
            if game in last_games or game in pending:
                state["report_digest"] = state.get("report_digest", 0) + 1
                continue
            pending[game] = {"id": digest(key.encode()), "issued_at": event["issued_at"]}
        slots = 12 - len(hourly)
        retry_cutoff = iso(now - timedelta(minutes=1))
        over_limit = len(pending) > slots
        for game, entry in sorted(pending.items(), key=lambda item: item[1]["issued_at"]):
            if slots <= 0:
                break
            if entry.get("attempted", "") > retry_cutoff:
                continue
            slots -= 1
            entry["attempted"] = iso(now)
            message = "Safety report about listed game " + game
            self.emit(message)
            receipt = self._deliver(entry["id"], message, now)
            if receipt:
                del pending[game]
                last_games[game] = iso(now)
                hourly.append(iso(now))
        last_summary = state.get("report_summary_at")
        if over_limit and (not last_summary or last_summary <= iso(now - timedelta(hours=1))):
            state["report_summary_at"] = iso(now)
            self._deliver(digest(canonical(["report-summary", iso(now)])), "Additional safety reports are in the daily digest", now)
        state.update(report_games=last_games, report_seen=seen, report_networks=networks,
                     report_urgent=hourly, report_pending=pending)

    def _collect(self, current, now):
        verify = read_json(bounded(self.paths.control, "verify.json")) or {}
        previous = verify.get("last_full_pass")
        if not previous or parse_iso(previous) <= now - timedelta(hours=24):
            current.add("verify-overdue")
        if verify.get("mismatch"):
            current.add("verify-mismatch")
        try:
            with get_db() as db:
                from ..lesson_sharing import revocation_pressure

                if revocation_pressure(db, now):
                    current.add("lesson-revocations-pressure")
                if fetchone(db, """SELECT 1 FROM publication_outbox WHERE processed_at IS NULL
                         AND created_at<=? LIMIT 1""", (iso(now - timedelta(minutes=10)),)):
                    current.add("outbox-overdue")
                if fetchone(db, """SELECT 1 FROM publication_state WHERE state_key='lock-holder'
                         AND started_at<=?""", (iso(now - timedelta(minutes=2)),)):
                    current.add("lock-overdue")
                if fetchone(db, "SELECT 1 FROM catalogue_listings WHERE render_status='failed' LIMIT 1"):
                    current.add("approval-render-failed")
                if fetchone(db, "SELECT 1 FROM publication_state WHERE state_key LIKE 'breaker-held:%' LIMIT 1"):
                    current.add("breaker-hold")
                if fetchone(db, """SELECT 1 FROM catalogue_listings l JOIN publication_revisions r
                    ON r.revision_sha256=l.pending_sha256 JOIN games g ON g.id=l.game_id
                    WHERE g.thumbnail_path IS NULL AND r.created_at<=? LIMIT 1""",
                    (iso(now - timedelta(hours=24)),)):
                    current.add("screenshot-overdue")
                return observations.reports(db, now)
        except Exception:
            current.add("database-unavailable")
            return ()


def apply_kills(db, kills):
    """Reconcile every historical kill exactly once, even when already cleared."""
    from .. import lesson_sharing

    for event in kills.events:
        verb, *args = event.action
        if verb not in {"game", "creator", "restore", "lesson"}:
            continue
        key = "kill-applied:" + event.id
        if fetchone(db, "SELECT 1 FROM publication_state WHERE state_key=?", (key,)):
            continue
        target, value = args if verb == "restore" else (verb, args[0])
        if target == "lesson":
            if lesson_paths.KEY.fullmatch(value):
                lesson_sharing.revoke(db, "key", value)
            else:
                binding = fetchone(db, "SELECT * FROM lesson_codes WHERE code=?", (value,))
                lesson_sharing.stop_code(db, binding)
                if binding:
                    lesson_sharing.revoke(db, "key", binding["lesson_key"])
                lesson_sharing.revoke(db, "code", value)
        else:
            if target == "game":
                games = fetchall(db, "SELECT id FROM games WHERE id=?", (int(value),))
            else:
                owner = fetchone(db, "SELECT id FROM users WHERE LOWER(username)=?", (value,))
                games = fetchall(db, "SELECT id FROM games WHERE owner_id=?", (owner["id"],)) if owner else []
                if owner:
                    queue.outbox(db, "creator_card", owner["id"], "operator_" + verb)
                    if verb == "creator":
                        from ..lesson_library.moderation import account_visibility

                        account_visibility(db, owner["id"], False)
                        for lesson in fetchall(db, "SELECT id FROM game_cartridges WHERE owner_id=?", (owner["id"],)):
                            lesson_sharing.delete_exports(db, lesson, ())
            for game in games:
                game_id = game["id"]
                queue.withdraw(db, game_id, "operator_" + verb, force=True)
                if fetchone(db, "SELECT 1 FROM catalogue_listings WHERE game_id=?", (game_id,)):
                    db.execute("UPDATE catalogue_listings SET state='blocked' WHERE game_id=?", (game_id,))
                else:
                    db.execute("INSERT INTO catalogue_listings(game_id,state) VALUES (?,'blocked')", (game_id,))
        db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)", (key, canonical(event.time)))
