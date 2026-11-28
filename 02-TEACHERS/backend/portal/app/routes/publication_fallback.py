"""The transition-only, manifest-bound fallback player."""
import json
from sqlite3 import Error as SQLiteError
from urllib.parse import quote

from sqlalchemy.exc import SQLAlchemyError
from werkzeug.wrappers import Request, Response

from ..db import get_db
from ..services.publication.control import kill_state
from ..services.publication.files import PublicationError, bounded
from ..services.publication.headers import FALLBACK_ORIGIN, FALLBACK_PREFIX, HTML, TABLE, release_headers, release_type
from ..services.publication.library import eligible
from ..services.publication.producer import _candidates, _current
from ..services.publication_inventory import DIGEST, digest


def _missing():
    return Response(b"Not found.\n", 404, headers={
        **TABLE["common"], "Content-Security-Policy": TABLE["inert"], "Cache-Control": "no-store",
    }, content_type="text/plain; charset=utf-8")


def _paused(paths):
    return any((paths.control / name).exists() for name in ("pause", "restore-pause"))


def _serve(app, request, path):
    paths = app.extensions.get("publication_paths")
    signer = app.extensions.get("publication_keyring")
    if (app.config.get("PUBLICATION_FALLBACK_ENABLED") is not True or not paths or not signer
            or request.environ.get("HTTP_HOST") != FALLBACK_ORIGIN.removeprefix("https://")
            or request.method not in {"GET", "HEAD"}):
        return _missing()
    raw = request.environ.get("RAW_URI") or request.environ.get("REQUEST_URI") or ""
    if raw.partition("?")[0] != quote(path, safe="/._()+,=@-"):
        return _missing()
    release, separator, name = path[len(FALLBACK_PREFIX):].partition("/")
    if not separator or not DIGEST.fullmatch(release) or not name or release_type(name) is None:
        return _missing()
    kills = kill_state(paths.control)
    if not kills.readable or kills.pause or _paused(paths):
        return _missing()
    try:
        _, docs = _current(paths, signer)
        record = next((record for shard in docs.get("games", []) for record in shard["records"]
                       if record["release"]["release_digest"] == release), None)
        if record is None:
            return _missing()
        game_id = record["game_id"]
        with get_db() as db:
            row = eligible(paths, _candidates(db, game_id=game_id).values(), record, kills)
        if row is None:
            return _missing()
        manifest = json.loads(row["manifest_bytes"])
        file = next((item for item in manifest["files"] if item["path"] == name), None)
        if file is None:
            return _missing()
        inner = release_type(name) in HTML and name.startswith("inner/")
        if inner and (name == manifest["entry"] or name not in record["release"].get("inner_frames", ())):
            return _missing()
        blob = bounded(paths.public, f"r/{release}/{name}").read_bytes()
        if len(blob) != file["bytes"] or digest(blob) != file["sha256"] or kill_state(paths.control) != kills or _paused(paths):
            return _missing()
        package = f"{FALLBACK_ORIGIN}{FALLBACK_PREFIX}{release}/"
        response = Response(blob, headers=release_headers(name, package, inner=inner, fallback=True))
        response.set_etag(file["sha256"])
        return response.make_conditional(request.environ)
    except (OSError, TypeError, ValueError, KeyError, PublicationError, SQLiteError, SQLAlchemyError):
        return _missing()


def install(app):
    """Handle the raw prefix before Flask routing, session or redirect handling."""
    wsgi = app.wsgi_app

    def fallback(environ, start_response):
        path = environ.get("PATH_INFO", "")
        raw = (environ.get("RAW_URI") or environ.get("REQUEST_URI") or "").partition("?")[0]
        if path.lstrip("/").startswith("cbg-fallback") or raw.lstrip("/").startswith("cbg-fallback"):
            with app.app_context():
                response = _serve(app, Request(environ), path) if path.startswith(FALLBACK_PREFIX) else _missing()
            return response(environ, start_response)
        return wsgi(environ, start_response)

    app.wsgi_app = fallback
