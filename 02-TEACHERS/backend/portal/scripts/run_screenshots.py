#!/usr/bin/env python3
"""Website screenshot and copyright worker. Schedule every minute; no browser/agent needed.

No create_app(): this process never migrates, seeds or resets the database.
Every tick has a hard wall-clock limit, so a stuck tick cannot keep the worker
lock (and silence the heartbeat) until someone notices. A tick that times out
or crashes leaves a small persisted trace. --status is read-only, has its own
time limit, and still reports the worker's files when the database is down.
"""
import argparse
import faulthandler
import json
import os
from pathlib import Path
import signal
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TICK_LIMIT_SECONDS = 240
STATUS_LIMIT_SECONDS = 30
# Room for normal unwinding, including a Cloudflare session create or DELETE
# (with its one retry) that the deadline waits for, within socket timeouts.
CLEANUP_GRACE_SECONDS = 60
STATUS_GRACE_SECONDS = 5
# Last resort when the process never returns to Python (a stall inside C code):
# a watchdog thread ends it this long after the hard exit was due.
WATCHDOG_MARGIN_SECONDS = 15
_watchdog_output = None


class TickDeadline(BaseException):
    """Raised from SIGALRM; a BaseException so no game-level handler absorbs it."""


def _arm_deadline(seconds, *, on_expire=None, grace=None, on_hard_exit=None, hold=None):
    """Unwind the tick normally first (child kill, session DELETE, lock release).

    on_expire (the persisted timeout trace) runs first; its failure never stops
    the deadline. hold(error) returning True means a billable session is open:
    the deadline is then raised as soon as that session has been deleted. If
    unwinding hangs, the hard exit follows `grace` seconds later and never
    waits; the kernel then releases the flock. A watchdog thread ends the
    process even if it never returns to Python at all (exit status 1).
    """
    global _watchdog_output
    grace = CLEANUP_GRACE_SECONDS if grace is None else grace

    def hard_exit(*_):
        try:
            if on_hard_exit is not None:
                on_hard_exit()
        finally:
            os._exit(124)

    def expire(*_):
        signal.signal(signal.SIGALRM, hard_exit)
        signal.alarm(grace)
        if on_expire is not None:
            try:
                on_expire()
            except Exception:
                pass
        # No local name for the exception: a frame that holds its own
        # exception forms a cycle that only the garbage collector would free.
        if hold is not None and hold(TickDeadline()):
            return
        raise TickDeadline()

    if _watchdog_output is None:
        _watchdog_output = open(os.devnull, "w")
    faulthandler.dump_traceback_later(seconds + grace + WATCHDOG_MARGIN_SECONDS, exit=True,
                                      file=_watchdog_output)
    signal.signal(signal.SIGALRM, expire)
    signal.alarm(seconds)


def _disarm():
    signal.alarm(0)
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    faulthandler.cancel_dump_traceback_later()


def _status_code(summary):
    """0: worker ready. 2: readable, but the worker is disabled or not ready.
    1: part of the status could not be read in time."""
    if (summary.get("database") != "ok" or summary.get("status_timed_out")
            or summary.get("unreadable")):
        return 1
    return 0 if summary.get("enabled") and summary.get("worker_ready") is True else 2


def _status():
    """Read-only summary as one JSON object, within STATUS_LIMIT_SECONDS.

    The worker's own files are reported even when the database refuses or
    stalls. Error text is never printed: database messages carry SQL.
    """
    from app.services import automatic_screenshots as screenshots
    summary = {}

    def emit():
        sys.stdout.write(json.dumps(summary, sort_keys=True) + "\n")
        sys.stdout.flush()

    def give_up():
        # The query ignored the first signal (stuck inside C code).
        summary.update(status_timed_out=True, database=summary.get("database", "timeout"))
        emit()

    _arm_deadline(STATUS_LIMIT_SECONDS, grace=STATUS_GRACE_SECONDS, on_hard_exit=give_up)
    try:
        try:
            summary.update(screenshots.worker_summary(database=False))
        except Exception:
            summary["unreadable"] = ["worker files"]
        try:
            summary.update(screenshots.queue_summary(ready=summary.get("worker_ready") is True))
            summary["database"] = "ok"
        except Exception:
            summary["database"] = "unavailable"
    except TickDeadline:
        summary.update(status_timed_out=True, database=summary.get("database", "timeout"))
    finally:
        _disarm()
    emit()
    return _status_code(summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Test actual browser, without touching app data")
    parser.add_argument("--status", action="store_true",
                        help="Read-only worker, lock and queue summary; opens no browser session. "
                             "Exit 0: ready; 2: disabled or not ready; 1: status incomplete")
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--max-seconds", type=int, default=TICK_LIMIT_SECONDS,
                        help="Hard wall-clock limit for this tick (60-900 seconds)")
    args = parser.parse_args()
    if args.status:
        return _status()
    from app.services.screenshot_renderer import backend, preflight, render
    from app.services.cloudflare_screenshots import hold_deadline
    from app.services.automatic_screenshots import (ScreenshotPreflightFailed, enabled, lock_holder,
                                                    note_unfinished_tick, run_batch)
    # Only scheduler ticks leave a timeout trace; a manual --check does not.
    tick_seconds = max(60, min(args.max_seconds, 900))
    _arm_deadline(tick_seconds, hold=hold_deadline,
                  on_expire=None if args.check else (lambda: note_unfinished_tick("timeout")))
    try:
        if args.check:
            try:
                preflight()
            except Exception:
                print(json.dumps({"ready": False, "reason": "Screenshot browser preflight failed"}))
                return 1
            print(json.dumps({"ready": True, "backend": backend(), "sandbox_required": True}))
            return 0
        try:
            # A Cloudflare render checks the actual connection and isolation itself.
            # Do not buy a second browser session for every batch's preflight.
            check = preflight if enabled() and backend() == "local" else None
            print(json.dumps(run_batch(render, limit=max(1, min(args.limit, 5)), check=check,
                                       tick_seconds=tick_seconds)))
        except BlockingIOError:
            # Whether the lock is really held now, and its recorded holder if any.
            print(json.dumps({"already_running": True, "lock": lock_holder()}))
        except ScreenshotPreflightFailed:
            print(json.dumps({"ready": False, "reason": "Screenshot browser preflight failed"}))
            return 1
        except Exception as error:
            # Class name only: database errors carry SQL and stored paths.
            try:
                note_unfinished_tick("error", error)
            except Exception:
                pass
            print(json.dumps({"failed": True, "error_type": type(error).__name__}))
            return 1
        return 0
    except TickDeadline:
        print(json.dumps({"timed_out": True}))
        return 1
    finally:
        _disarm()


if __name__ == "__main__":
    raise SystemExit(main())
