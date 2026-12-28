"""Game Well 1.0.13. Public games only. No portal credentials enter the classroom player."""
from functools import lru_cache
import gzip
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re
import time

from datetime import timedelta

from flask import Blueprint, Response, abort, current_app, g, jsonify, redirect, request, send_file
from PIL import Image, ImageOps

from ..i18n import LOCALES
from ..db import fetchall, fetchone, get_db
from ..services import (automatic_screenshots, avatars, catalogue, creations, game_revisions, link_review, stars,
                        well_address, well_rooms)
from ..services.csrf import ensure_csrf_token
from ..services.rate_limit import check_rate_limit
from ..services.security import iso, utcnow
from ..storage_paths import resolve_under_game, StoragePathError

bp = Blueprint("game_well", __name__, url_prefix="/game-well")
opens = Blueprint("game_well_opens", __name__)
ROOT = Path(__file__).resolve().parents[2] / "game-well"
WEB = Path(os.environ.get("TEACHERS_GAME_WELL_WEB", ROOT / "web")).resolve()
EXTRA = Path(os.environ.get("TEACHERS_GAME_WELL_EXTRA", ROOT)).resolve()
SLUG = re.compile(r"[a-zA-Z0-9_-]{1,160}")
NEW_FOR = timedelta(days=7)  # A game wears its "new" sticker this long after it was first published.
POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
          "img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self' blob:; "
          "frame-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; "
          "form-action 'none'; frame-ancestors 'none'")
# The temporary games are pages of our own build (GameWell/tooling/placeholders): the
# boards, the small games of the rooms and games that were sent for a window. Each is
# complete in itself. The page and a board in it have opaque sandbox origins: they
# reach no account, no cookie and no other address.
TEMPORARY = re.compile(r"placeholders/[a-z0-9][a-z0-9-]{0,80}\.html")
BOARD_POLICY = ("sandbox allow-scripts allow-forms; default-src 'none'; script-src 'unsafe-inline'; "
                "style-src 'unsafe-inline'; font-src data:; img-src data: blob:; media-src data: blob:; "
                "connect-src 'none'; frame-src about:; object-src 'none'; base-uri 'none'; "
                "form-action 'none'; frame-ancestors 'self'")
# Manually reviewed existing public screenshots. A new revision or changed cover
# must qualify again. For two menu screens, the second digest pins a capture of
# the actual round 2.7 s after Start. Original uploads and public covers stay intact.
REVIEWED = {
    # Existing teacher screenshots, pinned to one version. This grants no
    # copyright or publication clearance. Those checks run on every request.
    (3, "game", 1): {"sha256": "c70e276e1e570f67ffb03c7ee0b169f56caa2865ceff2939649542602c18a3dc"},
    (11, "game-2", 1): {"sha256": "d7f71c6ab0a053bfb6f2249a631c5534d27be613b9f30699deaa8a91c57cefb8"},
    (13, "game-4", 1): {"sha256": "17574e4a7cdb1c329fa221fb8c0b0447c5db92c8f366b080ddba97f9ea7cafc5"},
    (23, "spelling-safari", 1): {"sha256": "804c4a5997219be192680146b160dba86f53ef2176b2b85cd80bc0eb3ba57575",
        "link_sha256": "7da72dbce490b56d81dc12f1ef73f8de935fdadc9ebe92c4641ac41c0b1acb64"},
    (24, "balloon-pop-party", 1): {"sha256": "0e06e8a96cc5fbfa3866ef0ccb6b6181db593bc0b2579ae89d4f5033780d303a",
        "link_sha256": "738242ec14ad170fc5c5574545caa7710f09c5b25e1e251b45676597229977c2"},
    (25, "smart-pet-care-pip", 1): {"sha256": "fecc6c4085a05c1647508f09965e6b7151753e681d1ad85bab92a16490362257",
        "link_sha256": "657fa5adeb1361da036da81af4f2b427b6ee2124f28e1baf94a5a5c5d0556bc2"},
    (26, "math-biker", 1): {"sha256": "fe58684fa5a4dadef6bbfe4e1b03bc5abe14279e2f1af88954621e1d8d943c8d",
        "link_sha256": "dda5cb6baee5eefad759ed63ce895015d95cad9f681810747a03aa8fbcb53bf9"},
    (27, "galactic-word-explorer", 1): {"sha256": "ecfbae99dc47eee4184ee4b4e2eaeadff93f08dc57905f4ca3d50b56223db9b8",
        "link_sha256": "de463abbd7f68b384652f597eb9c44a0614dcfef1ab981ffacf6356bd5783160"},
    (28, "big-and-small-animal-picnic", 1): {"sha256": "4d011bef32781392b99d8591bd31cfdec5cad6dca484b686c060fdd0b9d3d683",
        "link_sha256": "45f0d1163cc969665623afcad8c2b4b206c2a4cacaf7b4f891a004e2a36f22d9"},
    (2, "taipei-dash", 1): {"sha256": "855bf95e762086c7f239924576462a6c0caca2ea9e9874f0e15f519cac934411"},
    (4, "on-the-move", 1): {"sha256": "47b8a2ac84b089784092de8a0f3ef01691fdb55b677728add86f9205e1211fb0"},
    (9, "drop-an-e", 1): {"sha256": "64b9dda1abd2437f3a2883c60639e4803274d94e7051511c3d59ed4d75eece17"},
    (14, "our-emotions", 1): {"sha256": "e2247cc49883108e7359353c4408cc32fb192c07bf580eea83a5270f194b2ee5"},
    (15, "belter-noun-or-verb-skelter", 1): {"sha256": "709f98fca80f8358a0b289e0239d499ef343c0be0ad25eec9e6822b76c837ca1",
        "capture": "15-v1.jpg", "capture_sha256": "ca86348982dcc451c2494c3738b335e3d99bd8a7117069e84745c06502829cc4"},
    (16, "weather-and-date-chart", 1): {"sha256": "14dfb6c78ea9ff15d271db01e55de58bfff1cfac5bf71483850a86d09c1c3cc9",
        "capture": "16-v1.jpg", "capture_sha256": "903578ebcc4096cc1b0763de0231a1399e8dc172848ac4aa21fff2dd3e461bf7"},
    (17, "am-is-are-all-stars", 1): {"sha256": "4b9aeb1ae0679dad4270698fc794961fb4e9d5899f7084fe03d0ee62ddc832f2"},
    (18, "world-quest-retro-8-bit-nationality-clash", 1): {"sha256": "6fd5e0e5e23145ff95d83cddff87136dd30416a6b103978bb2aab17715b1adfd"},
    (19, "storybook-sequence-library", 1): {"sha256": "f95dd384ebf8a9ed1fa5914c1a1f720c76f026ef55f0867f6f8dcbf974988143"},
    (20, "mega-bubble-phonics", 1): {"sha256": "67ae46d000cf49d2d4304202d95e7d700c2b0b4794674cadda79227eec316550"},
    (21, "what-are-they-wearing", 1): {"sha256": "ca24db11f49519d263305288c8d9718445f5a94f316ce4d8c94b945c4ef06a72"},
}


def reviewed(row):
    return REVIEWED.get((row["id"], row["slug"], row["current_version"]))


def _fingerprint(path):
    st = path.stat()
    if path.is_symlink() or not path.is_file() or not 0 < st.st_size <= 8_000_000:
        raise ValueError("No usable screenshot")
    return path, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@lru_cache(maxsize=256)
def _sha(key):
    return hashlib.sha256(key[0].read_bytes()).hexdigest()


def _proof(game):
    try:
        proof = automatic_screenshots.gameplay_receipt(game)
        if proof:
            path, expected = proof
            if _sha(_fingerprint(path)) == expected:
                return path
        image = resolve_under_game(game["thumbnail_path"], game["public_id"])
        stamp = _fingerprint(image)
        item = reviewed(game)
        linked = game.get("external_url")
        if item and _sha(stamp) == item["sha256"]:
            if linked and item.get("link_sha256") != hashlib.sha256(linked.encode()).hexdigest():
                return None
            if not linked and "link_sha256" in item:
                return None
            if "capture" in item:
                image = EXTRA / "verified" / item["capture"]
                if _sha(_fingerprint(image)) != item["capture_sha256"]:
                    return None
            return image
        if game.get("approved_cover") and cover_identity(game) == game["approved_cover"]:
            return image
    except (StoragePathError, OSError, TypeError, ValueError, Image.DecompressionBombError):
        pass
    return None


def cover_identity(game):
    """Staff may verify a real screenshot when a provider blocks anonymous play."""
    if not game["thumbnail_path"] or automatic_screenshots.auto_version(game["thumbnail_path"]):
        return None
    path = resolve_under_game(game["thumbnail_path"], game["public_id"])
    values = (game["public_id"], str(game["owner_id"]), str(game["current_version"]),
              game["runtime_type"], game["external_url"] or "", _sha(_fingerprint(path)))
    return hashlib.sha256("\0".join(values).encode()).digest()


def cover_review(db, game):
    """Admin fallback for an uploaded picture when a game cannot be auto-played."""
    if (game["status"] != "published" or game["creation_type"] not in ("game", "quiz")
            or not game["thumbnail_path"] or game.get("in_carousel") or game.get("banned")):
        return None
    try:
        identity = cover_identity(game)
        if not identity:
            return None
        previous = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?",
                            ("well-cover:" + str(game["id"]),))
        approved = bool(previous and previous["value_bytes"] == identity)
        if not approved:
            row = game_revisions.attach(db, [game])[0]
            if _proof(row):
                return None
            path = resolve_under_game(game["thumbnail_path"], game["public_id"])
            with Image.open(BytesIO(_render(_fingerprint(path), 768))) as pic:
                if min(pic.size) < 100:
                    return None
                automatic_screenshots.check_usable(pic.convert("RGB"))
        return {"stamp": identity.hex(), "approved": approved}
    except (StoragePathError, OSError, ValueError, TypeError, Image.DecompressionBombError):
        return None


def eligible(slug=None):
    # Publication, kill switches, copyright and access apply to the manifest,
    # individual pictures, play and ranking. A reviewed image cannot override them.
    where, args = catalogue.conditions({})
    tables, conditions = where.split(" WHERE ", 1)
    where = tables + """ JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
        WHERE """ + conditions + """ AND u.status='active' AND u.email_verified_at IS NOT NULL
        AND g.creation_type IN ('game','quiz')
        AND g.thumbnail_path IS NOT NULL AND g.thumbnail_path <> ''
        AND NOT EXISTS (SELECT 1 FROM game_carousel c WHERE c.game_id=g.id)
        AND NOT EXISTS (SELECT 1 FROM game_bans b WHERE b.game_id=g.id AND b.lifted_at IS NULL)
        AND ((v.runtime_type='hosted' AND COALESCE(v.external_url,'')=''
              AND v.html_path IS NOT NULL AND v.html_path<>'')
             OR (v.runtime_type IN ('external_launch','external_embed') AND v.external_url<>''))"""
    if slug is not None:
        where += " AND g.slug=?"
        args.append(slug)
    with get_db() as db:
        rows = fetchall(db, """SELECT g.id, g.slug, g.public_id, g.status, g.title, g.summary, g.age_band,
            g.current_version, g.play_count, g.language_focus, g.learning_objective, u.display_name,
            u.username, g.owner_id, g.creation_type, g.published_at, g.thumbnail_path, v.runtime_type, v.external_url,
            v.id AS version_id """ + where + " ORDER BY g.play_count DESC, g.published_at DESC, g.id DESC", args)
        games = well_rooms.attach(db, game_revisions.attach(db, rows))
        pending = link_review.pending_game_ids(db, games)
        approvals = {}
        for start in range(0, len(games), 300):
            keys = ["well-cover:" + str(g["id"]) for g in games[start:start+300]]
            params = ",".join("?" for _ in keys)
            approvals.update({r["state_key"]: r["value_bytes"] for r in fetchall(db,
                f"SELECT state_key,value_bytes FROM publication_state WHERE state_key IN ({params})", keys)})
        for game in games:
            game["approved_cover"] = approvals.get("well-cover:" + str(game["id"]))
            external = creations.external_runtime(game)
            if external and (not external["url"] or game["id"] in pending):
                game["unapproved"] = True
            game["external"] = external
    for game in games:
        if game.get("unapproved") or not SLUG.fullmatch(game["slug"]) or (slug and slug != game["slug"]):
            continue
        picture = _proof(game)
        if picture:
            yield dict(game, picture=picture)


_WINDOWS = {"until": 0.0, "slugs": frozenset()}


def windows():
    """Slugs of the games that have a window in the Well.

    The cards of every list ask for it. The answer is kept for a few seconds, and longer when a large library
    makes it slow to find, so that it never takes more than a small part of the server's time. A problem here
    must not take a list of games down with it: the cards then simply have no way into the Well.
    """
    now = time.monotonic()
    if now >= _WINDOWS["until"]:
        _WINDOWS["until"] = now + 60  # Meanwhile the others keep the previous answer.
        try:
            _WINDOWS["slugs"] = frozenset(game["slug"] for game in eligible())
            done = time.monotonic()
            _WINDOWS["until"] = done + min(60, max(3, 40 * (done - now)))
        except Exception:
            current_app.logger.exception("The windows of the Game Well could not be looked up")
    return _WINDOWS["slugs"]


def _item(slug):
    if not SLUG.fullmatch(slug):
        abort(404)
    game = next(iter(eligible(slug)), None)
    if not game:
        abort(404)
    return game


def _public_card(row):
    fields = ("slug", "title", "summary", "display_name", "username", "age_band", "language_focus", "learning_objective")
    card = {k: row.get(k) or "" for k in fields}
    root = "/game-well/picture/{}/{}".format(row["slug"], row["current_version"])
    card.update(play_count=max(0, int(row.get("play_count") or 0)), current_version=row["current_version"],
                url="/games/" + row["slug"], thumbnail=root, thumbnail_small=root+"?size=small",
                external=_away(row), members_only=False, creation_type=row.get("creation_type", "game"))
    # The room the game calls home, other rooms whose topic it shares, and the subjects its teacher ticked.
    card.update(place=row["place"], visits=row["visits"], categories=row["categories"])
    if _is_new(row):
        card["new"] = True
    image = row["picture"]
    card["image_key"] = (hashlib.sha256(image).hexdigest() if isinstance(image, bytes)
                         else _sha(_fingerprint(image)))[:16]
    if row.get("external"):
        card["provider"] = row["external"]["provider"]
        if card["external"]:
            card["well_launch"] = "/game-well/launch/{}/{}".format(row["slug"], row["current_version"])
        else:
            card["inside"] = True
    return card


def _away(row):
    """A game of another website that opens in a new tab. One that plays inside opens in the Well's own game window."""
    return bool(row.get("external")) and not row["external"].get("inside")


def _is_new(game):
    return (game["published_at"] or "") > iso(utcnow() - NEW_FOR)


def arrival(game):
    """How far one game is on its way into the Well, for its own teacher.

    "here": it is in its window now. "picture": only the picture of play is missing ("picture" says how that
    is going). "review": staff look at it first. "private": it is not published. "elsewhere": this kind of
    creation has no window.
    """
    here = game["status"] == "published" and bool(next(iter(eligible(game["slug"])), None))
    with get_db() as db:
        home = well_rooms.home(db, game["id"]) or {
            "room": well_rooms.attach(db, [dict(game)])[0]["place"], "chosen": False}
        result = {**home, "url": "/game-well/?at=door:" + game["slug"]}
        if here:
            return {**result, "step": "here", "new": _is_new(game), "picture_url":
                    "/game-well/picture/{}/{}".format(game["slug"], game["current_version"])}
        if game["creation_type"] not in ("game", "quiz") or fetchone(
                db, "SELECT game_id FROM game_carousel WHERE game_id=?", (game["id"],)):
            return {**result, "step": "elsewhere"}
        if game["status"] in ("draft", "unpublished", "archived"):
            return {**result, "step": "private"}
        if game["status"] != "published" or link_review.needs_review(db, game["id"]):
            return {**result, "step": "review"}
    state = automatic_screenshots.status(game)["state"]
    if state in ("ready", "paused"):
        state = "check"  # A saved picture that the Well does not show yet needs a look by staff.
    elif state == "queued" and automatic_screenshots.trying_again(game):
        state = "again"
    return {**result, "step": "picture", "picture": state}


@bp.get("/catalogue")
def library():
    query = request.args.get("q", "")[:180].casefold().split()
    page = max(1, request.args.get("page", 1, type=int))
    cards = []
    for row in eligible():
        card = _public_card(row)
        words = ("@" + card["username"] + " " + " ".join(str(card[k]) for k in
                 ("title", "display_name", "summary", "language_focus", "learning_objective"))).casefold()
        if all(q in words for q in query):
            cards.append(card)
    if request.args.get("view") == "well":
        # One coherent snapshot even if several games are published while loading.
        # Only metadata travels here. The 3D scene requests pictures for its own room.
        res = jsonify(page=1, pages=1, total=len(cards), games=cards)
        res.vary.add("Accept-Encoding")
        if len(res.get_data()) > 1024 and request.accept_encodings["gzip"] > 0:
            res.set_data(gzip.compress(res.get_data(), compresslevel=4, mtime=0))
            res.headers["Content-Encoding"] = "gzip"
        res.headers["Cache-Control"] = "private, no-cache, must-revalidate"
        res.add_etag()
        return res.make_conditional(request)
    size, start = 24, (page-1)*24
    res = jsonify(page=page, pages=max(1, (len(cards)+size-1)//size), total=len(cards),
                  games=cards[start:start+size])
    res.headers["Cache-Control"] = "no-store"
    return res


@lru_cache(maxsize=96)
def _render(source, width):
    # Trusted, version-checked gameplay stills only. Do not send camera metadata.
    stream = BytesIO(source) if isinstance(source, bytes) else source[0]
    with Image.open(stream) as pic:
        if pic.width*pic.height > 16000000 or getattr(pic, "n_frames", 1) != 1:
            raise ValueError("Invalid picture")
        pic = ImageOps.exif_transpose(pic).convert("RGB")
        pic.thumbnail((width, width), Image.Resampling.LANCZOS)
        out = BytesIO()
        pic.save(out, format="WEBP", quality=82, method=3)
        return out.getvalue()


@bp.get("/picture/<slug>/<int:version>")
def picture(slug, version):
    row = _item(slug)
    if version != row["current_version"]:
        abort(404)
    source = row["picture"]
    try:
        key = source if isinstance(source, bytes) else _fingerprint(source)
        data = _render(key, 256 if request.args.get("size") == "small" else 768)
    except (ValueError, OSError, Image.DecompressionBombError):
        abort(404)
    response = Response(data, mimetype="image/webp")
    response.headers["Cache-Control"] = "private, no-cache, must-revalidate"
    response.set_etag(hashlib.sha256(data).hexdigest())
    return response.make_conditional(request)


@bp.get("/play-frame/<slug>")
def launch(slug):
    # Recheck on click, including quarantine or an edit since the room loaded.
    row = _item(slug)
    if _away(row):
        abort(404)
    response = redirect(("/games/{}/inside" if row.get("external") else "/play-frame/{}").format(row["slug"]), 302)
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.get("/launch/<slug>/<int:version>")
def external_launch(slug, version):
    # The destination is always the current reviewed version, never a parameter.
    row = _item(slug)
    external = row.get("external")
    if version != row["current_version"] or not external or not external["url"]:
        abort(404)
    response = redirect(external["url"], 302)
    # Response-only marker, never derived from a query parameter or Host header.
    response.well_destination = external["url"]
    response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                             "X-Robots-Tag": "noindex, nofollow"})
    return response


# Only the trusted parent calls this pair after frame load or an explicit linked play.
# Keep these under /api. The shell, screenshots and game frames stay stateless.
@opens.get("/token")
def open_token():
    if request.headers.get("X-Game-Well") != "1":
        abort(400)
    res = jsonify(csrf=ensure_csrf_token())
    res.headers["Cache-Control"] = "private, no-store"
    return res


@opens.get("/teacher")
def signed_in_teacher():
    """For the GameBot of whoever is signed in: their name and the picture their profile shows, and nothing else.

    A game cannot ask. Its frame has an origin of its own, and no other origin may send this header. A visitor
    without an account is given no session for asking (load_user_and_csrf in factory.py).
    """
    if request.headers.get("X-Game-Well") != "1":
        abort(400)
    # At the Well's own address nobody is signed in. A pass from the website says whose GameBot it is.
    apart = well_address.at_the_well()
    user, cookie = well_address.visitor() if apart else (g.user, None)
    teacher = None
    if user:
        teacher = {"name": user.get("display_name") or user["username"]}
        if avatars.PHOTO_NAME.fullmatch(user.get("avatar_path") or ""):
            teacher["picture"] = avatars.avatar_url(user)
        else:
            teacher["character"] = avatars.selected_avatar(user)
    res = jsonify(teacher=teacher)
    res.headers["Cache-Control"] = "private, no-store"
    return well_address.remember(res, user, cookie) if apart else res


@opens.post("/open/<slug>")
def record_open(slug):
    # The portal validates X-CSRF-Token before calling this handler. A game may
    # have been replaced, hidden or quarantined since the parent fetched it.
    game = _item(slug)
    if request.form.get("version", type=int) != game["current_version"]:
        abort(404)
    # Share the 2D player’s per-browser, per-game day. Get the rate-limit
    # connection only once _item has released the catalogue connection.
    who = stars.session_rater(create=True)
    allowed, _ = check_rate_limit("play_open", key=f"{game['id']}:{who}", limit=10000,
                                  key_limit=1, window_seconds=86400)
    count = game["play_count"]
    if allowed:
        with get_db() as db:
            match = (game["id"], game["current_version"])
            db.execute("""UPDATE games SET play_count=play_count+1
                          WHERE id=? AND current_version=? AND status='published'""", match)
            current = fetchone(db, """SELECT play_count FROM games
                                       WHERE id=? AND current_version=? AND status='published'""", match)
            if current is None:
                abort(404)
            count = current["play_count"]
    res = jsonify(play_count=max(0, int(count or 0)))
    res.headers["Cache-Control"] = "private, no-store"
    return res


@bp.get("/portal-config.json")
def settings():
    res = jsonify(bundledSamples=False, demo=False, apiBase="", playBase="/game-well", historyPath="")
    res.headers["Cache-Control"] = "no-store"
    return res


TYPES = {".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".txt": "text/plain",
         ".svg": "image/svg+xml", ".webp": "image/webp", ".woff2": "font/woff2",
         ".glb": "model/gltf-binary", ".mp3": "audio/mpeg", ".html": "text/html"}
# Compiled once for the local preview. Production serves the exact same bytes
# straight from the release and needs neither Node nor the editable world.
BUILT = {}
BRAND = Path(__file__).resolve().parents[1] / "static/revival/assets"
MARKS = {"assets/brand/game-well" + ("" if code == "en" else "-" + code) + ".svg" for code in LOCALES}
TEXT = {".html", ".json", ".js", ".svg", ".css", ".txt"}


@lru_cache(maxsize=160)
def _text(stamp, compress):
    data = stamp[0].read_bytes()
    if compress:
        data = gzip.compress(data, compresslevel=5, mtime=0)
    return data, hashlib.sha256(data).hexdigest()


def _load(root, name):
    file = root / name
    if file.resolve() != file or not file.is_relative_to(root):
        abort(404)
    return file


@bp.get("/")
def home():
    return resource("index.html")


@bp.get("/here")
def here():
    """Can this address be reached? The website and the Well ask each other before they send a visitor over."""
    if not well_address.other_side():
        abort(404)
    return Response(status=204, headers={"Access-Control-Allow-Origin": well_address.other_side()})


@bp.get("/<path:name>")
def resource(name):
    # No dev tools, private captures, original archives, fixture catalogues or sample games.
    pages = {"index.html", "studio.html", "reward.html"}
    if name in pages and well_address.is_door(request):
        return well_address.door(*current_app.extensions["teachers_well_card"](name))
    temporary = bool(TEMPORARY.fullmatch(name))
    if name not in pages | {"music.js"} and not temporary and not re.fullmatch(
            r"(assets|js|css|vendor)/[a-zA-Z0-9_-][a-zA-Z0-9_./-]*", name):
        abort(404)
    if any(not part or part.startswith(".") for part in name.split("/")):
        abort(404)
    suffix = Path(name).suffix
    kind = TYPES.get(suffix)
    if name == "vendor/three/LICENSE":
        kind = "text/plain"
    if not kind or (suffix == ".html" and name not in pages and not temporary):
        abort(404)
    try:
        if name in MARKS:
            file = _load(BRAND, Path(name).name)
        elif name in BUILT:
            file = None
        else:
            if BUILT and not name.startswith(("assets/", "vendor/")):
                abort(404)
            file = _load(WEB, name)
        if suffix in TEXT:
            # Negotiate only existing representations. A cached gzip response
            # must never validate the ETag of an uncompressed or Brotli file.
            br = name + ".br"
            head = current_app.extensions.get("teachers_well_head") if suffix == ".html" else None
            # HTML with a localized preview must never serve the original prebuilt .br.
            has_br = not head and (br in BUILT if file is None else (file.parent / (file.name + ".br")).is_file())
            encoding = request.accept_encodings.best_match(
                ["br", "gzip", "identity"] if has_br else ["gzip", "identity"])
            if file is None or head:
                if head:
                    data = head(name, BUILT[name] if file is None else _text(_fingerprint(file), False)[0])
                else:
                    data = BUILT[br if encoding == "br" else name]
                if encoding == "gzip":
                    data = gzip.compress(data, compresslevel=5, mtime=0)
                etag = hashlib.sha256(data).hexdigest()
            else:
                if encoding == "br":
                    file = _load(WEB, br)
                data, etag = _text(_fingerprint(file), encoding == "gzip")
            res = Response(data, mimetype=kind)
            res.headers["Vary"] = "Accept-Encoding"
            if encoding in {"br", "gzip"}:
                res.headers["Content-Encoding"] = encoding
            res.set_etag(etag)
            res.make_conditional(request)
        elif file is None:
            res = send_file(BytesIO(BUILT[name]), mimetype=kind, conditional=True,
                            etag=hashlib.sha256(BUILT[name]).hexdigest())
        else:
            res = send_file(file, mimetype=kind, conditional=True)
    except (ValueError, RuntimeError, OSError):
        abort(404)
    res.headers["Content-Security-Policy"] = BOARD_POLICY if temporary else well_address.policy(POLICY)
    if name.startswith("js/packed/"):
        res.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif name.startswith("assets/"):
        res.headers["Cache-Control"] = "public, max-age=86400"
    else:
        res.headers["Cache-Control"] = "no-cache"
    return res
