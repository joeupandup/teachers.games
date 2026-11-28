"""Identity checks for the isolated Teachers.games installation."""
import json
import os
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

# The owner's master plan of 22 Nov 2026 (decision D87): the first deployment is teachersgames.org.
# teachers.games is added here only on his word.
ORIGIN = "https://teachersgames.org"
PROFILES = frozenset({"clean", "clean-local"})
DATABASE_NAME = re.compile(r"[a-z][a-z0-9_]{0,42}_tg_clean\Z")
MARKER = ".teachers-games-clean.json"
NO_PASSWORD = "!awaiting-owner-password"
SIGNUP_CLOSED = "Sign-up is closed for now."


def dedicated_database(database_url):
    target = urlsplit(database_url)
    database = target.path.removeprefix("/")
    user = unquote(target.username or "")
    if (target.scheme not in {"mysql+pymysql", "mariadb+pymysql"}
            or target.hostname != "localhost" or target.port not in (None, 3306)
            or target.query or target.fragment or not target.password
            or not DATABASE_NAME.fullmatch(database) or not DATABASE_NAME.fullmatch(user)):
        raise ValueError("Use a dedicated localhost database and user ending in _tg_clean. The old portal database is refused.")
    return database, user


def private_directory(path):
    return (path.is_absolute() and path == path.resolve() and path.is_dir()
            and path.stat().st_uid == os.getuid() and path.stat().st_mode & 0o077 == 0)


def private_file(path):
    return (path == path.resolve() and path.is_file() and path.stat().st_nlink == 1
            and path.stat().st_uid == os.getuid() and path.stat().st_mode & 0o077 == 0)


def inode(path):
    info = path.stat()
    return [info.st_dev, info.st_ino]


def target(database_url, db_path):
    if database_url:
        return ["mariadb", *dedicated_database(database_url)]
    return ["sqlite", str(db_path), inode(db_path)]


def identity(root, storage, database_url, db_path):
    marker = storage / MARKER
    if (storage != root / "storage" or not private_directory(root)
            or not private_directory(storage) or not private_file(marker)
            or marker.stat().st_size > 4096):
        raise ValueError("Teachers.games requires its own private, installed storage. The old portal storage is refused.")
    if not database_url and (db_path.parent != root or not private_file(db_path)):
        raise ValueError("Use the installed private SQLite database for the local rehearsal.")
    record = json.loads(marker.read_text())
    if (not isinstance(record, dict) or record.get("storage") != str(storage)
            or record.get("inode") != inode(storage) or record.get("database") != target(database_url, db_path)
            or not re.fullmatch(r"[0-9a-f]{64}", str(record.get("identity", "")))):
        raise ValueError("The installed Teachers.games storage or database does not match. The old portal targets are refused.")
    return record["identity"]


def check_database(db, expected):
    try:
        row = db.execute("SELECT instance_id FROM teachers_clean_identity WHERE singleton = 1").fetchone()
    except Exception:
        raise RuntimeError("The database has no Teachers.games clean identity. The old portal database is refused.") from None
    if not row or row[0] != expected:
        raise RuntimeError("The database identity does not match Teachers.games. The old portal database is refused.")


def only_origin(wsgi, origin):
    wanted = urlsplit(origin)
    host = wanted.netloc
    scheme = wanted.scheme
    from werkzeug.wrappers import Response

    def serve(environ, start_response):
        if (environ.get("HTTP_HOST", "").lower() != host or environ.get("wsgi.url_scheme") != scheme):
            return Response("This address does not serve Teachers.games.\n", status=400,
                            content_type="text/plain")(environ, start_response)
        return wsgi(environ, start_response)
    return serve


def board_route(path, endpoint):
    return (path in {"/admin/listings", "/send"}
            or path.startswith(("/admin/listings/", "/api/public/v1/", "/api/v1/pairings/"))
            or endpoint in {"public.short_game", "revival.profile_page", "lesson_sharing.link",
                            "lesson_sharing.share", "lesson_sharing.move", "lesson_sharing.stop_share",
                            "lesson_sharing.lesson_file", "lesson_sharing.sharing"})


# Decision D87: Teachers.games holds games made by teachers; the Game Party belongs to ClassboardGames.com.
# Decision D90: building a lesson is open here too, with the same maker; the library of ready-made and listed
# lessons, and everything that lists, saves or reviews a lesson in it, stays closed. Each has its switch.
LESSON_ENDPOINTS = frozenset({
    "revival.make_lesson", "revival.my_lessons", "revival.lesson_edit", "revival.fixed_lesson_edit",
    "revival.make_cartridge", "revival.cartridges", "revival.cartridge_edit",
})
GAME_PARTY_ENDPOINTS = frozenset({"revival.class_cup"})
LIBRARY_BLUEPRINTS = frozenset({"lesson_library_pages", "lesson_library_moderation"})


def closed_feature(endpoint, *, lessons_open, game_party_open, library_open=True):
    endpoint = endpoint or ""
    group = endpoint.split(".", 1)[0]
    if not lessons_open and (endpoint in LESSON_ENDPOINTS or group == "cartridges"):
        return True
    if not (lessons_open and library_open) and group in LIBRARY_BLUEPRINTS:
        return True
    return not game_party_open and endpoint in GAME_PARTY_ENDPOINTS


SITEMAP_ENDPOINTS = frozenset({
    "discovery.sitemap_index", "discovery.sitemap_pages", "discovery.sitemap_collection",
})


def shut_route(path, endpoint, *, lessons_open, library_open, game_party_open, search_index_open):
    """A clean route that must answer 404, including the search maps while that switch is off."""
    if board_route(path, endpoint) or closed_feature(
            endpoint, lessons_open=lessons_open, library_open=library_open, game_party_open=game_party_open):
        return True
    return not search_index_open and (endpoint or "") in SITEMAP_ENDPOINTS


def request_shut(path, endpoint, routing_exception, adapter, **flags):
    """True when this request lands on a shut route, including the wrong method.

    Werkzeug leaves ``endpoint`` empty when the method does not match, and the
    CSRF check would otherwise answer 400 before the router can say 405. A shut
    page has no allowed method. A trailing-slash redirect to a shut page is the
    same refusal.
    """
    if shut_route(path, endpoint, **flags):
        return True
    if routing_exception is None or adapter is None:
        return False
    from werkzeug.exceptions import MethodNotAllowed
    from werkzeug.routing.exceptions import RequestRedirect

    if isinstance(routing_exception, MethodNotAllowed):
        endpoints = []
        for method in routing_exception.valid_methods or ():
            try:
                rule, _args = adapter.match(path_info=path, method=method, return_rule=True)
            except Exception:
                continue
            endpoints.append(rule.endpoint)
        return bool(endpoints) and all(shut_route(path, item, **flags) for item in endpoints)
    if isinstance(routing_exception, RequestRedirect):
        target = urlsplit(routing_exception.new_url).path
        try:
            rule, _args = adapter.match(path_info=target, method="GET", return_rule=True)
        except Exception:
            return shut_route(target, None, **flags)
        return shut_route(target, rule.endpoint, **flags)
    return False
