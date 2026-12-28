"""Serve playable game HTML, assets, thumbnails and downloads.

Uploaded games are DATA, never code for this server: bytes are read from
storage and streamed to a sandboxed iframe with a strict CSP. Nothing a
teacher uploads is ever imported, executed, or installed here.
"""
from ..i18n import t
from hashlib import sha256
from html import escape
import io
import json
import os
import re
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from scripts.player_html import force_base

from flask import (
    Blueprint, Response, abort, current_app, redirect, send_file, g, request,
    session, url_for,
)
from werkzeug.wsgi import FileWrapper
from ..db import get_db, fetchone
from ..storage_paths import (
    StoragePathError,
    game_version_root,
    resolve_under_game,
    resolve_under_game_version,
)
from .. import config
from ..services.auth_service import can_preview_game, owner_access_frozen
from ..services import members_only
from ..services.player_security import (
    frame_ancestor_sources,
    issue_member_session,
    issue_preview_session,
    member_handle_allows,
    member_session_allows,
    member_session_ttl,
    member_token_allows,
    player_frame_url,
    player_origin,
    preview_handle_allows,
    preview_session_allows,
    preview_token_allows,
    preview_token_ttl,
)

bp = Blueprint("play_api", __name__)
PREVIEW_COOKIE_NAME = "cbg_player_preview_v1"
MEMBER_COOKIE_NAME = "cbg_player_member_v1"


def _preview_cookie_name():
    # HTTPS preview capabilities get the same sibling-cookie protection as
    # the Portal login. Plain HTTP is supported only for local development.
    prefix = "__Host-" if current_app.config.get("SESSION_COOKIE_SECURE", True) else ""
    return prefix + PREVIEW_COOKIE_NAME


def _member_cookie_name():
    # The members-only frame cookie (Game carousel games, 6 Nov 2026), kept apart from draft previews.
    prefix = "__Host-" if current_app.config.get("SESSION_COOKIE_SECURE", True) else ""
    return prefix + MEMBER_COOKIE_NAME


def _player_cookie_path():
    return "/" if current_app.config.get("SESSION_COOKIE_SECURE", True) else (request.script_root or "/")


def _member_cookie_policy():
    """(Secure, SameSite) for the members-only frame cookie.

    A game that reloads itself starts that request in its sandboxed, opaque origin, so Chrome treats it
    as cross-site and leaves Strict and Lax cookies off it (checked in real Chrome, 6 Nov 2026). Only a
    SameSite=None cookie keeps "Play again" working, and browsers accept that only with Secure: always on
    HTTPS, and on a loopback host, which browsers treat as secure. Other plain-HTTP development hosts fall
    back to Lax, where such a reload shows the player's error. The cookie still reaches nothing but the
    frame endpoint, which also needs the signed handle and the teacher's live sign-in.
    """
    if current_app.config.get("SESSION_COOKIE_SECURE", True):
        return True, "None"
    host = (urlsplit(request.host_url).hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost"):
        return True, "None"
    return False, "Lax"


def clear_player_cookies(response):
    """Signing out drops this browser's draft-preview and members-only frame cookies too."""
    preview_secure = bool(current_app.config.get("SESSION_COOKIE_SECURE", True))
    member_secure, member_same_site = _member_cookie_policy()
    for name, secure, same_site in ((_preview_cookie_name(), preview_secure, "Strict"),
                                    (_member_cookie_name(), member_secure, member_same_site)):
        response.delete_cookie(name, path=_player_cookie_path(), secure=secure, httponly=True,
                               samesite=same_site)
    return response


PLAYER_ENDPOINTS = frozenset(
    {
        "play_api.play_frame",
        "play_api.play_frame_preview_session",
        "play_api.game_asset",
        "play_api.game_asset_preview_session",
    }
)
_PLAYER_PATH = re.compile(r"^/play-frame(?:/|$)", re.IGNORECASE)
_ASSET_PATH = re.compile(r"^/game-asset(?:/|$)", re.IGNORECASE)
_PREVIEW_SESSION_PART = re.compile(r"^_preview_session$", re.IGNORECASE)


def _collapse_duplicate_slashes(path):
    """Collapse empty path segments (`//`, `///`) for player classification.

    `.` / `..` are left intact so `/./play-frame` stays a portal miss (080).
    """
    text = path or ""
    while "//" in text:
        text = text.replace("//", "/")
    return text


def portal_local_path(path):
    """Strip BASE_PATH so player classification matches blueprint-prefixed routes.

    Duplicate slashes are collapsed first so `/upload//play-frame` still
    classifies as the player surface (308 leftover, or 404 portal HTML once
    ``merge_slashes`` is off). The mount prefix is matched case-insensitively;
    `/play-frame` vs `/PLAY-FRAME` stays case-sensitive in ``_kind_for_local``.
    """
    raw = _collapse_duplicate_slashes(path or "")
    base = getattr(config, "BASE_PATH", "") or ""
    if base:
        raw_cf = raw.casefold()
        base_cf = base.casefold()
        if raw_cf == base_cf:
            return "/"
        if raw_cf.startswith(base_cf + "/"):
            stripped = raw[len(base):]
            return stripped if stripped.startswith("/") else ("/" + stripped if stripped else "/")
    return raw


def _has_control_chars(value):
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _kind_for_local(local):
    if re.match(r"^/play-frame(?:/|$)", local):
        return "frame"
    if re.match(r"^/game-asset(?:/|$)", local):
        return "asset"
    return ""


def player_surface_kind(path):
    """Classify an untrusted active-content path before Flask method routing.

    Matching stays case-sensitive so `/PLAY-FRAME` remains a portal miss (CSP
    tests). BASE_PATH is stripped because blueprints may be mounted under it.
    Percent-encoded prefixes are decoded so `/%70lay-frame` is still a frame.
    """
    raw = portal_local_path(path)
    candidates = [raw]
    decoded = unquote(raw)
    if decoded not in candidates:
        candidates.append(decoded)
        stripped = portal_local_path(decoded)
        if stripped not in candidates:
            candidates.append(stripped)
    for candidate in candidates:
        kind = _kind_for_local(candidate)
        if kind:
            return kind
    return ""


def _collapse_dot_segments(path):
    """Resolve `.` / `..` after slash collapse. Session block only, not CSP kind."""
    text = _collapse_duplicate_slashes(path or "").replace("\\", "/")
    parts = []
    for seg in text.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    return "/" + "/".join(parts)


def player_session_blocked(path, endpoint=None):
    """True when the Portal session cookie must not be opened or saved.

    Broader than ``player_surface_kind``: case-fold player prefixes, play_api
    endpoints, and leftover `/./` / `/foo/../` PATH_INFO are blocked so a
    mixed-case or prefixed player-like path cannot refresh ``Set-Cookie``.
    Kind matching stays case-sensitive (portal CSP on `/PLAY-FRAME`).
    """
    if player_surface_kind(path) or endpoint in PLAYER_ENDPOINTS:
        return True
    variants = []
    for candidate in (path or "", portal_local_path(path or "")):
        decoded = unquote(candidate)
        variants.extend(
            (
                candidate,
                decoded,
                _collapse_dot_segments(candidate),
                _collapse_dot_segments(decoded),
                portal_local_path(_collapse_dot_segments(candidate)),
                portal_local_path(_collapse_dot_segments(decoded)),
            )
        )
    seen = set()
    for candidate in variants:
        if candidate in seen:
            continue
        seen.add(candidate)
        local = portal_local_path(candidate)
        collapsed = _collapse_dot_segments(local)
        if (
            _PLAYER_PATH.match(candidate)
            or _ASSET_PATH.match(candidate)
            or _PLAYER_PATH.match(local)
            or _ASSET_PATH.match(local)
            or _PLAYER_PATH.match(collapsed)
            or _ASSET_PATH.match(collapsed)
        ):
            return True
    return False


# Locked-down policy for player 4xx/5xx (and collapsed 3xx). Matches the
# Worker fail-closed frame/error CSP: no scripts, no nested browsing contexts.
PLAYER_ERROR_CSP = (
    "sandbox; default-src 'none'; child-src 'none'; frame-ancestors 'none'; "
    "base-uri 'none'; object-src 'none'"
)


def fixed_player_error_response(error):
    """Never render Portal templates—or create session state—for API errors."""
    status = int(getattr(error, "code", 500) or 500)
    resp = Response(
        t('player.unavailable'),
        status=status,
        content_type="text/plain; charset=utf-8",
    )
    resp.headers["Content-Security-Policy"] = PLAYER_ERROR_CSP
    return resp


def _play_blueprint_error(error):
    """Player surfaces stay text/plain; ZIP/download/thumb misses use portal HTML."""
    if player_surface_kind(request.path):
        return fixed_player_error_response(error)
    from flask import render_template

    status = int(getattr(error, "code", 500) or 500)
    if status == 404:
        return render_template("errors/404.html"), 404
    if status == 403:
        return render_template("errors/403.html"), 403
    if status == 429:
        return render_template("errors/429.html"), 429
    if status == 500:
        return render_template("errors/500.html"), 500
    if status == 413:
        return render_template("errors/400.html", message="That request is too large."), 413
    if status == 415:
        return render_template("errors/400.html", message="That media type is not supported."), 415
    return render_template("errors/400.html", message=None), status


for _error_status in (400, 403, 404, 413, 415, 500):
    bp.register_error_handler(_error_status, _play_blueprint_error)


SAFE_ASSET_EXT = {
    ".html", ".htm", ".css", ".js", ".mjs", ".json", ".txt", ".md",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico",
    ".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".mp4", ".webm",
    ".woff", ".woff2", ".ttf", ".otf", ".wasm", ".bin", ".glb", ".gltf",
    ".map", ".csv", ".webmanifest", ".glsl", ".vert", ".frag",
}


def _resolve_game_root(game, version) -> Path:
    if not game or not version or not version["html_path"]:
        abort(404)
    try:
        version_dir = game_version_root(game["public_id"], version["version_number"])
        html = resolve_under_game_version(
            version["html_path"], game["public_id"], version["version_number"]
        )
    except (StoragePathError, TypeError, ValueError, OSError):
        abort(404)
    if not _exact_existing_file(html):
        abort(404)
    root = html.parent
    try:
        if root.is_symlink():
            abort(404)
        if root.name not in os.listdir(root.parent):
            abort(404)
        root.resolve().relative_to(version_dir.resolve())
    except (ValueError, OSError):
        abort(404)
    return root.resolve()


def _safe_entry_name(value) -> str:
    name = str(value or "index.html")
    if (
        not name
        or name != name.strip()
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or "%" in name
        or "\x00" in name
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)
        or len(name.encode("utf-8")) > 255
        or Path(name).name != name
    ):
        abort(404)
    return name


def _exact_existing_file(path: Path) -> bool:
    try:
        if path.is_symlink() or not path.is_file():
            return False
        parent = path.parent
        if parent.is_symlink():
            return False
        return path.name in os.listdir(parent)
    except OSError:
        return False


def _safe_under(root: Path, rel: str) -> Path:
    raw = rel or ""
    if "\x00" in raw or "\\" in raw or _has_control_chars(raw):
        abort(404)
    decoded = unquote(raw)
    if "\x00" in decoded or "\\" in decoded or _has_control_chars(decoded):
        abort(404)
    # Encoded slashes (`%2f`, `%252f`) must not become extra/empty segments,
    # and a decoded relative path must not start at the version root via `/`.
    if decoded.count("/") != raw.count("/") or decoded.startswith("/"):
        abort(404)
    parts = decoded.split("/")
    if not parts or any(p in ("", ".", "..") for p in parts) or ".." in decoded:
        abort(404)
    if any(
        "/" in p
        or "\\" in p
        or "\x00" in p
        or "%" in p
        or p in {".", ".."}
        or _PREVIEW_SESSION_PART.match(p)
        or len(p.encode("utf-8")) > 255
        for p in parts
    ):
        abort(404)
    try:
        root = Path(root).resolve()
        if root.is_symlink():
            abort(404)
        current = root
        for part in parts:
            current = current / part
            if current.is_symlink():
                abort(404)
        if not _exact_existing_file(current):
            abort(404)
        current.resolve().relative_to(root)
    except (OSError, ValueError):
        abort(404)
    if current.suffix.lower() not in SAFE_ASSET_EXT and current.name.lower() not in {
        "package.json", "license", "licence", "readme", "readme.md",
    }:
        abort(404)
    return current


def _current_version(db, game):
    """The version row the game's current_version pointer names (fallback: latest)."""
    version = None
    if "current_version" in game.keys() and game["current_version"]:
        version = fetchone(
            db,
            "SELECT * FROM game_versions WHERE game_id = ? AND version_number = ?",
            (game["id"], game["current_version"]),
        )
    if not version:
        version = fetchone(
            db,
            "SELECT * FROM game_versions WHERE game_id = ? ORDER BY version_number DESC LIMIT 1",
            (game["id"],),
        )
    return version


def _preview_identity(game):
    # Preview frames cannot read the portal session. Scope their signed access
    # to this staff-only hold, invalidating older owner and previous hold links.
    if owner_access_frozen(game):
        return dict(game, status=f"staff-quarantine-{game['status_serial']}")
    return game


def _load_game(slug, preview_handle="", *, asset_capability=False):
    """Authorize a frame or asset and say how: "public", "draft" or "member"."""
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE slug = ?", (slug,))
        kind = ""
        if game and preview_handle:
            identity = _preview_identity(game)
            if asset_capability:
                if preview_handle_allows(preview_handle, identity):
                    kind = "draft"
                elif member_handle_allows(db, preview_handle, game):
                    kind = "member"
            elif preview_session_allows(
                request.cookies.get(_preview_cookie_name(), ""),
                preview_handle,
                identity,
            ):
                kind = "draft"
            elif member_session_allows(
                db,
                request.cookies.get(_member_cookie_name(), ""),
                preview_handle,
                game,
            ):
                kind = "member"
        elif game and game["status"] == "published" and not members_only.in_carousel(db, game["id"]):
            # The owner's Game carousel games are never served by slug alone, to anyone (6 Nov 2026).
            kind = "public"
        # Active-content endpoints never consult the Portal login session.
        # This prevents a published game from using a teacher's browser cookie
        # to load another creator's private draft as a script or image.
        if not kind:
            abort(404)
        return game, _current_version(db, game), kind


@bp.get("/play-frame/<slug>")
def play_frame(slug):
    return _serve_play_frame(slug)


def lesson_frame(slug, number):
    return _serve_play_frame(slug, lesson_number=number)


@bp.get("/player-preview/<slug>/<preview_token>")
def preview_bootstrap(slug, preview_token):
    """Exchange a bootstrap for a signed handle and cookie: an owner's draft preview, or a signed-in
    teacher's members-only (Game carousel) game."""
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE slug = ?", (slug,))
        member = bool(
            game
            and g.user
            and member_token_allows(preview_token, game, g.user)
            and members_only.is_members_only(db, game["id"])
        )
    if member:
        handle, signed_cookie = issue_member_session(game, session.get("sid"), request.cookies.get(_member_cookie_name(), ""))
        cookie_name, max_age = _member_cookie_name(), member_session_ttl()
        secure, same_site = _member_cookie_policy()
    else:
        viewer_id = g.user.get("id") if g.user else None
        if not (
            game
            and can_preview_game(g.user, game)
            and preview_token_allows(preview_token, game, viewer_id=viewer_id)
        ):
            abort(404)
        handle, signed_cookie = issue_preview_session(_preview_identity(game))
        cookie_name, max_age, same_site = _preview_cookie_name(), preview_token_ttl(), "Strict"
        secure = bool(current_app.config.get("SESSION_COOKIE_SECURE", True))
    if not handle or not signed_cookie:
        abort(404)
    response = redirect(url_for(
        "play_api.play_frame_preview_session",
        slug=slug,
        preview_handle=handle,
    ))
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.set_cookie(
        cookie_name,
        signed_cookie,
        max_age=max_age,
        secure=secure,
        httponly=True,
        samesite=same_site,
        path=_player_cookie_path(),
    )
    return response


@bp.get("/play-frame/<slug>/_preview_session/<preview_handle>")
def play_frame_preview_session(slug, preview_handle):
    """Serve a draft or members-only frame only when signed handle and HttpOnly cookie match."""
    return _serve_play_frame(slug, preview_handle)


def _asset_base(slug, preview_handle=""):
    marker = "__cbg_asset_marker__"
    if preview_handle:
        value = url_for(
            "play_api.game_asset_preview_session",
            slug=slug,
            preview_handle=preview_handle,
            asset_path=marker,
        )
    else:
        value = url_for("play_api.game_asset", slug=slug, asset_path=marker)
    value = value.replace(marker, "")
    if not value.endswith("/"):
        value += "/"
    return value


# No menu from a right click or a long press inside a game (the owner, 28 Dec 2026): the lines of the website's own
# script, put in while the page is served. The stored game stays as its teacher made it.
NO_MENU = "<script>" + re.sub(r"(?m)^\s*//.*\n", "", (
    Path(__file__).resolve().parents[1] / "static/js/no-menu.js").read_text(encoding="utf-8")) + "</script>"


def _force_player_base(html, base_href):
    """Make the player asset base the document's first effective asset base."""
    page = force_base(html, base_href)
    if not config.CLEAN_INSTANCE:
        return page
    base = '<base href="' + escape(base_href, quote=True) + '">'
    return page.replace(base, base + NO_MENU, 1)


def _game_document_csp(*, allow_remote_https=True, package="", local_blobs=False):
    ancestors = " ".join(frame_ancestor_sources())
    remote = " https:" if allow_remote_https else ""
    connect = f"{package} blob:" if package else "blob:" if local_blobs else "'none'"
    return (
        # D101 (owner, 27 Nov 2026): a game's own Submit buttons work, so games that start through a form can start.
        # The form-action rule below stops every form on the game's own pages from sending anything anywhere; the two
        # go together. The frame's box also covers any page the game sends its frame to: the site's own pages refuse
        # every frame unless they name their framers themselves (factory.py; those few carry no site form), and the
        # site refuses a form sent from inside a frame (services/csrf.py).
        "sandbox allow-scripts allow-pointer-lock allow-forms; "
        "default-src 'none'; "
        f"img-src 'self' data: blob:{remote}; "
        f"media-src 'self' data: blob:{remote}; "
        f"style-src 'unsafe-inline' 'self'{remote}; "
        f"script-src 'unsafe-inline' 'self'{remote} 'unsafe-eval'; "
        f"font-src 'self' data:{remote}; "
        "worker-src 'self' blob:; "
        f"connect-src {connect}; "
        "form-action 'none'; "
        "frame-src 'none'; "
        "child-src 'none'; "
        f"frame-ancestors {ancestors}; "
        "base-uri 'self'; "
        "object-src 'none'"
    )


def _serve_play_frame(slug, preview_handle="", *, lesson_number=None):
    if lesson_number is None:
        game, version, kind = _load_game(slug, preview_handle)
        base_href = _asset_base(slug, preview_handle)
    else:
        from .game_lessons import launch_version
        if request.query_string:
            abort(404)
        with get_db() as db:
            game, version = launch_version(db, slug, lesson_number)
        kind = "lesson"
        sentinel = "__asset__"
        base_href = url_for("play_api.lesson_asset", slug=slug, number=lesson_number,
                            asset_path=sentinel).removesuffix(sentinel)
    if not version or not version["html_path"]:
        abort(404)
    root = _resolve_game_root(game, version)
    try:
        entry_name = _safe_entry_name(version["playable_entry"] or "index.html")
        entry = root / entry_name
        if not _exact_existing_file(entry):
            abort(404)
        html = entry.read_text(encoding="utf-8", errors="replace")
    except (StoragePathError, TypeError, ValueError, OSError):
        abort(404)

    package = ""
    if _checked_package(version):
        base_href += f"_v/{version['version_number']}/"
        package = _package_source(base_href)
    validated = _recorded_validation(version)
    local_blobs = not version["source_zip_path"] and validated.get("content_mode") == "paste" and bool(validated.get("content_sha256"))
    return _game_document(html, base_href, kind, package, local_blobs=local_blobs)


def _recorded_validation(version):
    try:
        validation = json.loads(version["validation_json"] or "{}")
    except (TypeError, ValueError):
        return {}
    return validation if isinstance(validation, dict) else {}


def _checked_package(version):
    if not version["source_zip_path"]:
        return None
    validation = _recorded_validation(version)
    if (isinstance(validation.get("checked_pages"), dict) and isinstance(validation.get("files"), list)
            and isinstance(validation.get("playable_entry"), str)):
        return validation


def _package_source(base_href):
    from ..services.player_security import _origin
    origin = _origin(request.host_url)
    return origin + base_href if origin else ""


def _game_document(html, base_href, kind, package, *, local_blobs=False):
    # Keep the unique opaque origin on direct navigation as well as in an iframe.
    # The server-generated base is the first effective href.
    response = Response(_force_player_base(html, base_href), content_type="text/html; charset=utf-8")
    response.headers["Content-Security-Policy"] = _game_document_csp(
        allow_remote_https=kind not in {"draft", "lesson"}, package=package, local_blobs=local_blobs
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.get("/game-asset/<slug>/<path:asset_path>")
def game_asset(slug, asset_path):
    """Serve relative assets for a playable game package (path-traversal safe)."""
    return _serve_game_asset(slug, asset_path)


@bp.get("/game-asset/<slug>/_preview_session/<preview_handle>/<path:asset_path>")
def game_asset_preview_session(slug, preview_handle, asset_path):
    """Serve an allowlisted draft or members-only asset for its bound signed bearer handle."""
    return _serve_game_asset(slug, asset_path, preview_handle)


def lesson_asset(slug, number, asset_path):
    return _serve_game_asset(slug, asset_path, lesson_number=number)


def _serve_game_asset(slug, asset_path, preview_handle="", *, lesson_number=None):
    pinned = re.fullmatch(r"_v/([1-9][0-9]{0,9})/(.+)", asset_path)
    document = pinned and Path(pinned[2]).suffix.lower() in {".html", ".htm"}
    if lesson_number is None:
        game, version, kind = _load_game(slug, preview_handle, asset_capability=bool(preview_handle) and not document)
        base = _asset_base(slug, preview_handle) if pinned else ""
    else:
        from .game_lessons import launch_version
        with get_db() as db:
            game, version = launch_version(db, slug, lesson_number)
        kind = "lesson"
        base = url_for("play_api.lesson_asset", slug=slug, number=lesson_number,
                       asset_path="__asset__").removesuffix("__asset__") if pinned else ""
    root = _resolve_game_root(game, version)
    if pinned:
        validation = _checked_package(version)
        if int(pinned[1]) != version["version_number"] or not validation:
            abort(404)
        asset_path = pinned[2]
        raw_uri = (request.environ.get("RAW_URI") or request.environ.get("REQUEST_URI") or "").partition("?")[0]
        parts = asset_path.split("/")
        if (any(part in {"", ".", ".."} for part in parts) or "\\" in asset_path
                or re.search(r"%(?:2f|5c|2e|25)", raw_uri, re.I)):
            abort(404)
        member = (PurePosixPath(validation["playable_entry"]).parent / PurePosixPath(*parts)).as_posix()
        if member not in validation["files"]:
            abort(404)
    target = _safe_under(root, asset_path)
    if target.suffix.lower() in {".html", ".htm"}:
        if not pinned:
            abort(415)
        if parts[0] == "inner" or member not in validation["checked_pages"]:
            abort(404)
        blob = target.read_bytes()
        if sha256(blob).hexdigest() != validation["checked_pages"][member]:
            abort(404)
        package_base = base + f"_v/{pinned[1]}/"
        from urllib.parse import quote
        page_base = package_base + (quote(asset_path.rsplit("/", 1)[0]) + "/" if "/" in asset_path else "")
        return _game_document(blob.decode("utf-8", errors="replace"), page_base, kind, _package_source(package_base))
    resp = send_file(target)
    suffix = target.suffix.lower()
    if suffix == ".svg":
        # SVG is an active document format.  It never receives script rights,
        # whether loaded as an image, framed, or opened in a top-level tab.
        resp.headers["Content-Security-Policy"] = (
            "sandbox; default-src 'none'; img-src data:; "
            "style-src 'unsafe-inline'; script-src 'none'; "
            "form-action 'none'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    # Asset URLs follow the mutable current-version pointer. Never let a v1
    # response survive a replacement or rollback and mix with v2 HTML.
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _add_frame_source(csp, origin):
    """Add an exact player origin to the portal's frame-src directive."""
    if not csp or not origin or origin in csp:
        return csp
    match = re.search(r"(?:^|;\s*)frame-src\s+([^;]+)", csp)
    if match:
        old = match.group(0)
        return csp.replace(old, old + " " + origin, 1)
    return csp.rstrip("; ") + f"; frame-src 'self' {origin}"


def _ensure_csp_directive(csp, name, value):
    """Append a CSP directive when the header does not already name it."""
    if not name or not value:
        return csp or ""
    header = csp or ""
    if re.search(rf"(?:^|;\s*){re.escape(name)}\s+", header, flags=re.I):
        return header
    if not header.strip():
        return f"{name} {value}"
    return header.rstrip("; ") + f"; {name} {value}"


def _final_player_headers(resp):
    """Run after the app-wide header hook and enforce the player boundary.

    This is installed as an app hook during blueprint registration.  Flask
    executes after-request hooks in reverse registration order, so it can
    remove the app's SAMEORIGIN header when a separate player host is used.
    CSP frame-ancestors remains the authoritative embedding policy.
    """
    endpoint = request.endpoint or ""
    surface_kind = player_surface_kind(request.path)
    if player_session_blocked(request.path, endpoint):
        resp.headers.remove("Set-Cookie")
        resp.headers.remove("Set-Cookie2")
    if endpoint in {"public.game_play", "public.game_detail", "revival.lesson_play"}:
        # Owner draft pages contain a short-lived capability URL; never let an
        # intermediary or browser cache retain it. Published play pages are
        # dynamic too (they increment play counts), so the same rule is safe.
        # The lesson player mounts the same sandboxed player frames in order.
        resp.headers["Cache-Control"] = "private, no-store"
        csp = resp.headers.get("Content-Security-Policy", "")
        external_origin = getattr(g, "external_frame_origin", "")
        if external_origin and resp.status_code == 200:
            csp = _add_frame_source(csp, external_origin)
        origin = player_origin()
        if origin:
            csp = _add_frame_source(csp, origin)
        # Nothing frames these pages, and a game could send its own frame to one of them (the game page carries
        # Remix, Report and Sign out): they refuse every frame, like every page that names no framer (factory.py).
        resp.headers["Content-Security-Policy"] = _ensure_csp_directive(
            csp, "frame-ancestors", "'none'"
        )
        resp.headers["X-Frame-Options"] = "DENY"
        return resp

    if endpoint == "play_api.preview_bootstrap":
        # This trusted Portal redirect is the only endpoint allowed to set the
        # separate HttpOnly preview cookie. It never serves uploaded content.
        resp.headers["Cache-Control"] = "private, no-store"
        return resp

    if (not endpoint.startswith("play_api.") and not surface_kind) or endpoint in {
        "play_api.game_thumb", "play_api.download_source", "play_api.download_html",
    }:
        return resp

    # Active endpoints are skipped by the app's session/CSRF loader and never
    # authorize from g.user. Defensive removal catches any future view drift,
    # including obsolete Set-Cookie2 if a hook or WSGI layer emits it.
    resp.headers.remove("Set-Cookie")
    resp.headers.remove("Set-Cookie2")
    resp.headers.remove("X-Frame-Options")
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = (
        "geolocation=(), microphone=(), camera=(), payment=(), usb=(), "
        "serial=(), bluetooth=(), clipboard-read=(), clipboard-write=(), "
        "fullscreen=(), display-capture=()"
    )
    resp.headers["Origin-Agent-Cluster"] = "?1"
    is_frame = surface_kind == "frame" or endpoint in {
        "play_api.play_frame", "play_api.play_frame_preview_session",
    }
    is_asset = surface_kind == "asset" or endpoint in {
        "play_api.game_asset", "play_api.game_asset_preview_session",
    }
    if is_frame or is_asset:
        # Werkzeug merge_slashes emits 308 HTML before the view runs. That
        # page is portal-origin, has no CSP sandbox, and this hook already
        # stripped XFO — so treat player 3xx like the Worker (no redirects).
        if 300 <= resp.status_code < 400:
            resp.status_code = 404
            if "Location" in resp.headers:
                resp.headers.remove("Location")
        if request.method not in {"GET", "HEAD"}:
            resp.status_code = 405
            resp.headers["Allow"] = "GET, HEAD"
        if resp.status_code >= 400:
            resp.set_data(b"Player resource unavailable.")
            resp.content_type = "text/plain; charset=utf-8"
            resp.headers["Content-Security-Policy"] = PLAYER_ERROR_CSP

    if is_frame:
        # Cross-origin permits the portal to embed a dedicated play.* host;
        # frame-ancestors still limits which sites may do so.
        resp.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
        resp.headers["Cache-Control"] = "no-store"
    elif is_asset:
        # The sandboxed document has an opaque origin. Explicitly credential-
        # free cross-origin asset delivery lets its scripts, styles, modules,
        # fonts, images and media load without granting portal-origin access.
        from ..services.publication.library import approved_only, is_board_origin

        c1 = approved_only()
        resp.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
        if c1:
            resp.vary.add("Origin")
        if not c1 or not is_board_origin(request.headers.get("Origin")):
            resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers.remove("Access-Control-Allow-Credentials")
        resp.headers["Cache-Control"] = "no-store"
    else:
        resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return resp


@bp.record_once
def _install_player_boundary(state):
    # Registered before factory.py's generic hook; reverse after-request order
    # makes this the final authority for game-content responses.
    state.app.after_request(_final_player_headers)
    if state.app.config.get("LESSONS_ENABLED"):
        state.add_url_rule("/play-frame/<slug>/_lesson/<int:number>", endpoint="lesson_frame", view_func=lesson_frame)
        state.add_url_rule("/game-asset/<slug>/_lesson/<int:number>/<path:asset_path>", endpoint="lesson_asset", view_func=lesson_asset)


@bp.app_context_processor
def _player_template_helpers():
    return {"player_frame_url": player_frame_url}


@bp.get("/game-thumb/<slug>")
def game_thumb(slug):
    """Serve the creator-uploaded thumbnail for a game card."""
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE slug = ?", (slug,))
        if not can_preview_game(g.user, game):
            abort(404)
    if "thumbnail_path" not in game.keys() or not game["thumbnail_path"]:
        abort(404)
    try:
        p = resolve_under_game(game["thumbnail_path"], game["public_id"])
    except (StoragePathError, TypeError, ValueError, OSError):
        abort(404)
    if p.is_symlink() or not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        abort(404)
    try:
        # Check visibility above before evaluating validators. A cached public
        # thumbnail must never return 304 after its game has been withdrawn.
        resp = send_file(p, conditional=game["status"] == "published")
    except Exception:
        abort(500)
    g.revalidate_thumbnail = game["status"] == "published"
    return resp


def _downloadable_game(db, slug):
    """Published + licence allows copying, for a signed-in account, OR the owner/staff downloading
    their own work. Playing is free for everyone; downloading needs a free account, and the owner's
    Game carousel games are downloaded by nobody but their owner and admins (6 Nov 2026)."""
    from ..services.publication.control import require_game

    require_game(db, slug=slug)
    game = fetchone(
        db,
        """SELECT g.*, l.allows_copy FROM games g JOIN licences l ON l.id = g.licence_id
           WHERE g.slug = ?""",
        (slug,),
    )
    if not can_preview_game(g.user, game):
        abort(404)
    if members_only.in_carousel(db, game["id"]):
        if members_only.may_copy(g.user, game):
            return game
        abort(404)
    is_owner = g.user and (
        g.user.get("id") == game["owner_id"] or g.user.get("role") in ("admin", "moderator")
    )
    if is_owner:
        return game
    if game["status"] == "published" and game["allows_copy"]:
        if not g.user:
            # Back to the game page after signing in: a download link as the next page would leave
            # the teacher looking at the sign-in form while the file downloads.
            abort(redirect(url_for("auth.login", next=url_for("public.game_detail", slug=game["slug"]))))
        return game
    abort(404)


@bp.get("/download/<slug>.zip")
def download_source(slug):
    """Full package download: original source ZIP if one exists, otherwise a
    ZIP built from the playable files. Works on every device, worldwide."""
    with get_db() as db:
        game = _downloadable_game(db, slug)
        version = _current_version(db, game)
        if not version:
            abort(404)
        source_zip = None
        if version["source_zip_path"]:
            try:
                source_zip = resolve_under_game_version(
                    version["source_zip_path"],
                    game["public_id"],
                    version["version_number"],
                )
            except (StoragePathError, TypeError, ValueError, OSError):
                source_zip = None
        if source_zip and not source_zip.is_symlink() and source_zip.is_file():
            try:
                return send_file(
                    source_zip,
                    as_attachment=True,
                    download_name=f"{slug}-source.zip",
                )
            except Exception:
                abort(500)
        # Build a ZIP of the playable tree on the fly (pasted-HTML games).
        if version["html_path"]:
            try:
                html_file = resolve_under_game_version(
                    version["html_path"],
                    game["public_id"],
                    version["version_number"],
                )
            except (StoragePathError, TypeError, ValueError, OSError):
                abort(404)
            root = html_file.parent if html_file.is_file() else html_file
            if root.is_symlink() or not root.is_dir():
                abort(404)
            buf = io.BytesIO()
            try:
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                    for f in sorted(root.rglob("*")):
                        if f.is_symlink() or not f.is_file():
                            continue
                        try:
                            f.resolve().relative_to(root.resolve())
                        except (ValueError, OSError):
                            continue
                        zf.write(f, f.relative_to(root).as_posix())
            except Exception:
                abort(500)
            buf.seek(0)
            try:
                # LiteSpeed's optimized file wrapper requires fileno(), which
                # BytesIO cannot provide. Stream generated ZIPs portably.
                response = Response(
                    FileWrapper(buf),
                    mimetype="application/zip",
                    direct_passthrough=True,
                )
                response.headers.set(
                    "Content-Disposition", "attachment", filename=f"{slug}.zip",
                )
                response.content_length = buf.getbuffer().nbytes
                response.cache_control.no_cache = True
                return response
            except Exception:
                buf.close()
                abort(500)
    abort(404)


@bp.get("/download/<slug>.html")
def download_html(slug):
    """Single-file download of the playable HTML document."""
    with get_db() as db:
        game = _downloadable_game(db, slug)
        version = _current_version(db, game)
        html_path = None
        if version and version["html_path"]:
            try:
                html_path = resolve_under_game_version(
                    version["html_path"],
                    game["public_id"],
                    version["version_number"],
                )
            except (StoragePathError, TypeError, ValueError, OSError):
                html_path = None
        if html_path and not html_path.is_symlink() and html_path.is_file():
            try:
                return send_file(
                    html_path,
                    as_attachment=True,
                    download_name=f"{slug}.html",
                    mimetype="text/html",
                )
            except Exception:
                abort(500)
    abort(404)
