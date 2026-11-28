"""Addresses for public teacher corners; account and player origins stay separate.

Only the existing ASCII username alphabet receives short addresses. Imported
Unicode, conflicting and otherwise unusual accounts retain their legacy URL;
this service never renames, normalizes or writes an account.
"""
import re
from html import escape, unescape
from html.parser import HTMLParser
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from .. import config

PROFILE_ORIGIN = "https://classboardgames.com"
HANDLE_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,29}\Z", re.ASCII)
# Keep aligned with the narrowly scoped main-host facade and its tests. Existing
# files/directories take precedence at that facade too, including future schools.
RESERVED_HANDLES = frozenset("""
about admin api assets avatars categories community community-guidelines covers
dashboard edit explore favicon for-creators forgot-password games game-asset
game-thumb health how-it-works index login logout play play-frame player-preview
portal privacy profile profiles publish publish-guide published recipes register
reset-password robots school schools settings sitemap sitemaps static storage
teachers terms terminal upload uploads verify-email wellesley www
en zh-tw es ru vi th ms-my ko ja zh-hans
""".split())


def short_profile_handle(username):
    if not isinstance(username, str) or not HANDLE_RE.fullmatch(username):
        return None
    handle = username.lower()
    return None if handle in RESERVED_HANDLES else handle


def short_profile_url(username):
    handle = short_profile_handle(username)
    return PROFILE_ORIGIN + "/" + handle if handle else None


def public_profile_url(username, **values):
    short = short_profile_url(username) if getattr(config, "SHORT_PROFILE_URLS_ENABLED", False) else None
    url = short or config.PUBLIC_BASE_URL.rstrip("/") + "/teachers/" + quote(str(username), safe="")
    query = urlencode({key: value for key, value in values.items() if value is not None}, doseq=True)
    return url + ("?" + query if query else "")


def surface_url(value):
    """Resolve trusted rendered links for the main-host public-only surface."""
    if not value or not value.startswith("/") or value.startswith("//"):
        return value
    parts = urlsplit(value)
    path = parts.path
    mount = config.BASE_PATH.rstrip("/")
    if mount and path.startswith(mount + "/"):
        path = path[len(mount):]
    # These assets already form the main site's release, including font files.
    if path.startswith("/static/revival/"):
        return urlunsplit(("", "", path, parts.query, parts.fragment))
    if path.startswith(("/teachers/", "/@")):
        from urllib.parse import unquote
        username = unquote(path[len("/teachers/"):] if path.startswith("/teachers/") else path[2:])
        target = short_profile_url(username)
        if target:
            return target + ("?" + parts.query if parts.query else "") + ("#" + parts.fragment if parts.fragment else "")
    if path in {"/", "/for-creators", "/how-it-works"}:
        return PROFILE_ORIGIN + path + ("?" + parts.query if parts.query else "") + ("#" + parts.fragment if parts.fragment else "")
    return config.PUBLIC_BASE_URL.rstrip("/") + path + ("?" + parts.query if parts.query else "") + ("#" + parts.fragment if parts.fragment else "")


class _SurfaceHTML(HTMLParser):
    """Change URL attributes only, retaining escaped teacher text and markup."""
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        original = self.get_starttag_text()
        def replace(match):
            prefix, delimiter, value = match.groups()
            return prefix + delimiter + escape(surface_url(unescape(value)), quote=True) + delimiter
        self.parts.append(re.sub(r"(\b(?:href|src|action)\s*=\s*)([\"'])(.*?)\2", replace, original, flags=re.I | re.S))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        self.parts.append("</" + tag + ">")

    def handle_data(self, data):
        self.parts.append(data)

    def handle_entityref(self, name):
        self.parts.append("&" + name + ";")

    def handle_charref(self, name):
        self.parts.append("&#" + name + ";")

    def handle_comment(self, data):
        self.parts.append("<!--" + data + "-->")

    def handle_decl(self, decl):
        self.parts.append("<!" + decl + ">")


def public_surface_html(html):
    parser = _SurfaceHTML()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)
