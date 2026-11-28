"""Simple session CSRF tokens (no Flask-WTF dependency)."""
from ..i18n import t
import re
import secrets

from flask import session, request, abort

# secrets.token_urlsafe alphabet. Leftover encodings (BOM, UTF-7, ZWSP) 400.
_CSRF_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_ALLOWED_FORM_CHARSETS = frozenset(
    {"", "utf-8", "utf8", "us-ascii", "ascii", "iso-8859-1", "latin-1", "latin1"}
)
_FORM_MIMETYPES = frozenset(
    {"application/x-www-form-urlencoded", "multipart/form-data"}
)


def ensure_csrf_token():
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


def rotate_csrf_token():
    token = secrets.token_urlsafe(32)
    session["_csrf"] = token
    return token


def _form_charset_allowed():
    """Reject leftover form charsets (utf-7/utf-16/utf-32) that still bound ASCII."""
    if request.mimetype not in _FORM_MIMETYPES:
        return True
    raw = (request.mimetype_params.get("charset") or "").strip().strip("\"'").lower()
    return raw in _ALLOWED_FORM_CHARSETS


def _tokens_match(expected, provided):
    """Timing-safe compare that stays 400 on leftover encodings / non-ASCII."""
    if not isinstance(expected, str) or not isinstance(provided, str):
        return False
    if not expected or not provided:
        return False
    if not _CSRF_TOKEN_RE.fullmatch(expected) or not _CSRF_TOKEN_RE.fullmatch(provided):
        return False
    try:
        left = expected.encode("ascii")
        right = provided.encode("ascii")
    except (UnicodeError, AttributeError):
        return False
    return secrets.compare_digest(left, right)


def _sent_from_a_framed_page_of_another_origin():
    """D101: inside a game's frame a game's own Submit buttons work (allow-forms). A game may send its own frame to
    one of the site's pages, and WebKit (Safari, and every browser on an iPad) still sends the teacher's session there,
    so a site form shown inside a game's frame could act as the teacher. The first guard is that the site's pages
    refuse every frame unless they name their framers themselves (factory.py; those few carry no site form), in every
    browser. This is the second: browsers mark the navigation of a frame
    (Sec-Fetch-Dest iframe or frame) and say who started it (Sec-Fetch-Site). A page of the site inside one of the
    site's own frames is same-origin. A game's page has an opaque origin: cross-site, or none in Safari 16.4 to 17
    when that page sent no Referer. Anything but same-origin is refused before the form's token is read. Browsers
    without Fetch Metadata send none of these headers; the frame rule covers them."""
    return (request.headers.get("Sec-Fetch-Mode") == "navigate"
            and request.headers.get("Sec-Fetch-Dest") in ("iframe", "frame")
            and request.headers.get("Sec-Fetch-Site") != "same-origin")


def validate_csrf():
    if not _form_charset_allowed():
        abort(400, description=t('errors.csrf'))
    if _sent_from_a_framed_page_of_another_origin():
        abort(400, description=t('errors.csrf'))
    expected = session.get("_csrf")
    provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not _tokens_match(expected, provided):
        abort(400, description=t('errors.csrf'))


def csrf_protect(view):
    from functools import wraps

    @wraps(view)
    def wrapped(*args, **kwargs):
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            validate_csrf()
        return view(*args, **kwargs)

    return wrapped
