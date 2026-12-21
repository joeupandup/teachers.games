"""Game Well 1.0.13. Public games only. No portal credentials enter the classroom player."""
from functools import lru_cache
import gzip
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re

from flask import Blueprint, Response, abort, current_app, jsonify, redirect, request, send_file
from PIL import Image, ImageOps

from ..i18n import LOCALES
from ..db import fetchall, fetchone, get_db
from ..services import automatic_screenshots, catalogue, stars
from ..services.csrf import ensure_csrf_token
from ..services.rate_limit import check_rate_limit
from ..storage_paths import resolve_under_game, StoragePathError

bp = Blueprint("game_well", __name__, url_prefix="/game-well")
opens = Blueprint("game_well_opens", __name__)
ROOT = Path(__file__).resolve().parents[2] / "game-well"
WEB = Path(os.environ.get("TEACHERS_GAME_WELL_WEB", ROOT / "web")).resolve()
EXTRA = Path(os.environ.get("TEACHERS_GAME_WELL_EXTRA", ROOT)).resolve()
SLUG = re.compile(r"[a-zA-Z0-9_-]{1,160}")
POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
          "img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self' blob:; "
          "frame-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; "
          "form-action 'none'; frame-ancestors 'none'")
# Only the reviewed, self-contained owner games may run under this policy.
# Both the enclosing page and its srcdoc board have opaque sandbox origins.
PLACEHOLDERS = frozenset("placeholders/" + slug + ".html" for slug in """
    feed-the-monster volcano-rumble rocket-rally
    dino-egg-hatch garden-grower train-builder hot-air-balloon ice-cream-wobble
    penguin-slide falling-stars shark-alarm colour-cauldron
    robot-says flashlight-hide-and-seek vet-clinic laundry-day
""".split())
BOARD_POLICY = ("sandbox allow-scripts allow-forms; default-src 'none'; script-src 'unsafe-inline'; "
                "style-src 'unsafe-inline'; font-src data:; img-src data: blob:; media-src data: blob:; "
                "connect-src 'none'; frame-src about:; object-src 'none'; base-uri 'none'; "
                "form-action 'none'; frame-ancestors 'self'")
# Manually reviewed existing public screenshots. A new revision or changed cover
# must qualify again. For two menu screens, the second digest pins a capture of
# the actual round 2.7 s after Start. Original uploads and public covers stay intact.
REVIEWED = {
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
        image = resolve_under_game(game["thumbnail_path"], game["public_id"])
        stamp = _fingerprint(image)
        item = reviewed(game)
        if item and _sha(stamp) == item["sha256"]:
            if "capture" in item:
                image = EXTRA / "verified" / item["capture"]
                if _sha(_fingerprint(image)) != item["capture_sha256"]:
                    return None
            return image
        # Some releases support signed automated gameplay proofs. On earlier
        # releases only individually reviewed, pinned images are eligible.
        verify = getattr(automatic_screenshots, "verified_gameplay", None)
        if verify and verify(game):
            return image
    except (StoragePathError, OSError, TypeError, ValueError, Image.DecompressionBombError):
        pass
    return None


def eligible(slug=None):
    # Use exactly the public library's publication and copyright restrictions.
    # A direct play address alone never makes a title discoverable.
    where, args = catalogue.conditions({"type": "game"})
    where += """ AND u.status='active' AND u.email_verified_at IS NOT NULL
        AND g.thumbnail_path IS NOT NULL AND g.thumbnail_path <> ''
        AND NOT EXISTS (SELECT 1 FROM game_carousel c WHERE c.game_id=g.id)
        AND NOT EXISTS (SELECT 1 FROM game_bans b WHERE b.game_id=g.id AND b.lifted_at IS NULL)
        AND EXISTS (SELECT 1 FROM game_versions v WHERE v.game_id=g.id
            AND v.version_number=g.current_version AND v.runtime_type='hosted'
            AND (v.external_url IS NULL OR v.external_url='') AND v.html_path IS NOT NULL AND v.html_path<>'')"""
    if slug is not None:
        where += " AND g.slug=?"
        args.append(slug)
    with get_db() as db:
        rows = fetchall(db, """SELECT g.id, g.slug, g.public_id, g.status, g.title, g.summary, g.age_band,
            g.current_version, g.play_count, g.language_focus, g.learning_objective, u.display_name, g.thumbnail_path """
            + where + " ORDER BY g.play_count DESC, g.published_at DESC, g.id DESC", args)
    for game in rows:
        if SLUG.fullmatch(game["slug"]) and (slug is None or slug == game["slug"]):
            picture = _proof(game)
            if picture:
                yield dict(game, picture=picture)


def _item(slug):
    if not SLUG.fullmatch(slug):
        abort(404)
    game = next(iter(eligible(slug)), None)
    if not game:
        abort(404)
    return game


def _public_card(row):
    fields = ("slug", "title", "summary", "display_name", "age_band", "language_focus", "learning_objective")
    card = {k: row.get(k) or "" for k in fields}
    root = "/game-well/picture/{}/{}".format(row["slug"], row["current_version"])
    card.update(play_count=max(0, int(row.get("play_count") or 0)), current_version=row["current_version"],
                url="/games/" + row["slug"], thumbnail=root, thumbnail_small=root+"?size=small",
                external=False, members_only=False, creation_type="game")
    return card


@bp.get("/catalogue")
def library():
    query = request.args.get("q", "")[:180].casefold().split()
    page = min(max(1, request.args.get("page", 1, type=int)), 200)
    cards = []
    for row in eligible():
        card = _public_card(row)
        words = " ".join(str(card[k]) for k in ("title", "display_name", "summary",
                                              "language_focus", "learning_objective")).casefold()
        if all(q in words for q in query):
            cards.append(card)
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
    response = redirect("/play-frame/" + row["slug"], 302)
    response.headers["Cache-Control"] = "no-store"
    return response


# Only the trusted parent calls this pair, after an actual teacher frame loads.
# Keep these under /api. The shell, screenshots and game frames stay stateless.
@opens.get("/token")
def open_token():
    if request.headers.get("X-Game-Well") != "1":
        abort(400)
    res = jsonify(csrf=ensure_csrf_token())
    res.headers["Cache-Control"] = "private, no-store"
    return res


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


@bp.get("/<path:name>")
def resource(name):
    # No dev tools, private captures, original archives, fixture catalogues or sample games.
    pages = {"index.html", "studio.html", "reward.html"} | PLACEHOLDERS
    if name not in pages | {"music.js"} and not re.fullmatch(
            r"(assets|js|css|vendor)/[a-zA-Z0-9_-][a-zA-Z0-9_./-]*", name):
        abort(404)
    if any(not part or part.startswith(".") for part in name.split("/")):
        abort(404)
    suffix = Path(name).suffix
    kind = TYPES.get(suffix)
    if name == "vendor/three/LICENSE":
        kind = "text/plain"
    if not kind or (suffix == ".html" and name not in pages):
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
    res.headers["Content-Security-Policy"] = BOARD_POLICY if name in PLACEHOLDERS else POLICY
    if name.startswith("js/packed/"):
        res.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif name.startswith("assets/"):
        res.headers["Cache-Control"] = "public, max-age=86400"
    else:
        res.headers["Cache-Control"] = "no-cache"
    return res
