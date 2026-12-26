"""Durable, restart-safe thumbnail work without a schema or upload-path change.

The current game/version is the queue. A scheduled worker finds missing images,
renders outside web requests, then compares the version and previous thumbnail
before committing. Creator-selected images always win. No source is rewritten.
"""
import fcntl
import hashlib
import io
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from .. import config
from ..db import get_db, execute, fetchall, fetchone
from ..storage_paths import game_dir, kind_dir, path_for_database, safe_public_id, set_storage_mode
from . import game_revisions
from .auth_service import audit
from .cloudflare_screenshots import ScreenshotServiceUnavailable

AUTO_NAME = re.compile(r"^thumb-auto-v([1-9][0-9]*)-[a-f0-9]{12}\.webp$")
ELIGIBLE = ("draft", "pending_review", "published")
MAX_ATTEMPTS = 3
RETRY_DELAYS = (60, 300, 1800)
FRAME = (1280, 720)
# Share of sharp neighbouring-pixel steps below which a capture is a solid
# colour, gradient or vignette: a page whose game has not drawn anything yet.
# Real covers measured 0.5%-28%; blank and gradient-only captures measured 0%.
MIN_EDGE_FRACTION = 0.001
# Framing: a pixel within this many levels of the page colour on every RGB
# channel is page. Anything else, however thin or dim, is game and is kept.
PAGE_TOLERANCE = 6
MAX_FRAME_ZOOM = 2.0
HISTORY_LENGTH = 6
# Ticks start every minute and finish in a few. When ticks keep starting
# without finishing (hung, killed or crashing), the worker is not ready.
INCOMPLETE_TICK_LIMIT = 600
UNFINISHED_TICK_FILE = "unfinished-tick.json"
QUEUE_SQL = """SELECT g.*, v.runtime_type AS capture_runtime FROM games g JOIN users u ON u.id = g.owner_id
    LEFT JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
    WHERE g.status IN ('draft','pending_review','published')
      AND u.status = 'active' AND u.email_verified_at IS NOT NULL
      AND (g.thumbnail_path IS NULL OR g.thumbnail_path = ''
           OR g.thumbnail_path LIKE ?) ORDER BY g.id"""


def _queue_games(db):
    """Exclude unreviewed links before preflight, image reuse or browser work."""
    from . import link_review
    if not config.CLEAN_INSTANCE:
        return fetchall(db, QUEUE_SQL, ("%/thumb-auto-v%",))
    from .copyright_check import not_quiet_sql
    from .creations import EXTERNAL_RUNTIMES
    # A new save can require a separate Well picture even with a teacher cover.
    # Public links are never visited while private, on hold, banned or unapproved.
    rows = fetchall(db, """SELECT g.*,v.runtime_type,v.id AS version_id,v.external_url
        FROM games g JOIN users u ON u.id=g.owner_id
        JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
        WHERE g.status IN ('draft','pending_review','published') AND g.creation_type <> 'paper'
          AND u.status='active' AND u.email_verified_at IS NOT NULL
          AND NOT EXISTS(SELECT 1 FROM game_bans b WHERE b.game_id=g.id AND b.lifted_at IS NULL)
          AND """ + not_quiet_sql("g") + " ORDER BY g.id")
    games = []
    pending = link_review.pending_game_ids(db, rows)
    for game in game_revisions.attach(db, rows):
        game["capture_runtime"] = game["runtime_type"]
        if game["capture_runtime"] != "hosted":
            if (game["capture_runtime"] not in EXTERNAL_RUNTIMES or game["status"] != "published"
                    or game["creation_type"] not in ("game", "quiz")
                    or game["id"] in pending):
                continue
        if game["game_revision"] or not game["thumbnail_path"] or auto_version(game["thumbnail_path"]):
            games.append(game)
    return games


def _link_pending(game):
    if not config.CLEAN_INSTANCE:
        return False
    from . import link_review
    with _read_only_db() as db:
        from .copyright_check import not_quiet_sql
        row = fetchone(db, """SELECT v.runtime_type,g.status,g.creation_type
                            FROM games g JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
                            WHERE g.id=? AND g.current_version=? AND """ + not_quiet_sql("g"),
                       (game["id"], game["current_version"]))
        return (not row or (row["runtime_type"] != "hosted" and
                (row["status"] != "published" or row["creation_type"] not in ("game", "quiz")
                 or link_review.needs_review(db, game["id"], game["current_version"]))))


class ScreenshotPreflightFailed(RuntimeError):
    """The local browser preflight failed, so no game was attempted this tick."""


def enabled():
    return bool(getattr(config, "AUTO_SCREENSHOTS_ENABLED", False))


def auto_version(path):
    match = AUTO_NAME.fullmatch(Path(path or "").name)
    return int(match[1]) if match else None


def _with_revision(game):
    if not config.CLEAN_INSTANCE or "game_revision" in game.keys() or "id" not in game.keys():
        return dict(game)
    with _read_only_db() as db:
        return game_revisions.attach(db, [game])[0]


def needs_image(game):
    old = game["thumbnail_path"]
    if dict(game).get("game_revision") and game["status"] in ELIGIBLE:
        state = _read_or_empty(_state_path(game))
        capture = _capture(state.get("capture"))
        if capture and _matches(game, capture):
            # A draft picture is refreshed separately, respecting its own retry limit.
            if state.get("state") == "ready" or (capture["offline"] and state.get("offline")):
                return False
        return True
    return game["status"] in ELIGIBLE and (
        not old or (auto_version(old) is not None
                    and auto_version(old) != int(game["current_version"]))
    )


def capture_is_offline(game, version):
    """Private hosted drafts render without third-party resources.

    This matches their live preview. The renderer and the queue share this
    rule, so a draft result can be redone once the game is published.
    """
    return version["runtime_type"] == "hosted" and game["status"] != "published"


def _state_dir(*, create=True):
    """The worker's private state folder; read-only callers never create it."""
    path = kind_dir("logs", "automatic-screenshots")
    if create:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _state_path(game, directory=None):
    # Only a file name under logs/: the public ID must be one safe storage
    # component, so no per-game folder (or listing of games/) is involved.
    public_id = safe_public_id(game["public_id"])
    folder = directory if directory is not None else _state_dir(create=False)
    revision = _with_revision(game).get("game_revision")
    suffix = f"-r{revision}" if revision else ""
    if suffix and not re.fullmatch(r"-r[a-f0-9]{32}", suffix):
        raise ValueError("Invalid capture revision.")
    return folder / f"{public_id}-v{int(game['current_version'])}{suffix}.json"


def _read(path):
    if path.is_symlink():
        raise ValueError("Screenshot state cannot be a symbolic link.")
    try:
        if path.stat().st_size > 8192:
            raise ValueError("Invalid screenshot state.")
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def _read_or_empty(path):
    """Diagnostic files only: an unreadable one counts as absent."""
    try:
        value = _read(path)
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write(path, payload):
    if path.is_symlink():
        raise ValueError("Screenshot state cannot be a symbolic link.")
    temporary = path.with_name(path.name + "." + secrets.token_hex(8))
    try:
        with temporary.open("x") as target:
            os.chmod(temporary, 0o600)
            json.dump(payload, target, sort_keys=True)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_quietly(path, payload):
    """For a state written after the database already changed: never abort the tick."""
    try:
        _write(path, payload)
    except (OSError, ValueError):
        pass


def _capture(record):
    """A recorded {'file', 'offline'} pair for one stored image, or None."""
    if not isinstance(record, dict) or not isinstance(record.get("file"), str):
        return None
    if not AUTO_NAME.fullmatch(record["file"]):
        return None
    result = {"file": record["file"], "offline": record.get("offline") is True}
    if record.get("gameplay") is True and isinstance(record.get("sha256"), str):
        result.update(gameplay=True, sha256=record["sha256"])
    if re.fullmatch(r"[0-9a-f]{64}", str(record.get("cover", ""))):
        result["cover"] = record["cover"]
    return result


def _matches(game, capture):
    path = game["thumbnail_path"]
    if not path or auto_version(capture["file"]) != int(game["current_version"]):
        return False
    if "cover" in capture:
        return (auto_version(path) is None and
                hashlib.sha256(str(path).encode()).hexdigest() == capture["cover"])
    return Path(path).name == capture["file"]


def _job_state(previous, state, attempts, *, outcome, **fields):
    """Next per-version state, keeping a short outcome history.

    Only timestamps, fixed outcome words and exception class names are kept:
    never URLs, game text, provider responses or credentials. Earlier failures
    therefore remain visible after a later success or retry. The record of the
    newest image stored for this version ('capture') is carried forward.
    """
    history = previous.get("history") if isinstance(previous.get("history"), list) else []
    entry = {"at": int(time.time()), "outcome": outcome}
    if isinstance(fields.get("error_type"), str):
        entry["error_type"] = fields["error_type"][:64]
    payload = {"state": state, "attempts": attempts,
               "history": [item for item in history if isinstance(item, dict)][-(HISTORY_LENGTH - 1):] + [entry]}
    capture = _capture(previous.get("capture"))
    if capture:
        payload["capture"] = capture
    payload.update({key: value for key, value in fields.items() if value is not None})
    return payload


def _process_started(pid):
    """Kernel start time of a process (Linux /proc), so a reused PID is not taken for it."""
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as handle:
            fields = handle.read(4096).rsplit(b")", 1)[1].split()
        return int(fields[19])
    except (OSError, IndexError, ValueError):
        return None


def _set_lock_record(descriptor, record):
    """Best effort: a full disk or quota must never stop the lock or a game delete."""
    try:
        os.ftruncate(descriptor, 0)
        if record is not None:
            os.pwrite(descriptor, json.dumps(record).encode(), 0)
    except OSError:
        pass


@contextmanager
def worker_lock():
    path = _state_dir() / "worker.lock"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Holder identity for read-only diagnosis only. The flock, not this
        # text, is the lock; the kernel releases it however the process ends.
        record = {"pid": os.getpid(), "since": int(time.time())}
        started = _process_started(os.getpid())
        if started is not None:
            record["started"] = started
        _set_lock_record(descriptor, record)
        try:
            yield
        finally:
            _set_lock_record(descriptor, None)
    finally:
        os.close(descriptor)


def heartbeat(*, ready=None, tick_started=False):
    """Scheduler liveness is independent of the last actual browser check.

    Empty ticks refresh liveness without acquiring a billable browser session
    or converting a previous browser failure into a successful check.
    """
    path = _state_dir() / "worker.json"
    state = _read(path)
    now = time.time()
    if tick_started:
        if not _ticks_started_here(state):
            # An older worker kept the heartbeat (a partial rollback): any
            # unfinished-tick markers from before then are stale.
            state.pop("incomplete_since", None)
        # Kept until a tick finishes (_note_tick): the oldest unfinished start.
        state.setdefault("incomplete_since", now)
        state["tick_started_at"] = now
    state.update(time=now, scheduler_ready=True)
    if ready is not None:
        state.update(ready=bool(ready), browser_checked_at=now)
        if ready:
            state.pop("provider_backoff_until", None)
            state.pop("provider_reason", None)
    _write(path, state)


def _finished_at(worker):
    tick = worker.get("last_tick")
    value = tick.get("finished_at") if isinstance(tick, dict) else None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _ticks_started_here(worker):
    """Whether the latest heartbeat came from a tick this worker started.

    An older worker (after a partial rollback) refreshes the heartbeat in place
    but never records tick starts or finishes. Its markers are then stale and
    readiness falls back to the heartbeat alone, as that worker expects.
    """
    started, beat = worker.get("tick_started_at"), worker.get("time")
    return _number(started) and _number(beat) and float(beat) - float(started) < 300


def _current_unfinished(worker, trace):
    """The timeout/crash trace, while no tick has finished since it was written.

    A finished tick removes incomplete_since, so its presence (not a clock
    comparison with the finish time) decides; a trace from before the current
    run of unfinished ticks, such as one left before a partial rollback, is old.
    """
    at, since = trace.get("at"), worker.get("incomplete_since")
    return trace if _number(at) and _number(since) and at >= since else None


def worker_ready():
    directory = _state_dir(create=False)
    state = _read(directory / "worker.json")
    now = time.time()
    age = now - float(state.get("time", 0))
    # A newly started remote scheduler can accept work before its first render;
    # absence of a paid idle probe is not an outage. A failed explicit preflight
    # remains unavailable until a real browser check/render succeeds.
    scheduler_ready = state.get("scheduler_ready", state.get("ready", False))
    if not (bool(scheduler_ready) and state.get("ready") is not False and 0 <= age < 300
            and float(state.get("provider_backoff_until", 0)) <= now):
        return False
    # The heartbeat is written as a tick starts, so it stays fresh even when
    # every tick hangs or crashes. Only finished ticks show real progress.
    if not _ticks_started_here(state):
        return True
    if _current_unfinished(state, _read_or_empty(directory / UNFINISHED_TICK_FILE)):
        return False
    incomplete = state.get("incomplete_since")
    return not (_number(incomplete) and now - float(incomplete) >= INCOMPLETE_TICK_LIMIT)


def _pause_provider(error):
    """Account-wide outages pause dispatch, not the games' capture attempts."""
    path = _state_dir() / "worker.json"
    state = _read(path)
    until = time.time() + error.retry_after
    state.update(time=time.time(), scheduler_ready=True,
                 provider_backoff_until=until, provider_reason=error.reason)
    _write(path, state)
    return until


def _note_tick(result, started):
    """Record the last finished tick's counts for --status; no game identities."""
    path = _state_dir() / "worker.json"
    state = _read(path)
    state.pop("incomplete_since", None)
    # Sub-second, so a tick that finishes in the same second as an earlier
    # timeout still counts as finishing after it.
    state["last_tick"] = {"finished_at": round(time.time(), 3), "seconds": round(time.monotonic() - started, 1),
                          **{key: value for key, value in result.items() if isinstance(value, (bool, int))}}
    _write(path, state)


def note_unfinished_tick(reason, error=None):
    """Persist that a scheduler tick ended without finishing.

    Called from the scheduler's deadline handler ('timeout') and its crash
    path ('error'), outside the normal tick flow, so it writes its own small
    file and never worker.json. Holds only a time, a fixed reason word, an
    exception class name and the count since the last finished tick.
    """
    directory = _state_dir()
    path = directory / UNFINISHED_TICK_FILE
    previous = _read_or_empty(path)
    consecutive = 1
    if (_current_unfinished(_read_or_empty(directory / "worker.json"), previous)
            and isinstance(previous.get("consecutive"), int)):
        consecutive = previous["consecutive"] + 1
    record = {"at": time.time(), "reason": reason if reason in ("timeout", "error") else "error",
              "consecutive": consecutive}
    if error is not None:
        record["error_type"] = _error_name(error)
    _write(path, record)


def _queue_label(game, state):
    if state.get("attempts", 0) >= MAX_ATTEMPTS and state.get("state") == "failed":
        if not (state.get("offline") is True and game["status"] == "published"):
            return "failed"
    return "processing" if state.get("state") == "processing" else "queued"


def status(game):
    """Owner-facing status; never include URLs, errors, paths or credentials."""
    game = _with_revision(game)
    if game["thumbnail_path"] and not needs_image(game):
        return {"state": "ready", "automatic": auto_version(game["thumbnail_path"]) is not None}
    if game["status"] not in ELIGIBLE or _link_pending(game):
        return {"state": "paused"}
    if not enabled() or not worker_ready():
        return {"state": "unavailable"}
    return {"state": _queue_label(game, _read(_state_path(game)))}


def trying_again(game):
    """A picture did not work, and another try is planned later."""
    state = _read_or_empty(_state_path(game))
    return state.get("state") == "failed" and 0 < state.get("attempts", 0) < MAX_ATTEMPTS


def retry(game):
    game = _with_revision(game)
    if not enabled() or not needs_image(game) or _link_pending(game):
        return False
    with worker_lock():
        path = _state_path(game)
        _write(path, _job_state(_read(path), "queued", 0, outcome="owner-retry", next_at=0))
    return True


def _error_name(error):
    """A class-name style label only; never an exception message."""
    name = getattr(error, "kind", None)
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", name):
        name = type(error).__name__
    return name[:48]


def edge_fraction(rgb):
    """Share (0-1) of sharp colour steps between neighbouring pixels.

    Text, sprites, buttons and shapes make sharp steps. Solid colours,
    gradients and vignettes, which is what an undrawn game page shows, do not.
    Each RGB channel is measured on its own and the largest step counts, so
    shapes that differ from their background mainly in hue are seen as well.
    """
    small = rgb.convert("RGB").resize((640, 360), Image.BILINEAR)
    width, height = small.size
    base = small.crop((0, 0, width - 1, height - 1))
    across = ImageChops.difference(base, small.crop((1, 0, width, height - 1)))
    down = ImageChops.difference(base, small.crop((0, 1, width - 1, height)))
    red, green, blue = ImageChops.lighter(across, down).split()
    histogram = ImageChops.lighter(ImageChops.lighter(red, green), blue).histogram()
    return sum(histogram[24:]) / max(1, sum(histogram))


def check_usable(rgb):
    """Reject blank, solid and gradient-only renders (nothing drawn yet)."""
    if (max(ImageStat.Stat(rgb.resize((160, 90))).stddev) < 2
            or edge_fraction(rgb) < MIN_EDGE_FRACTION):
        raise ValueError("The game has not rendered a usable image.")


def frame_game(rgb):
    """Trim a plain page margin around a smaller game area; keep 16:9.

    Many classroom games draw a fixed-size canvas in the middle of a plain page.
    Only page colour is trimmed: every pixel more than PAGE_TOLERANCE levels
    from it, however thin or dim, stays inside the crop. The test runs at full
    resolution, so no averaging can hide a thin stroke. Full-bleed games,
    gradients and anything touching the page edge are returned unchanged.
    Enlargement is capped at MAX_FRAME_ZOOM so a small game is not blurred.
    """
    width, height = rgb.size
    band = 12
    edge = Image.new("L", rgb.size, 255)
    edge.paste(0, (band, band, width - band, height - band))
    background = tuple(int(value) for value in ImageStat.Stat(rgb, edge).median)
    red, green, blue = ImageChops.difference(rgb, Image.new("RGB", rgb.size, background)).split()
    distance = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    content = distance.point(lambda value: 255 if value > PAGE_TOLERANCE else 0)
    # A plain page margin: nearly all of the outer band is page colour.
    if ImageStat.Stat(content, edge).mean[0] > 0.03 * 255:
        return rgb
    found = content.getbbox()
    if not found:
        return rgb
    left, top, right, bottom = found
    if (right - left) * (bottom - top) >= 0.6 * width * height:
        return rgb
    pad = round(0.04 * width)
    left, top, right, bottom = left - pad, top - pad, right + pad, bottom + pad
    crop_width = min(width, max(right - left, (bottom - top) * 16 / 9, width / MAX_FRAME_ZOOM))
    crop_height = crop_width * 9 / 16
    if crop_width >= 0.9 * width:
        return rgb
    x = min(max((left + right - crop_width) / 2, 0), width - crop_width)
    y = min(max((top + bottom - crop_height) / 2, 0), height - crop_height)
    box = (math.floor(x), math.floor(y), math.ceil(x + crop_width), math.ceil(y + crop_height))
    # Never cut: every non-page pixel must lie inside the crop.
    if box[0] > found[0] or box[1] > found[1] or box[2] < found[2] or box[3] < found[3]:
        return rgb
    return rgb.crop(box).resize(FRAME, Image.LANCZOS)


def normalise_image(data):
    """Decode actual renderer pixels, reject blanks, frame, strip metadata, bound size."""
    if not data or len(data) > 8 * 1024 * 1024:
        raise ValueError("Invalid renderer image size.")
    with Image.open(io.BytesIO(data)) as image:
        if image.size != FRAME or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Invalid renderer dimensions.")
        rgb = image.convert("RGB")
    check_usable(rgb)
    rgb = frame_game(rgb)
    output = io.BytesIO()
    rgb.save(output, "WEBP", quality=86, method=4)
    result = output.getvalue()
    if len(result) > 2_000_000:
        raise ValueError("Rendered image is too large.")
    return result


def _commit(game, key, *, reused=False):
    """CAS prevents a late job overwriting a manual image, version or owner."""
    # If commit becomes ambiguous, keep the image object. Never delete a
    # potentially referenced object or any earlier thumbnail on rollback.
    with get_db() as db:
        from . import link_review
        manual = bool(game["thumbnail_path"] and not auto_version(game["thumbnail_path"]))
        if config.CLEAN_INSTANCE:
            # Acquire the same lock as the save path before reading the generation.
            lock = " FOR UPDATE" if getattr(db, "dialect_name", "") == "mysql" else ""
            row = fetchone(db, "SELECT status FROM games WHERE id=?" + lock, (game["id"],))
            if (not row or row["status"] != game["status"] or
                    game_revisions.current(db, game["id"]) != dict(game).get("game_revision", "")):
                return False
        if link_review.needs_review(db, game["id"], game["current_version"]):
            return False
        result = execute(db, """UPDATE games SET thumbnail_path = ?
            WHERE id = ? AND public_id = ? AND owner_id = ? AND current_version = ?
              AND COALESCE(thumbnail_path, '') = ?
              AND status IN ('draft', 'pending_review', 'published')
              AND EXISTS (SELECT 1 FROM users u WHERE u.id = games.owner_id
                          AND u.status = 'active' AND u.email_verified_at IS NOT NULL)""",
            (game["thumbnail_path"] if manual else key, game["id"], game["public_id"], game["owner_id"],
             game["current_version"], game["thumbnail_path"] or ""))
        if result.rowcount != 1:
            return False
        details = {"version": game["current_version"]}
        if manual:
            details["well_only"] = True
        if reused:
            details["reused"] = True
        audit(db, None, "game.screenshot.automatic", "game", str(game["id"]), details)
    return True


def _store_image(game, data):
    image = normalise_image(data)
    directory = game_dir(game["public_id"])
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"thumb-auto-v{int(game['current_version'])}-{secrets.token_hex(6)}.webp"
    with path.open("xb") as target:
        target.write(image)
    set_storage_mode(path)
    return path


def save_result(game, data):
    return _commit(game, path_for_database(_store_image(game, data), preserve_legacy_absolute=False))


def existing_image(game, state):
    """The image this worker recorded for the current version, if still usable.

    Versions are immutable and public IDs are never reused, so a retained
    thumb-auto-vN file still shows version N, for example after a rollback.
    Only the file named in the version's own state is considered, so how it
    was rendered (draft or published) is known. Files from older workers, or
    images whose save was never recorded, are rendered again instead. Old
    blank captures fail the same check as new ones and are not reused.
    """
    capture = _capture(state.get("capture"))
    if not capture or auto_version(capture["file"]) != int(game["current_version"]):
        return None
    try:
        path = game_dir(game["public_id"]) / capture["file"]
        if path.is_symlink() or not path.is_file() or path.lstat().st_size > 2_000_000:
            return None
        with Image.open(path) as image:
            if image.format != "WEBP" or image.size != FRAME or getattr(image, "n_frames", 1) != 1:
                return None
            check_usable(image.convert("RGB"))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    return path


def gameplay_receipt(game):
    """Return the file and pinned digest. A teacher cover remains the 2D cover."""
    if game["status"] != "published" or not game["thumbnail_path"]:
        return None
    game = _with_revision(game)
    if not game.get("game_revision") and not auto_version(game["thumbnail_path"]):
        return None
    state = _read_or_empty(_state_path(game))
    capture = _capture(state.get("capture"))
    if (state.get("state") != "ready" or not capture or not capture.get("gameplay")
            or capture["offline"] or not _matches(game, capture)):
        return None
    path = game_dir(game["public_id"]) / capture["file"]
    if "cover" not in capture and path_for_database(path, preserve_legacy_absolute=False) != game["thumbnail_path"]:
        return None
    return path, capture["sha256"]


def verified_gameplay(game):
    try:
        proof = gameplay_receipt(game)
        if not proof:
            return False
        path, sha = proof
        return bool(not path.is_symlink() and path.is_file() and path.stat().st_size <= 2_000_000
                    and hashlib.sha256(path.read_bytes()).hexdigest() == sha)
    except (KeyError, IndexError, OSError, TypeError, ValueError):
        return False


def _reuse(game, state_path, state, attempts):
    """Point the game at its recorded image without a browser.

    Returns the outcome counted for the tick, or None when there is no
    image to reuse and the game should be rendered.
    """
    if dict(game).get("game_revision"):
        # Never revive an earlier save's picture or an uncommitted receipt.
        return None
    path = existing_image(game, state)
    if path is None:
        return None
    offline = _capture(state.get("capture"))["offline"]
    try:
        saved = _commit(game, path_for_database(path, preserve_legacy_absolute=False), reused=True)
    except Exception as error:
        # Recorded like a failed render: counted against the retry budget,
        # backed off, class name only. Database errors carry SQL and stored
        # paths in their text, which must never reach the scheduler log.
        _write_quietly(state_path, _job_state(
            state, "failed", attempts + 1, outcome="failed", error_type=_error_name(error),
            offline=state.get("offline") if game["status"] != "published" else None,
            next_at=time.time() + RETRY_DELAYS[min(attempts, 2)]))
        heartbeat()
        return "failed"
    if saved:
        # A draft-era image keeps its marker, so the published game is
        # captured again, once, with its public dependencies.
        _write_quietly(state_path, _job_state(state, "ready", 0, outcome="reused", offline=offline or None))
        return "reused"
    # The game row changed since the queue was read; the next tick re-reads it.
    _write_quietly(state_path, _job_state(state, "superseded", 0, outcome="superseded"))
    return "superseded"


def run_batch(render, *, limit=3, max_seconds=50, check=None, tick_seconds=240):
    """One bounded scheduler tick. The second look has its own time before pictures."""
    from . import copyright_second_look
    pictures = enabled()
    result = {"saved": 0, "failed": 0, "superseded": 0} if pictures else {"disabled": True}
    with worker_lock():
        start = time.monotonic()
        if pictures:
            heartbeat(tick_started=True)
        try:
            seconds = min(copyright_second_look.TIME_BUDGET, tick_seconds - 20)
            outcome = copyright_second_look.run_one(seconds=seconds)
        except Exception:
            # A broken check leaves its note in place. Never print private error text or stop the pictures.
            outcome = "failed"
        if outcome:
            result["copyright"] = outcome
        if not pictures:
            return result
        picture_start = time.monotonic()
        directory = _state_dir()
        provider = _read(directory / "worker.json")
        if float(provider.get("provider_backoff_until", 0)) > time.time():
            result["paused"] = True
            _note_tick(result, start)
            return result
        with get_db() as db:
            games = _queue_games(db)
        # Missing images come first. Refreshing a published game's draft-era
        # image only uses what is left of the tick, so it never starves new
        # uploads. Neither probe touches a per-game folder.
        missing, refreshable = [], []
        for game in games:
            if needs_image(game):
                missing.append(game)
            elif game["status"] == "published" and (dict(game).get("game_revision") or auto_version(game["thumbnail_path"])):
                refreshable.append(game)
        attempted = 0
        checked = False
        for game in missing + refreshable:
            if attempted >= limit or time.monotonic() - picture_start >= max_seconds:
                break
            needed = needs_image(game)
            state_path = _state_path(game, directory)
            state = _read(state_path)
            # A draft captured without its public dependencies is redone once,
            # after publication; the earlier image stays until a new one saves.
            refresh = not needed and state.get("offline") is True
            if not needed and not refresh:
                continue
            attempts = int(state.get("attempts", 0))
            if needed and state.get("offline") is True and game["status"] == "published":
                attempts = 0  # Draft-only failures say nothing about the published game.
            elif (attempts >= MAX_ATTEMPTS and state.get("state") == "failed") or state.get("next_at", 0) > time.time():
                continue
            if needed:
                reused = _reuse(game, state_path, state, attempts)
                if reused is not None:
                    result[reused] = result.get(reused, 0) + 1
                    continue
            if check and not checked:
                try:
                    check()
                except ScreenshotServiceUnavailable as error:
                    _pause_provider(error)
                    result["paused"] = True
                    break
                except Exception:
                    heartbeat(ready=False)
                    raise ScreenshotPreflightFailed("Screenshot browser preflight failed.") from None
                heartbeat(ready=True)
                checked = True
            with get_db() as db:
                version = fetchone(db, """SELECT * FROM game_versions
                    WHERE game_id = ? AND version_number = ?""", (game["id"], game["current_version"]))
            offline = bool(version) and capture_is_offline(game, version)
            attempted += 1
            # A killed worker is retried after its short lease; no permanent
            # 'processing' state and no need for a browser to remain open.
            state = _job_state(state, "processing", attempts, outcome="started",
                               next_at=time.time() + 90, offline=True if refresh else offline or None)
            _write(state_path, state)
            try:
                if not version:
                    raise ValueError("Game version is unavailable.")
                from .screenshot_renderer import GameplayCapture
                pixels = render(game, version)
                path = _store_image(game, pixels)
                # Recorded before the commit, so a retained image is reused
                # later only when this worker knows how it was rendered.
                state["capture"] = {"file": path.name, "offline": offline}
                if game["thumbnail_path"] and not auto_version(game["thumbnail_path"]):
                    # Bind a separate Well derivative to this exact creator-selected cover.
                    state["capture"]["cover"] = hashlib.sha256(str(game["thumbnail_path"]).encode()).hexdigest()
                if isinstance(pixels, GameplayCapture):
                    state["capture"].update(gameplay=True, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
                saved = _commit(game, path_for_database(path, preserve_legacy_absolute=False))
                result["saved" if saved else "superseded"] += 1
                _write(state_path, _job_state(state, "ready" if saved else "superseded", 0,
                                              outcome="saved" if saved else "superseded",
                                              offline=offline or None))
                heartbeat(ready=True)
            except ScreenshotServiceUnavailable as error:
                until = _pause_provider(error)
                _write(state_path, _job_state(state, "ready" if refresh else "queued", attempts,
                                              outcome="provider-" + error.reason, next_at=until,
                                              offline=True if refresh else offline or None))
                result["paused"] = True
                break
            except Exception as error:
                result["failed"] += 1
                # Never log submitted URLs, URL tokens, game text, credentials,
                # Playwright stderr or a potentially private exception message.
                if refresh:
                    # Keep the existing image. The refresh is retried with the
                    # usual back-off; after MAX_ATTEMPTS the draft-era image stays.
                    if attempts + 1 < MAX_ATTEMPTS:
                        _write(state_path, _job_state(
                            state, "failed", attempts + 1, outcome="refresh-failed",
                            error_type=_error_name(error), offline=True,
                            next_at=time.time() + RETRY_DELAYS[min(attempts, 2)]))
                    else:
                        _write(state_path, _job_state(state, "ready", 0, outcome="refresh-failed",
                                                      error_type=_error_name(error)))
                    heartbeat()
                    continue
                _write(state_path, _job_state(state, "failed", attempts + 1, outcome="failed",
                                              error_type=_error_name(error), offline=offline or None,
                                              next_at=time.time() + RETRY_DELAYS[min(attempts, 2)]))
                # A game-specific failure does not prove the scheduler died.
                # Preserve the last browser readiness result, and expose this
                # game's bounded retry/failure state through its own record.
                heartbeat()
        _note_tick(result, start)
    return result


def _lock_record(descriptor):
    try:
        data = os.pread(descriptor, 257, 0)
        record = json.loads(data) if 0 < len(data) <= 256 else None
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    if any(type(record.get(key)) is not int for key in ("pid", "since")):
        return None
    return record


def _pid_running(record):
    """True or False, or None when this account cannot tell; never a guess."""
    pid = record["pid"]
    if pid <= 0:
        return False
    if isinstance(record.get("started"), int) and os.path.exists("/proc/self/stat"):
        # Same PID and same kernel start time: the same process, not a reuse.
        return _process_started(pid) == record["started"]
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return None  # It exists but belongs to someone else: not our worker's proof.
    return True


def lock_holder():
    """Read-only: whether the worker lock is held now, and the recorded holder.

    The flock itself is tested with a shared, non-blocking attempt that is
    released at once, so a holder that recorded nothing (an older worker) is
    still seen, and a record left by a killed or hard-exited holder is
    reported as stale instead of as a holder. A tick that starts in that
    instant skips one run.
    """
    report = {"held": None, "pid": None, "pid_running": None, "held_seconds": None, "stale_record": False}
    path = _state_dir(create=False) / "worker.lock"
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return dict(report, held=False)
    except OSError:
        return report
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return report
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            held = True
        except OSError:
            return report
        else:
            held = False
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        record = _lock_record(descriptor)
    finally:
        os.close(descriptor)
    if not held:
        return dict(report, held=False, stale_record=record is not None)
    if record is None:
        return dict(report, held=True)  # For example an older worker, which records nothing.
    running = _pid_running(record)
    if running is False:
        return dict(report, held=True, stale_record=True)
    return dict(report, held=True, pid=record["pid"], pid_running=running,
                held_seconds=max(0, int(time.time()) - record["since"]))


def _age(now, value):
    if not _number(value):
        return None
    return int(now - float(value))


def worker_summary(*, now=None, database=True):
    """Read-only operator view for scripts/run_screenshots.py --status.

    No titles, URLs, file paths, provider text or credentials. Opens no browser
    session and creates nothing. Each part is read on its own, so one damaged
    file is reported under "unreadable" without hiding the rest.
    database=False returns only what the worker's own files and lock show.
    """
    now = time.time() if now is None else now
    summary = {"enabled": enabled(), "backend": getattr(config, "AUTO_SCREENSHOT_BACKEND", "local")}
    unreadable = []
    worker, trace = {}, {}
    try:
        directory = _state_dir(create=False)
        summary["state_dir_exists"] = directory.is_dir()
    except (OSError, ValueError):
        directory = None
        summary["state_dir_exists"] = None
        unreadable.append("state folder")
    if directory is not None:
        try:
            worker = _read(directory / "worker.json")
            if not isinstance(worker, dict):
                raise ValueError("Invalid worker state.")
        except (OSError, ValueError):
            worker = {}
            unreadable.append("worker.json")
        trace = _read_or_empty(directory / UNFINISHED_TICK_FILE)
    try:
        ready = worker_ready() if "worker.json" not in unreadable else None
    except (OSError, ValueError):
        ready = None
    try:
        lock = lock_holder()
    except (OSError, ValueError):
        lock = None
        unreadable.append("worker.lock")
    started_here = _ticks_started_here(worker)
    unfinished = _current_unfinished(worker, trace) if started_here else None
    paused = worker.get("provider_backoff_until")
    summary.update({
        "worker_ready": ready, "lock": lock,
        "heartbeat_age_seconds": _age(now, worker.get("time")),
        "last_browser_success_age_seconds": _age(now, worker.get("browser_checked_at")),
        "provider_paused_seconds": max(0, int(float(paused) - now)) if _number(paused) else 0,
        "provider_reason": worker.get("provider_reason"), "last_tick": worker.get("last_tick"),
        "last_tick_age_seconds": _age(now, _finished_at(worker)),
        "oldest_unfinished_tick_age_seconds": (_age(now, worker.get("incomplete_since"))
                                               if started_here else None),
        "unfinished_ticks_since_last_finished": (trace.get("consecutive", 1) if unfinished else 0),
        "last_unfinished_tick": ({"age_seconds": _age(now, trace.get("at")),
                                  "reason": trace.get("reason"),
                                  "error_type": trace.get("error_type")} if _number(trace.get("at")) else None)})
    if unreadable:
        summary["unreadable"] = unreadable
    if database:
        summary.update(queue_summary(ready=ready is True))
    return summary


@contextmanager
def _read_only_db():
    """Queue reads that create nothing: no folder, no database or side file, no write."""
    if config.DATABASE_BACKEND == "mysql":
        with get_db() as db:
            yield db
        return
    path = Path(config.DB_PATH)
    if not path.is_file():
        raise FileNotFoundError("The portal database file does not exist.")
    with path.open("rb") as handle:
        header = handle.read(100)
    # A WAL database with no -wal file is open nowhere. Read it as immutable,
    # so SQLite creates no -wal/-shm side files (which would then belong to
    # whoever ran --status, possibly another user). Otherwise share them.
    idle_wal = (header[:16] == b"SQLite format 3\x00" and len(header) > 18 and header[18] == 2
                and not path.with_name(path.name + "-wal").exists())
    connection = sqlite3.connect(path.as_uri() + ("?mode=ro&immutable=1" if idle_wal else "?mode=ro"),
                                 uri=True, timeout=config.SQLITE_BUSY_TIMEOUT_MS / 1000)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def queue_summary(*, ready=False):
    """Queue counts and failing game-version labels for --status (read-only).

    ready is the worker's readiness, read separately by the caller, so a
    damaged worker file is never reported as a database failure.
    """
    directory = _state_dir(create=False)
    ready = enabled() and ready is True
    with _read_only_db() as db:
        games = _queue_games(db)
    queue = {"waiting": 0, "processing": 0, "failed": 0}
    problems = []
    for game in games:
        if not needs_image(game):
            continue
        try:
            state = _read_or_empty(_state_path(game, directory))
        except ValueError:
            state = {}
        label = _queue_label(game, state) if ready else "unavailable"
        bucket = "failed" if label == "failed" else "processing" if label == "processing" else "waiting"
        queue[bucket] += 1
        if state.get("attempts") and len(problems) < 20:
            problems.append({"game": f"{game['public_id']}-v{int(game['current_version'])}",
                             "attempts": state.get("attempts"), "state": state.get("state"),
                             "error_type": state.get("error_type")})
    return {"queue": queue, "failing": problems}
