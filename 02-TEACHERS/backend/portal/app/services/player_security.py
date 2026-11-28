"""Security boundary and URL helpers for browser-played teacher HTML.

Game files are untrusted active content. Published games may be served through
the cookie-less ``PLAYER_BASE_URL`` host (for example
``https://play.classboardgames.com``). Draft previews stay on the authenticated
Portal host long enough to exchange an owner-only bootstrap for a separate
preview cookie, but active-content endpoints never authorize from the Portal
session. Members-only games (the owner's Game carousel, 6 Nov 2026) use the
same shape with their own salts, cookie and lifetimes: the bootstrap is issued
to a signed-in teacher only, and the frame cookie is bound to that teacher's
live sign-in. CSP sandboxing remains mandatory in both arrangements and protects
someone who opens a frame or an HTML asset directly.

No setting in this module is evaluated at import time.  That is deliberate so
Passenger, tests, and a future configuration layer can supply the player host
through either Flask config or environment variables without rebuilding URLs.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import ipaddress
import re
import secrets
from urllib.parse import urlsplit, urlunsplit

from flask import current_app, g, request, url_for
from itsdangerous import BadData, SignatureExpired, URLSafeTimedSerializer

from ..db import fetchall, fetchone, get_db
from . import members_only
from .security import parse_iso, utcnow


_PREVIEW_SALT = "classboard-games/player-preview/v1"
_PREVIEW_SESSION_SALT = "classboard-games/player-preview-session/v1"
_PREVIEW_HANDLE_SALT = "classboard-games/player-preview-handle/v1"
_DEFAULT_PREVIEW_TTL = 300
_MIN_PREVIEW_TTL = 60
_MAX_PREVIEW_TTL = 1800
_MEMBER_SALT = "classboard-games/player-member/v1"
_MEMBER_SESSION_SALT = "classboard-games/player-member-session/v1"
_MEMBER_HANDLE_SALT = "classboard-games/player-member-handle/v1"
_DEFAULT_MEMBER_BOOTSTRAP_TTL = 1800
_DEFAULT_MEMBER_SESSION_TTL = 10800


def _valid_host(host: str) -> bool:
    if not host or len(host) > 253 or "*" in host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        labels = host.split(".")
        return all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in labels
        )


def _value(name: str, default: str = "") -> str:
    """Read a runtime player setting without requiring a config.py change."""
    configured = current_app.config.get(name)
    if configured is not None:
        return str(configured).strip()
    return os.environ.get(name, default).strip()


def preview_token_ttl() -> int:
    """Short, bounded lifetime for draft preview bootstrap/session values."""
    try:
        ttl = int(_value("PLAYER_PREVIEW_TOKEN_TTL", str(_DEFAULT_PREVIEW_TTL)))
    except (TypeError, ValueError):
        ttl = _DEFAULT_PREVIEW_TTL
    return max(_MIN_PREVIEW_TTL, min(ttl, _MAX_PREVIEW_TTL))


def _bounded_setting(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(_value(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(low, min(value, high))


def member_bootstrap_ttl() -> int:
    """How long a play page's members-only address can be opened (the classic page mints it on load)."""
    return _bounded_setting("PLAYER_MEMBER_BOOTSTRAP_TTL", _DEFAULT_MEMBER_BOOTSTRAP_TTL, 60, 3600)


def member_session_ttl() -> int:
    """How long one opened members-only game keeps loading its files: a lesson, not a day."""
    return _bounded_setting("PLAYER_MEMBER_SESSION_TTL", _DEFAULT_MEMBER_SESSION_TTL, 600, 43200)


def _normalise_base(raw: str) -> str:
    """Return a safe absolute player application base, or an empty string.

    The optional path is the mount point on the player host.  Examples:
    ``https://play.example`` and ``https://play.example/upload`` are both
    valid.  Production player URLs must be HTTPS; HTTP is accepted only for
    localhost development.
    """
    if not raw:
        return ""
    try:
        if (
            "\\" in raw
            or "%" in raw
            or any(ord(character) < 32 or ord(character) == 127 for character in raw)
        ):
            return ""
        parsed = urlsplit(raw)
        host = (parsed.hostname or "").lower()
        local_http = parsed.scheme == "http" and host in {
            "localhost", "127.0.0.1", "::1",
        }
        if (
            not parsed.netloc
            or not _valid_host(host)
            or (parsed.scheme != "https" and not local_http)
        ):
            return ""
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            return ""
        if (
            not re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*/?", parsed.path)
        ):
            return ""
        # Accessing ``port`` also rejects malformed/out-of-range values.
        parsed.port
        path = parsed.path.rstrip("/")
        return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))
    except (TypeError, ValueError):
        return ""


def player_base_url() -> str:
    """Configured public base of the isolated player application, if any."""
    raw = _value("PLAYER_BASE_URL")
    normalised = _normalise_base(raw)
    if raw and not normalised:
        raise RuntimeError("PLAYER_BASE_URL is invalid; refusing same-host fallback.")
    public_origin = _origin(_value("PUBLIC_BASE_URL"))
    if normalised and _origin(normalised) == public_origin:
        raise RuntimeError("PLAYER_BASE_URL must use a different origin from the Portal.")
    return normalised


def _origin(raw: str) -> str:
    try:
        if (
            "\\" in raw
            or "%" in raw
            or any(ord(character) < 32 or ord(character) == 127 for character in raw)
        ):
            return ""
        parsed = urlsplit(raw)
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        if (
            scheme not in ("http", "https")
            or not parsed.netloc
            or not _valid_host(host)
        ):
            return ""
        if parsed.username or parsed.password:
            return ""
        port = parsed.port
        default_port = (scheme == "https" and port == 443) or (
            scheme == "http" and port == 80
        )
        rendered_host = f"[{host}]" if ":" in host else host
        netloc = rendered_host if port is None or default_port else f"{rendered_host}:{port}"
        return f"{scheme}://{netloc}"
    except (TypeError, ValueError):
        return ""


def _exact_origin(raw: str) -> str:
    """Return a canonical HTTP(S) origin only when no path/query is supplied."""
    try:
        parsed = urlsplit(raw)
    except (TypeError, ValueError):
        return ""
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        return ""
    return _origin(raw)


def player_origin() -> str:
    return _origin(player_base_url())


def frame_ancestor_sources() -> tuple[str, ...]:
    """CSP sources allowed to embed a game frame.

    The portal origin is derived from PUBLIC_BASE_URL.  Additional exact
    origins can be supplied as a comma-separated PLAYER_FRAME_ANCESTORS value
    for a staging portal.  Paths, wildcards, credentials, and non-HTTP schemes
    are discarded.
    """
    from .publication.headers import BOARD, FALLBACK_ORIGIN

    public_url = _value("PUBLIC_BASE_URL", FALLBACK_ORIGIN)
    out = ["'self'"]
    public_origin = _origin(public_url)
    if public_origin:
        out.append(public_origin)
    for candidate in _value("PLAYER_FRAME_ANCESTORS").split(","):
        origin = _exact_origin(candidate.strip())
        if origin and origin not in out:
            out.append(origin)
    return tuple(origin for origin in out if origin not in BOARD)


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.secret_key, salt=_PREVIEW_SALT)


def _field(record, name, default=None):
    try:
        return record[name]
    except (KeyError, TypeError, IndexError):
        return default


def issue_preview_token(game) -> str:
    """Issue a capability URL only to the draft owner or platform staff.

    The current version is bound into the token so a token cannot silently
    begin serving a later upload.  Published games do not need a capability.
    """
    user = getattr(g, "user", None)
    if not user or _field(game, "status") == "published":
        return ""
    is_staff = user.get("role") in ("admin", "moderator")
    if not is_staff and user.get("id") != _field(game, "owner_id"):
        return ""
    payload = {
        "purpose": "game-preview",
        "game_id": _field(game, "id"),
        "public_id": _field(game, "public_id"),
        "slug": _field(game, "slug"),
        "version": _field(game, "current_version", 1),
        "owner": _field(game, "owner_id"),
        "status": _field(game, "status"),
        "viewer": user.get("id"),
    }
    return _serializer().dumps(payload)


def preview_token_allows(token: str, game, viewer_id=None) -> bool:
    """Validate a short-lived preview capability against the current game."""
    if not token or not game:
        return False
    try:
        payload = _serializer().loads(token, max_age=preview_token_ttl())
    except (BadData, SignatureExpired, TypeError, ValueError):
        return False
    expected = {
        "purpose": "game-preview",
        "game_id": _field(game, "id"),
        "public_id": _field(game, "public_id"),
        "slug": _field(game, "slug"),
        "version": _field(game, "current_version", 1),
        "owner": _field(game, "owner_id"),
        "status": _field(game, "status"),
    }
    if not all(payload.get(key) == value for key, value in expected.items()):
        return False
    return viewer_id is None or payload.get("viewer") == viewer_id


def issue_preview_session(game) -> tuple[str, str]:
    """Create a signed asset handle plus a signed, HttpOnly-cookie payload.

    The frame needs both values. Relative package assets accept the short-lived
    bearer handle alone because opaque-origin modules and fonts may omit the
    cookie. The original owner bootstrap is consumed by a trusted Portal
    redirect and never reaches uploaded code.
    """
    user = getattr(g, "user", None)
    if not user or _field(game, "status") == "published":
        return "", ""
    identity = {
        "game_id": _field(game, "id"),
        "public_id": _field(game, "public_id"),
        "slug": _field(game, "slug"),
        "version": _field(game, "current_version", 1),
        "owner": _field(game, "owner_id"),
        "status": _field(game, "status"),
    }
    handle = URLSafeTimedSerializer(
        current_app.secret_key,
        salt=_PREVIEW_HANDLE_SALT,
    ).dumps({
        "purpose": "game-preview-handle",
        "nonce": secrets.token_urlsafe(24),
        **identity,
    })
    payload = {
        "purpose": "game-preview-session",
        "handle": handle,
        **identity,
        "viewer": user.get("id"),
    }
    signed = URLSafeTimedSerializer(
        current_app.secret_key,
        salt=_PREVIEW_SESSION_SALT,
    ).dumps(payload)
    return handle, signed


def preview_session_allows(cookie_value: str, handle: str, game) -> bool:
    """Validate a preview cookie against its signed handle and exact version."""
    if not cookie_value or not handle or not game:
        return False
    try:
        payload = URLSafeTimedSerializer(
            current_app.secret_key,
            salt=_PREVIEW_SESSION_SALT,
        ).loads(cookie_value, max_age=preview_token_ttl())
    except (BadData, SignatureExpired, TypeError, ValueError):
        return False
    expected = {
        "purpose": "game-preview-session",
        "handle": handle,
        "game_id": _field(game, "id"),
        "public_id": _field(game, "public_id"),
        "slug": _field(game, "slug"),
        "version": _field(game, "current_version", 1),
        "owner": _field(game, "owner_id"),
        "status": _field(game, "status"),
    }
    return (
        all(payload.get(key) == value for key, value in expected.items())
        and preview_handle_allows(handle, game)
    )


def preview_handle_allows(handle: str, game) -> bool:
    """Validate the short-lived asset capability embedded in a draft base URL.

    Sandboxed documents have an opaque origin, so ES modules and fonts cannot
    reliably send the HttpOnly preview cookie. The signed handle lets those
    package assets load without exposing the owner bootstrap or Portal session.
    """
    if not handle or not game:
        return False
    try:
        payload = URLSafeTimedSerializer(
            current_app.secret_key,
            salt=_PREVIEW_HANDLE_SALT,
        ).loads(handle, max_age=preview_token_ttl())
    except (BadData, SignatureExpired, TypeError, ValueError):
        return False
    expected = {
        "purpose": "game-preview-handle",
        "game_id": _field(game, "id"),
        "public_id": _field(game, "public_id"),
        "slug": _field(game, "slug"),
        "version": _field(game, "current_version", 1),
        "owner": _field(game, "owner_id"),
        "status": _field(game, "status"),
    }
    return all(payload.get(key) == value for key, value in expected.items())


def _member_identity(game) -> dict:
    # No public_id and no owner: signed values are readable, and the handle reaches the game's own code.
    return {
        "game_id": _field(game, "id"),
        "slug": _field(game, "slug"),
        "version": _field(game, "current_version", 1),
        "status": _field(game, "status"),
    }


def _auth_version(user) -> int:
    try:
        return int(_field(user, "auth_version", 1) or 1)
    except (TypeError, ValueError):
        return 1


def _session_digest(sid: str) -> str:
    key = current_app.secret_key
    key = key.encode("utf-8") if isinstance(key, str) else bytes(key)
    return hmac.new(key, ("member-play-session:" + sid).encode("utf-8"), hashlib.sha256).hexdigest()


def _member_serializer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.secret_key, salt=salt)


def _matches(payload, expected: dict) -> bool:
    return isinstance(payload, dict) and all(payload.get(key) == value for key, value in expected.items())


def issue_member_token(game) -> str:
    """The members-only bootstrap: a published carousel game, for the signed-in teacher only."""
    user = getattr(g, "user", None)
    if not user or not user.get("id") or _field(game, "status") != "published":
        return ""
    return _member_serializer(_MEMBER_SALT).dumps({
        "purpose": "game-member",
        **_member_identity(game),
        "viewer": user.get("id"),
        "auth_v": _auth_version(user),
    })


def member_token_allows(token: str, game, user) -> bool:
    """Only the teacher it was issued to, still at the same sign-in generation, can exchange it."""
    if not token or not game or not user or not user.get("id") or _field(game, "status") != "published":
        return False
    try:
        payload = _member_serializer(_MEMBER_SALT).loads(token, max_age=member_bootstrap_ttl())
    except (BadData, SignatureExpired, TypeError, ValueError):
        return False
    return _matches(payload, {
        "purpose": "game-member",
        **_member_identity(game),
        "viewer": user.get("id"),
        "auth_v": _auth_version(user),
    })


def _browser_bind(key: str, nonce: str) -> str:
    """Ties one handle to this browser's frame cookie without linking handles to each other."""
    return hmac.new(key.encode("utf-8"), ("member-handle:" + nonce).encode("utf-8"), hashlib.sha256).hexdigest()


def _member_cookie_payload(cookie_value: str):
    if not cookie_value:
        return None
    try:
        payload = _member_serializer(_MEMBER_SESSION_SALT).loads(cookie_value, max_age=member_session_ttl())
    except (BadData, SignatureExpired, TypeError, ValueError):
        return None
    if not _matches(payload, {"purpose": "game-member-browser"}) or not isinstance(payload.get("key"), str):
        return None
    return payload


def issue_member_session(game, sid, current_cookie: str = "") -> tuple[str, str]:
    """A signed asset handle (no viewer in it) plus the browser's frame cookie, bound to this teacher's
    sign-in.

    The cookie holds a random key for this browser, not one handle, so every carousel game opened here
    (several tabs, or one game after another) keeps reloading. A cookie made for another account or
    another sign-in is replaced with a new key, so its handles stop opening.
    """
    user = getattr(g, "user", None)
    if not user or not user.get("id") or not isinstance(sid, str) or not sid or _field(game, "status") != "published":
        return "", ""
    binding = {"viewer": user.get("id"), "auth_v": _auth_version(user), "session": _session_digest(sid)}
    current = _member_cookie_payload(current_cookie)
    key = current["key"] if current and _matches(current, binding) else secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    handle = _member_serializer(_MEMBER_HANDLE_SALT).dumps({
        "purpose": "game-member-handle",
        "nonce": nonce,
        **_member_identity(game),
        "bind": _browser_bind(key, nonce),
    })
    signed = _member_serializer(_MEMBER_SESSION_SALT).dumps({
        "purpose": "game-member-browser",
        **binding,
        "key": key,
    })
    return handle, signed


def _member_handle_payload(db, handle: str, game):
    if not handle or not game or _field(game, "status") != "published":
        return None
    try:
        payload = _member_serializer(_MEMBER_HANDLE_SALT).loads(handle, max_age=member_session_ttl())
    except (BadData, SignatureExpired, TypeError, ValueError):
        return None
    if not _matches(payload, {"purpose": "game-member-handle", **_member_identity(game)}):
        return None
    if not isinstance(payload.get("nonce"), str) or not isinstance(payload.get("bind"), str):
        return None
    if not members_only.in_carousel(db, _field(game, "id")):
        return None
    return payload


def member_handle_allows(db, handle: str, game) -> bool:
    """The asset capability of an opened members-only game: this exact version, still in the carousel."""
    return _member_handle_payload(db, handle, game) is not None


def member_session_allows(db, cookie_value: str, handle: str, game) -> bool:
    """The frame needs the handle, this browser's cookie and the teacher's sign-in still being live."""
    handle_payload = _member_handle_payload(db, handle, game)
    cookie = _member_cookie_payload(cookie_value)
    if not handle_payload or not cookie:
        return False
    if not hmac.compare_digest(_browser_bind(cookie["key"], handle_payload["nonce"]), handle_payload["bind"]):
        return False
    return _viewer_still_signed_in(db, cookie)


def _viewer_still_signed_in(db, payload) -> bool:
    """Signing out, a password change or a suspension stops the game from being reopened.

    The frame never reads the Portal session cookie: it checks the users and sessions rows the cookie
    names, the same rows the Portal itself trusts.
    """
    viewer = payload.get("viewer")
    digest = payload.get("session")
    if not isinstance(viewer, int) or isinstance(viewer, bool) or not isinstance(digest, str) or not digest:
        return False
    user = fetchone(db, "SELECT * FROM users WHERE id = ?", (viewer,))
    if (
        not user
        or user["status"] != "active"
        or not user["email_verified_at"]
        or _auth_version(user) != payload.get("auth_v")
    ):
        return False
    now = utcnow()
    for row in fetchall(db, "SELECT id, expires_at FROM sessions WHERE user_id = ?", (viewer,)):
        expiry = parse_iso(row["expires_at"]) if row["expires_at"] else None
        if expiry and expiry > now and hmac.compare_digest(_session_digest(str(row["id"])), digest):
            return True
    return False


def _on_player_base(route_url: str) -> str:
    """Move a mount-aware Flask route to PLAYER_BASE_URL when configured."""
    base = player_base_url()
    if not base:
        return route_url
    route = urlsplit(route_url)
    route_path = route.path
    script_root = (request.script_root or "").rstrip("/")
    if script_root and (
        route_path == script_root or route_path.startswith(script_root + "/")
    ):
        route_path = route_path[len(script_root):] or "/"
    base_parts = urlsplit(base)
    joined = base_parts.path.rstrip("/") + "/" + route_path.lstrip("/")
    return urlunsplit((base_parts.scheme, base_parts.netloc, joined, route.query, ""))


def player_frame(game) -> tuple[str, int]:
    """The frame address for this viewer, and how long a bootstrap address lasts (0: it never expires).

    A public game gets the slug-only player (on PLAYER_BASE_URL when configured); a draft's owner or staff
    and a signed-in teacher on a members-only game get a trusted same-host bootstrap; a visitor on a
    members-only game gets no address at all ("", 0), never the slug-only player.
    """
    slug = _field(game, "slug")
    token = issue_preview_token(game)
    if token:
        # The bootstrap must stay on the authenticated Portal host. It verifies
        # the owner session and redirects to a signed, short-lived handle backed
        # by a separate HttpOnly preview cookie. Uploaded code sees the handle,
        # never the owner bootstrap or Portal session.
        return url_for(
            "play_api.preview_bootstrap",
            slug=slug,
            preview_token=token,
        ), preview_token_ttl()
    if _field(game, "status") == "published":
        with get_db() as db:
            locked = members_only.in_carousel(db, _field(game, "id"))
        if locked:
            # The same Portal-only exchange as a draft, never PLAYER_BASE_URL: the cookie-less
            # player host can carry neither the handle path nor the cookie.
            token = issue_member_token(game)
            if not token:
                return "", 0
            return url_for(
                "play_api.preview_bootstrap",
                slug=slug,
                preview_token=token,
            ), member_bootstrap_ttl()
    route = url_for("play_api.play_frame", slug=slug)
    return _on_player_base(route), 0


def player_frame_url(game) -> str:
    """Build a public player URL, or a trusted same-host draft or members-only bootstrap URL."""
    return player_frame(game)[0]
