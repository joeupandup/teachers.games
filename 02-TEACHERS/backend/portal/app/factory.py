from .i18n import t
import os
import zlib
from urllib.parse import urlsplit

from flask import Flask, abort, g, session, request
from flask.sessions import SecureCookieSessionInterface

# config loads .env before evaluating SECRET_KEY (see app/config.py)
from . import config
from .db import init_db, get_db, fetchone, execute, startup_db
from .services.security import iso, parse_iso, utcnow
from .services.csrf import ensure_csrf_token
from .services import lesson_board, well_address
from .services.publication.control import portal_gate

# Absolute WSGI ceiling remains the game-package envelope. Per-request limits
# below are the security policy for every other endpoint.
DEFAULT_REQUEST_MAX_BYTES = 256 * 1024
DEFAULT_FORM_PARTS = 32
GAME_PACKAGE_ENDPOINTS = frozenset({"dashboard.games_new", "dashboard.game_edit"})
_PUBLIC_400_MESSAGES = frozenset(
    {
        "Invalid or missing CSRF token.",
        "Choose a valid report reason.",
        "Please briefly explain the concern.",
    }
)


def _relative_on_origin_location(location):
    """Rewrite an absolute 3xx Location to a same-origin relative path.

    Werkzeug merge_slashes 308s used ``HTTP_HOST`` (``Host: evil.example`` →
    ``Location: https://evil.example/...``). Relative paths stay as-is.
    Fragments and control bytes are dropped. Returns None when the value
    cannot be a single-slash local path.
    """
    if not location or not isinstance(location, str):
        return None
    raw = location.strip()
    if not raw or any(ch in raw for ch in ("\\", "\r", "\n", "\x00")):
        return None
    parsed = urlsplit(raw)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    if not path.startswith("/") or path.startswith("//"):
        return None
    if ":" in path.split("?", 1)[0]:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
        return None
    return path


def _frame_ancestors(policy):
    """The value of a Content-Security-Policy's frame-ancestors directive, or None when it has none."""
    for directive in (policy or "").split(";"):
        name, _, value = directive.strip().partition(" ")
        if name.lower() == "frame-ancestors":
            return value.strip()
    return None


def _strip_framework_redirect_html(resp):
    """Drop Werkzeug 'Redirecting…' HTML; browsers follow Location anyway."""
    if not (300 <= resp.status_code < 400) or resp.status_code == 304:
        return
    if getattr(resp, "direct_passthrough", False):
        return
    try:
        body = resp.get_data(as_text=True)
    except RuntimeError:
        return
    if "Redirecting..." in body or "<title>Redirecting" in body:
        resp.set_data(b"")
        resp.mimetype = "text/plain"


def _limit_request_body():
    """Reject oversized bodies before CSRF or view code reads the stream."""
    if request.endpoint == "ludusbench.submit":
        from .services.bench_checks import MAX_BYTES
        request.max_content_length = MAX_BYTES + 128 * 1024
        request.max_form_memory_size = 128 * 1024
        request.max_form_parts = 16
        return
    if request.endpoint in GAME_PACKAGE_ENDPOINTS:
        ceiling = config.MAX_GAME_PACKAGE_BYTES + (3 * 1024 * 1024)
        request.max_content_length = ceiling
        request.max_form_memory_size = ceiling
        # Folder uploads contain one part per file, plus bounded metadata.
        # The same request byte ceiling and per-file/package validation apply.
        request.max_form_parts = config.MAX_EXTRACTED_GAME_FILES + 64
        return
    if request.endpoint == "dashboard.settings_profile":
        from .services.avatars import MAX_AVATAR_BYTES, MAX_COVER_BYTES

        request.max_content_length = MAX_AVATAR_BYTES + MAX_COVER_BYTES + 64 * 1024
        request.max_form_parts = 20
        request.max_form_memory_size = 256 * 1024
        return
    if request.blueprint == "connector":
        from .routes.connector import limit_body
        limit_body(request)
        return
    if request.endpoint in {"lesson_records.create", "lesson_records.check", "lesson_records.save"}:
        request.max_content_length = 264 * 1024
        request.max_form_memory_size = 264 * 1024
        request.max_form_parts = DEFAULT_FORM_PARTS
        return
    request.max_content_length = DEFAULT_REQUEST_MAX_BYTES
    request.max_form_memory_size = DEFAULT_REQUEST_MAX_BYTES
    request.max_form_parts = DEFAULT_FORM_PARTS


def create_app():
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
        static_url_path="/static",
    )
    from . import static_delivery
    app.config["LIGHT_FIRST_VISIT"] = os.environ.get("CBG_LIGHT_FIRST_VISIT", "1") != "0"
    static_delivery.install(app)

    # FLASK_DEBUG must not enable the Werkzeug debugger on Passenger/WSGI.
    # Pin TESTING / PROPAGATE so leftover env flags cannot re-enable
    # exception passthrough (CBG-SEC-038 leftovers).
    app.config["DEBUG"] = False
    app.debug = False
    app.config["TESTING"] = False
    app.config["PROPAGATE_EXCEPTIONS"] = False
    app.config["TRAP_HTTP_EXCEPTIONS"] = False
    # Empty path segments must 404, not Werkzeug 308 HTML (CBG-SEC-078 leftover
    # on non-player routes). Player // is still classified and fail-closed.
    app.url_map.merge_slashes = False
    app.config["SECRET_KEY"] = config.SECRET_KEY
    app.config["LESSONS_ENABLED"] = (config.CLEAN_LESSONS_OPEN if config.CLEAN_INSTANCE
                                     else os.environ.get("CBG_LESSONS_ENABLED", "1") != "0")
    app.config["PUBLIC_BASE_URL"] = config.PUBLIC_BASE_URL
    app.config["PLAYER_BASE_URL"] = config.PLAYER_BASE_URL
    app.config["PLAYER_PREVIEW_TOKEN_TTL"] = getattr(config, "PLAYER_PREVIEW_TOKEN_TTL", 300)
    app.config["PLAYER_MEMBER_BOOTSTRAP_TTL"] = getattr(config, "PLAYER_MEMBER_BOOTSTRAP_TTL", 1800)
    app.config["PLAYER_MEMBER_SESSION_TTL"] = getattr(config, "PLAYER_MEMBER_SESSION_TTL", 10800)
    app.config["MAX_GAME_PACKAGE_BYTES"] = config.MAX_GAME_PACKAGE_BYTES
    # Form encoding and the independently bounded thumbnail need limited
    # overhead. The actual package is always checked against the exact 50 MiB
    # boundary after parsing; this request ceiling is not the security policy.
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_GAME_PACKAGE_BYTES + (3 * 1024 * 1024)
    app.config["MAX_FORM_MEMORY_SIZE"] = DEFAULT_REQUEST_MAX_BYTES
    app.config["MAX_FORM_PARTS"] = DEFAULT_FORM_PARTS
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = config.SESSION_COOKIE_SECURE
    app.config["SESSION_COOKIE_NAME"] = config.SESSION_COOKIE_NAME
    app.config["SESSION_COOKIE_DOMAIN"] = config.SESSION_COOKIE_DOMAIN
    app.config["SESSION_COOKIE_PATH"] = config.SESSION_COOKIE_PATH
    app.config["PERMANENT_SESSION_LIFETIME"] = config.SESSION_DAYS * 24 * 3600
    app.config["PREFERRED_URL_SCHEME"] = "https"

    app.config["CLEAN_INSTANCE"] = config.CLEAN_INSTANCE
    if config.CLEAN_INSTANCE:
        app.wsgi_app = config.clean_instance.only_origin(app.wsgi_app, config.PORTAL_ORIGIN, config.GAME_WELL_ORIGIN)
        app.config["LESSON_BOARD_ORIGINS"] = ()
    if os.environ.get("CBG_PUBLICATION_SETTINGS"):
        from .services.publication.settings import keyring, paths, settings

        publication = settings()
        roots = paths(publication)
        app.extensions["publication_paths"] = roots
        app.extensions["publication_settings"] = publication
        app.config["PUBLICATION_PLAY_ORIGINS"] = tuple(publication.get(key) for key in ("play_origin", "play_alias")
                                                      if publication.get(key))
        app.config["PUBLICATION_FALLBACK_ENABLED"] = publication.get("fallback_enabled") is True
        if publication.get("keyring"):
            app.extensions["publication_keyring"] = keyring(publication, roots)

    # One MariaDB advisory-lock scope covers DDL, migrations, and catalogue
    # seeding so concurrent Passenger workers cannot race application startup.
    with startup_db() as startup_connection:
        config.initialize_storage()
        init_db(startup_connection)
        _seed_if_empty(startup_connection)
        if app.extensions.get("publication_paths"):
            from .services.publication import register

            register.seed(app.extensions["publication_paths"], startup_connection)
        from .services import on_hold

        on_hold.settle(startup_connection)

    from .routes.public import bp as public_bp
    from .routes.discovery import bp as discovery_bp
    from .routes.auth import bp as auth_bp, first_password
    from .routes.dashboard import bp as dash_bp
    from .routes.admin import bp as admin_bp
    from .routes.api_play import (
        bp as play_bp,
        fixed_player_error_response,
        player_session_blocked,
        player_surface_kind,
    )
    from .routes.terminal import create_terminal_blueprint

    if config.CLEAN_INSTANCE:
        from .routes import identity
    if config.CLEAN_CONNECTOR_OPEN:
        from .routes import connected_tools, connector

    def stateless_public_resource(path):
        local = path[len(config.BASE_PATH):] if config.BASE_PATH and path.startswith(config.BASE_PATH + "/") else path
        if config.CLEAN_INSTANCE and identity.is_resource(local):
            return True
        if config.CLEAN_CONNECTOR_OPEN and connector.is_machine(local):
            return True
        return (local.startswith(("/static/", "/game-well/", "/avatars/", "/covers/", "/sitemaps/", "/api/library/", "/api/profile/", "/api/teacher-shares/"))
                or local in {"/robots.txt", "/sitemap.xml"}
                or lesson_board.is_board_request(path, config.BASE_PATH))

    class PlayerSurfaceSessionInterface(SecureCookieSessionInterface):
        """Keep Portal sessions entirely outside untrusted player requests."""

        def open_session(self, session_app, player_request):
            if player_session_blocked(player_request.path) or (stateless_public_resource(player_request.path)
                                                               and not well_address.is_door(player_request)):
                return self.session_class()
            return super().open_session(session_app, player_request)

        def save_session(self, session_app, player_session, response):
            if player_session_blocked(request.path, request.endpoint) or stateless_public_resource(
                request.path
            ):
                return None
            return super().save_session(session_app, player_session, response)

    # Flask saves (and can refresh permanent) sessions after after_request
    # hooks. Guarding both ends of the session interface is therefore the only
    # reliable way to ensure active player surfaces neither receive nor emit
    # the real Portal session cookie. The trusted /player-preview exchange is
    # intentionally outside this path classifier and can authenticate normally.
    app.session_interface = PlayerSurfaceSessionInterface()

    capability_service = None
    # Loading a configured service while the route gate is off lets the exact
    # handoff contract be exercised in tests without making the incomplete
    # lifecycle reachable in a real staging process.
    if config.CBG_ENVIRONMENT == "staging" and config.LAUNCH_HMAC_KEYRING:
        from .services.terminal_capability import LaunchCapabilityService

        capability_service = LaunchCapabilityService(
            keys=config.LAUNCH_HMAC_KEYRING,
            active_kid=config.LAUNCH_HMAC_ACTIVE_KID,
            issuer=config.PORTAL_ORIGIN,
            audience=config.TERMINAL_ORIGIN,
        )

    # Handoff: BASE_PATH blank → blueprints at internal root
    prefix = config.BASE_PATH or None
    app.register_blueprint(public_bp, url_prefix=prefix)
    app.register_blueprint(discovery_bp, url_prefix=prefix)
    app.register_blueprint(auth_bp, url_prefix=prefix)
    if config.CLEAN_INSTANCE:
        app.add_url_rule("/set-first-password", "auth.first_password", first_password, methods=["GET", "POST"])
    if config.CLEAN_INSTANCE:
        identity.install(app, prefix)
        from .routes.game_well import bp as game_well_bp, opens as well_opens_bp
        app.register_blueprint(game_well_bp, url_prefix=(prefix or "") + "/game-well")
        app.register_blueprint(well_opens_bp, url_prefix=(prefix or "") + "/api/game-well")
        from .routes import paper
        from .routes.ludusbench import bp as ludusbench_bp
        app.register_blueprint(ludusbench_bp, url_prefix=prefix)
        from .services.bench_jobs import after_save
        app.after_request(after_save)
        paper.register_routes(app, prefix or "")
        if config.CLEAN_CONNECTOR_OPEN:
            connector.install(app, prefix)
            connected_tools.register_routes(app, prefix or "")
    app.register_blueprint(dash_bp, url_prefix=prefix)
    from .routes import publication  # registers staff listing routes
    app.config["PUBLICATION_OWNER_ID"] = config.PUBLICATION_OWNER_ID
    app.register_blueprint(admin_bp, url_prefix=prefix)
    app.register_blueprint(play_bp, url_prefix=prefix)
    app.register_blueprint(
        create_terminal_blueprint(capability_service),
        url_prefix=prefix,
    )

    from .i18n import init_i18n
    init_i18n(app)

    from .services.avatars import avatar_url
    from .services.creations import CREATION_TYPES
    app.jinja_env.globals["creation_types"] = CREATION_TYPES
    from .services.lesson_moments import MOMENTS as LESSON_MOMENTS
    app.jinja_env.globals["lesson_moments"] = LESSON_MOMENTS
    from .services.well_rooms import choices as well_rooms
    app.jinja_env.globals["well_rooms"] = well_rooms
    app.jinja_env.globals["avatar_url"] = avatar_url
    app.jinja_env.autoescape = True

    @app.context_processor
    def inject_globals():
        return {
            "BASE_PATH": config.BASE_PATH,
            "PUBLIC_BASE_URL": config.PUBLIC_BASE_URL,
            "MAIN_SITE": "" if config.CLEAN_INSTANCE else "https://classboardgames.com/",
            "clean_instance": config.CLEAN_INSTANCE,
            # The owner's Choice A (28 Nov 2026): while Teachers.games' sign-up is closed, a visitor is not asked to
            # publish, share a prompt or make an account. The same rule as the sign-up page's own.
            "signup_closed": config.CLEAN_INSTANCE and not config.CLEAN_SIGNUP_OPEN,
            "lessons_open": config.CLEAN_LESSONS_OPEN,
            "lesson_library_open": bool(app.config["LESSONS_ENABLED"]) and config.CLEAN_LESSON_LIBRARY_OPEN,
            "game_party_open": config.CLEAN_GAME_PARTY_OPEN,
            "connector_open": config.CLEAN_CONNECTOR_OPEN,
            "current_user": getattr(g, "user", None),
            "now_year": utcnow().year,
            "publish_mode": config.PUBLISH_MODE,
            "csrf_token": ensure_csrf_token(),
            "mail_configured": config.mail_ready(),
            "portal_version": config.PORTAL_VERSION,
            "terminal_launch_enabled": config.TERMINAL_LAUNCH_ENABLED,
            "automatic_screenshots_enabled": config.AUTO_SCREENSHOTS_ENABLED,
            "hold_flagged_games": config.HOLD_FLAGGED_GAMES,
            **config.GAME_PACKAGE_LIMIT.template_context(),
        }

    @app.before_request
    def load_user_and_csrf():
        g.user = None
        if config.CLEAN_INSTANCE:
            from flask.globals import request_ctx
            if config.clean_instance.request_shut(
                    request.path, request.endpoint, request.routing_exception, request_ctx.url_adapter,
                    lessons_open=config.CLEAN_LESSONS_OPEN, library_open=config.CLEAN_LESSON_LIBRARY_OPEN,
                    game_party_open=config.CLEAN_GAME_PARTY_OPEN, search_index_open=config.CLEAN_SEARCH_INDEX):
                abort(404)
        maintenance = None if config.CLEAN_INSTANCE else portal_gate(app)
        if maintenance is not None:
            return maintenance
        if lesson_board.is_board_request(request.path, config.BASE_PATH):
            if request.routing_exception:
                return app.response_class(status=request.routing_exception.code)
            return
        _limit_request_body()
        encoding = (request.headers.get("Content-Encoding") or "").strip().lower()
        if encoding and encoding != "identity":
            abort(415)
        door = well_address.is_door(request)
        if stateless_public_resource(request.path) and not door:
            return
        # The public staging identity marker is deliberately stateless: no
        # session is read or created and therefore no Portal cookie is emitted.
        if request.endpoint == "terminal_integration.staging_identity":
            return
        # Untrusted active-content endpoints must never consume the Portal
        # session or create a CSRF value. Published content is public; private
        # previews use a distinct signed HttpOnly preview cookie plus signed
        # bearer asset handle. This also prevents error responses from overwriting login
        # state after a missing game asset.
        if player_surface_kind(request.path) or request.endpoint in {
            "play_api.play_frame",
            "play_api.play_frame_preview_session",
            "play_api.game_asset",
            "play_api.game_asset_preview_session",
        }:
            return
        # The Game Well asks who is signed in. A child in class has no account, and gets no session for this either.
        # Nor does the old address of the Well give one, when it leads to the new one.
        if (door or request.endpoint == "game_well_opens.signed_in_teacher") and not session.get("uid"):
            return
        ensure_csrf_token()
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            from .services.csrf import validate_csrf
            validate_csrf()
        uid = session.get("uid")
        sid = session.get("sid")
        if not uid:
            if sid:
                session.clear()
            return
        if not isinstance(uid, int) or not isinstance(sid, str) or not sid:
            session.clear()
            return
        with get_db() as db:
            stored = fetchone(
                db, "SELECT user_id, expires_at FROM sessions WHERE id = ?", (sid,)
            )
            expiry = parse_iso(stored["expires_at"]) if stored else None
            if (
                not stored
                or int(stored["user_id"]) != uid
                or not expiry
                or expiry <= utcnow()
            ):
                if stored:
                    execute(db, "DELETE FROM sessions WHERE id = ?", (sid,))
                session.clear()
                return
            user = fetchone(db, "SELECT * FROM users WHERE id = ?", (uid,))
            if not user or user["status"] == "suspended":
                session.clear()
                return
            auth_v = user["auth_version"] if "auth_version" in user.keys() else 1
            # Cookies without a generation marker predate revocable sessions and
            # must be refreshed through a new login after the v3.2 upgrade.
            if session.get("auth_v") != auth_v:
                session.clear()
                return
            if user["status"] != "active" or not user["email_verified_at"]:
                session.clear()
                return
            g.user = dict(user)

    @app.after_request
    def inline_publication_withdrawal(response):
        if config.CLEAN_INSTANCE:
            return response
        events = getattr(g, "publication_events", ())
        lessons = getattr(g, "publication_lesson_changes", False)
        if not (events or lessons) or response.status_code >= 400:
            return response
        roots = app.extensions.get("publication_paths")
        from .services.publication.control import control_root
        from .services.publication.files import PublicationError, atomic, bounded

        try:
            from .services.publication import producer
            if roots is None:
                raise PublicationError("Publication roots are unavailable.")
            producer.inline(roots, events, lessons=lessons)
        except Exception:
            app.logger.error("Inline publication withdrawal is pending reconciliation.")
            marker_root = control_root()
            if marker_root.is_dir():
                try:
                    atomic(bounded(marker_root, "inline-pending"), b"pending\n", private=True)
                except (OSError, PublicationError):
                    app.logger.error("Inline withdrawal alert marker is unavailable.")
            response.headers["X-CBG-Withdrawal"] = "pending"
        return response

    @app.after_request
    def security_headers(resp):
        if (config.CBG_ENVIRONMENT == "demo" or app.config.get("DEMO_SIGNUP_CLOSED")
                or config.CLEAN_INSTANCE and not config.CLEAN_SEARCH_INDEX):
            resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        if lesson_board.is_board_request(request.path, config.BASE_PATH):
            resp = lesson_board.response_headers(resp)
            # A shut or rejected board answer is still a page. Successful JSON
            # stays on the board headers and does not take the portal policy.
            if resp.mimetype == "text/html" or resp.status_code >= 400:
                policy = resp.headers.get("Content-Security-Policy", "")
                if _frame_ancestors(policy) is None:
                    policy = (policy.rstrip("; ") + "; frame-ancestors 'none'").lstrip("; ")
                    resp.headers["Content-Security-Policy"] = policy
                resp.headers["X-Frame-Options"] = "DENY"
            return resp
        # The portal embeds account state and CSRF tokens even in public HTML.
        # Published thumbnails may reuse browser-cached bytes only after a
        # visibility check. Keep these credential-aware URLs out of shared
        # caches; drafts, errors and account HTML must still never be stored.
        # The Game Well shell and art are stateless, fingerprinted resources.
        # The blueprint also rechecks visibility on every cover revalidation.
        well_resource = (request.endpoint in {"game_well.resource", "game_well.home", "game_well.picture", "game_well.library"}
                         and resp.status_code in (200, 206, 304) and not well_address.is_door(request))
        identity_resource = (request.blueprint == "discovery.identity"
                             and resp.status_code in (200, 206, 304))
        if (not player_surface_kind(request.path) and request.endpoint != "static"
                and not well_resource and not identity_resource):
            if (request.endpoint == "play_api.game_thumb"
                    and resp.status_code in (200, 304)
                    and getattr(g, "revalidate_thumbnail", False)):
                resp.headers["Cache-Control"] = "private, no-cache, must-revalidate"
                resp.headers.pop("Pragma", None)
            else:
                resp.headers["Cache-Control"] = "private, no-store"
                resp.headers["Pragma"] = "no-cache"
        if request.endpoint in {"auth.reset_password", "auth.first_password", "auth.verify_email"}:
            resp.headers["Referrer-Policy"] = "no-referrer"
            resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        if not config.IS_DEV and config.PUBLIC_BASE_URL.lower().startswith("https://"):
            # A cautious launch value. Cloudflare/Spaceship may raise this after
            # HTTPS is verified end-to-end; subdomains are intentionally excluded.
            try:
                max_age = int(getattr(config, "HSTS_MAX_AGE", 86400))
            except (TypeError, ValueError):
                max_age = 86400
            if max_age > 0:
                resp.headers.setdefault("Strict-Transport-Security", f"max-age={max_age}")
        if not player_surface_kind(request.path):
            # Portal HTML, including 404s whose path merely *contains*
            # /play-frame/ or /game-asset/, must keep the portal CSP. The
            # player surface classifier — not a substring — is the gate.
            resp.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                "font-src 'self' data:; script-src 'self'; frame-src 'self'; connect-src 'self'",
            )
        if 300 <= resp.status_code < 400:
            location = resp.headers.get("Location")
            # Only the exact, reviewed destination attached by the Well or by a press on a
            # game can leave this origin. Keep the origin guard on all framework redirects.
            approved_launch = (config.CLEAN_INSTANCE and request.endpoint in {"game_well.external_launch", "public.game_play"}
                               and resp.status_code == 302 and location and location.startswith("https://")
                               and location == getattr(resp, "well_destination", None))
            # The answer to a tool goes to the address it registered (routes/connected_tools.py).
            approved_answer = (config.CLEAN_CONNECTOR_OPEN
                               and request.endpoint in {"dashboard.connect_question", "dashboard.connect_allow"}
                               and resp.status_code == 302 and location
                               and location == getattr(resp, "connector_answer", None))
            if location and not (approved_launch or approved_answer):
                relative = _relative_on_origin_location(location)
                if relative is None:
                    if "Location" in resp.headers:
                        resp.headers.remove("Location")
                    resp.status_code = 404
                    if not player_surface_kind(request.path):
                        from flask import render_template

                        resp.set_data(render_template("errors/404.html"))
                        resp.content_type = "text/html; charset=utf-8"
                else:
                    resp.headers["Location"] = relative
            _strip_framework_redirect_html(resp)
        # D101 follow-up (27 Nov 2026): no page of the site opens inside a frame unless it names its framers. A game
        # may send its own frame to any address on the site, and WebKit (Safari, and every browser on an iPad) still
        # sends the teacher's session there, so a site page shown inside a game's frame would be signed in and its
        # buttons would work. A page that names its framers itself keeps them (frame-ancestors 'self': the lesson
        # wrapper and the listing preview, which the lesson preview and the listing review frame; the starter quiz;
        # the terminal launch), and none of those carries a site form; the player's own documents set their own rule;
        # a redirect shows nothing and keeps what it had. Every other page refuses every frame, in every browser:
        # X-Frame-Options says the same to browsers that do not read frame-ancestors.
        # D102 (28 Nov 2026): the games in the lesson preview and the listing review, Teachers.games' previews of the
        # ClassBoardGames.com board, may use their own Submit buttons too (allow-scripts allow-forms), and this rule
        # covers them as well. No page here names a ClassBoardGames.com origin as a framer: only the fallback player
        # does, and it answers before Flask (routes/publication_fallback.py). This holds outside the legacy
        # setting with the portal at https://classboardgames.com/upload (config.py), where 'self' would be the board
        # itself; integration v1.6 §18 forbids that setting, and it is recorded as open.
        policy = resp.headers.get("Content-Security-Policy")
        if (policy is not None and _frame_ancestors(policy) is None and not 300 <= resp.status_code < 400
                and not player_surface_kind(request.path)):
            policy = policy.rstrip("; ") + "; frame-ancestors 'none'"
            resp.headers["Content-Security-Policy"] = policy
        resp.headers["X-Frame-Options"] = "DENY" if _frame_ancestors(policy) == "'none'" else "SAMEORIGIN"
        return resp

    @app.errorhandler(404)
    def not_found(e):
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        return render_template("errors/404.html"), 404

    @app.errorhandler(403)
    def forbidden(e):
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        return render_template("errors/403.html"), 403

    @app.errorhandler(400)
    def bad_request(e):
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        description = getattr(e, "description", None)
        from .i18n import system_text
        allowed = {system_text(value) for value in _PUBLIC_400_MESSAGES}
        message = system_text(description) if description in _PUBLIC_400_MESSAGES or description in allowed else None
        return render_template("errors/400.html", message=message), 400

    @app.errorhandler(405)
    def method_not_allowed(e):
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        return render_template(
            "errors/400.html",
            message=t('errors.methodNotAllowed'),
        ), 405

    @app.errorhandler(500)
    def server_error(e):
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        return render_template("errors/500.html"), 500

    @app.errorhandler(429)
    def too_many_requests(e):
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        return render_template("errors/429.html"), 429

    @app.errorhandler(413)
    def request_too_large(e):
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        if request.endpoint == "dashboard.settings_profile":
            return render_template("errors/400.html", message=t('errors.uploadTooLargeProfile')), 413
        if request.endpoint in GAME_PACKAGE_ENDPOINTS:
            return render_template(
                "errors/400.html",
                message=t('errors.uploadTooLargeGame'),
            ), 413
        return render_template("errors/400.html", message=t('errors.requestTooLarge')), 413

    @app.errorhandler(415)
    def unsupported_media_type(e):
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        return render_template("errors/400.html", message=t('errors.unsupportedMedia')), 415

    @app.errorhandler(409)
    def conflict(e):
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        return render_template(
            "errors/400.html",
            message=t('errors.conflict'),
        ), 409

    @app.errorhandler(zlib.error)
    def zlib_failure(e):
        app.logger.exception("zlib failure")
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        return render_template("errors/500.html"), 500

    @app.errorhandler(Exception)
    def unhandled_exception(e):
        from werkzeug.exceptions import HTTPException

        if isinstance(e, HTTPException):
            code = int(e.code or 500)
            if 300 <= code < 400:
                return e
            if player_surface_kind(request.path):
                return fixed_player_error_response(e)
            from flask import render_template
            if code == 404:
                return render_template("errors/404.html"), 404
            if code == 403:
                return render_template("errors/403.html"), 403
            if code >= 500:
                return render_template("errors/500.html"), code
            return render_template("errors/400.html", message=None), code
        app.logger.exception("Unhandled server error")
        if player_surface_kind(request.path):
            return fixed_player_error_response(e)
        from flask import render_template
        return render_template("errors/500.html"), 500

    from .services.revival_copy import rt
    from .services.moderation_copy import mt
    from .services.link_labels import lt
    from .services.paper_copy import at, browse_copy
    from .services.paper import FORMATS
    app.jinja_env.globals.update(rt=rt, mt=mt, lt=lt, at=at, paper_formats=FORMATS, paper_labels=browse_copy)
    from .services.revival_copy import rt_forms
    app.jinja_env.globals["rt_forms"] = rt_forms
    from .routes import cartridges, collections, community, feedback, game_lessons, lesson_records, lesson_sharing, ratings, revival
    community.register(app)
    ratings.register(app)
    feedback.register(app)
    collections.register(app)
    cartridges.register(app)
    if app.config["LESSONS_ENABLED"]:
        from .routes import lesson_library_moderation, lesson_library_pages, lesson_owner_search
        from .services.lesson_library import board_search
        from .services.lesson_voice import delivery as lesson_voice

        lesson_records.register(app)
        lesson_sharing.register(app, base_path=config.BASE_PATH)
        game_lessons.register(app)
        app.register_blueprint(lesson_library_pages.bp, url_prefix=config.BASE_PATH or None)
        app.register_blueprint(lesson_owner_search.bp, url_prefix=config.BASE_PATH or None)
        board_search.register(app)
        lesson_library_moderation.register(app, base_path=config.BASE_PATH)
        lesson_voice.register(app)
    revival.register(app)
    from .routes.publication_fallback import install as install_publication_fallback

    if not config.CLEAN_INSTANCE:
        install_publication_fallback(app)
    return app


def _seed_if_empty(db):
    from .services.security import hash_password, iso, password_issues
    from . import config as cfg

    n = fetchone(db, "SELECT COUNT(*) AS c FROM licences")["c"]
    if n == 0:
        # Open source is the platform default: CC BY 4.0 is preselected
        # (is_default=1) so games are shareable and remixable out of the box.
        licences = [
            ("cc-by-4", "CC BY 4.0", "Copy, remix and share with attribution.", 1, 1, 1, 1),
            ("cc-by-sa-4", "CC BY-SA 4.0", "Share-alike remix with attribution.", 1, 1, 1, 0),
            ("cc0", "CC0 1.0", "Public domain dedication — free to reuse.", 1, 1, 0, 0),
            ("mit", "MIT Licence", "Permissive open licence with attribution notice.", 1, 1, 1, 0),
            ("view-only", "View & Play Only", "Play allowed; copying source disabled.", 0, 0, 1, 0),
        ]
        for row in licences:
            db.execute(
                "INSERT INTO licences(slug,name,summary,allows_copy,allows_remix,requires_attribution,is_default,is_active) VALUES (?,?,?,?,?,?,?,1)",
                row,
            )
        cats = [
            ("esl-efl", "ESL / EFL", "English language learning games", 10),
            ("kindergarten", "Kindergarten", "Early years classroom games", 20),
            ("primary", "Primary", "Primary / elementary activities", 30),
            ("vocabulary", "Vocabulary", "Words, flashcards, spelling", 40),
            ("grammar", "Grammar", "Structures and patterns", 50),
            ("phonics", "Phonics", "Sounds and decoding", 60),
            ("maths", "Maths", "Numbers and problem solving", 70),
            ("science", "Science", "Science exploration", 80),
            ("team-games", "Team Games", "Whole-class competition", 90),
            ("hybrid-movement", "Hybrid / Movement", "Screen + room participation", 100),
            ("warmup", "Warm-ups", "Lesson openers", 110),
            ("review", "Review", "Revision and practice", 120),
            ("interactive-whiteboard", "Interactive Whiteboard", "Board-first experiences", 130),
        ]
        for slug, name, desc, order in cats:
            db.execute(
                "INSERT INTO categories(slug,name,description,sort_order,is_active) VALUES (?,?,?,?,1)",
                (slug, name, desc, order),
            )
        db.execute(
            "INSERT OR REPLACE INTO site_settings(key,value) VALUES ('publish_mode', ?)",
            (cfg.PUBLISH_MODE,),
        )

    # Bootstrap admin ONLY when private env credentials are fully supplied.
    if (
        cfg.ADMIN_BOOTSTRAP_USERNAME
        and cfg.ADMIN_BOOTSTRAP_EMAIL
        and cfg.ADMIN_BOOTSTRAP_PASSWORD
        and not password_issues(cfg.ADMIN_BOOTSTRAP_PASSWORD)
    ):
        admin = fetchone(
            db, "SELECT id FROM users WHERE username = ?", (cfg.ADMIN_BOOTSTRAP_USERNAME,)
        )
        if not admin:
            now = iso()
            db.execute(
                """INSERT INTO users(username,email,password_hash,display_name,bio,role,status,email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    cfg.ADMIN_BOOTSTRAP_USERNAME,
                    cfg.ADMIN_BOOTSTRAP_EMAIL,
                    hash_password(cfg.ADMIN_BOOTSTRAP_PASSWORD),
                    "Administrator",
                    "Platform administrator",
                    "admin",
                    "active",
                    now,
                    1,
                    now,
                    now,
                ),
            )

    _remove_legacy_demo_fixture_once(db, cfg)


def _remove_legacy_demo_fixture_once(db, cfg):
    """Record retirement of automatic demo deletion; retain the legacy API/key.

    Names, titles and a missing marker do not establish that data is disposable.
    Existing accounts, games, versions and files survive startup in every
    environment. Keep any old marker verbatim; a new one records retirement,
    not a claim that data was deleted. There is no cleanup opt-in or bypass.
    """
    db.execute(
        "INSERT OR IGNORE INTO site_settings(key, value) VALUES (?, ?)",
        ("legacy_demo_fixture_cleanup_v32", "retired_without_cleanup"),
    )
