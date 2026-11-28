#!/usr/bin/env python3
"""Run one isolated PB-17/18 recovery drill and optionally retain its board view."""
import argparse
import base64
from datetime import timedelta
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

PORTAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORTAL))

from scripts import demo_publish_locally as demo


class Drill:
    def __init__(self, fixture, root, output):
        from app import config
        from app.services.publication.operations import Checkpoints, LocalMonitor

        self.fixture, self.root, self.output = fixture, root, output
        self.public = root / "public"
        self.publisher, self.clock, self.game, self.release = demo.setup(fixture, self.public, root)
        self.paths = self.publisher.paths
        self.signer = self.publisher.signer
        self.monitor = LocalMonitor(root / "external-checkpoint")
        self.checkpoint = Checkpoints(self.paths, self.signer, self.monitor, initialize=True, clock=lambda: self.now)
        self.publisher.checkpoint = self.checkpoint
        self.paths.prepare()
        keyring = root / "keyring.json"
        keyring.write_text(json.dumps({"active": "demo", "keys": {"demo": base64.b64encode(demo.FIXTURE_KEY).decode()}}))
        keyring.chmod(0o600)
        self.settings = root / "settings.json"
        self.settings.write_text(json.dumps({**{key: str(value) for key, value in vars(self.paths).items()},
            "keyring": str(keyring), "play_origin": demo.PLAY_ORIGIN, "teacher_origin": "https://teachers.games",
            "local_monitor": str(self.monitor.root)}))
        self.settings.chmod(0o600)
        for file in ("kill-list.txt", "kill-log"):
            (self.paths.control / file).touch()
        self.db_path = config.DB_PATH
        self.witness = root / "external-witness"
        assert self.publisher.run() == "published"
        self.first = self.current()[0]
        self.backup_time = self.first["issued_at"]
        self.save_db(root / "before.sqlite", self.db_path)
        self.saved_pointer = root / "old-public"
        demo.snapshot(self.public, self.saved_pointer)
        self.saved_private = {}
        for relative in ("state/latest.json", "state/acknowledged.json", "register/events.jsonl"):
            self.saved_private[relative] = (self.paths.private / relative).read_bytes()
        self.capture("before")

    @property
    def now(self):
        return self.clock[0]

    def current(self):
        from app.services.publication.producer import _current

        return _current(self.paths, self.signer)

    @staticmethod
    def save_db(target, source):
        with sqlite3.connect(source) as origin, sqlite3.connect(target) as destination:
            origin.backup(destination)

    def rewind(self, *, public=False, register=False):
        self.save_db(self.db_path, self.root / "before.sqlite")
        if public:
            self.public.rename(self.root / "moved-out-public")
            demo.snapshot(self.saved_pointer, self.public)
            for name, data in self.saved_private.items():
                if name.startswith("register/") and not register:
                    continue
                target = self.paths.private / name
                # Replace paths so earlier immutable evidence is untouched.
                temporary = target.with_suffix(".restored")
                temporary.write_bytes(data)
                temporary.replace(target)

    def capture(self, name):
        if self.output:
            demo.snapshot(self.public, self.output / name)

    def observe(self):
        from app.services.publication.witness import observe

        result, _ = observe(self.paths, self.witness, self.now)
        assert not result, result
        return self.witness / "bundle.json"

    def operator(self, tool, *args):
        subprocess.run([PORTAL / "scripts" / tool, self.paths.public, self.paths.private,
                        self.paths.control, *args], check=True, timeout=20)

    def cli(self, *args, code=0):
        result = subprocess.run([sys.executable, "-B", PORTAL / "scripts/run_publisher.py", *args],
                                env={**os.environ, "CBG_PUBLICATION_SETTINGS": str(self.settings)},
                                text=True, capture_output=True, timeout=30)
        assert result.returncode == code, (result.returncode, result.stdout, result.stderr)
        if code:
            assert result.stderr.strip(), ("Missing refusal reason", args)
        return result.stdout.strip()

    def withdraw(self):
        from app.db import get_db
        from app.services.lesson_sharing import revoke

        # Exercise an allocated but never publicly listed id.
        with self.fixture._create_game(self.fixture.alice, "Burned identifier") as response:
            assert response.status_code == 302
        self.burned = self.fixture._game("burned-identifier")["id"]
        with get_db() as db:
            db.execute("DELETE FROM games WHERE id=?", (self.burned,))
            for kind, name in (("key", "l" + "1" * 20), ("code", "23456789a"),
                               ("share", "tg." + "c" * 22), ("kid", "fixture-retired")):
                revoke(db, kind, name)
        with self.fixture._post(self.fixture.admin, f"/admin/games/{self.game}/status",
                                {"status": "quarantined"}) as response:
            assert response.status_code == 302
        self.clock[0] += timedelta(minutes=1)
        assert self.publisher.run() == "published"
        self.second = self.current()[0]
        assert self.checkpoint.read()["max_game_id"] >= self.burned
        self.observe()
        self.capture("before-restore")
        self.recent_register = self.root / "recent-register.jsonl"
        self.recent_register.write_bytes((self.paths.private / "register/events.jsonl").read_bytes())
        self.clock[0] += timedelta(minutes=20)

    def safe(self, *, new_epoch=False):
        from app.db import get_db
        from app.services.publication import register
        from app.services.game_activity import short_code

        head, docs = self.current()
        assert (head["epoch"] != self.first["epoch"]) is new_epoch
        assert head["generation"] > self.second["generation"]
        assert all(record["game_id"] != self.game for shard in docs["games"] for record in shard["records"])
        assert not (self.public / "r" / self.release).exists()
        assert {item["kind"] for item in docs["lessons-revoked"][0]["entries"]} >= {"key", "code", "share", "kid"}
        with get_db() as db:
            assert db.execute("SELECT seq FROM sqlite_sequence WHERE name='games'").fetchone()[0] > self.burned
            assert db.execute("SELECT seq FROM sqlite_sequence WHERE name='users'").fetchone()[0] >= 100000
        with self.fixture._create_game(self.fixture.alice, "Burned identifier") as response:
            assert response.status_code == 302
        new_id = self.fixture._game("burned-identifier-2")["id"]
        assert new_id > self.burned and short_code(new_id) != short_code(self.burned)

    def capture_pause(self):
        if self.output:
            self.capture("paused")
            (self.output / "kill-log-paused").write_bytes((self.paths.control / "kill-log").read_bytes())

    def end(self, notes):
        if self.output:
            self.capture("after")
            log = (self.paths.control / "kill-log").read_bytes()
            (self.output / "kill-log").write_bytes(log)
            head, _ = self.current()
            (self.output / demo.KEY_NAME).write_bytes(demo.FIXTURE_KEY)
            (self.output / demo.KEY_NAME).chmod(0o600)
            (self.output / "README.txt").write_text(
                "Serve before/, before-restore/ if present, then after/. Keep board state between reads.\n"
                "If paused/ is present, first test with paused/ and kill-log-paused. Then apply kill-log.\n"
                "Pin https://play.example.test and use loopback transport. Read /catalogue/v4/current.json.\n"
                "Use HS256 kid demo and the raw bytes in demo-hs256.key outside the docroot.\n"
                f"Before epoch {self.first['epoch']} generation {self.first['generation']}.\n"
                f"After epoch {head['epoch']} generation {head['generation']}.\n"
                "Use the fixture issue times for the consumer clock. Replay kill-log in the same order.\n"
                + notes + "\n", encoding="utf-8")


def r1(drill):
    from app.services.publication import recovery

    state = drill.paths.private / "state/latest.json"
    state.unlink()
    assert drill.publisher.run() == "unchanged"
    assert "restore-R1" in drill.publisher.conditions and state.is_file()
    assert not (drill.paths.control / "hold").exists()
    drill.withdraw()
    drill.rewind()
    drill.clock[0] -= timedelta(minutes=20)
    assert drill.publisher.run() == "published"
    assert "restore-R2" in drill.publisher.conditions
    assert not recovery.active(drill.paths)
    assert not (drill.paths.control / "hold").exists()
    report = json.loads(recovery.state(drill.paths, "restore-import-report").read_bytes())
    assert report["orphans"] is None
    drill.safe()


def r2(drill, from_register=False):
    from unittest.mock import patch

    from app.db import get_db
    from app.services.publication import producer, recovery, register
    from app.services.publication_queue import outbox
    from app.services.publication_inventory import canonical, digest

    drill.withdraw()
    drill.operator("cbg-kill", "creator bob")
    drill.rewind(public=from_register)
    orphan = b"Recoverable fixture"
    evidence = canonical({"game_id": 90001, "version_number": 1, "entry": "index.html",
                          "files": [{"path": "index.html", "bytes": len(orphan), "sha256": digest(orphan)}]})
    orphan_id = digest(evidence)
    (drill.paths.private / "manifests" / (orphan_id + ".json")).write_bytes(evidence)
    target = drill.public / "r" / orphan_id / "index.html"
    target.parent.mkdir(parents=True)
    target.write_bytes(orphan)
    with get_db() as db:
        db.execute("DELETE FROM catalogue_listings WHERE game_id=?", (drill.game,))
        outbox(db, "purge", drill.game, "fixture", drill.release)
    with patch.object(producer, "_prune", side_effect=AssertionError("Pruned during restore")):
        assert drill.publisher.run() == "published"
    assert "restore-R2" in drill.publisher.conditions and recovery.active(drill.paths)
    assert not (drill.paths.control / "hold").exists()
    assert b"restore game " in (drill.paths.control / "kill-log").read_bytes()
    assert b"restore creator bob" in (drill.paths.control / "kill-log").read_bytes()
    assert list((drill.paths.private / "manifests").glob(drill.release + ".json"))
    assert not (drill.paths.private / "purge").exists()
    assert not target.exists()
    recovered, = list((drill.paths.private / "withdrawn").glob(f"*/r/{orphan_id}/index.html"))
    assert recovered.read_bytes() == orphan
    report = json.loads(recovery.state(drill.paths, "restore-import-report").read_bytes())
    orphan_rows = json.loads((drill.paths.private / report["orphans"]).read_bytes())
    assert any(row["release"] == orphan_id and row["held_paths"] and row["files"] for row in orphan_rows)
    drill.safe()
    assert register.merge(drill.paths, drill.recent_register) == 0
    recovery.confirm_handled(drill.paths)


def r3(drill):
    from unittest.mock import patch

    from app.db import get_db
    from app.services.publication import recovery, register
    from app.services.publication.files import PublicationError

    saved = drill.observe()
    old_bundle = drill.root / "old-witness.json"
    old_bundle.write_bytes(saved.read_bytes())
    drill.fixture._create_user("MsLin")
    creator = drill.fixture._login("MsLin")
    with drill.fixture._create_game(creator, "Uppercase handle", action="publish", attested=True) as response:
        assert response.status_code == 302
    demo.fixture_approval(drill.fixture, "uppercase-handle")
    drill.clock[0] += timedelta(minutes=1)
    assert drill.publisher.run() == "published"
    drill.observe()
    assert not register.reserved(drill.paths, "user", "MsLin")
    drill.withdraw()
    sampled = drill.checkpoint.read()
    observed_high = {**sampled, "generation": sampled["generation"] + 1}
    drill.monitor.write(drill.signer.checkpoint(observed_high, sampled["max_game_id"]), timeout=5)
    drill.rewind(public=True, register=True)
    assert drill.publisher.run() == "R3"
    drill.capture_pause()
    assert drill.fixture.anon.post("/register").status_code == 503
    with get_db() as db:
        try:
            recovery.reset_heartbeat(drill.paths, db, drill.checkpoint, old_bundle,
                                     drill.current()[0], "Genuine restore fixture", drill.now)
        except PublicationError as error:
            assert "15 minutes" in str(error), str(error)
        else:
            raise AssertionError("A stale witness cleared a genuine R3.")
    hold = drill.paths.control / "hold"
    hold.unlink()
    assert drill.publisher.run() == "R3" and hold.exists()
    bundle = drill.witness / "bundle.json"
    first = drill.cli("--merge-register", drill.recent_register)
    assert first.startswith("Merged ") and not first.startswith("Merged 0 ")
    assert drill.cli("--merge-register", drill.recent_register) == "Merged 0 register entries."
    assert drill.publisher.run() == "R3"
    assert json.loads(drill.cli("--status"))["restore"]["hold"] == "R3"
    args = ("--restore-import", bundle, "--backup-time", drill.backup_time)
    drill.cli(*args, code=2)
    drill.cli("--restore-import", bundle, "--backup-time",
              drill.backup_time.removesuffix("Z") + "+00:00", "--confirm-kill-replay", code=2)
    drill.cli("--restore-import", bundle, "--backup-time", drill.backup_time[:10] + "Z",
              "--confirm-kill-replay", code=2)
    assert hold.exists()
    drill.cli(*args, "--confirm-kill-replay")
    assert not hold.exists()
    assert drill.publisher.run() == "restore-planning"
    imported = json.loads(drill.cli("--status"))["restore"]["import"]
    assert imported["witness_generation"] == sampled["generation"] and imported["floor"] == observed_high["generation"]
    from app.services.security import iso, parse_iso

    assert imported["cutoff"] == iso(parse_iso(drill.backup_time) - timedelta(minutes=5))
    with get_db() as db:
        row = db.execute("SELECT value_bytes FROM publication_state WHERE state_key='restore-import'").fetchone()
        assert row and json.loads(row["value_bytes"])["cutoff"] == imported["cutoff"]
    planned = drill.cli("--confirm-new-epoch")
    assert drill.publisher.run() == "published"
    assert drill.current()[0]["epoch"] == planned
    assert drill.current()[0]["previous_epoch"] == drill.first["epoch"]
    drill.cli("--confirm-new-epoch", code=2)
    assert not json.loads(drill.cli("--status"))["restore"]["plan"]
    drill.operator("cbg-kill", "resume restore")
    drill.safe(new_epoch=True)
    drill.cli("--confirm-restore-handled")
    assert register.reserved(drill.paths, "user", "MSLIN")
    with patch("app.services.mailer.verification_email", return_value={"ok": True}) as mail:
        drill.fixture._post(drill.fixture.anon, "/register", {"username": "mslin",
            "email": "new-fixture@example.test", "password": "SecurePass!23",
            "password2": "SecurePass!23", "accept": "1"}).close()
        mail.assert_not_called()
    with get_db() as db:
        assert not db.execute("SELECT 1 FROM users WHERE username='mslin' COLLATE NOCASE").fetchone()


def r4(drill):
    from app.db import get_db
    from app.services.publication import recovery
    from app.services.publication.files import PublicationError

    drill.observe()
    prior = drill.monitor.read(timeout=5)
    drill.withdraw()
    drill.rewind(public=True, register=True)
    from app.services.publication.witness import observe
    (drill.monitor.root / "checkpoint.json").unlink()
    assert drill.publisher.run() == "heartbeat-invalid"
    assert not (drill.paths.control / "hold").exists()
    signals, lines = observe(drill.paths, drill.witness, drill.now)
    assert "pointer-regressed" in signals and f"restore game {drill.game}" in lines
    drill.monitor.write(prior, timeout=5)
    bundle = drill.witness / "bundle.json"
    path = drill.paths.control / "witness-bundle.json"
    path.write_bytes(bundle.read_bytes())
    assert drill.publisher.run() == "R4"
    with get_db() as db:
        try:
            recovery.release_hold(drill.paths, db, drill.checkpoint, path, drill.current()[0])
        except PublicationError:
            pass
        else:
            raise AssertionError("A witness ahead of the restored pair released the hold.")
    # The genuine R4 stays held for the import runbook.
    assert (drill.paths.control / "hold").read_text() == "R4"
    assert drill.current()[0]["generation"] == drill.first["generation"]


def false_signals(drill):
    from app.db import get_db
    from app.services.publication import recovery
    from app.services.publication.files import PublicationError

    verified = drill.observe()
    real = drill.current()[0]
    remote = drill.checkpoint.read()
    false_high = {**remote, "generation": remote["generation"] + 3}
    drill.monitor.write(drill.signer.checkpoint(false_high, remote["max_game_id"]), timeout=5)
    drill.operator("cbg-kill", "game 900001")
    (drill.paths.control / "publisher-success").write_text("1")
    assert drill.publisher.run() == "R3"
    assert drill.current()[0] is None
    drill.capture_pause()
    wrong = drill.root / "wrong-bundle.json"
    from app.services.publication_inventory import canonical
    bad = json.loads(verified.read_bytes())
    bad["latest"]["signature"] = base64.b64encode(b'{"alg":"HS256","kid":"demo","sig":"bogus"}').decode()
    wrong.write_bytes(canonical(bad))
    with get_db() as db:
        try:
            recovery.reset_heartbeat(drill.paths, db, drill.checkpoint, wrong, None, "Fixture", drill.now)
        except PublicationError:
            assert (drill.paths.control / "hold").exists()
        else:
            raise AssertionError("An unauthenticated bundle reset the checkpoint.")
        from unittest.mock import patch

        read = drill.monitor.read
        old = read(timeout=5)
        with patch.object(drill.monitor, "read", side_effect=[old, old]):
            try:
                recovery.reset_heartbeat(drill.paths, db, drill.checkpoint, verified, None, "Fixture", drill.now)
            except PublicationError:
                assert (drill.paths.control / "hold").exists()
            else:
                raise AssertionError("A changed read-back resolved R3.")
        recovery.reset_heartbeat(drill.paths, db, drill.checkpoint, verified, None, "Fixture retry", drill.now)
    audit, = (drill.paths.private / "state/heartbeat-resets").glob("*.json")
    assert json.loads(audit.read_bytes())["old"]["generation"] == false_high["generation"]
    drill.operator("cbg-kill", "resume restore")
    assert drill.publisher.run() == "published"
    current = drill.current()[0]
    assert current["epoch"] == real["epoch"] and current["generation"] > false_high["generation"]
    witness = drill.observe()
    state = recovery.state(drill.paths, "latest")
    previous = state.read_bytes()
    state.write_bytes(canonical({**json.loads(previous), "epoch": "f" * 32}))
    assert drill.publisher.run() == "R4"
    assert not (drill.paths.control / "restore-pause").exists()
    with get_db() as db:
        try:
            recovery.release_hold(drill.paths, db, drill.checkpoint, witness, current)
        except PublicationError as error:
            assert "R4" in str(error)
        else:
            raise AssertionError("The conflicting epoch released the hold.")
        state.write_bytes(previous)
        recovery.release_hold(drill.paths, db, drill.checkpoint, witness, current)
    assert not recovery.active(drill.paths)


def r5(drill):
    from app.services.publication import recovery

    drill.clock[0] += timedelta(hours=7)
    assert drill.publisher.run() == "published"
    assert "restore-R5" in drill.publisher.conditions
    assert not any((drill.paths.control / name).exists() for name in ("hold", "pause", "restore-pause"))
    assert not recovery.active(drill.paths)
    assert drill.publisher.run() == "unchanged"
    assert "restore-R5" not in drill.publisher.conditions


def lost_origin(drill):
    drill.public.rename(drill.root / "lost-origin")
    assert drill.publisher.run() == "published"
    head, docs = drill.current()
    assert head["epoch"] == drill.first["epoch"] and head["generation"] > drill.first["generation"]
    assert docs["games"][0]["records"][0]["game_id"] == drill.game


def lost_register(drill):
    from unittest.mock import patch

    from app.db import get_db
    from app.services.lesson_sharing import reserve_code, checked_version
    from app.services.publication import register

    drill.fixture.enterContext(demo.fixture_lesson_signer(drill.root))
    row = demo.reviewed_lesson(drill.fixture)
    # Keep the lesson content in the DB backup but remove the code allocated after it.
    drill.save_db(drill.root / "before.sqlite", drill.db_path)
    with drill.fixture.app.app_context(), get_db() as db:
        lesson = checked_version(db, row, public=True)
        burned_code = reserve_code(db, row, lesson)["code"]
    drill.withdraw()
    drill.rewind()
    ledger = register.path(drill.paths)
    ledger.unlink()
    assert not register.entries(drill.paths)
    assert register.merge(drill.paths, drill.recent_register) > 0
    older = drill.root / "older-register.jsonl"
    older.write_bytes(drill.saved_private["register/events.jsonl"])
    assert register.merge(drill.paths, older) == 0
    assert drill.publisher.run() == "published"
    with drill.fixture.app.app_context(), get_db() as db:
        assert not db.execute("SELECT 1 FROM lesson_codes WHERE code=?", (burned_code,)).fetchone()
        with patch("app.services.lesson_sharing.make_code", side_effect=(burned_code, "23456789a", "333333333")):
            assert reserve_code(db, row, lesson)["code"] == "333333333"
    drill.safe()


def rollback(drill):
    from app.db import get_db
    from app.services.publication import recovery
    from app.publication_schema import TRIGGERS, apply
    from app import migrations
    from unittest.mock import patch
    from app.services.auth_service import audit

    unaffected, _ = demo.lesson_game(drill.fixture)
    drill.clock[0] += timedelta(minutes=1)
    assert drill.publisher.run() == "published"

    with patch.object(migrations, "MIGRATIONS", tuple(row for row in migrations.MIGRATIONS if row[0] <= 22)):
        assert drill.fixture.anon.get("/health/ready").status_code == 200
    flag = drill.paths.control / "writer-freeze"
    flag.touch()
    additions = drill.paths.control / "additions-off"
    additions.touch()
    assert drill.fixture.anon.post("/login").status_code == 503
    assert drill.fixture.anon.get("/health/ready").status_code == 200
    drill.operator("cbg-kill", "pause rollback")
    drill.capture_pause()
    with get_db() as db:
        audit(db, None, "admin.game_status", "game", str(drill.game), {"status": "quarantined"})
        db.execute("UPDATE audit_events SET created_at=? WHERE action='admin.game_status'",
                   ((drill.now + timedelta(seconds=1)).isoformat().replace("+00:00", "Z"),))
        for trigger in TRIGGERS.values():
            db.execute(f"DROP TRIGGER {trigger}")
        db.execute("UPDATE games SET status='quarantined' WHERE id=?", (drill.game,))
        db.execute("UPDATE games SET status='published' WHERE id=?", (drill.game,))
    with get_db() as db:
        recovery.reconcile_gap(drill.paths, db, drill.now, drill.signer)
        apply(db)
    drill.clock[0] += timedelta(hours=7)
    assert drill.publisher.run() == "published"
    assert "restore-R5" in drill.publisher.conditions
    assert not (drill.paths.control / "hold").exists()
    _, docs = drill.current()
    assert [record["game_id"] for record in docs["games"][0]["records"]] == [unaffected]
    drill.operator("cbg-kill", "resume rollback")
    flag.unlink()
    additions.unlink()
    assert not (drill.paths.control / "pause").exists()
    assert drill.fixture.anon.get("/health/ready").status_code == 200


CASES = {"r1": r1, "r2": r2, "r2-register": lambda drill: r2(drill, True), "r3": r3, "r4": r4,
         "r5": r5, "lost-origin": lost_origin, "lost-register": lost_register, "b-a-b": rollback,
         "false-signals": false_signals}
BOARD = {
    "r1": "The state-file repair alone changes no public state. Apply the later same-epoch restore lines after the simulated lost commit.",
    "r2": "Apply restore lines as board-only withdrawals. The original game stays out.",
    "r2-register": "Apply the restore log despite an older retained folder. Keep the original game withdrawn.",
    "r3": "Apply the restore lines and Lesson revocations. Keep the new epoch held until explicit acceptance. After acceptance, keep the withdrawn game out.",
    "r4": "Observe the regressed pointer and keep the last accepted board generation. The restored portal stays held.",
    "false-signals": "Apply the pause first. Keep the current accepted epoch and apply the verified resume.",
    "b-a-b": "Apply pause before launch. Apply the later resume only after reconciliation. The original approval was invalidated.",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output.resolve() if args.output else None
    if output and (output.exists() or any((parent / ".git").exists() for parent in output.parents)):
        parser.error("Choose a new output path outside a Git checkout.")
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.mkdir()
    fixture = demo.authz._AuthzApp()
    try:
        fixture.setUp()
        with TemporaryDirectory(dir=output.parent if output else None) as folder:
            drill = Drill(fixture, Path(folder), output)
            CASES[args.case](drill)
            drill.end(BOARD.get(args.case, "Continue in the current accepted epoch."))
            print(f"{args.case}: passed")
    finally:
        fixture.doCleanups()
        if hasattr(fixture, "_tmp"):
            fixture.tearDown()


if __name__ == "__main__":
    main()
