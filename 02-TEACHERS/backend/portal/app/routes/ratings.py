"""Save and remove a teacher's rating. Reading stays on the revival adapters."""
from flask import Blueprint, g, jsonify, request

from app.db import fetchone, get_db
from app.services.ratings import REASONS, RatingError, can_rate, delete_rating, save_rating

bp = Blueprint("ratings", __name__)


def _game(db, slug):
    return fetchone(db, "SELECT * FROM games WHERE slug=?", (slug,))


def _rejected(error):
    return jsonify(error=str(error), reason=getattr(error, "reason", None)), error.status


@bp.post("/api/community/game/<slug>/rating")
def save_rating_route(slug):
    if not g.user:
        return jsonify(error=REASONS["signed_out"], reason="signed_out"), 401
    with get_db() as db:
        game = _game(db, slug)
        if not game or game["status"] != "published":
            return jsonify(error=REASONS["not_published"]), 404
        ok, reason = can_rate(db, g.user, game)
        if not ok:
            return jsonify(error=REASONS.get(reason, REASONS["not_played"]), reason=reason), 403
        try:
            return jsonify(save_rating(db, g.user, game, request.form))
        except RatingError as error:
            return _rejected(error)


@bp.post("/api/community/game/<slug>/rating/delete")
def delete_rating_route(slug):
    if not g.user:
        return jsonify(error=REASONS["signed_out"], reason="signed_out"), 401
    with get_db() as db:
        game = _game(db, slug)
        if not game or game["status"] != "published":
            return jsonify(error=REASONS["not_published"]), 404
        try:
            removed = delete_rating(db, g.user, game)
        except RatingError as error:
            return _rejected(error)
        if not removed:
            return jsonify(error="This rating was not found."), 404
        return jsonify(removed)


def register(app):
    from app import config
    app.register_blueprint(bp, url_prefix=config.BASE_PATH or None)
