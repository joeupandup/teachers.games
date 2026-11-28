"""Lesson export, board transport, and the signed-in phone."""
import os
import re
from functools import wraps
from io import BytesIO

from flask import (
    Blueprint, Response, current_app, g, jsonify, redirect, render_template, request,
    send_file, session, url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge

from .. import config
from ..db import fetchall, get_db
from ..services import lesson_board as board
from ..services import lesson_pairings as pairings
from ..services import lesson_sharing as shares
from ..services.cartridge_store import CartridgeError, lock_owner
from ..services.lesson_records import store
from ..services.lesson_seals import TG_SHARE_ID, lesson_link
from ..vendor.rfc8785 import dumps

bp = Blueprint("lesson_sharing", __name__)
PUBLIC = "/api/public/v1/"
PHONE = "/api/v1/pairings/"
OWN = "/api/community/lesson-records/"
TOKEN = re.compile(r"[A-Za-z0-9_.-]{16,200}")
LANGUAGES = ("en", "zh-TW", "zh-Hans", "ja", "ko", "ru", "es", "th", "ms", "vi")
SHA256 = re.compile(r"[0-9a-f]{64}")


def _closed(body, fields):
    if body.keys() != fields:
        raise CartridgeError("This request could not be read.", 400)


def _retry(delay):
    return Response(status=429, headers={"Retry-After": str(delay)})


def _board_post(path):
    def decorator(view):
        @bp.post(PUBLIC + path, provide_automatic_options=False)
        @wraps(view)
        def process():
            if not board.board_origin():
                return Response(status=403)
            resting = not current_app.config.get("LESSON_BOARD_LIVE")
            if resting and path != "lesson-codes/lookup":
                return Response(status=503, headers={"Retry-After": "30"})
            try:
                data = board.parse_board_body()
                if path == "lesson-codes/lookup":
                    if _lookup_off(data):
                        return Response(status=404)
                    if resting:
                        return Response(status=503, headers={"Retry-After": "30"})
                if path == "lessons/search":
                    _check_search_request(data)
                    if not current_app.config.get("LESSON_BOARD_SEARCH_LIVE"):
                        return Response(status=503, headers={"Retry-After": "30"})
                with board.board_slot() as admitted:
                    if not admitted:
                        return Response(status=503, headers={"Retry-After": "30"})
                    return view(data)
            except RequestEntityTooLarge:
                return Response(status=413)
            except CartridgeError as exc:
                if exc.status == 429:
                    return _retry(60)
                if exc.status == 503:
                    return Response(status=503, headers={"Retry-After": "30"})
                return Response(status=exc.status)
            except ValueError:
                return Response(status=400)
        return process
    return decorator


def _private_post(path):
    def decorator(view):
        @bp.post(path)
        @wraps(view)
        def process():
            if not g.user:
                return jsonify(error="Sign in to use Lessons."), 401
            if request.query_string or not request.is_json:
                return jsonify(error="This request could not be read."), 400
            try:
                data = board.strict_object(request.get_data())
                return view(data)
            except CartridgeError as exc:
                if exc.status == 429:
                    return jsonify(error=str(exc)), 429, {"Retry-After": "60"}
                return jsonify(error=str(exc)), exc.status
            except ValueError:
                return jsonify(error="This request could not be read."), 400
        return process
    return decorator


def _check_board_token(value):
    if value is not None and (not isinstance(value, str) or not TOKEN.fullmatch(value)):
        raise ValueError("Invalid board token shape")


def _lookup_off(data):
    if data.keys() not in ({"code", "token"}, {"share", "token"}):
        raise CartridgeError("This request could not be read.", 400)
    _check_board_token(data["token"])
    switch = "LESSON_BOARD_SEARCH_LIVE" if "share" in data else "LESSON_CODE_SHARE"
    return not current_app.config.get(switch)


def _check_search_request(data):
    _closed(data, {"format", "q", "ui", "fits", "page", "token"})
    q, ui, fits, page = (data[field] for field in ("q", "ui", "fits", "page"))
    if (
        data["format"] != "cbg-lesson-search/1"
        or not isinstance(q, str) or not 1 <= len(q) <= 100 or not q.strip()
        or any(ord(char) < 32 or ord(char) == 127 for char in q)
        or ui not in LANGUAGES
        or (fits is not None and not pairings._slug(fits))
        or not pairings.integer_in(page, 1, 20)
    ):
        raise ValueError("Invalid search request")
    _check_board_token(data["token"])


@_board_post("lessons/search")
def search(data):
    q, ui, fits, page = (data[field] for field in ("q", "ui", "fits", "page"))
    token = board.read_token(data["token"])
    network = board.search_network()
    if retry := board.search_budget(network, token):
        return _retry(retry)
    engine = current_app.extensions.get("lesson_board_search")
    result = engine(q=q, ui=ui, fits=fits, page=int(page)) if engine else {
        "format": "cbg-lesson-search/1", "reading": [], "sections": [], "next_page": None,
    }
    if token is None and (issued := board.issue_token(network)):
        result = {**result, "token": issued}
    return jsonify(result)


@_board_post("lesson-codes/lookup")
def lookup(data):
    token = board.read_token(data["token"])
    if "share" in data:
        finder = current_app.extensions.get("lesson_library_lookup")
        share = data["share"]
        if not (finder and isinstance(share, str) and TG_SHARE_ID.fullmatch(share)):
            return Response(status=404)
        with get_db() as db:
            found = finder(db, share)
            if found:
                row, lesson, _ = found
                result = shares.seal_version(db, row, lesson, channel="library", share_id=share)
        if found:
            board.note_lookup(board.search_network(), token)
            return jsonify(result)
        return Response(status=404)
    scope = board.networks()
    code = board.normalize_code(data["code"], 9, "chip:")
    found = None
    if code:
        from ..services.publication.control import control_root, kill_state

        if ("lesson", code) in kill_state(control_root()).targets:
            return Response(status=404)
        with get_db() as db:
            found = shares.code_lesson(db, code)
            if found:
                row, lesson, binding = found
                result = shares.seal_version(db, row, lesson, channel="code", share_id=binding["share_id"])
    if not found:
        if retry := board.code_miss_budget(scope):
            return _retry(retry)
        return Response(status=404)
    board.note_lookup(board.search_network(), token)
    return jsonify(result)


@_board_post("pairings")
def create_pair(data):
    _closed(data, set())
    if retry := board.budget("lesson-pair-create", board.networks()[-1:], limit=30, window=3600):
        return _retry(retry)
    with get_db() as db:
        return jsonify(pairings.create(db))


def _with_board_pair(data, action, callback, *, lock=False):
    network = board.networks()[-1:]
    if retry := board.budget("lesson-pair-" + action, network, limit=600, window=60):
        return _retry(retry)
    try:
        with get_db() as db:
            row = pairings.board_row(db, data["pair"], lock=lock)
            return callback(db, row)
    except CartridgeError as exc:
        if exc.status != 404:
            raise
        if retry := board.budget("lesson-pair-unknown", network, limit=60, window=60):
            return _retry(retry)
        return Response(status=404)


@_board_post("pairings/poll")
def poll(data):
    _closed(data, {"pair"})

    def answer(db, row):
        claimed = bool(row["claim_hash"])
        if retry := board.budget("lesson-pair-poll-bound" if claimed else "lesson-pair-poll-waiting",
                                 (row["pair_hash"],), limit=2 if claimed else 12, window=60):
            return _retry(retry)
        return jsonify(pairings.poll(db, row))

    return _with_board_pair(data, "poll-net", answer)


@_board_post("pairings/pack")
def pack(data):
    _closed(data, {"pair", "sha256"})
    if not isinstance(data["sha256"], str) or not SHA256.fullmatch(data["sha256"]):
        raise ValueError("Invalid pack digest")

    def response(db, row):
        reader = current_app.extensions.get("lesson_pair_pack")
        payload = reader(db, row, data["sha256"]) if reader else None
        return Response(payload, mimetype="application/json", status=200 if payload is not None else 404)

    return _with_board_pair(data, "pack", response)


@_board_post("pairings/end")
def end_pair(data):
    _closed(data, {"pair"})

    def end(db, row):
        pairings.end(db, row)
        return Response(status=204)

    return _with_board_pair(data, "end", end, lock=True)


@_board_post("pairings/save-playlist")
def propose(data):
    _closed(data, {"pair", "playlist"})
    if not current_app.config.get("LESSON_PAIRED_PLAYLIST_SAVE"):
        return Response(status=404)

    def save(db, row):
        pairings.propose(db, data["pair"], data["playlist"])
        return Response(status=202)

    return _with_board_pair(data, "save", save, lock=True)


@bp.get("/send")
def send_page():
    if not g.user:
        return redirect(url_for("auth.login", next=url_for(".send_page")))
    with get_db() as db:
        lessons = fetchall(db, """SELECT public_id AS id,title FROM game_cartridges
            WHERE owner_id=? AND status='active' ORDER BY updated_at DESC""", (g.user["id"],))
        playlists = fetchall(db, """SELECT public_id AS id,title FROM board_playlists
            WHERE owner_id=? ORDER BY created_at DESC""", (g.user["id"],))
    return render_template("revival/send_lessons.html", lessons=lessons, playlists=playlists,
                           paired_save_enabled=current_app.config.get("LESSON_PAIRED_PLAYLIST_SAVE", False))


@_private_post(PHONE + "claim")
def claim(data):
    _closed(data, {"code"})
    subjects = (*board.networks()[-1:], f"account:{g.user['id']}")
    if retry := board.budget("lesson-claim-fail", subjects, limit=10, window=3600, count=False):
        return _retry(retry)
    code = board.normalize_code(data["code"], 6, "send:")
    try:
        with get_db() as db:
            return jsonify(pairings.claim(db, code, g.user, session.get("sid")))
    except CartridgeError as exc:
        if exc.status == 404:
            board.budget("lesson-claim-fail", subjects, limit=10, window=3600)
        raise


@_private_post(PHONE + "send")
def send(data):
    fields = {"claim", "lessons", "playlists"}
    if data.keys() not in (fields, fields | {"confirm_own"}) or (
        "confirm_own" in data and not isinstance(data["confirm_own"], str)
    ):
        raise CartridgeError("This request could not be read.", 400)
    if retry := board.budget("lesson-pair-send", (f"account:{g.user['id']}",), limit=100, window=86400):
        return _retry(retry)
    with get_db() as db:
        challenge = pairings.send(db, data["claim"], g.user, session.get("sid"), data["lessons"], data["playlists"],
                                  confirm_own=data.get("confirm_own"))
    if challenge:
        return jsonify(challenge), 409
    return Response(status=204)


@_private_post(PHONE + "stop")
def stop(data):
    _closed(data, {"claim"})
    with get_db() as db:
        row = pairings.phone_row(db, data["claim"], g.user, session.get("sid"), lock=True)
        pairings.end(db, row)
    return Response(status=204)


@_private_post(PHONE + "pending-save")
def pending(data):
    _closed(data, {"claim"})
    with get_db() as db:
        row = pairings.phone_row(db, data["claim"], g.user, session.get("sid"))
        proposal = pairings.pending(db, row)
    return jsonify(proposal) if proposal else Response(status=204)


@_private_post(PHONE + "save-confirm")
def confirm(data):
    _closed(data, {"claim", "request_id", "confirm"})
    if (
        not isinstance(data["request_id"], str) or not pairings.SELECTION.fullmatch(data["request_id"])
        or type(data["confirm"]) is not bool
    ):
        raise ValueError("Invalid confirmation")
    with get_db() as db:
        row = pairings.phone_row(db, data["claim"], g.user, session.get("sid"), lock=True)
        pairings.confirm(db, row, data["request_id"], data["confirm"])
    return Response(status=204)


def _summary(db, row):
    code = shares.active_code(db, row["id"])
    allowed = False
    try:
        current = shares.checked_version(db, row, public=True)
        allowed = shares.public_source(current)
    except CartridgeError as exc:
        if exc.status not in {403, 404}:
            raise
    return {
        "code": code["code"] if code else None,
        "version": code["version_number"] if code else None,
        "current_version": row["current_version"],
        "public_allowed": allowed,
        "code_allowed": current_app.config.get("LESSON_CODE_SHARE", False),
    }


@_private_post(OWN + "sharing")
def sharing(data):
    _closed(data, {"id"})
    with get_db() as db:
        return jsonify(_summary(db, store.owned(db, data["id"], g.user, statuses=("active",))))


def _code_action(data, *, move):
    _closed(data, {"id", "written", "no_names"})
    if data["written"] is not True or data["no_names"] is not True:
        raise CartridgeError("Please confirm both sharing checks.", 400)
    with get_db() as db:
        lock_owner(db, g.user)
        row = store.owned(db, data["id"], g.user, statuses=("active",))
        lesson = shares.checked_version(db, row, public=True)
        if move:
            shares.move_code(db, shares.active_code(db, row["id"]), lesson)
        else:
            shares.reserve_code(db, row, lesson)
        return jsonify(_summary(db, row))


@_private_post(OWN + "share")
def share(data):
    if not current_app.config.get("LESSON_CODE_SHARE"):
        return Response(status=404)
    return _code_action(data, move=False)


@_private_post(OWN + "move-code")
def move(data):
    if not current_app.config.get("LESSON_CODE_SHARE"):
        return Response(status=404)
    return _code_action(data, move=True)


@_private_post(OWN + "stop-share")
def stop_share(data):
    _closed(data, {"id"})
    with get_db() as db:
        lock_owner(db, g.user)
        row = store.owned(db, data["id"], g.user)
        shares.stop_code(db, shares.active_code(db, row["id"]))
    return Response(status=204)


@_private_post(OWN + "file")
def lesson_file(data):
    _closed(data, {"id"})
    with get_db() as db:
        lock_owner(db, g.user)
        row = store.owned(db, data["id"], g.user)
        lesson = shares.checked_version(db, row, public=True)
        sealed = shares.seal_version(db, row, lesson, channel="file")
    title = re.sub(r'[<>:"/\\|?*]', "_", lesson["title"]).strip(". ")
    filename = (title or "lesson")[:110] + ".lesson.json"
    return send_file(BytesIO(dumps(sealed)), as_attachment=True, download_name=filename,
                     mimetype="application/vnd.cbg.lesson+json", max_age=0)


@_private_post(OWN + "link")
def link(data):
    _closed(data, {"id"})
    with get_db() as db:
        lock_owner(db, g.user)
        row = store.owned(db, data["id"], g.user, statuses=("active",))
        lesson = shares.checked_version(db, row, public=True)
        sealed = shares.seal_version(db, row, lesson, channel="link")
        result = lesson_link(sealed, board_origin=current_app.config.get(
            "LESSON_BOARD_LINK_ORIGIN", "https://classboardgames.com"))
        if result is None:
            raise CartridgeError("This lesson is too long for a link. Download its lesson file.", 409)
    return jsonify(link=result)


def register(app, *, base_path):
    if config.CLEAN_INSTANCE:
        app.config.update(LESSON_BOARD_LIVE=False, LESSON_CODE_SHARE=False,
                          LESSON_BOARD_SEARCH_LIVE=False, LESSON_PAIRED_PLAYLIST_SAVE=False)
    app.config.setdefault("LESSON_BOARD_LIVE", os.environ.get("LESSON_BOARD_LIVE") == "1")
    app.config.setdefault("LESSON_CODE_SHARE", os.environ.get("LESSON_CODE_SHARE") == "1")
    app.config.setdefault("LESSON_PAIRED_PLAYLIST_SAVE", os.environ.get("LESSON_PAIRED_PLAYLIST_SAVE", "1") == "1")
    if config.IS_DEV:
        configured = os.environ.get("LESSON_BOARD_DEV_ORIGINS", "").split(",")
        localhost = re.compile(r"https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?\Z")
        app.config.setdefault("LESSON_BOARD_ORIGINS", board.BOARD_ORIGINS + tuple(
            origin for raw in configured if localhost.fullmatch(origin := raw.strip())
        ))
    app.extensions["lesson_delete_cleanup"] = shares.delete_exports
    app.register_blueprint(bp, url_prefix=base_path or None)
