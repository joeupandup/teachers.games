from .. import config
from ..i18n import t
import unicodedata
from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort
from urllib.parse import unquote, urlsplit

from ..services import auth_service
from ..services.csrf import csrf_protect

bp = Blueprint("auth", __name__)


def _safe_internal_next(value):
    """Accept a single-slash local path; reject browser-normalized redirects."""
    fallback = url_for("dashboard.home")
    if not value:
        return fallback
    candidate = str(value).strip()
    decoded = unquote(candidate)
    # CBG-SEC-106: nested percent encodings (/%252f, /%25252f) still decode
    # further. Overlong UTF-8 and Unicode slashes survive one unquote as
    # non-ASCII path bytes and must not reconstruct // or \.
    # CBG-SEC-159: NFKC so fullwidth solidus becomes ASCII `/` and is then
    # rejected as `//`; `.` segments and `#javascript:` fragments are leftovers.
    # CBG-SEC-163: NFKC *before* the ASCII gate accepted compatibility
    # characters whose decomposition is a safe-looking ASCII path (℀ → a/c,
    # ‥‥ → ....). Require the pre-NFKC value to be ASCII as well.
    if unquote(decoded) != decoded:
        return fallback
    try:
        decoded.encode("ascii")
        candidate.encode("ascii")
    except UnicodeEncodeError:
        return fallback
    try:
        decoded = unicodedata.normalize("NFKC", decoded)
        candidate_norm = unicodedata.normalize("NFKC", candidate)
    except (TypeError, ValueError, UnicodeError):
        return fallback
    try:
        decoded.encode("ascii")
        candidate_norm.encode("ascii")
    except UnicodeEncodeError:
        return fallback
    for check in (candidate, candidate_norm, decoded):
        lower = check.lower()
        path_only = check.split("?", 1)[0].split("#", 1)[0]
        if (
            not check.startswith("/")
            or "//" in check
            or "\\" in check
            or "#" in check
            or "javascript:" in lower
            or ":" in path_only
            or "@" in check
            or "%" in path_only
            or any(part in (".", "..") for part in path_only.split("/"))
            or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in check)
            or any(
                encoded in lower
                for encoded in (
                    "%2f",
                    "%5c",
                    "%2e",
                    "%0d",
                    "%0a",
                    "%00",
                    "%09",
                    "%0b",
                    "%0c",
                    "%20",
                    "%c0",
                    "%e0",
                    "%ef",
                    "%e2",
                )
            )
        ):
            return fallback
        parts = urlsplit(check)
        if (
            parts.scheme
            or parts.netloc
            or parts.username
            or parts.password
            or not parts.path.startswith("/")
            or "//" in parts.path
            or ":" in parts.path
            or any(part in (".", "..") for part in parts.path.split("/"))
            or any(char.isspace() or ord(char) < 32 for char in parts.path + parts.query)
        ):
            return fallback
    return candidate


@bp.route("/register", methods=["GET", "POST"])
@csrf_protect
def register():
    if config.CBG_ENVIRONMENT == "demo":
        abort(404)
    if config.CLEAN_INSTANCE and not config.CLEAN_SIGNUP_OPEN:
        return render_template("auth/register_closed.html", message=config.clean_instance.SIGNUP_CLOSED), (
            403 if request.method == "POST" else 200)
    if g.user:
        return redirect(url_for("dashboard.home"))
    errors = []
    form = {"username": "", "email": "", "display_name": "", "accept": False}
    if request.method == "POST":
        form["username"] = (request.form.get("username") or "").strip()
        form["email"] = (request.form.get("email") or "").strip()
        form["display_name"] = (request.form.get("display_name") or "").strip()
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""
        accept = request.form.get("accept")
        form["accept"] = bool(accept)
        if password != password2:
            errors.append(t('auth.error.passwordsDoNotMatch'))
        if not accept:
            errors.append(t('auth.error.acceptTerms'))
        if not errors:
            result = auth_service.register_user(
                form["username"], form["email"], password, form["display_name"],
                terms_accepted=bool(accept),
                terms_version=auth_service.TERMS_VERSION,
            )
            if result["ok"]:
                flash(
                    result.get("message")
                    or (
                        "If this registration can proceed, a verification email has been sent. "
                        "Check your inbox and spam folder. If you already have an account, sign in instead."
                    ),
                    "success",
                )
                return redirect(url_for("auth.login"))
            errors = result["errors"]
    return render_template(
        "auth/register.html",
        errors=errors,
        form=form,
        terms_version=auth_service.TERMS_VERSION,
    )


@bp.route("/login", methods=["GET", "POST"])
@csrf_protect
def login():
    if g.user:
        return redirect(_safe_internal_next(request.args.get("next")))
    error = None
    if request.method == "POST":
        result = auth_service.login_user(
            (request.form.get("login") or "").strip(),
            request.form.get("password") or "",
        )
        if result["ok"]:
            flash(t('auth.flash.welcomeBack', username=(result['user']['username'])), "success")
            return redirect(_safe_internal_next(request.args.get("next")))
        error = result["error"]
    return render_template("auth/login.html", error=error)


@bp.post("/logout")
# CSRF is validated globally in factory.load_user_and_csrf before an expired
# or revoked session is cleared; re-validating here would 400 that sign-out.
def logout():
    auth_service.logout_user()
    flash(t('auth.flash.signedOut'), "success")
    from .api_play import clear_player_cookies
    return clear_player_cookies(redirect(url_for("public.home")))


@bp.get("/verify-email")
def verify_email():
    token = request.args.get("token") or ""
    result = auth_service.verify_email_token(token)
    return render_template("auth/verify_email.html", result=result)


@bp.route("/resend-verification", methods=["GET", "POST"])
@csrf_protect
def resend_verification():
    message = None
    if request.method == "POST":
        result = auth_service.resend_verification(
            (request.form.get("email") or request.form.get("login") or "").strip()
        )
        message = result.get("message")
    return render_template("auth/resend_verification.html", message=message)


@bp.route("/forgot-password", methods=["GET", "POST"])
@csrf_protect
def forgot_password():
    if config.CLEAN_INSTANCE and not config.mail_ready():
        return render_template("auth/register_closed.html", title="Password reset",
                               message="Password reset by e-mail is unavailable for now.")
    message = None
    if request.method == "POST":
        result = auth_service.request_password_reset((request.form.get("email") or "").strip())
        message = result.get("message")
    return render_template("auth/forgot_password.html", message=message, sent=bool(message))


@bp.route("/reset-password", methods=["GET", "POST"])
@csrf_protect
def reset_password():
    from ..services.rate_limit import check_rate_limit
    allowed, _ = check_rate_limit("reset_token", limit=30, window_seconds=900)
    if not allowed:
        abort(429)
    token = (request.form.get("token") if request.method == "POST" else request.args.get("token")) or ""
    valid_token = auth_service.password_reset_token_valid(token)
    errors = []
    done = False
    if request.method == "POST":
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""
        if password != password2:
            errors.append(t('auth.error.passwordsDoNotMatch'))
        else:
            result = auth_service.reset_password(token, password)
            if result["ok"]:
                done = True
                flash(t('auth.flash.passwordUpdated'), "success")
            else:
                errors = result.get("errors") or [t('auth.error.resetFailed')]
    if done:
        return redirect(url_for("auth.login"))
    return render_template("auth/reset_password.html", token=token if valid_token else "",
                           errors=errors, done=done, valid_token=valid_token)


@csrf_protect
def first_password():
    if request.method == "GET":
        return render_template("auth/reset_password.html", first_password=True, valid_token=True)
    from ..services.rate_limit import check_rate_limit
    allowed, _ = check_rate_limit("reset_token", limit=30, window_seconds=900)
    if not allowed:
        abort(429)
    token = request.form.get("token", "")
    password = request.form.get("password", "")
    if password != request.form.get("password2"):
        errors = [t("auth.error.passwordsDoNotMatch")]
    else:
        result = auth_service.reset_password(token, password)
        if result["ok"]:
            flash(t("auth.flash.passwordUpdated"), "success")
            return redirect(url_for("auth.login"), code=303)
        errors = result["errors"]
    return render_template("auth/reset_password.html", first_password=True, valid_token=True,
                           token=token if auth_service.password_reset_token_valid(token) else "",
                           errors=errors), 400
