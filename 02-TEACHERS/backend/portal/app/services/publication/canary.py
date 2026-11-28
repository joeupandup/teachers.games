"""Probe exact response policy on the primary and alias, without redirects."""
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from urllib.parse import urlsplit

from .files import PublicationError, atomic, bounded
from .headers import BOARD, TABLE, apache, release_headers

MARKER = b"cbg executable sentinel"
VOICE = "v/" + "0" * 64 + ".json"
DENIED = ("probe.php", "probe.php.png", "probe.php7.png", "probe.PHP", "probe.phtml", "probe.shtml",
          "folder", ".private", "missing.html")


def fixtures():
    page = b"<!doctype html><html lang=en><title>Play header canary</title><p>Canary</p></html>"
    files = {name: page for name in ("entry.html", "sub/page.html", "inner/page.html", "folder/index.html")}
    files.update({"a.js": b"void 0;\n", "a.mjs": b"export {};\n", "a.svg": b'<svg xmlns="http://www.w3.org/2000/svg"/>',
                  "a.wasm": b"\x00asm\x01\x00\x00\x00", "a.json": b"{}", "a.webmanifest": b"{}",
                  "a.glb": b"glTF", "LICENSE": b"Canary fixture\n", VOICE: b"{}"})
    files.update({name: MARKER for name in DENIED if name.startswith("probe.") or name == ".private"})
    return files


def install(root, primary, alias, *, transition=True, demo=None):
    files = {**apache(primary, alias, transition=transition, demo=demo),
             **{"_canary/" + name: data for name, data in fixtures().items()},
             "robots.txt": b"User-agent: *\nDisallow: /\n",
             "index.html": b'<!doctype html><html lang=en><title>ClassBoardGames.com play origin</title>'
                           b'<p>This origin serves sandboxed classroom games for '
                           b'<a href="https://classboardgames.com/">ClassBoardGames.com</a>.</p></html>\n'}
    if demo:
        files["index.html"] = b'<!doctype html><html lang=en><title>Demo play origin</title><p>Classroom game demo files.</p></html>\n'
    for name, data in files.items():
        path = bounded(root, name)
        if path.exists() and path.read_bytes() != data:
            raise PublicationError("Refusing to overwrite an existing play-origin file.")
    for name, data in files.items():
        if not bounded(root, name).exists():
            atomic(bounded(root, name), data)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def get(origin, path, headers):
    from urllib.request import Request

    try:
        response = build_opener(ProxyHandler({}), NoRedirect()).open(Request(origin + path, headers=headers), timeout=4)
    except HTTPError as err:
        response = err
    with response:
        return response.status, response.headers, response.read(32 * 1024)


def expected(name, origin, *, transition=True, demo=None):
    if name == VOICE:
        return {**TABLE["common"], "Cache-Control": TABLE["cache"]["voice"],
                "Content-Type": "application/json; charset=utf-8", "Vary": "Origin",
                "Content-Security-Policy": TABLE["inert"], "Access-Control-Allow-Origin": demo[1] if demo else BOARD[0]}
    headers = release_headers(name, origin + "/_canary/", inner=name.startswith("inner/"), transition=transition, allow=demo)
    headers["Cache-Control"] = "no-store"
    return headers


def matches(headers, key, expected_value):
    value = headers.get(key, "")
    if key == "Content-Type":
        value = value.replace(" ", "").lower()
        expected_value = expected_value.replace(" ", "").lower()
    return value == expected_value


def inspect(root, primary, alias, *, transition=True, fetch=get, demo=None):
    include = apache(primary, alias, transition=transition, demo=demo)
    conditions = set()
    try:
        if any(bounded(root, name).read_bytes() != value for name, value in include.items()):
            conditions.add("header-drift")
    except (OSError, PublicationError):
        conditions.add("header-drift")
    for origin in set((primary, alias)):
        def check(path, headers=None):
            return fetch(origin, "/_canary/" + path, headers or {})
        try:
            for home in ("/", "/index.html"):
                status, headers, _ = fetch(origin, home, {})
                if (status != 200 or any(not matches(headers, key, value) for key, value in TABLE["home"].items())
                        or (demo and headers.get("X-Robots-Tag") != "noindex, nofollow")):
                    conditions.add("canary")
            for name in fixtures():
                if name in DENIED or name == "folder/index.html":
                    continue
                request = {"Origin": demo[1] if demo else BOARD[0]} if name == VOICE else {}
                status, headers, _ = check(name, request)
                if (status != 200 or "Set-Cookie" in headers or "X-Frame-Options" in headers or
                        any(not matches(headers, key, value)
                            for key, value in expected(name, origin, transition=transition, demo=demo).items())):
                    conditions.add("canary")
            for name in DENIED:
                status, _, payload = check(name)
                if status not in {403, 404} or MARKER in payload:
                    conditions.add("canary")
            status, _, _ = check("entry.html", {"Host": "unlisted.example.test"})
            if status != 404:
                conditions.add("canary")
            _, headers, _ = check(VOICE, {"Origin": "null"})
            if "Access-Control-Allow-Origin" in headers:
                conditions.add("canary")
        except (OSError, HTTPException):
            conditions.add("canary")
    return conditions
