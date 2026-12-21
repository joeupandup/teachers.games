"""Registration, verification, login, password reset."""
from ..i18n import t, current_locale, with_locale
import secrets
from datetime import timedelta

from flask import g, has_request_context, request, session
from ..db import get_db, fetchone, execute, is_duplicate_key_error
from .security import (
    hash_password, verify_password, password_issues, valid_username, valid_email,
    new_token, hash_token, iso, expires_in, parse_iso, utcnow,
)
from . import mailer
from .csrf import rotate_csrf_token
from .rate_limit import check_rate_limit
from .. import config


# Versioned consent text lets future policy updates request fresh acceptance
# without losing the exact agreement recorded at account creation.
TERMS_VERSION = config.TERMS_VERSION

# Pay the current password-hash cost once during module initialization, before
# either a known or a missing account can make a login request. A match against
# this process-local pad must never authenticate an absent user. Existing hashes
# keep their stored methods and costs; this does not rewrite account credentials.
_MISSING_USER_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


def mail_is_configured():
    return config.mail_ready()


def _client_meta():
    if not has_request_context():
        return "", ""
    ip = (request.remote_addr or "")[:64]
    try:
        user_agent = (request.user_agent.string or "")[:1000]
    except Exception:
        user_agent = ""
    return ip, user_agent


def insert_session_row(db, user_id, session_id=None):
    """Persist a server-side session id bound to the signed cookie."""
    sid = session_id or secrets.token_urlsafe(32)
    ip, user_agent = _client_meta()
    execute(
        db,
        """INSERT INTO sessions(id, user_id, created_at, expires_at, ip, user_agent)
           VALUES (?,?,?,?,?,?)""",
        (
            sid,
            int(user_id),
            iso(),
            expires_in(config.SESSION_DAYS * 24),
            ip,
            user_agent,
        ),
    )
    return sid


def persist_login_session(flask_session, user_id, auth_version=1, csrf=None):
    """Issue uid/auth_v/sid into a Flask session (login and tests)."""
    with get_db() as db:
        sid = insert_session_row(db, user_id)
    flask_session["uid"] = int(user_id)
    flask_session["auth_v"] = int(auth_version)
    flask_session["sid"] = sid
    flask_session.permanent = True
    if csrf is not None:
        flask_session["_csrf"] = csrf
    return sid


def register_user(
    username,
    email,
    password,
    display_name="",
    *,
    terms_accepted=False,
    terms_version=TERMS_VERSION,
):
    if config.CLEAN_INSTANCE and not config.CLEAN_SIGNUP_OPEN:
        return {"ok": False, "errors": [config.clean_instance.SIGNUP_CLOSED]}
    display_name = (display_name or "").strip()[:80]
    errors = []
    if not valid_username(username):
        errors.append(t('auth.error.usernameFormat'))
    if not valid_email(email):
        errors.append(t('auth.error.validEmail'))
    if not terms_accepted:
        errors.append(t('auth.error.acceptTerms'))
    errors.extend(password_issues(password))
    if errors:
        return {"ok": False, "errors": errors}

    allowed, _ = check_rate_limit(
        "register", key=email, limit=config.RATE_REGISTER_PER_IP, window_seconds=config.RATE_WINDOW_SECONDS
    )
    if not allowed:
        return {
            "ok": False,
            "errors": [t('auth.error.tooManyRegister')],
        }

    if not mail_is_configured():
        return {
            "ok": False,
            "errors": [
                t('auth.error.mailNotConfigured')
            ],
            "mail_error": "mail_not_configured",
        }

    # The same public result covers delivery success, failure and taken
    # credentials. Do not claim a delivery status for an undisclosed account.
    generic_ok = {
        "ok": True,
        "message": (
            t('auth.flash.registerGeneric')
        ),
    }

    token = new_token()
    # A taken name must not bypass the current password-hash cost.
    password_hash = hash_password(password)
    with get_db() as db:
        existing_user = fetchone(
            db, "SELECT id FROM users WHERE username = ? COLLATE NOCASE", (username,)
        )
        existing_email = fetchone(
            db, "SELECT id FROM users WHERE email = ? COLLATE NOCASE", (email,)
        )
        from .publication import register

        roots = register.app_paths()
        if existing_user or existing_email or (roots is not None and register.reserved(roots, "user", username)):
            # Do not create a second account and do not send another verification email
            # for an already-registered identity (including active accounts).
            return generic_ok

        now = iso()
        try:
            cur = execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?, 'teacher','pending',1,?,?)""",
                (username, email.lower(), password_hash, display_name or username, now, now),
            )
        except Exception as exc:
            # A simultaneous identical registration may win after our generic
            # pre-check. Preserve the same non-enumerating response; unrelated
            # integrity and operational failures still surface.
            if is_duplicate_key_error(exc):
                return generic_ok
            raise
        user_id = cur.lastrowid
        register.reserve(roots, "user", user_id, username)
        execute(
            db,
            "UPDATE users SET terms_accepted_at = ?, terms_version = ? WHERE id = ?",
            (now, terms_version, user_id),
        )
        execute(
            db,
            """INSERT INTO auth_tokens(user_id,purpose,token_hash,expires_at,created_at)
               VALUES (?,?,?,?,?)""",
            (user_id, "email_verify", hash_token(token), expires_in(24), now),
        )
        audit(db, user_id, "user.register", "user", str(user_id))

    link = f"{config.PUBLIC_BASE_URL}/verify-email?token={token}"
    sent = mailer.verification_email(email, username, with_locale(link), locale=current_locale())
    if not sent.get("ok"):
        if roots is not None:
            # The reservation is permanent. This pending account can retry delivery
            # through the verification resend flow.
            return generic_ok
        with get_db() as db:
            execute(db, "DELETE FROM auth_tokens WHERE user_id = ?", (user_id,))
            execute(db, "DELETE FROM audit_events WHERE actor_id = ?", (user_id,))
            execute(db, "DELETE FROM sessions WHERE user_id = ?", (user_id,))
            execute(db, "DELETE FROM users WHERE id = ?", (user_id,))
        # Keep rollback and the mailer's redacted diagnostics, but do not expose
        # delivery failure only for new identities: that would enumerate users.
        return generic_ok

    from .recognition import award_new_founder
    with get_db() as db:
        award_new_founder(db, user_id)
    return {**generic_ok, "user_id": user_id}


def verify_email_token(token):
    if not token:
        return {"ok": False, "error": t('auth.error.verifyInvalid')}
    th = hash_token(token)
    with get_db() as db:
        row = fetchone(
            db,
            """SELECT * FROM auth_tokens WHERE token_hash = ? AND purpose = 'email_verify'""",
            (th,),
        )
        if not row or row["used_at"]:
            return {"ok": False, "error": t('auth.error.verifyInvalid')}
        if parse_iso(row["expires_at"]) < utcnow():
            return {"ok": False, "error": t('auth.error.verifyExpired')}

        user = fetchone(db, "SELECT * FROM users WHERE id = ?", (row["user_id"],))
        if not user:
            return {"ok": False, "error": t('auth.error.verifyInvalid')}
        if user["status"] == "suspended":
            return {"ok": False, "error": t('auth.error.cannotActivate')}

        now = iso()
        claimed = execute(
            db,
            "UPDATE auth_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL",
            (now, row["id"]),
        )
        if claimed.rowcount != 1:
            return {"ok": False, "error": t('auth.error.verifyInvalid')}
        # Invalidate any other unused verification tokens
        execute(
            db,
            """UPDATE auth_tokens SET used_at = ?
               WHERE user_id = ? AND purpose = 'email_verify' AND used_at IS NULL AND id != ?""",
            (now, row["user_id"], row["id"]),
        )
        execute(
            db,
            "UPDATE users SET status = 'active', email_verified_at = ?, updated_at = ? WHERE id = ? AND status != 'suspended'",
            (now, now, row["user_id"]),
        )
        # D94: an account that becomes active again gets back the games a hold took down.
        if fetchone(db, "SELECT status FROM users WHERE id = ?", (row["user_id"],))["status"] == "active":
            from . import owner_holds
            owner_holds.restore_games(db, row["user_id"])
        audit(db, row["user_id"], "user.verify_email", "user", str(row["user_id"]))
    return {"ok": True}


def resend_verification(email_or_username: str):
    generic = {
        "ok": True,
        "message": t('auth.resend.generic'),
    }
    key = (email_or_username or "").strip()[:190]
    if not key:
        return generic

    allowed, _ = check_rate_limit(
        "resend", key=key, limit=config.RATE_RESEND_PER_IP, window_seconds=config.RATE_WINDOW_SECONDS
    )
    if not allowed:
        return generic

    if not mail_is_configured():
        return generic

    delivery = None
    with get_db() as db:
        user = fetchone(
            db,
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE OR email = ? COLLATE NOCASE",
            (key, key),
        )
        if not user or user["status"] != "pending" or user["email_verified_at"]:
            return generic
        if user["status"] == "suspended":
            return generic

        # Per-account cooldown
        last = fetchone(
            db,
            """SELECT created_at FROM auth_tokens
               WHERE user_id = ? AND purpose = 'email_verify'
               ORDER BY id DESC LIMIT 1""",
            (user["id"],),
        )
        if last and last["created_at"]:
            created = parse_iso(last["created_at"])
            if created and (utcnow() - created).total_seconds() < config.RESEND_COOLDOWN_SECONDS:
                return generic

        recent = fetchone(
            db,
            """SELECT COUNT(*) AS c FROM auth_tokens
               WHERE user_id = ? AND purpose = 'email_verify' AND created_at > ?""",
            (user["id"], iso(utcnow() - timedelta(hours=1))),
        )
        if recent and recent["c"] >= config.RESEND_MAX_PER_HOUR:
            return generic

        # Supersede prior unused verification tokens
        now = iso()
        execute(
            db,
            """UPDATE auth_tokens SET used_at = ?
               WHERE user_id = ? AND purpose = 'email_verify' AND used_at IS NULL""",
            (now, user["id"]),
        )
        token = new_token()
        cur = execute(
            db,
            """INSERT INTO auth_tokens(user_id,purpose,token_hash,expires_at,created_at)
               VALUES (?,?,?,?,?)""",
            (user["id"], "email_verify", hash_token(token), expires_in(24), now),
        )
        link = f"{config.PUBLIC_BASE_URL}/verify-email?token={token}"
        delivery = (user["id"], user["email"], user["username"], cur.lastrowid, link, now)

    # SMTP may take tens of seconds. Never occupy a pooled DB connection or
    # retain row locks while waiting on the mail provider.
    user_id, address, username, token_id, link, created_at = delivery
    sent = mailer.verification_email(address, username, with_locale(link), locale=current_locale())
    with get_db() as db:
        if not sent.get("ok"):
            execute(
                db,
                "UPDATE auth_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL",
                (created_at, token_id),
            )
            return generic
        audit(db, user_id, "user.resend_verify", "user", str(user_id))
    return generic


def login_user(login, password):
    login = (login or "").strip()[:190]
    if len(password or "") > 256:
        return {"ok": False, "error": t('auth.error.incorrectCredentials')}
    allowed, _ = check_rate_limit(
        "login", key=login, limit=config.RATE_LOGIN_PER_IP, window_seconds=config.RATE_WINDOW_SECONDS
    )
    if not allowed:
        return {"ok": False, "error": t('auth.error.tooManySignIn')}

    with get_db() as db:
        user = fetchone(
            db,
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE OR email = ? COLLATE NOCASE",
            (login, login),
        )
        usable_password = user and user["password_hash"] != config.clean_instance.NO_PASSWORD
        stored_hash = user["password_hash"] if usable_password else _MISSING_USER_PASSWORD_HASH
        password_matches = verify_password(stored_hash, password)
        if not usable_password or not password_matches:
            return {"ok": False, "error": t('auth.error.incorrectCredentials')}
        if user["status"] == "suspended":
            return {"ok": False, "error": t('auth.error.suspended')}
        if user["status"] == "pending" or not user["email_verified_at"]:
            return {
                "ok": False,
                "error": t('auth.error.verifyBeforeSignIn'),
            }
        previous_sid = session.get("sid")
        session.clear()
        if isinstance(previous_sid, str) and previous_sid:
            # Rotate only this user's row. A stuffed foreign sid must not
            # DELETE another account's live session (login race / sid leftover).
            execute(
                db,
                "DELETE FROM sessions WHERE id = ? AND user_id = ?",
                (previous_sid, int(user["id"])),
            )
        sid = insert_session_row(db, user["id"])
        session["uid"] = user["id"]
        session["auth_v"] = user["auth_version"] if "auth_version" in user.keys() else 1
        session["sid"] = sid
        session.permanent = True
        rotate_csrf_token()
        execute(db, "UPDATE users SET last_login_at = ? WHERE id = ?", (iso(), user["id"]))
        audit(db, user["id"], "user.login", "user", str(user["id"]))
        return {"ok": True, "user": dict(user)}


def logout_user():
    uid = session.get("uid")
    sid = session.get("sid")
    session.clear()
    with get_db() as db:
        if sid:
            execute(db, "DELETE FROM sessions WHERE id = ?", (sid,))
        if uid:
            audit(db, uid, "user.logout", "user", str(uid))


def change_password(user_id, current_password, password, password_confirmation):
    """Change a password, revoke other sessions, and return the new auth version.

    Flask's signed cookie for the current browser is refreshed by the caller;
    cookies in other browsers retain the old generation and are rejected by
    ``factory.load_user_and_csrf``.
    """
    errors = []
    if password != password_confirmation:
        errors.append(t('auth.error.newPasswordsDoNotMatch'))
    errors.extend(password_issues(password))

    with get_db() as db:
        user = fetchone(db, "SELECT * FROM users WHERE id = ?", (user_id,))
        if not user or not verify_password(user["password_hash"], current_password):
            errors.insert(0, t('auth.error.currentPasswordIncorrect'))
        if errors:
            return {"ok": False, "errors": list(dict.fromkeys(errors))}

        now = iso()
        new_auth_version = int(user["auth_version"] or 1) + 1
        execute(
            db,
            """UPDATE users SET password_hash = ?, auth_version = ?, updated_at = ?
               WHERE id = ?""",
            (hash_password(password), new_auth_version, now, user_id),
        )
        execute(db, "DELETE FROM sessions WHERE user_id = ?", (user_id,))
        new_sid = insert_session_row(db, user_id)
        execute(
            db,
            """UPDATE auth_tokens SET used_at = ?
               WHERE user_id = ? AND purpose = 'password_reset' AND used_at IS NULL""",
            (now, user_id),
        )
        audit(db, user_id, "user.change_password", "user", str(user_id))
    return {"ok": True, "auth_version": new_auth_version, "sid": new_sid}


def request_password_reset(email):
    generic = {
        "ok": True,
        "message": t('auth.forgot.genericSent'),
    }
    email = (email or "").strip().lower()[:190]
    allowed, _ = check_rate_limit(
        "reset", key=email, limit=config.RATE_RESET_PER_IP, window_seconds=config.RATE_WINDOW_SECONDS
    )
    if not allowed:
        return generic
    if not email or not valid_email(email):
        return generic
    if not mail_is_configured():
        return generic

    delivery = None
    with get_db() as db:
        user = fetchone(db, "SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email,))
        if not user or user["status"] == "suspended":
            return generic
        now = iso()
        # Invalidate prior unused reset tokens
        execute(
            db,
            """UPDATE auth_tokens SET used_at = ?
               WHERE user_id = ? AND purpose = 'password_reset' AND used_at IS NULL""",
            (now, user["id"]),
        )
        token = new_token()
        cur = execute(
            db,
            """INSERT INTO auth_tokens(user_id,purpose,token_hash,expires_at,created_at)
               VALUES (?,?,?,?,?)""",
            (user["id"], "password_reset", hash_token(token), expires_in(1), now),
        )
        link = f"{config.PUBLIC_BASE_URL}/reset-password?token={token}"
        delivery = (user["id"], user["email"], user["username"], cur.lastrowid, link, now)

    user_id, address, username, token_id, link, created_at = delivery
    sent = mailer.reset_email(address, username, with_locale(link), locale=current_locale())
    with get_db() as db:
        if not sent.get("ok"):
            execute(
                db,
                "UPDATE auth_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL",
                (created_at, token_id),
            )
            return generic
        audit(db, user_id, "user.request_reset", "user", str(user_id))
    return generic


def password_reset_token_valid(token):
    if not token or len(token) > 256:
        return False
    with get_db() as db:
        row = fetchone(db, """SELECT t.expires_at FROM auth_tokens t
                JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = ? AND t.purpose = 'password_reset'
                AND t.used_at IS NULL AND u.status != 'suspended'""", (hash_token(token),))
    return bool(row and parse_iso(row["expires_at"]) and parse_iso(row["expires_at"]) > utcnow())


def reset_password(token, password):
    issues = password_issues(password)
    if issues:
        return {"ok": False, "errors": issues}
    if not password_reset_token_valid(token):
        return {"ok": False, "errors": [t('auth.error.resetInvalid')]}
    th = hash_token(token)
    with get_db() as db:
        row = fetchone(
            db,
            "SELECT * FROM auth_tokens WHERE token_hash = ? AND purpose = 'password_reset'",
            (th,),
        )
        if not row or row["used_at"] or parse_iso(row["expires_at"]) < utcnow():
            return {"ok": False, "errors": [t('auth.error.resetInvalid')]}
        now = iso()
        claimed = execute(
            db,
            "UPDATE auth_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL",
            (now, row["id"]),
        )
        if claimed.rowcount != 1:
            return {"ok": False, "errors": [t('auth.error.resetInvalid')]}
        # Invalidate other reset tokens
        execute(
            db,
            """UPDATE auth_tokens SET used_at = ?
               WHERE user_id = ? AND purpose = 'password_reset' AND used_at IS NULL""",
            (now, row["user_id"]),
        )
        execute(
            db,
            """UPDATE users SET password_hash = ?, updated_at = ?,
               auth_version = COALESCE(auth_version, 1) + 1 WHERE id = ?""",
            (hash_password(password), now, row["user_id"]),
        )
        execute(db, "DELETE FROM sessions WHERE user_id = ?", (row["user_id"],))
        audit(db, row["user_id"], "user.reset_password", "user", str(row["user_id"]))
    session.clear()
    return {"ok": True}


def server_session_is_live(uid, sid):
    """True only when the signed cookie still names an unexpired server row."""
    if not isinstance(uid, int) or not isinstance(sid, str) or not sid:
        return False
    with get_db() as db:
        stored = fetchone(
            db, "SELECT user_id, expires_at FROM sessions WHERE id = ?", (sid,)
        )
        if not stored or int(stored["user_id"]) != uid:
            return False
        expiry = parse_iso(stored["expires_at"]) if stored else None
        return bool(expiry and expiry > utcnow())


def _bounce_stale_session():
    """Clear a revoked cookie that passed the request-start loader (TOCTOU)."""
    from flask import g, session

    if not g.user:
        return True
    if server_session_is_live(session.get("uid"), session.get("sid")):
        return False
    session.clear()
    g.user = None
    return True


def login_required(view):
    from functools import wraps
    from flask import redirect, url_for, flash, request, g

    @wraps(view)
    def wrapped(*args, **kwargs):
        if _bounce_stale_session():
            flash(t('auth.flash.pleaseSignInContinue'), "warn")
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    from functools import wraps
    from flask import redirect, url_for, flash, abort, g, request

    moderator_endpoints = {
        "admin.home",
        "admin.games",
        "admin.listing_queue",
        "admin.listing_review",
        "admin.game_status",
        "admin.game_ban",
        "admin.copyright",
        "admin.copyright_through",
        "admin.reports",
        "admin.report_status",
        "admin.ratings",
        "admin.rating_action",
        "admin.feedback",
        "admin.feedback_comment",
        "admin.feedback_stars",
    }

    @wraps(view)
    def wrapped(*args, **kwargs):
        if _bounce_stale_session():
            flash(t('auth.flash.pleaseSignIn'), "warn")
            return redirect(url_for("auth.login"))
        role = g.user["role"]
        if role == "admin":
            return view(*args, **kwargs)
        if role != "moderator" or request.endpoint not in moderator_endpoints:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def _audit_json_value(value):
    """The database values JSON has no type for, as MariaDB hands them back.

    MariaDB returns SUM() as a Decimal and DATE/DATETIME columns as date objects, where SQLite gives int and text.
    A whole Decimal is written as a number, any other Decimal as its exact text, a date as ISO text. Anything else
    still fails as json.dumps fails, so a real fault (a set, bytes, an object) is not hidden.
    """
    import datetime
    from decimal import Decimal

    if isinstance(value, Decimal):
        return int(value) if value.is_finite() and value == value.to_integral_value() else str(value)
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def audit(db, actor_id, action, entity_type="", entity_id="", meta=None):
    import json
    execute(
        db,
        """INSERT INTO audit_events(actor_id,action,entity_type,entity_id,meta_json,created_at)
           VALUES (?,?,?,?,?,?)""",
        (actor_id, action, entity_type, entity_id, json.dumps(meta or {}, default=_audit_json_value), iso()),
    )


def owner_access_frozen(game) -> bool:
    """Teachers.games keeps a quarantined upload intact for staff review."""
    return config.CLEAN_INSTANCE and game["status"] == "quarantined"


def can_preview_game(user, game) -> bool:
    if not game:
        return False
    if game["status"] == "published":
        return True
    if not user:
        return False
    if user.get("role") in ("admin", "moderator"):
        return True
    return user.get("id") == game["owner_id"] and not owner_access_frozen(game)
