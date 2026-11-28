#!/usr/bin/env python3
"""Run the release B producer without starting Flask or migrating a database."""
import argparse
import json
from pathlib import Path
import sys
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config
from app.db import fetchone, get_db
from app.services.publication.files import PublicationError
from app.services.publication.locks import Deadline, LockBusy
from app.services.publication.operations import Alerts, Checkpoints, LocalMonitor, read_json
from app.services.publication.schemas import RecordValidationError
from app.services.publication.producer import Publisher, lineage_exclusions
from app.services.publication import recovery, register
from app.services.publication.locks import file_lock, publication_lock
from app.services.publication.producer import _current, inline
from app.services.security import utcnow
from app.services.publication.settings import keyring, paths, settings


def status(roots):
    hold = roots.control / "hold"
    restore = {"signal": (read_json(recovery.state(roots, "restore-signal")) or {}).get("signal"),
               "hold": hold.read_text().strip() if hold.is_file() else None,
               "pause": (roots.control / "pause").exists() or (roots.control / "restore-pause").exists(),
               "mode": read_json(recovery.state(roots, "restore-mode")),
               "import": read_json(recovery.state(roots, "imported")),
               "plan": read_json(recovery.state(roots, "epoch-plan")),
               "completed": read_json(recovery.state(roots, "epoch-completed"))}

    if config.DATABASE_BACKEND == "sqlite" and not config.DB_PATH.is_file():
        print(json.dumps({"committed": None, "holder": None, "restore": restore}))
        return 1
    with get_db() as db:
        holder = fetchone(db, """SELECT pid,connection_id,entry_point,started_at,deadline
            FROM publication_state WHERE state_key='lock-holder'""")
        last = fetchone(db, """SELECT epoch,generation,issued_at FROM publication_state
            WHERE generation IS NOT NULL ORDER BY generation DESC LIMIT 1""")
        exclusions = lineage_exclusions(db)
    print(json.dumps({"committed": dict(last) if last else None,
                      "lineage_exclusions": exclusions,
                      "holder": dict(holder) if holder else None, "restore": restore}))
    return 0 if last else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--status", action="store_true")
    commands.add_argument("--resume", action="store_true", help="Enforce an already-written reasoned resume.")
    commands.add_argument("--alerts-only", action="store_true", help="Retry queued kill alerts and evaluate conditions.")
    commands.add_argument("--reconcile-gap", action="store_true")
    commands.add_argument("--seed-register", action="store_true")
    commands.add_argument("--merge-register", type=Path)
    commands.add_argument("--restore-import", type=Path)
    commands.add_argument("--confirm-new-epoch", action="store_true")
    commands.add_argument("--confirm-restore-handled", action="store_true")
    commands.add_argument("--release-hold", action="store_true")
    commands.add_argument("--reset-heartbeat-record", action="store_true")
    parser.add_argument("--backup-time")
    parser.add_argument("--confirm-kill-replay", action="store_true")
    parser.add_argument("--witness", type=Path)
    parser.add_argument("--reason")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    if (args.release_hold or args.reset_heartbeat_record) and args.witness is None:
        parser.error("Use --witness with a verified operator bundle.")
    if args.restore_import and not (args.backup_time and args.confirm_kill_replay):
        parser.error("Restore import requires --backup-time and --confirm-kill-replay.")
    alerts = publisher = None
    try:
        cfg = settings()
        if not cfg:
            print("Publication settings are absent.", file=sys.stderr)
            return 2
        roots = paths(cfg)
        if args.status:
            return status(roots)
        roots.prepare()
        monitor = None
        if cfg.get("local_monitor"):
            service = Path(cfg["local_monitor"]).resolve()
            if any(service.is_relative_to(path) or path.is_relative_to(service)
                   for path in (roots.public, roots.private, roots.control, config.STORAGE.resolve())):
                raise PublicationError("The stand-in monitor must have a separate root.")
            monitor = LocalMonitor(service)
        alerts = Alerts(roots, monitor)
        if args.alerts_only:
            alerts.update()
            return 0
        if args.resume:
            subprocess.run([str(Path(__file__).with_name("cbg-kill-enforce")),
                            str(roots.public), str(roots.private), str(roots.control)],
                           check=True, timeout=60)
            alerts.update()
            return 0 if not (roots.control / "pause").exists() else 2
        from app.services.publication.records import Catalogue
        from app.services.publication import canary, observations

        signer = keyring(cfg, roots)
        checkpoint = Checkpoints(roots, signer, monitor, initialize=cfg.get("initialize_checkpoint") is True) if monitor else None
        if any((args.reconcile_gap, args.seed_register, args.merge_register, args.restore_import,
                args.confirm_new_epoch, args.confirm_restore_handled, args.release_hold, args.reset_heartbeat_record)):
            with file_lock(roots.control / "publisher.run.lock", 0):
                with publication_lock(roots, "operator") as db:
                    if args.reconcile_gap:
                        recovery.reconcile_gap(roots, db, utcnow(), signer)
                    elif args.seed_register:
                        register.seed(roots, db)
                    elif args.merge_register:
                        print(f"Merged {register.merge(roots, args.merge_register)} register entries.")
                    elif args.confirm_new_epoch:
                        print(recovery.plan_epoch(roots)["next_epoch"])
                    elif args.confirm_restore_handled:
                        recovery.confirm_handled(roots)
                    elif not checkpoint:
                        raise PublicationError("An authenticated checkpoint adapter is required.")
                    elif args.restore_import:
                        recovery.full_import(roots, db, checkpoint, args.restore_import,
                                             args.backup_time, utcnow(), args.confirm_kill_replay)
                    else:
                        current, _ = _current(roots, signer)
                        if args.release_hold:
                            recovery.release_hold(roots, db, checkpoint, args.witness, current)
                        else:
                            recovery.reset_heartbeat(roots, db, checkpoint, args.witness, current,
                                                     args.reason, utcnow())
                    db.commit()
                if args.reconcile_gap:
                    with get_db() as db:
                        from app.db import fetchall

                        pending = {row["id"] for row in fetchall(db, """SELECT id FROM publication_outbox
                            WHERE kind='withdraw' AND processed_at IS NULL""")}
                    inline(roots, pending)
            return 0

        def header_checks():
            flags = observations.budgets(roots, read_json(roots.control / "observations.json", {}))
            if not cfg.get("play_alias"):
                return flags | {"canary"}
            return flags | canary.inspect(roots.public, cfg["play_origin"], cfg["play_alias"],
                                          transition=cfg["teacher_origin"] == "https://portal.classboardgames.com")

        publisher = Publisher(roots, signer, Catalogue(cfg["play_origin"], cfg["teacher_origin"], fallback=cfg.get("fallback_enabled") is True),
                              checkpoint=checkpoint, additions=cfg.get("additions") is True, enforce_control=True, checks=header_checks)
        outcome = publisher.run()
        succeeded = outcome in {"published", "unchanged"}
        if succeeded and monitor:
            monitor.ping(utcnow())
        alerts.update(publisher.conditions | (set() if succeeded else {"run-failure", outcome}))
        if args.verbose:
            print(outcome)
        return 0 if succeeded else 2
    except LockBusy as error:
        if args.restore_import or args.confirm_new_epoch or args.confirm_restore_handled or args.release_hold or args.reset_heartbeat_record or args.merge_register or args.reconcile_gap:
            print(f"Publication lock is busy ({error}). Retry the command after the current run.", file=sys.stderr)
        if alerts:
            alerts.update({"run-lock-busy"}, collect=False)
        return 1
    except Deadline:
        if alerts:
            alerts.update({"run-failure", "run-deadline"})
        return 2
    except RecordValidationError as error:
        if alerts:
            alerts.update({"run-failure", "record-validation-failure"})
        print(str(error), file=sys.stderr)
        return 2
    except PublicationError as error:
        if alerts and publisher:
            alerts.update(publisher.conditions | {"run-failure"})
        print(str(error), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TimeoutError, subprocess.CalledProcessError) as error:
        if alerts:
            alerts.update({"run-failure"})
        print(f"Publication could not verify its configuration or state ({type(error).__name__}).", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
