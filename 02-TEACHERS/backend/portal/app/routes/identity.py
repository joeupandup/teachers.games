"""Teachers.games identity files and public, server-rendered link previews."""
from base64 import b64encode
from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.parse import quote, urlencode

from flask import Blueprint, Response, abort, current_app, g, request
from jinja2 import pass_context
from PIL import Image, ImageOps

from .. import config
from ..db import fetchone, get_db
from ..i18n import current_locale, normalize_locale
from ..services import copyright_check, well_address
from ..services.publication.control import public_game_conditions
from ..services.revival_copy import rt
from ..storage_paths import resolve_under_game, StoragePathError

bp = Blueprint("identity", __name__)
ASSETS = "revival/assets/identity/"
ROOT = Path(__file__).resolve().parents[1] / "static" / ASSETS
FILES = {
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
    "/apple-touch-icon-precomposed.png": ("apple-touch-icon.png", "image/png"),
    "/site.webmanifest": ("site.webmanifest", "application/manifest+json"),
}
LOCALES = {
    "en": "en_US", "zh-TW": "zh_TW", "zh-Hans": "zh_CN", "es": "es_ES",
    "ru": "ru_RU", "vi": "vi_VN", "th": "th_TH", "ms-MY": "ms_MY",
    "ko": "ko_KR", "ja": "ja_JP",
}
# Exact endpoints only. Never turn an arbitrary template title, report,
# authentication link, edit page or form submission into a public card.
PUBLIC_PAGES = frozenset("""
    public.home public.explore public.category_page public.game_detail public.game_play
    public.teacher_profile public.how_it_works public.about public.publish_guide public.terms
    public.privacy public.community_guidelines revival.make_game revival.make_lesson
    revival.school_it revival.collections revival.collection revival.lessons
    revival.creators revival.recipes revival.recipe ludusbench.home ludusbench.method
""".split())


# Readers for shared links get only the public routes and card assets while
# general search is off. This affects discovery only, never authorization.
PREVIEW_AGENTS = (
    "facebookexternalhit", "WhatsApp", "Twitterbot", "LinkedInBot",
    "Slackbot-LinkExpanding", "Slack-ImgProxy", "Discordbot", "TelegramBot",
    "SkypeUriPreview", "LineBot", "PagePoker",
)
_PREVIEW_UA = re.compile(r"\b(?:" + "|".join(re.escape(a) for a in PREVIEW_AGENTS) + r")\b", re.I)


def preview_read():
    """Background previews of a /play address should not count as a class playing."""
    return request.method == "HEAD" or (
        request.headers.get("Sec-Fetch-Mode") != "navigate"
        and _PREVIEW_UA.search(request.headers.get("User-Agent", "")[:1024]) is not None)


def preview_robots():
    pages = ("/", "/games", "/explore", "/about", "/how-it-works", "/publish-guide",
             "/terms", "/privacy", "/community-guidelines", "/for-creators",
             "/make-a-game", "/make-a-lesson", "/school-it", "/collections",
             "/lessons", "/recipes", "/ludusbench", "/ludusbench/how-it-works",
             "/game-well", "/game-well/", "/game-well/index.html",
             "/game-well/studio.html", "/game-well/reward.html", "/starter-quizzes/cbg-quiz/", *FILES)
    prefixes = ("/static/" + ASSETS, "/share/games/", "/share/well/", "/game-well/placeholders/",
                "/games/", "/teachers/", "/@", "/categories/", "/collections/", "/recipes/")
    lines = ["User-agent: " + name for name in PREVIEW_AGENTS]
    lines.append("Disallow: /")
    for page in pages:
        lines += ["Allow: " + page + "$", "Allow: " + page + "?"]
    lines.extend("Allow: " + prefix for prefix in prefixes)
    lines.extend(["Disallow: /games/*/", "Allow: /games/*/play$", "Allow: /games/*/play?",
                  "Disallow: /recipes/new", "Disallow: /recipes/*/edit",
                  "", "User-agent: *", "Disallow: /", ""])
    return "\n".join(lines)


def is_resource(local_path):
    return local_path in FILES or local_path.startswith(("/share/games/", "/share/well/"))


def _asset(filename):
    return config.PUBLIC_BASE_URL.rstrip("/") + "/static/" + ASSETS + filename


def _file():
    name, mimetype = FILES[request.path.removeprefix(config.BASE_PATH)]
    response = current_app.send_static_file(ASSETS + name)
    response.mimetype = mimetype
    response.headers["Cache-Control"] = "public, max-age=86400"
    return response


for url in FILES:
    bp.add_url_rule(url, "file", _file)


def share_game(db, slug):
    """Never confer staff/owner preview rights. Check again even on an image 304."""
    if not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", slug):
        return None
    clauses, args = public_game_conditions()
    clauses += ["g.slug = ?", "g.status = 'published'", "u.status = 'active'",
                copyright_check.not_quiet_sql("g"),
                "NOT EXISTS (SELECT 1 FROM game_bans b WHERE b.game_id=g.id AND b.lifted_at IS NULL)",
                "NOT EXISTS (SELECT 1 FROM game_carousel m WHERE m.game_id=g.id)"]
    return fetchone(db, """SELECT g.id, g.public_id, g.slug, g.title, g.summary, g.status,
                        g.current_version, g.thumbnail_path, g.creation_type
                    FROM games g JOIN users u ON u.id=g.owner_id WHERE """
                    + " AND ".join(clauses), (*args, slug))


def _brief(text, limit):
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[:limit-1].rstrip() + "…"


def _card(title, description, canonical, locale, *, image=None, alt=None):
    title = _brief(title, 105)
    return dict(title=title, description=_brief(description, 220), url=canonical,
                locale=LOCALES.get(locale, "en_US"), image=image or _asset("teachers-games.jpg"),
                alt=_brief(alt or "Teachers.games", 170))


@pass_context
def page_card(context):
    endpoint = request.endpoint
    if (request.method not in ("GET", "HEAD") or endpoint not in PUBLIC_PAGES
            or context.get("robots", "index,follow") != "index,follow"):
        return None
    base = config.PUBLIC_BASE_URL.rstrip("/")
    # Do not reflect Host, arbitrary filters, return URLs or tokens into shared links.
    canonical = base + quote(request.path, safe="/@")
    query = {}
    locale = current_locale()
    title = context.get("page_title") or context.get("native_title")
    description = context.get("page_description") or context.get("native_description")
    default = rt("Open the game on your shared screen. Invite the whole class to think and play.")
    image = alt = None
    if endpoint in ("public.game_detail", "public.game_play"):
        # Supplied during the route's existing DB session. In particular the
        # paper template can render while the only DB connection is in use.
        game = getattr(g, "share_game", None)
        if not game:
            return None
        slug = quote(game["slug"], safe="")
        canonical = base + "/games/" + slug
        title, description = game["title"], game["summary"] or game["title"]
        if game["creation_type"] != "paper" and game["thumbnail_path"] and game["current_version"]:
            image = base + "/share/games/" + slug + "/v" + str(game["current_version"]) + ".jpg"
            alt = title + " · Teachers.games"
    elif endpoint == "public.home":
        title, description = rt("A game for your next lesson"), default
    elif endpoint in ("public.explore", "public.category_page"):
        if request.args.get("type") == "paper":
            from ..services.paper_copy import at
            title = at("Paper & Whiteboard Activities")
            description = at("Find everything you need to run each activity right here.")
            query["type"] = "paper"
        else:
            title, description = rt("Browse games by picture"), rt("Whole-class games. Made by teachers.")
    elif endpoint == "public.teacher_profile":
        if context.get("canonical"):
            canonical = context["canonical"]
        profile = context.get("profile") or context.get("teacher")
        if not profile:
            return None
        title = profile["display_name"] or profile["username"]
        description = profile["bio"] or rt("Whole-class games. Made by teachers.")
    elif endpoint in ("ludusbench.home", "ludusbench.method"):
        image, alt = _asset("ludusbench.jpg"), "LudusBench · Teachers.games"
    elif endpoint in ("public.how_it_works", "revival.creators", "revival.collections", "revival.recipes"):
        label, detail = {
            "public.how_it_works": ("How it works", "Whole-class games. Made by teachers."),
            "revival.creators": ("For creators", "Make a game with your preferred tool, or start with a recipe."),
            "revival.collections": ("Curriculum collections", "Organise games into a curriculum you can play on the board."),
            "revival.recipes": ("Game recipes", "The prompts behind the games. Shared by teachers."),
        }[endpoint]
        title, description = rt(label), rt(detail)
    elif endpoint.startswith("public."):
        description = rt("Whole-class games. Made by teachers.")
    if not title:
        return None
    if normalize_locale(request.args.get("lang")):
        query["lang"] = locale
    if query:
        canonical += "?" + urlencode(query)
    if description == "Whole-class games for your board. Made by teachers.":
        description = rt("Whole-class games. Made by teachers.")
    headline = ("Teachers.games · " + str(title) if endpoint == "public.home"
                else str(title) + " · Teachers.games")
    return _card(headline, description or default, canonical, locale, image=image, alt=alt)


def compose(data):
    """Frame one local screenshot, preserving the whole game and dropping file metadata."""
    if not 0 < len(data) <= 8_000_000:
        raise ValueError("Unusable cover size")
    with Image.open(BytesIO(data), formats=("PNG", "WEBP", "JPEG", "GIF")) as source:
        if source.width * source.height > 12_000_000 or min(source.size) < 32 or max(source.size) > 8192:
            raise ValueError("Unusable cover dimensions")
        source.draft("RGB", (800, 450))
        thumb = ImageOps.exif_transpose(source)
        square = thumb.width <= thumb.height
        thumb = ImageOps.contain(thumb.convert("RGBA"), (450 if square else 800, 450),
                                 method=Image.Resampling.LANCZOS)
    with Image.open(ROOT / ("square-frame.jpg" if square else "game-frame.jpg")) as canvas:
        canvas.paste(thumb, (600 - thumb.width // 2, 346 - thumb.height // 2), thumb)
        for quality, sampling in ((87, 0), (81, 2), (68, 2)):
            buf = BytesIO()
            canvas.save(buf, format="JPEG", quality=quality, subsampling=sampling, optimize=True)
            if buf.tell() < 280_000:
                break
        return buf.getvalue()


@lru_cache(maxsize=24)
def _framed(stamp):
    # Cache only composed bytes, keyed by file identity, never the access decision.
    with stamp[0].open("rb") as image:
        return compose(image.read(8_000_001))


def _screenshot(game):
    from . import game_well
    path = resolve_under_game(game["thumbnail_path"], game["public_id"])
    if path.suffix.lower() not in {".jpg", ".jpeg", ".webp", ".png", ".gif"}:
        raise ValueError("Not a game image")
    # For reviewed titles that originally showed a menu, use the pinned
    # in-round capture only while both the upload and its proof still match.
    proof = game_well.reviewed(game)
    if proof and "capture" in proof:
        path = game_well._proof(game) or path
    return _framed(game_well._fingerprint(path))


@bp.get("/share/games/<slug>/v<int:version>.jpg")
def game_image(slug, version):
    with get_db() as db:
        row = share_game(db, slug)
    if not row or row["current_version"] != version or row["creation_type"] == "paper":
        abort(404)
    try:
        data = _screenshot(row) if row["thumbnail_path"] else None
    except (OSError, StoragePathError, TypeError, ValueError, SyntaxError, Image.DecompressionBombError):
        data = None
    response = Response(data or (ROOT / "teachers-games.jpg").read_bytes(), mimetype="image/jpeg")
    response.headers["Cache-Control"] = "private, no-cache, must-revalidate"
    response.add_etag()
    return response.make_conditional(request)


# The Well is served as a static HTML shell, before the 3D client loads.
# Use only its explicit supported language and classroom stops, never cookies.
WELL_TEXT = {
    "en": "Explore a 3D world, meet the lobby dragon and step through colourful windows to play games made by teachers.",
    "zh-TW": "探索 3D 世界，和大廳裡的小龍打招呼，穿過彩色窗戶，玩老師設計的遊戲。",
    "zh-Hans": "探索 3D 世界，和大厅里的小龙打招呼，穿过彩色窗户，玩老师设计的游戏。",
    "es": "Explora un mundo en 3D, conoce al dragón del vestíbulo y atraviesa ventanas de colores para jugar a juegos creados por docentes.",
    "ru": "Исследуйте трёхмерный мир, познакомьтесь с драконом в холле и шагните сквозь витражи в игры, созданные учителями.",
    "vi": "Khám phá thế giới 3D, gặp chú rồng ở sảnh và bước qua những ô cửa đầy màu sắc để chơi các trò chơi do giáo viên tạo ra.",
    "th": "สำรวจโลก 3 มิติ ทักทายมังกรที่โถงต้อนรับ แล้วก้าวผ่านหน้าต่างสีสันสดใสไปเล่นเกมที่คุณครูสร้างขึ้น",
    "ms-MY": "Terokai dunia 3D, temui naga di lobi dan lalui tingkap berwarna-warni untuk bermain permainan ciptaan guru.",
    "ko": "3D 세계를 탐험하고 로비에서 용을 만나 보세요. 알록달록한 창문을 지나 선생님들이 만든 게임을 즐겨 보세요.",
    "ja": "3Dの世界を探検し、ロビーのドラゴンに会いに行こう。色とりどりの窓の向こうには、先生たちが作ったゲームが待っています。",
}
@lru_cache(maxsize=1)
def _well_titles():
    # Generated from the same public translations and approved placeholder list
    # as the 3D client. No lesson content or arbitrary parameters are included.
    return json.loads((ROOT / "well-titles.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=16)
def _felt_card(data):
    return compose(data)


@bp.get("/share/well/<slug>.jpg")
def well_image(slug):
    from . import game_well
    if slug not in _well_titles()["games"]:
        abort(404)
    name = "assets/placeholders/" + slug + ".webp"
    try:
        if name in game_well.BUILT:
            data = _felt_card(game_well.BUILT[name])
        else:
            source = game_well._load(game_well.WEB, name)
            data = _framed(game_well._fingerprint(source))
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        data = (ROOT / "game-well.jpg").read_bytes()
    response = Response(data, mimetype="image/jpeg")
    response.headers["Cache-Control"] = "public, max-age=3600"
    response.add_etag()
    return response.make_conditional(request)


def _well_lesson(titles, query):
    if request.args.get("mode") == "list":
        query["mode"] = "list"
    stop = request.args.get("at", "")
    if stop == "keeper":
        query["at"] = stop
    if not stop.startswith("place:"):
        return None
    place = titles.get(stop.replace(":", ".") + ".name")
    if not place:
        return None
    query["at"] = stop
    # The films and games of a room. GameWell/tooling/rooms.mjs writes their names into the same file.
    room = _well_titles().get("rooms", {}).get(stop.removeprefix("place:"))
    activity = request.args.get("activity", "")
    if room and room + "." + activity in titles:
        query["activity"] = activity
        chapter = request.args.get("chapter", "")
        if re.fullmatch(r"[1-9]", chapter):
            query["chapter"] = chapter
        return titles[room + "." + activity]
    return place


@lru_cache(maxsize=1)
def inline_icon():
    return "data:image/png;base64," + b64encode((ROOT / "favicon-32.png").read_bytes()).decode("ascii")


def well_card(name):
    """The card of one of the Well's pages, and what the Well is called in the language of the address."""
    sandbox = name.startswith("placeholders/")
    lang = normalize_locale(request.args.get("lang"))
    locale = lang or "en"
    catalog = _well_titles()
    titles = catalog["titles"][locale]
    label, detail = titles["app.name"], WELL_TEXT[locale]
    base = config.PUBLIC_BASE_URL.rstrip("/")
    canonical = well_address.home() + ("" if name == "index.html" else name)
    query = {"lang": lang} if lang else {}
    image = _asset("game-well" + ("" if locale == "en" else "-" + locale) + ".jpg")
    subject = None
    if name == "index.html":
        subject = _well_lesson(titles, query)
    elif name == "studio.html":
        subject = titles["studio.name"]
    elif name == "reward.html":
        subject = "Bookpad"
    elif sandbox:
        slug = Path(name).stem
        if slug in catalog["games"]:
            subject, detail = catalog["games"][slug]
            image = base + "/share/well/" + slug + ".jpg"
        else:  # the three small games of a room share one page
            subject = titles.get("place." + slug.removeprefix("room-") + ".name")
    title = subject + " · " + label if subject else label
    if query:
        canonical += "?" + urlencode(query, safe=":")
    card = _card(title + " · Teachers.games", detail, canonical, locale, image=image,
                 alt=(subject if sandbox and subject else label) + " · Teachers.games")
    return dict(card, lang=locale), label


def well_head(name, raw):
    card, _ = well_card(name)
    # Render without Flask context processors so the public shell stays session-free.
    template = current_app.jinja_env.get_template("revival/_identity.html")
    # The website's app manifest starts the website. The Well at its own address is not a part of it.
    head = template.render(card=card, inline_icon=inline_icon() if name.startswith("placeholders/") else "",
                           omit_manifest=well_address.at_the_well()).encode()
    head = well_address.website_line().encode() + head
    old_icon = b'<link rel="icon" href="assets/brand/teachers-games-book.svg">'
    if old_icon in raw[:2048]:
        return raw.replace(old_icon, head, 1)
    return raw.replace(b"</title>", b"</title>\n" + head, 1)


def starter_head():
    # Only the hosted Teachers.games page gets these extra tags. Its strict
    # policy permits same-site images and forbids loading a web app manifest.
    page = config.PUBLIC_BASE_URL.rstrip("/") + "/starter-quizzes/cbg-quiz/"
    card = _card("CBG Quiz · Teachers.games", rt("Whole-class games. Made by teachers."),
                 page, current_locale())
    return current_app.jinja_env.get_template("revival/_identity.html").render(
        card=card, omit_manifest=True).encode()


def install(app, prefix):
    app.register_blueprint(bp, name_prefix="discovery", url_prefix=prefix)
    app.jinja_env.globals["page_card"] = page_card
    app.extensions["teachers_well_head"] = well_head
    app.extensions["teachers_well_card"] = well_card
    app.extensions["teachers_starter_head"] = starter_head
