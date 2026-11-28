"""Trust controls and a same-origin wrapper for portal lesson previews."""
from flask import Blueprint, abort, g, jsonify, make_response, redirect, render_template, request, url_for

from .. import config
from ..db import fetchall, fetchone, get_db
from ..services import game_lesson_ready, members_only
from ..services.auth_service import admin_required, audit
from ..services.lesson_library import search
from ..services.lesson_records import check, format as lesson_format, store, views
from ..services.player_security import _origin
from ..services.security import iso
from .public import _current_version


bp = Blueprint("game_lessons", __name__)
_PLAYABLE = """SELECT g.* FROM games g JOIN users u ON u.id = g.owner_id
               WHERE g.status = 'published' AND u.status = 'active'"""


def launch_version(db, slug, version_number):
    """Bind the wrapper and game document to the same still-trusted public version."""
    game = fetchone(db, _PLAYABLE + " AND g.slug = ?", (slug,))
    if not game or members_only.is_members_only(db, game["id"]):
        abort(404)
    version = _current_version(db, game)
    if (not version or version["version_number"] != version_number or not version["html_path"]
            or not game_lesson_ready.block(db, version)):
        abort(404)
    return game, version


@bp.post("/admin/games/<int:game_id>/lesson-trust")
@admin_required
def trust(game_id):
    action = request.form.get("trusted")
    if action not in {"0", "1"}:
        abort(400)
    with get_db() as db:
        lock = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
        if not lock:
            db.execute("BEGIN IMMEDIATE")
        game = fetchone(db, "SELECT * FROM games WHERE id = ?" + lock, (game_id,))
        if not game:
            abort(404)
        version = _current_version(db, game)
        if not version or request.form.get("version") != str(version["version_number"]):
            abort(409)
        if action == "1" and not game_lesson_ready.declaration(version):
            abort(400)
        present = bool(game_lesson_ready.block(db, version))
        if present != (action == "1"):
            if action == "1":
                db.execute("INSERT INTO lesson_trust (game_version_id, granted_by, granted_at) VALUES (?, ?, ?)",
                           (version["id"], g.user["id"], iso()))
            else:
                db.execute("DELETE FROM lesson_trust WHERE game_version_id = ?", (version["id"],))
            audit(db, g.user["id"], "admin.lesson_trust", "game", str(game_id),
                  {"version": version["version_number"], "trusted": action == "1"})
    return redirect(url_for("admin.games"))


@bp.post("/api/community/lesson-records/preview")
def preview():
    if not g.user:
        return jsonify(error="Sign in to make lessons."), 401
    fields = set(request.form) - {"csrf_token"}
    if request.query_string or fields not in ({"id"}, {"public_id"}) or any(
        len(values) != 1 for _, values in request.form.lists()
    ):
        return jsonify(error="This request could not be read."), 400
    try:
        with get_db() as db:
            if "public_id" in fields:
                # The HTML library is already shut. This preview must not be a side door.
                if not config.CLEAN_LESSON_LIBRARY_OPEN:
                    abort(404)
                detail = search.read_public(db, request.form["public_id"], for_play=True)
                if not detail:
                    abort(404)
                lesson = detail["lesson"]
            else:
                row = store.owned(db, request.form["id"], g.user, statuses=("active",))
                lesson = store.read_version(db, row)
                if any(problem["severity"] == "red" for problem in check.play_checks(lesson)):
                    abort(404)
            games = []
            for game in fetchall(db, _PLAYABLE + " AND EXISTS (SELECT 1 FROM game_versions v JOIN lesson_trust lt"
                                " ON lt.game_version_id=v.id WHERE v.game_id=g.id AND v.version_number=g.current_version)"
                                " ORDER BY g.title, g.slug"):
                if members_only.is_members_only(db, game["id"]):
                    continue
                version = _current_version(db, game)
                if not version or not version["html_path"]:
                    continue
                block = game_lesson_ready.block(db, version)
                if block and game_lesson_ready.fits(lesson, block):
                    games.append({"title": game["title"], "release": {"lesson": block},
                                  "wrapper": url_for("game_lessons.wrapper", slug=game["slug"], number=version["version_number"])})
    except store.LessonError as error:
        if error.status == 403:
            abort(404)
        return jsonify(error=str(error)), error.status
    response = jsonify(lesson=lesson_format.game_view(lesson), key=lesson_format.lesson_key(lesson),
                       ask_count=views.summary(lesson)["ask_count"], games=games)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.get("/lesson-player/<slug>/<int:number>")
def wrapper(slug, number):
    if not g.user:
        abort(404)
    if request.query_string:
        abort(404)
    with get_db() as db:
        launch_version(db, slug, number)
    entry = url_for("play_api.lesson_frame", slug=slug, number=number)
    origin = _origin(request.host_url)
    if not origin:
        abort(404)
    response = make_response(render_template("revival/lesson_wrapper.html", entry=entry))
    response.headers["Content-Security-Policy"] = (
        f"default-src 'none'; script-src 'self'; style-src 'self'; frame-src {origin}{entry}; "
        "frame-ancestors 'self'; base-uri 'none'; object-src 'none'; form-action 'none'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "private, no-store"
    return response


def register(app):
    app.register_blueprint(bp, url_prefix=config.BASE_PATH or None)
