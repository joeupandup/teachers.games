"""Launch screenshot browser separately from the portal and its environment."""
import base64
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from .. import config
from ..storage_paths import resolve_under_game_version

DIAGNOSTIC_STAGES = frozenset({"payload", "playwright-import", "driver-start", "cdp-connect",
    "guardrail-new-context", "guardrail-new-page", "guardrail-probe", "guardrail-close-context",
    "guardrails-verified", "new-context", "context-isolation", "new-page", "offline-probe",
    "offline-verified", "install-resource-route", "private-resource-probe", "private-resources-verified",
    "screenshot", "screenshot-complete"})
DIAGNOSTIC_ERRORS = frozenset({"Error", "TimeoutError", "ValueError", "RuntimeError", "ModuleNotFoundError",
    "ImportError", "ScreenshotConnectionUnavailable", "ScreenshotIsolationUnavailable", "OtherError"})
DIAGNOSTIC_LABELS = frozenset({"proxy", "browser-context", "permission", "cdp-protocol", "offline", "timeout", "unsupported"})
# The child's last stderr line is only an exception class name. Map the known
# ones to stable labels recorded in the game's private retry state.
FAILURE_KINDS = {b"ValueError": "game-not-rendered", b"TimeoutError": "browser-timeout",
                 b"Error": "browser-error", b"ModuleNotFoundError": "browser-missing",
                 b"ImportError": "browser-missing", b"GameNotStarted": "game-not-started"}
# A job that starts the game first takes longer: scripts/screenshot_play.PLAY_SECONDS in the browser, and
# fifteen more for the browser to open and close.
PLAY_TIMEOUT = 95


class GameplayCapture(bytes):
    """Only the local runner may return this after verifying a gameplay frame."""


class ScreenshotRenderFailed(RuntimeError):
    """A capture failed for this game. Carries a fixed label, never child text."""
    def __init__(self, kind="unknown"):
        self.kind = kind if kind in set(FAILURE_KINDS.values()) | {"unknown", "too-large"} else "unknown"
        super().__init__("Screenshot browser did not finish.")


def sanitised_diagnostics(errors):
    """Return bounded enums only, even if a child prints arbitrary stderr."""
    records = []
    for line in errors[:16384].splitlines()[:64]:
        if not line.startswith(b"CBG_DIAG:") or len(line) > 1024:
            continue
        try:
            item = json.loads(line[len(b"CBG_DIAG:"):])
        except (ValueError, UnicodeError):
            continue
        if not isinstance(item, dict) or not isinstance(item.get("stage"), str) or item["stage"] not in DIAGNOSTIC_STAGES:
            continue
        record = {"stage": item["stage"]}
        if isinstance(item.get("error_type"), str) and item["error_type"] in DIAGNOSTIC_ERRORS:
            record["error_type"] = item["error_type"]
        if isinstance(item.get("labels"), list):
            record["labels"] = sorted(set(label for label in item["labels"] if isinstance(label, str) and label in DIAGNOSTIC_LABELS))
        records.append(record)
    return records


def backend():
    value = getattr(config, "AUTO_SCREENSHOT_BACKEND", "local")
    if value not in ("local", "cloudflare"):
        raise RuntimeError("Unknown screenshot backend.")
    return value


def run_browser(job):
    if backend() == "cloudflare":
        from .cloudflare_screenshots import session
        deadline = time.monotonic() + 40
        # The parent retains the session ID and closes it even when the child
        # process hangs or dies. A remote failure never launches local Chromium.
        owned = session(deadline=deadline)
        try:
            with owned as remote:
                return _run_browser(dict(job, cdp=remote),
                                    timeout=max(1, deadline - time.monotonic() - 6))
        finally:
            # A tick deadline that lands inside the context manager's own enter
            # or exit skips its exit; closing it here still deletes the session
            # now. A no-op otherwise; the original outcome is kept.
            try:
                owned.gen.close()
            except Exception:
                pass
    return _run_browser(dict(job), timeout=PLAY_TIMEOUT if job.get("play") else 40)


def _run_browser(job, *, timeout, diagnostics=None):
    command = [sys.executable, "-B", str(config.ROOT / "scripts/screenshot_browser.py")]
    executable = getattr(config, "AUTO_SCREENSHOT_EXECUTABLE", "")
    if executable and not job.get("cdp"):
        job["executable"] = executable
    with tempfile.TemporaryDirectory(prefix="cbg-screenshot-") as temporary:
        # Uploaded JavaScript never receives the web application's environment,
        # browser profile, session cookies, database credentials or secret key.
        environment = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": temporary,
                       "TMPDIR": temporary, "LANG": "en_US.UTF-8"}
        browsers = getattr(config, "AUTO_SCREENSHOT_BROWSERS_PATH", "")
        if browsers:
            environment["PLAYWRIGHT_BROWSERS_PATH"] = browsers
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=environment, start_new_session=True, cwd=temporary)
        try:
            # CDP auth exists only in this private pipe and the connection
            # handshake. It is never a game URL, page header or environment var.
            output, errors = process.communicate(json.dumps(job).encode(), timeout=timeout)
            diagnostic_mode = bool(job.get("cdp") and job.get("preflight") and job.get("diagnostic"))
            if diagnostic_mode and isinstance(diagnostics, list):
                diagnostics[:] = sanitised_diagnostics(errors)
            # The child's own final line names the exception class. Earlier
            # lines (for example a browser-driver warning) must not hide it.
            marker = errors.strip().splitlines()[-1] if errors.strip() else b""
            if job.get("cdp") and process.returncode:
                from .cloudflare_screenshots import ScreenshotServiceUnavailable
                if marker == b"ScreenshotConnectionUnavailable":
                    raise ScreenshotServiceUnavailable("network", 120)
                if marker == b"ScreenshotIsolationUnavailable":
                    raise ScreenshotServiceUnavailable("configuration", 900)
            if process.returncode:
                raise ScreenshotRenderFailed(FAILURE_KINDS.get(marker, "unknown"))
            # A partial deployment with a legacy browser would silently ignore
            # verify_gameplay. Never mark its unverified output as gameplay.
            if job.get("verify_gameplay") and marker != b"CBG_CAPTURE:verified-gameplay-v1":
                raise ScreenshotRenderFailed("game-not-started")
            if len(output) > 12 * 1024 * 1024:
                raise ScreenshotRenderFailed("too-large")
            return base64.b64decode(output, validate=True)
        finally:
            # Include orphaned browser children, even after a normal parent
            # exit. The process group is unique to this bounded capture.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


def preflight():
    from .automatic_screenshots import normalise_image
    normalise_image(run_browser({"preflight": True}))


def render(game, version):
    from .automatic_screenshots import capture_is_offline
    if version["runtime_type"] == "hosted":
        source = resolve_under_game_version(version["html_path"], game["public_id"], version["version_number"])
        if source.is_symlink() or not source.is_file():
            raise ValueError("Missing game source.")
        if config.CLEAN_INSTANCE and config.AUTO_SCREENSHOT_PLAY:
            # Strictly local. No outside resources, forms, dialogs or title-screen fallback.
            if backend() != "local":
                raise ScreenshotRenderFailed("game-not-started")
            return GameplayCapture(run_browser({
                "root": str(source.parent), "entry": source.name, "play": True,
                "verify_gameplay": True, "allow_remote": False, "menu_ok": False}))
        return run_browser({"root": str(source.parent), "entry": source.name,
                            # Match existing draft privacy: third-party
                            # dependencies run only for published hosted games.
                            "allow_remote": not capture_is_offline(game, version),
                            # The picture shows play: the game is started first.
                            "play": bool(getattr(config, "AUTO_SCREENSHOT_PLAY", True)),
                            "menu_ok": bool(getattr(config, "AUTO_SCREENSHOT_MENU_PICTURES", False))})
    from .creations import public_creation_url
    if config.CLEAN_INSTANCE:
        # A job can wait in the queue while staff review or a new version changes the link.
        # Re-check the current record immediately before handing any URL to the browser.
        from ..db import fetchone, get_db
        from . import game_revisions, link_review
        from .copyright_check import not_quiet_sql
        from .creations import EXTERNAL_RUNTIMES
        with get_db() as db:
            current = fetchone(db, """SELECT v.version_number, v.external_url, v.runtime_type
                FROM games g JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
                JOIN users u ON u.id=g.owner_id
                WHERE g.id=? AND g.status='published' AND g.creation_type IN ('game','quiz')
                  AND u.status='active' AND u.email_verified_at IS NOT NULL
                  AND NOT EXISTS (SELECT 1 FROM game_bans b WHERE b.game_id=g.id AND b.lifted_at IS NULL)
                  AND """ + not_quiet_sql("g"), (game["id"],))
            if (not current or version["runtime_type"] not in EXTERNAL_RUNTIMES
                    or current["version_number"] != game["current_version"]
                    or ("game_revision" in game.keys()
                        and game["game_revision"] != game_revisions.current(db, game["id"]))
                    or current["runtime_type"] != version["runtime_type"]
                    or current["external_url"] != version["external_url"]
                    or link_review.needs_review(db, game["id"], current["version_number"])):
                raise ScreenshotRenderFailed("game-not-rendered")
        if config.AUTO_SCREENSHOT_PLAY:
            if backend() != "local":
                raise ScreenshotRenderFailed("game-not-started")
            return GameplayCapture(run_browser({
                "url": public_creation_url(version["external_url"]), "allow_remote": True,
                "linked": True, "play": True, "verify_gameplay": True, "menu_ok": False}))
    return run_browser({"url": public_creation_url(version["external_url"]), "allow_remote": True})
