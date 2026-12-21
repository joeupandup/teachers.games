"""Public guide and signed-in private classroom game checks."""
from datetime import datetime, timezone
from functools import lru_cache
import json
from pathlib import Path
import re

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for

from ..i18n import current_locale
from ..services import bench_checks as checks, bench_jobs as jobs
from ..services.auth_service import login_required

bp = Blueprint("ludusbench", __name__)


@lru_cache(maxsize=2)
def _dictionary(name):
    path = Path(__file__).resolve().parents[1] / "services" / (name + ".json")
    return json.loads(path.read_text(encoding="utf-8"))


def copy():
    code = current_locale()
    return {**_dictionary("ludusbench")[code], **_dictionary("ludusbench_submit")[code]}


@bp.app_context_processor
def creator_tools():
    active = jobs.queue()
    return {"bench_words": copy, "bench_active": bool(active and active.ready())}


@bp.after_request
def no_store(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@bp.get("/ludusbench", strict_slashes=False)
def home():
    return render_template("public/ludusbench.html", lb=copy())


@bp.get("/ludusbench/how-it-works", strict_slashes=False)
def method():
    return render_template("public/ludusbench_method.html", lb=copy())


def _schedule(queue, owner):
    if not queue or not queue.ready():
        raise checks.Invalid("unavailable")
    fields = request.form
    if any(len(fields.getlist(k)) != 1 for k in fields) or len(request.files.getlist("file")) > 1:
        raise checks.Invalid("fileError")
    if set(fields) - {"csrf_token", "source", "game", "mode", "key", "band", "language", "goal",
                      "standard", "reuse", "address"} or set(request.files) - {"file"}:
        raise checks.Invalid("fileError")
    brief = checks.make_brief(fields)
    posted = request.files.get("file")
    if fields.get("source") == "link":
        if posted and posted.filename:
            raise checks.Invalid("linkError")
        source = jobs.site_link(owner, fields.get("address", ""))
        jobs.playable(source)
        return queue.add(owner, source=source, brief=brief)
    if fields.get("source") == "game":
        value = fields.get("game", "")
        if not re.fullmatch(r"[1-9]\d{0,18}/[1-9]\d{0,9}", value) or (posted and posted.filename):
            raise checks.Invalid("unavailableGame")
        source = jobs.lookup(owner, *map(int, value.split("/")))
        jobs.playable(source)
        return queue.add(owner, source=source, brief=brief, reuse=fields.get("reuse") == "1")
    if (fields.get("source") != "file" or not posted or not posted.filename
            or not posted.filename.lower().endswith((".html", ".htm"))):
        raise checks.Invalid("fileError")
    return queue.add(owner, payload=posted.stream.read(checks.MAX_BYTES + 1), brief=brief)


@bp.route("/ludusbench/submit", methods=["GET", "POST"], strict_slashes=False)
def submit():
    queue = jobs.queue()
    owner = g.user["id"] if g.user else None
    error = None
    if request.method == "POST":
        if owner is None:
            abort(403)
        try:
            token = _schedule(queue, owner)
        except checks.Invalid as exc:
            error = exc.args[0]
        else:
            return redirect(url_for(".result", token=token, lang=current_locale()), code=303)
    games = jobs.sources(owner) if owner else []
    selected = next((s for s in games if s["id"] == request.args.get("game", type=int)), None)
    recent = queue.list(owner) if owner and queue else []
    for item in recent:
        when = datetime.fromtimestamp(item["created"], timezone.utc)
        item.update(timestamp=when.isoformat(), time_label=when.strftime("%Y-%m-%d %H:%M UTC"))
    if selected:
        recent.sort(key=lambda row: row["game_id"] != selected["id"])
    if request.args.get("game") and owner and not selected and not error:
        error = "unavailableGame"
    return render_template("public/ludusbench_submit.html", lb=copy(), games=games,
                           selected=selected, active=bool(queue and queue.ready()), recent=recent,
                           languages=checks.LANGUAGES, error=error, data=request.form), (
                               422 if error and request.method == "POST" else 200)


def _get(token):
    queue = jobs.queue()
    if not queue or not re.fullmatch(r"[-_a-zA-Z0-9]{32}", token):
        abort(404)
    rows = queue.list(g.user["id"], token)
    if not rows:
        abort(404)
    return rows[0]


@bp.get("/ludusbench/results/<token>")
@login_required
def result(token):
    item = _get(token)
    if request.args.get("status") == "1":
        return jsonify(state=item["state"])
    words = copy()
    labels = {**words["study"], **dict(zip(checks.PLAY, words["questions"]))}
    suggestions = {"S1": 4, "S2": 4, "S3": 4, "S4": 4, "leaves": 4, "L2": 2, "L3": 2,
                   "random_full_score": 2, "F2": 3, "F8": 3, "A1": 1, "A2": 1, "A3": 1,
                   "L1": 1, "L4": 1}
    reasons = {"pupil_could_not_read": 0, "time_ran_out": 1, "key_covers_too_little": 2,
               "question_only_in_picture": 3, "play_not_supported": 4, "engine_fault": 5}
    details = item.get("result") or {}
    if details.get("rows"):
        # Keep related checks in their original order inside each group.
        details["rows"].sort(key=lambda row: not row[2])
    hints = []
    if details.get("reason") in reasons:
        hints.append(words["reason"][reasons[details["reason"]]])
    for key, _, concern in details.get("rows", []):
        action = words["action"][suggestions.get(key, 5)]
        if concern and action not in hints:
            hints.append(action)
    if details.get("outcome") == "not_measured" and not hints:
        hints.append(words["unansweredBody"])
    hints.append(words["action"][0])
    return render_template("public/ludusbench_report.html", lb=words, item=item,
                           labels=labels, hints=hints)


@bp.post("/ludusbench/results/<token>/remove")
@login_required
def remove(token):
    _get(token)
    jobs.queue().forget(g.user["id"], token)
    return redirect(url_for(".submit", lang=current_locale()), code=303)
