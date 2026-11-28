"""Game stars and comments: write endpoints.

Reading stays on the revival adapters (/api/library and /api/studio). Every
POST here passes the portal's global CSRF check in factory.load_user_and_csrf.
"""
from flask import Blueprint, g, jsonify, request

from app.db import fetchone, get_db, is_deadlock_error
from app.services import comments, stars
from app.services.ratings import RatingError

bp = Blueprint("feedback", __name__)


class _Reply(Exception):
    """Carries a finished response out of a retried transaction."""

    def __init__(self, response):
        super().__init__("reply")
        self.response = response


def _retried(work):
    """Run one database transaction, retrying once if MariaDB picked it as a deadlock victim.

    The first votes on two different games can take overlapping gap locks on the
    new tables; MariaDB then rolls one transaction back (1213). get_db() has
    already rolled back, so a single retry is safe.
    """
    for attempt in (1, 2):
        try:
            return work()
        except _Reply as reply:
            return reply.response
        except Exception as error:
            if attempt == 1 and is_deadlock_error(error):
                continue
            raise


def _published(db, slug):
    game = fetchone(db, "SELECT * FROM games WHERE slug=?", (slug,))
    return game if game and game["status"] == "published" else None


def _error(error):
    return jsonify(error=str(error)), getattr(error, "status", 400)


@bp.post("/api/community/game/<slug>/stars")
def star_vote(slug):
    def work():
        with get_db() as db:
            game = _published(db, slug)
            if not game:
                raise _Reply((jsonify(error="This game is not available."), 404))
            try:
                stars.star(db, game, user=g.user)
                return stars.summary(db, game, viewer=g.user, include_viewer=True, current=True)
            except (stars.StarError, RatingError) as error:
                raise _Reply(_error(error))
    result = _retried(work)
    if isinstance(result, dict):
        return stars.attach_visitor_cookie(jsonify(result))
    return result


@bp.post("/api/community/game/<slug>/stars/delete")
def star_remove(slug):
    def work():
        with get_db() as db:
            game = _published(db, slug)
            if not game:
                raise _Reply((jsonify(error="This game is not available."), 404))
            try:
                stars.unstar(db, game, user=g.user)
            except (stars.StarError, RatingError) as error:
                raise _Reply(_error(error))
            # Nothing to remove is not an error: the reply carries the true state,
            # so a page left open elsewhere repaints instead of getting stuck.
            return stars.summary(db, game, viewer=g.user, include_viewer=True, current=True)
    result = _retried(work)
    return jsonify(result) if isinstance(result, dict) else result


@bp.post("/api/community/game/<slug>/comments")
def comment_create(slug):
    with get_db() as db:
        game = _published(db, slug)
        if not game:
            return jsonify(error="This game is not available."), 404
        try:
            result = comments.create(db, g.user, game, request.form.get("body", ""))
        except comments.CommentError as error:
            return _error(error)
    return jsonify(result), 201


@bp.post("/api/community/comments/<int:comment_id>/delete")
def comment_delete(comment_id):
    if not g.user:
        return jsonify(error="Sign in to comment."), 401
    with get_db() as db:
        removed = comments.delete_own(db, g.user, comment_id)
    if not removed:
        return jsonify(error="This comment was not found."), 404
    return jsonify(removed)


@bp.post("/api/community/comments/<int:comment_id>/report")
def comment_report(comment_id):
    def work():
        with get_db() as db:
            try:
                return comments.report(db, g.user, comment_id, request.form.get("reason"))
            except comments.CommentError as error:
                raise _Reply(_error(error))
    result = _retried(work)
    if isinstance(result, dict):
        return jsonify(result)
    return result


def register(app):
    from app import config
    app.register_blueprint(bp, url_prefix=config.BASE_PATH or None)
