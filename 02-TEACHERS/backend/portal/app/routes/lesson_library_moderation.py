"""Library contribution and organization on Teachers.games."""
import json
import os
from datetime import timedelta
from functools import wraps

from flask import Blueprint, abort, current_app, g, jsonify, redirect, render_template, request, url_for

from ..db import execute, fetchall, fetchone, get_db
from ..services import lesson_board
from ..services.auth_service import audit
from ..services.cartridge_store import CartridgeError
from ..services.lesson_library import activity, listed_copy, moderation
from ..services.lesson_records import drafts, store, text
from ..services.revival_copy import rt
from ..services.security import iso, utcnow, valid_email
from .cartridges import RATE_LIMITS, _limited, _retried, _too_many
from .lesson_library_pages import _lines

bp = Blueprint("lesson_library_moderation", __name__)
COMMUNITY = "/api/community/"


def _login_target():
    return redirect(url_for("auth.login", next=request.path))


def _post(*paths, signed_in=True):
    def decorate(view):
        @wraps(view)
        def process():
            if signed_in and not g.user:
                return jsonify(error="Sign in to use Lessons."), 401
            if not request.is_json or request.query_string:
                return jsonify(error="This request could not be read."), 400
            try:
                return view(lesson_board.strict_object(request.stream.read(4097)))
            except CartridgeError as exc:
                return jsonify(error=str(exc)), exc.status
            except ValueError:
                return jsonify(error="This request could not be read."), 400
        for path in paths:
            bp.add_url_rule(path, view_func=process, methods=["POST"])
        return process
    return decorate


@bp.get("/dashboard/lesson-listing")
def listing_page():
    if not g.user:
        return _login_target()
    with get_db() as db:
        lessons = fetchall(db, """SELECT c.public_id AS id,c.title,c.current_version,l.public_id,
            CASE WHEN s.state IN ('pending','fix') THEN s.state ELSE l.state END AS state,
            COALESCE(s.reason,l.review_note) AS review_note, l.state AS public_state,
            l.review AS public_review, l.version_number AS listed_version, s.version_number AS submitted_version
            FROM game_cartridges c LEFT JOIN lesson_library l ON l.lesson_id=c.id
            LEFT JOIN lesson_submissions s ON s.id=(
                SELECT id FROM lesson_submissions WHERE lesson_id=c.id ORDER BY version_number DESC LIMIT 1)
            WHERE c.owner_id=? AND c.status='active' ORDER BY c.updated_at DESC""", (g.user["id"],))
        categories = fetchall(db, """SELECT code,facet,label_en AS label FROM taxonomy_values
            WHERE status='live' AND facet IN ('topic','grammar','phonics') ORDER BY facet,label_en""")
        reports = fetchall(db, """SELECT l.title, r.reason, r.line_ref, r.note, r.outcome
            FROM lesson_reports r JOIN lesson_library l ON l.lesson_id=r.lesson_id
            WHERE l.owner_id=? AND r.reason IN ('wrong_answer','two_right','spelling')
            ORDER BY r.created_at DESC LIMIT 100""", (g.user["id"],))
    category_groups = [{"label": rt(label), "categories": [row for row in categories if row["facet"] == facet]}
                       for facet, label in (("topic", "Topics"), ("grammar", "Grammar"), ("phonics", "Phonics"))]
    mode = moderation.listing_mode()
    return render_template("revival/lesson_listing.html", lessons=lessons, category_groups=category_groups,
                           listing_mode=mode, listing_enabled=mode != "off", reports=reports)


@_post(COMMUNITY + "lesson-records/list", COMMUNITY + "lesson-records/update-listing")
def submit(data):
    with get_db() as db:
        return jsonify(moderation.submit(db, g.user, data))


@_post(COMMUNITY + "lesson-records/list-preview")
def listing_preview(data):
    if set(data) != {"id"}:
        abort(400)
    with get_db() as db:
        record = store.owned(db, data["id"], g.user, statuses=("active",))
        lesson = store.read_version(db, record)
        marks = store.delivery_review(db, record, lesson)
    projection = {key: value for key, value in lesson.items() if key != "meta"}
    return jsonify(title=lesson["title"], text=text.to_text(projection), problems=marks["problems"],
                   title_advice=marks["title_advice"], name_hold=marks["name_hold"])


@_post(COMMUNITY + "lesson-records/unlist")
def unlist(data):
    with get_db() as db:
        return jsonify(moderation.withdraw(db, g.user, data.get("public_id")))


@_post(COMMUNITY + "lesson-records/copy-listed")
def copy_listed(data):
    if _limited(RATE_LIMITS["create"]):
        return _too_many()

    def work(db):
        saved = listed_copy.create(db, g.user, data, on_saved=current_app.extensions.get("lesson_saved"))
        audit(db, g.user["id"], "lesson.copy", "lesson", saved["public_id"], None)
        return saved

    return jsonify(_retried(work)), 201


@bp.get("/admin/lesson-reviews")
def editor_queue():
    if not g.user:
        return _login_target()
    with get_db() as db:
        if moderation.role(db, g.user) != "editor":
            abort(403)
        rows = fetchall(db, """SELECT s.*, l.public_id, c.current_version
            FROM lesson_submissions s JOIN lesson_library l ON l.lesson_id=s.lesson_id
            JOIN game_cartridges c ON c.id=s.lesson_id AND c.status='active'
            WHERE s.state='pending' ORDER BY s.submitted_at LIMIT 100""")
        reviews = []
        category_labels = {row["code"]: row["label_en"] for row in fetchall(
            db, "SELECT code,label_en FROM taxonomy_values WHERE status='live'",
        )}
        for row in rows:
            try:
                record = moderation._record(db, row["lesson_id"])
                if moderation._content_digest(db, record, row["version_number"]) != row["content_sha256"]:
                    continue
                lesson = store.read_version(db, record, row["version_number"])
            except CartridgeError:
                continue
            proposal = json.loads(row["proposal"])
            reviews.append({**dict(row), "title": lesson["title"], "proposal": proposal,
                            "sections": _lines(lesson), "full_text": text.to_text(lesson),
                            "marks": store.delivery_review(db, record, lesson)["problems"],
                            "source_label": rt("My own words") if proposal["made_from"] == "teacher-notes"
                            else proposal["made_from"],
                            "category_labels": " · ".join(category_labels.get(code, code)
                                                          for code in proposal["categories"]),
                            "stale": row["current_version"] != row["version_number"]})
        reports = fetchall(db, """SELECT l.public_id,l.title,r.id,r.reason,r.line_ref AS line,r.note,r.state,
            (SELECT COUNT(DISTINCT seen.network_hash) FROM lesson_reports seen
             WHERE seen.lesson_id=r.lesson_id AND seen.version_number=r.version_number
               AND seen.reason=r.reason AND seen.state IN ('open','author','editor')) AS report_network_count
            FROM lesson_reports r JOIN lesson_library l ON l.lesson_id=r.lesson_id
            WHERE r.state IN ('editor','open') OR (r.state='author' AND r.created_at<=?)
            ORDER BY CASE WHEN report_network_count>=3 THEN 0 ELSE 1 END,r.created_at LIMIT 100""",
            (iso(utcnow() - timedelta(days=7)),))
        rights = fetchall(db, """SELECT q.public_id,l.title,q.id,q.contact,q.detail AS details,q.state
            FROM lesson_rights_requests q LEFT JOIN lesson_library l ON l.public_id=q.public_id
            WHERE q.state='open' ORDER BY q.created_at LIMIT 100""")
    return render_template("admin/lesson_reviews.html", reviews=reviews, reports=reports, rights=rights)


@_post("/api/admin/lesson-reviews/action")
def editor_action(data):
    action = data.get("action")
    if action == "hold-line":
        if set(data) != {"public_id", "action", "line", "reason"}:
            abort(400)
    elif not set(data) <= {"public_id", "action", "reason", "submission_id", "version", "read"}:
        abort(400)
    with get_db() as db:
        if action == "hold-line":
            return jsonify(moderation.hold_line(
                db, g.user, data.get("public_id"), data.get("line"), data.get("reason"),
            ))
        return jsonify(moderation.decide(
            db, g.user, data.get("public_id"), action, data.get("reason", ""),
            submission_id=data.get("submission_id"), version=data.get("version"), read=data.get("read"),
        ))


@_post("/api/admin/lesson-reviews/rights")
def editor_rights(data):
    identifier, action, reason = (data.get(field) for field in ("request_id", "action", "reason"))
    if (set(data) != {"request_id", "action", "reason"} or type(identifier) is not int or identifier < 1
            or action not in ("resolve", "takedown") or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 300):
        abort(400)
    with get_db() as db:
        moderation._editor(db, g.user)
        target = fetchone(db, "SELECT public_id FROM lesson_rights_requests WHERE id=? AND state='open'", (identifier,))
        if not target:
            abort(404)
        if action == "takedown":
            return jsonify(moderation.decide(db, g.user, target["public_id"], "takedown", reason.strip()))
        changed = execute(db, """UPDATE lesson_rights_requests SET state='resolved',decided_at=?
            WHERE id=? AND state='open'""", (iso(), identifier))
        if changed.rowcount != 1:
            abort(409)
        listing = fetchone(db, "SELECT * FROM lesson_library WHERE public_id=?", (target["public_id"],))
        if listing:
            moderation._log(db, listing, "rights-resolved", g.user, reason.strip())
    return jsonify(state="resolved")


@_post("/api/admin/lesson-reviews/report")
def editor_report(data):
    if set(data) != {"request_id", "action", "reason"}:
        abort(400)
    with get_db() as db:
        return jsonify(moderation.decide_report(
            db, g.user, data["request_id"], data["action"], data["reason"],
        ))


@bp.get("/library/report/<public_id>")
def report_lesson(public_id):
    try:
        with get_db() as db:
            listing = activity.public_listing(db, public_id)
    except CartridgeError:
        abort(404)
    line = request.args.get("line", "")
    if line and not moderation.LINE.fullmatch(line):
        abort(404)
    return render_template("revival/lesson_report.html", public_id=public_id, lesson_title=listing["title"], line=line)


@_post(COMMUNITY + "lesson-reports", signed_in=False)
def report(data):
    network = lesson_board.networks()[-1]
    if retry := lesson_board.budget("lesson-reports-network", (network,), limit=100, window=86400):
        return jsonify(error="Try again later."), 429, {"Retry-After": str(retry)}
    if g.user:
        if retry := lesson_board.budget("lesson-reports-account", (str(g.user["id"]),), limit=20, window=86400):
            return jsonify(error="Try again later."), 429, {"Retry-After": str(retry)}
    with get_db() as db:
        return jsonify(moderation.report(db, g.user, network, data))


@bp.get("/library/rights")
def rights_page():
    return render_template("revival/lesson_rights.html")


@_post(COMMUNITY + "lesson-rights", signed_in=False)
def rights(data):
    public_id, contact, details = (data.get(field, "") for field in ("public_id", "contact", "details"))
    if not (
        isinstance(public_id, str) and moderation.PUBLIC_ID.fullmatch(public_id)
        and isinstance(contact, str) and len(contact) <= 254 and valid_email(contact)
        and isinstance(details, str) and 1 <= len(details.strip()) <= 1000
    ):
        raise CartridgeError("Check the lesson reference, contact and description.", 400)
    if retry := lesson_board.budget("lesson-rights-network", lesson_board.networks()[-1:], limit=10, window=86400):
        return jsonify(error="Try again later."), 429, {"Retry-After": str(retry)}
    with get_db() as db:
        execute(db, """INSERT INTO lesson_rights_requests(public_id,contact,detail,created_at)
            VALUES(?,?,?,?)""", (public_id, contact, details.strip(), iso()))
    return jsonify(received=True), 201


def _available_entries(db, rows):
    entries = []
    for row in rows:
        try:
            activity.public_listing(db, row["public_id"])
        except CartridgeError:
            available = False
        else:
            available = True
        entries.append({**dict(row), "available": available})
    return entries


@bp.get("/dashboard/lesson-organize")
def organize():
    if not g.user:
        return _login_target()
    owner_id = g.user["id"]
    with get_db() as db:
        own_lessons = fetchall(db, """SELECT c.public_id AS id,c.title FROM game_cartridges c
            JOIN game_cartridge_versions v ON v.cartridge_id=c.id AND v.version_number=c.current_version
            WHERE c.owner_id=? AND c.status='active' AND v.format<>? ORDER BY c.updated_at DESC""",
            (owner_id, drafts.FORMAT))
        classes = fetchall(db, """SELECT public_id AS id,title,grade,book,unit,pace FROM teacher_classes
            WHERE owner_id=? ORDER BY updated_at DESC""", (owner_id,))
        saved = _available_entries(db, fetchall(db, """SELECT l.public_id,l.title
            FROM lesson_saves s JOIN lesson_library l ON l.lesson_id=s.lesson_id
            WHERE s.owner_id=? ORDER BY s.created_at DESC""", (owner_id,)))
        groups = fetchall(db, """SELECT id,public_id AS selector,title FROM lesson_collections
            WHERE owner_id=? ORDER BY created_at DESC""", (owner_id,))
        collections = []
        for group in groups:
            lessons = _available_entries(db, fetchall(db, """SELECT l.public_id,l.title
                FROM lesson_collection_items i JOIN lesson_library l ON l.lesson_id=i.lesson_id
                WHERE i.collection_id=? ORDER BY i.created_at DESC""", (group["id"],)))
            collections.append({"id": group["selector"], "title": group["title"], "lessons": lessons})
        rows = fetchall(db, """SELECT public_id AS id,title,payload FROM board_playlists
            WHERE owner_id=? ORDER BY created_at DESC""", (owner_id,))
        playlists = []
        for row in rows:
            ref = json.loads(row["payload"])["lesson"]
            available = True
            if "own" in ref:
                try:
                    store.owned(db, ref["own"], g.user, statuses=("active",))
                except CartridgeError:
                    available = False
            elif "code" in ref:
                available = activity.code_lesson(db, ref["code"]) is not None
            playlists.append({"id": row["id"], "title": row["title"], "available": available})
    return render_template("revival/lesson_organize.html", own_lessons=own_lessons, classes=classes, saved=saved,
                           collections=collections, playlists=playlists)


@_post(COMMUNITY + "lesson-classes/save")
def save_class(data):
    with get_db() as db:
        return jsonify(activity.save_class(db, g.user, data))


@_post(COMMUNITY + "lesson-library/save")
def save(data):
    with get_db() as db:
        listing = activity.public_listing(db, data.get("public_id"))
        activity.save_lesson(db, listing, g.user["id"])
    return jsonify(saved=True)


@_post(COMMUNITY + "lesson-library/unsave")
def unsave(data):
    with get_db() as db:
        activity.delete_saved(db, data.get("public_id"), g.user["id"])
    return jsonify(saved=False)


@_post(COMMUNITY + "lesson-library/merit")
def merit(data):
    with get_db() as db:
        listing = activity.public_listing(db, data.get("public_id"))
        changed = activity.merit(db, listing, g.user)
    return jsonify(recorded=changed)


@_post(COMMUNITY + "lesson-library/collection")
def collection(data):
    with get_db() as db:
        return jsonify(activity.collection(db, g.user["id"], data.get("title"))), 201


@_post(COMMUNITY + "lesson-library/collect")
def collect(data):
    with get_db() as db:
        listing = activity.public_listing(db, data.get("public_id"))
        activity.add_to_collection(db, g.user["id"], data.get("collection_id"), listing)
    return jsonify(saved=True)


@_post(COMMUNITY + "lesson-playlists")
def playlist(data):
    with get_db() as db:
        return jsonify(activity.save_playlist(db, g.user, data.get("playlist"))), 201


def register(app, *, base_path):
    app.config.setdefault("LESSON_LISTING", os.environ.get("LESSON_LISTING", "review"))
    app.config.setdefault("LESSON_APPROVED_LISTING_LANGUAGES", tuple(
        value.strip() for value in os.environ.get("LESSON_APPROVED_LISTING_LANGUAGES", "").split(",") if value.strip()
    ))
    app.config.setdefault("LESSON_OPEN_LISTING_APPROVED", os.environ.get("LESSON_OPEN_LISTING_APPROVED") == "1")
    remove_delivery = app.extensions.get("lesson_delete_cleanup")

    def archive_and_delete(db, record, keys):
        moderation.withdraw_archived(db, record)
        if remove_delivery:
            remove_delivery(db, record, keys)

    app.extensions["lesson_archive_cleanup"] = moderation.withdraw_archived
    app.extensions["lesson_delete_cleanup"] = archive_and_delete
    app.extensions["lesson_account_visibility"] = moderation.account_visibility
    app.extensions["lesson_owner_list_status"] = activity.annotate_owner
    app.register_blueprint(bp, url_prefix=base_path or None)
