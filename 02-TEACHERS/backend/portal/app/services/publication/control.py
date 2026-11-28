"""Readers for the operator-owned control files shared by release B tools."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re

from flask import abort, current_app, has_app_context, has_request_context, request

from ... import config
from ...db import fetchone, get_db

HEX = re.compile(r"[a-f0-9]{64}\Z")
WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})
ALLOCATES = frozenset({"auth.register", "dashboard.games_new", "dashboard.remix_create"})


@dataclass(frozen=True)
class KillEvent:
    id: str
    time: str
    source: str
    line: str
    action: tuple


@dataclass(frozen=True)
class Kills:
    events: tuple
    targets: frozenset
    pause: bool
    readable: bool

    def denies(self, game_id, username):
        return ("game", str(game_id)) in self.targets or ("creator", (username or "").lower()) in self.targets


@lru_cache(maxsize=16)
def _load(log, stamp):
    events = []
    targets = set()
    pause = False
    for line in log.read_text(encoding="utf-8").rstrip("\n").split("\n"):
        if not line:
            continue
        fields = line.split("\t")
        if len(fields) != 5 or not HEX.fullmatch(fields[0]):
            raise ValueError("Invalid kill log entry.")
        event_id, time, source, text, action = fields
        verb, *args = action.split(" ")
        if verb in {"game", "creator", "lesson"} and len(args) == 1:
            targets.add((verb, args[0]))
        elif verb in {"clear", "restore"} and len(args) == 2:
            if verb == "clear":
                targets.discard(tuple(args))
                targets.discard(("restore-" + args[0], args[1]))
            else:
                targets.add(("restore-" + args[0], args[1]))
        elif verb in {"pause", "malformed", "resume"} and not args:
            pause = verb != "resume"
        else:
            raise ValueError("Invalid kill log action.")
        events.append(KillEvent(event_id, time, source, text, (verb, *args)))
    return Kills(tuple(events), frozenset(targets), pause, True)


def kill_state(root):
    log = root / "kill-log"
    try:
        stat = log.stat()
        return _load(log, (stat.st_ino, stat.st_mtime_ns, stat.st_size))
    except (OSError, ValueError):
        return Kills((), frozenset(), False, False)


def control_root():
    if config.CLEAN_INSTANCE:
        return config.STORAGE / ".board-off"
    if has_app_context():
        paths = current_app.extensions.get("publication_paths")
        if paths:
            return paths.control
        if current_app.config.get("PUBLICATION_CONTROL_ROOT"):
            return Path(current_app.config["PUBLICATION_CONTROL_ROOT"])
    return Path.home() / "cbg-control"


def require_game(db, *, slug=None, game_id=None):
    """Apply the same kill decision to a game selected by a route or a read model."""
    kills = kill_state(control_root())
    if not kills.targets or (game_id is None and slug is None):
        return
    if game_id is not None and ("game", str(game_id)) in kills.targets:
        abort(404)
    column, value = ("id", game_id) if game_id is not None else ("slug", slug)
    row = fetchone(db, f"SELECT g.id,u.username FROM games g JOIN users u ON u.id=g.owner_id WHERE g.{column}=?",
                   (value,))
    if row and kills.denies(row["id"], row["username"]):
        abort(404)


def public_game_conditions():
    """Apply kills before collection paging and counts."""
    clauses, args = [], []
    if has_request_context():
        targets = kill_state(control_root()).targets
        for kind, column, convert in (("game", "g.id", int), ("creator", "LOWER(u.username)", str)):
            values = [convert(value) for name, value in sorted(targets) if name == kind]
            if values:
                clauses.append(column + " NOT IN (" + ",".join("?" for _ in values) + ")")
                args.extend(values)
    return clauses, args


def portal_gate(app):
    root = control_root()
    endpoint = request.endpoint or ""
    checking = (root / "writer-freeze-checking").exists()
    sign_in = endpoint == "auth.login" and request.method == "POST"
    frozen = (root / "writer-freeze").exists() or (checking and not sign_in)
    if request.method in WRITES and (frozen or (endpoint in ALLOCATES and (root / "hold").exists())):
        from ..revival_copy import rt

        return app.response_class(rt("Publishing is undergoing maintenance. Please try again shortly."),
                                  status=503, headers={"Retry-After": "300"}, mimetype="text/plain")
    kills = kill_state(root)
    if not kills.targets:
        return None
    args = request.view_args or {}
    game_id, slug = args.get("game_id"), args.get("slug")
    if endpoint == "public.category_page":
        slug = None
    if endpoint == "public.short_game":
        from ..game_activity import decode_short_code

        game_id = decode_short_code(args["code"])
    if game_id is not None or slug is not None:
        with get_db() as db:
            require_game(db, game_id=game_id, slug=slug)
    if any(("creator", args.get(key, "").lower()) in kills.targets for key in ("username", "handle")):
        abort(404)
    return None
