"""The Game Well at an address of its own (GAME_WELL_ORIGIN), apart from the website.

A browser keeps cookies and saved things for each address apart. So two things have to be brought over.

The teacher. The website's sign-in belongs to the website alone, and it stays there: nobody can sign in, publish or
change anything at the Well's address. The Well needs one thing from it, the GameBot of a teacher who is signed in.
Whoever comes from the website therefore brings a pass. It is signed, good for five minutes, and worth nothing but
that teacher's name and picture. The Well keeps it as a cookie of its own and asks each time whether the same sign-in
still stands on the website. Signing out there ends it here.

What a browser has saved: medals, the passport, settings. The old address, /game-well/ of the website, is a small page
now (door). It packs them (static/js/well-door.js) and goes on to the new address, where the Well unpacks them
(GameWell/world/js/core/arrive.js). Whoever opens the new address first is sent over the old one once in a while.

Should the new address be out of reach, because a school's filter does not know it yet, the old one opens the Well
itself, as it always did ("stay").

While GAME_WELL_ORIGIN is empty nothing in this file is used, and the Well lives at /game-well/ of the website.
"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import secrets

from flask import Response, current_app, g, request, session
from itsdangerous import BadData, URLSafeSerializer, URLSafeTimedSerializer
from markupsafe import Markup

from .. import config
from ..db import fetchall, fetchone, get_db
from .security import parse_iso, utcnow

PASS_HEADER = "X-Well-Pass"
PASS_SECONDS = 300
SCRIPT = Path(__file__).resolve().parents[1] / "static/js/well-door.js"
_DOORS = {"/game-well/": "index.html",
          **{"/game-well/" + name: name for name in ("index.html", "studio.html", "reward.html")}}


def at_the_well():
    """This request came in at the Well's own address."""
    return bool(config.GAME_WELL_ORIGIN) and request.environ.get(config.clean_instance.AT_THE_WELL) is True


def is_door(asked):
    """This request came in at the old address of one of the Well's pages, on the website."""
    return (bool(config.GAME_WELL_ORIGIN) and asked.path in _DOORS
            and asked.environ.get(config.clean_instance.AT_THE_WELL) is not True and asked.args.get("stay") != "1")


def home():
    """Where the Well lives: its own address, or its folder on the website. Ends in a slash."""
    return (config.GAME_WELL_ORIGIN or config.PUBLIC_BASE_URL.rstrip("/") + "/game-well") + "/"


def other_side():
    """The other of the two addresses, seen from this request. Each lets the other ask whether it can be reached."""
    if not config.GAME_WELL_ORIGIN:
        return ""
    return config.PORTAL_ORIGIN if at_the_well() else config.GAME_WELL_ORIGIN


@lru_cache(maxsize=1)
def _script():
    return SCRIPT.read_text(encoding="utf-8")


def door(card, name):
    """The page at the old address: the colour of the cloud, and a few lines that lead on at once."""
    page = _DOORS[request.path]
    query = config.clean_instance.query_of(request.environ)
    to = home() + ("" if page == "index.html" else page) + query
    nonce = secrets.token_urlsafe(18)
    # What static/js/well-door.js reads from the link. "ticket" is the signed pass, empty for a visitor.
    leads = {"to": to, "ticket": issue(g.user, session), "here": home() + "game-well/here",
             "stay": request.path + (query + "&" if query else "?") + "stay=1", "pack": "" if page == "reward.html" else "1"}
    # Without Flask's context processors: this page gives nobody a session.
    template = current_app.jinja_env.get_template("public/well-door.html")
    answer = Response(template.render(card=card, name=name, door=leads, nonce=nonce, omit_manifest=True,
                                      script=Markup(_script())), mimetype="text/html")
    answer.headers["Content-Security-Policy"] = (
        f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self'; "
        f"connect-src {config.GAME_WELL_ORIGIN}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
    return answer


def _pass():
    return URLSafeTimedSerializer(current_app.secret_key, salt="game-well-pass")


def _visit():
    return URLSafeSerializer(current_app.secret_key, salt="game-well-visit")


def _mark(sid):
    # The Well never learns the number of the sign-in itself, only this mark of it.
    return sha256(("game-well:" + sid).encode()).hexdigest()[:32]


def cookie_name():
    return "__Host-tg_well_visit" if config.SESSION_COOKIE_SECURE else "tg_well_visit"


def issue(user, sign_in):
    """A pass for the teacher who is signed in on the website, or nothing."""
    sid = sign_in.get("sid")
    if not user or not isinstance(sid, str) or not sid:
        return ""
    return _pass().dumps([int(user["id"]), _mark(sid), int(sign_in.get("auth_v") or 1)])


def _standing(record):
    """The teacher behind a pass while that very sign-in still stands: (user, seconds left), or (None, 0)."""
    if not (isinstance(record, list) and len(record) == 3 and type(record[0]) is type(record[2]) is int
            and isinstance(record[1], str)):
        return None, 0
    uid, mark, generation = record
    now, left = utcnow(), 0
    with get_db() as db:
        for row in fetchall(db, "SELECT id, expires_at FROM sessions WHERE user_id = ?", (uid,)):
            end = parse_iso(row["expires_at"])
            if end and secrets.compare_digest(_mark(row["id"]), mark):
                left = int((end - now).total_seconds())
        user = fetchone(db, "SELECT * FROM users WHERE id = ?", (uid,)) if left > 0 else None
    if (not user or user["status"] != "active" or not user["email_verified_at"]
            or int(user["auth_version"] or 1) != generation):
        return None, 0
    return dict(user), left


def visitor():
    """Who asks at the Well's address: (user or None, value and lifetime of a new cookie or None)."""
    readers = ((request.headers.get(PASS_HEADER, ""), lambda text: _pass().loads(text, max_age=PASS_SECONDS), True),
               (request.cookies.get(cookie_name(), ""), lambda text: _visit().loads(text), False))
    for text, read, fresh in readers:
        if not 0 < len(text) <= 600:
            continue
        try:
            record = read(text)
        except BadData:
            continue
        user, left = _standing(record)
        if user:
            return user, (_visit().dumps(record), left) if fresh else None
    return None, None


def remember(response, user, cookie):
    """Keep the visit as long as the sign-in on the website lasts, and forget it once that has ended."""
    kind = dict(path="/", secure=config.SESSION_COOKIE_SECURE, httponly=True, samesite="Strict")
    if cookie:
        response.set_cookie(cookie_name(), cookie[0], max_age=cookie[1], **kind)
    elif not user and request.cookies.get(cookie_name()):
        response.delete_cookie(cookie_name(), **kind)
    return response


def website_line():
    """For the head of the Well's pages at their own address: where the website is."""
    return f'  <meta name="game-well-website" content="{config.PORTAL_ORIGIN}">\n' if at_the_well() else ""


def policy(rules):
    """The Well's own rules, which let it ask whether the website can be reached. Nothing else leaves its address."""
    return rules.replace("connect-src 'self'", "connect-src 'self' " + config.PORTAL_ORIGIN, 1) if at_the_well() else rules


def robots(agents, files):
    """For its own address. Shared links keep their pictures; general search follows the website's own switch."""
    if config.CLEAN_SEARCH_INDEX:
        return "User-agent: *\nAllow: /\n"
    lines = ["User-agent: " + name for name in agents] + ["Disallow: /"]
    for page in ("/", "/studio.html", "/reward.html", *(name for name in files if not name.endswith("manifest"))):
        lines += ["Allow: " + page + "$", "Allow: " + page + "?"]
    lines += ["Allow: /placeholders/", "Allow: /share/well/", "Allow: /static/revival/assets/identity/",
              "", "User-agent: *", "Disallow: /", ""]
    return "\n".join(lines)
