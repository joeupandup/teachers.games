"""Game cartridges HTTP boundary (the owner's names, 7 Nov 2026).

Every route needs a signed-in teacher and passes the site's CSRF check; nothing here is public, and the public
library (/api/library) never serves a cartridge. Rate limits run before any database lock.
"""
from flask import Blueprint, g, jsonify, request

from .. import config
from ..db import get_db, is_deadlock_error
from ..services import cartridge_store as store
from ..services import cartridges
from ..services.auth_service import audit
from ..services.rate_limit import check_rate_limit

bp = Blueprint("cartridges", __name__)
MAX_CHARS = 100_000
MAX_LINES = 3_000
# Each teacher's own tries: (counter, tries, seconds). A school's teachers often share one address, so the address
# may make PER_ADDRESS times as many and one busy colleague never uses up another's.
RATE_LIMITS = {"check": (("cartridges.check", 1200, 3600),),
               "create": (("cartridges.create", 60, 3600),),
               "save": (("cartridges.save", 240, 3600), ("cartridges.save_day", 800, 86400)),
               "status": (("cartridges.status", 120, 3600),)}
PER_ADDRESS = 10


def _too_many():
    return jsonify(error="Too many tries. Please wait a little and try again."), 429


def _limited(limits):
    """Rate limits first, on their own connection, before the teacher's lock is taken."""
    for action, limit, window in limits:
        allowed, _ = check_rate_limit(action, key=str(g.user["id"]), limit=limit * PER_ADDRESS, key_limit=limit,
                                      window_seconds=window)
        if not allowed:
            return True
    return False


def _retried(work):
    """One transaction, retried once if MariaDB picked it as a deadlock victim (get_db has rolled it back)."""
    for attempt in (1, 2):
        try:
            with get_db() as db:
                return work(db)
        except Exception as error:
            if attempt == 1 and is_deadlock_error(error):
                continue
            raise


def _error(error):
    body = {"error": str(error), **error.details}
    if error.problems:
        body["problems"] = error.problems
    return jsonify(body), error.status


@bp.post("/api/community/cartridges/check")
def check():
    """Read and check a pasted chat-tool reply. Nothing is stored (only the rate-limit counter moves)."""
    if not g.user:
        return jsonify(error="Sign in to make lessons."), 401
    if _limited(RATE_LIMITS["check"]):
        return _too_many()
    text = request.form.get("text", "")
    if len(text) > MAX_CHARS or text.count("\n") >= MAX_LINES:
        return jsonify(error="This text is too long to read."), 400
    return jsonify(**cartridges.inspect(text))


@bp.post("/api/community/cartridges")
def create():
    """Save a checked cartridge as a new private cartridge (version 1)."""
    if not g.user:
        return jsonify(error="Sign in to make lessons."), 401
    if _limited(RATE_LIMITS["create"]):
        return _too_many()
    try:
        cartridge = store.parse_form(request.form)

        def work(db):
            saved = store.create(db, g.user, cartridge)
            audit(db, g.user["id"], "cartridge.create", "cartridge", saved["public_id"], {"version": 1})
            return saved
        return jsonify(_retried(work)), 201
    except store.CartridgeError as error:
        return _error(error)


@bp.post("/api/community/cartridges/<public_id>/<action>")
def mutate(public_id, action):
    """save (a new version), archive or restore one of the teacher's own cartridges, with the page's revision."""
    if action not in ("save", "archive", "restore"):
        return jsonify(error="This lesson is unavailable."), 404
    if not g.user:
        return jsonify(error="Sign in to make lessons."), 401
    if _limited(RATE_LIMITS["save" if action == "save" else "status"]):
        return _too_many()
    try:
        if action == "save":
            cartridge = store.parse_form(request.form)

            def work(db):
                saved = store.save(db, g.user, public_id, cartridge, request.form)
                if saved["changed"]:
                    audit(db, g.user["id"], "cartridge.save", "cartridge", public_id, {"version": saved["version"]})
                return saved
        else:
            def work(db):
                changed = store.set_status(db, g.user, public_id, request.form, archived=action == "archive")
                audit(db, g.user["id"], "cartridge." + action, "cartridge", public_id, None)
                return changed
        return jsonify(_retried(work))
    except store.CartridgeError as error:
        return _error(error)


def read(resource):
    """The teacher's own cartridges (revival.read_model sends only signed-in /api/studio reads here)."""
    try:
        with get_db() as db:
            if resource == "my-cartridges":
                return jsonify(store.list_owned(db, g.user, archived=request.args.get("archived") == "1"))
            parts = resource.split("/")
            if len(parts) == 3 and parts[0] == "cartridges" and parts[2] == "play":
                # Insert into names the game (?into=<slug>): only a game that takes cartridges now, only what fits.
                return jsonify(store.play(db, g.user, parts[1], into=request.args.get("into")))
            if len(parts) == 2 and parts[0] == "cartridges":
                return jsonify(store.detail(db, g.user, parts[1]))
        store.unavailable()
    except store.CartridgeError as error:
        return _error(error)


def register(app):
    app.register_blueprint(bp, url_prefix=config.BASE_PATH or None)
