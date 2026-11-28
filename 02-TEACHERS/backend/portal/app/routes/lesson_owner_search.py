"""A body-only My lessons search that proves account scope before reading rows."""
from flask import Blueprint, abort, g, jsonify, request

from ..db import get_db
from ..services.lesson_library import owner_search
from ..services.lesson_records import format
from .cartridges import _limited, _too_many


bp = Blueprint("lesson_owner_search", __name__)


@bp.post("/api/community/lesson-records/search")
def search():
    if not g.user:
        abort(401)
    if request.query_string or not request.is_json:
        abort(400)
    try:
        body = format.strict_parse(request.stream.read(1025), limit=1024)
    except ValueError:
        abort(400)
    query = body.get("query")
    if (body.keys() != {"query"} or not isinstance(query, str) or not 1 <= len(query) <= 100
            or any(0xD800 <= ord(char) <= 0xDFFF for char in query)):
        abort(400)
    if _limited((("lessons.owner_search", 60, 60),)):
        return _too_many()
    with get_db() as db:
        result = owner_search.find(db, g.user, query)
    return jsonify(result), 200, {"Cache-Control": "private, no-store"}
