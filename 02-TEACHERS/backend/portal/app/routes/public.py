from ..i18n import t, category_text
import json
import os
import secrets
from urllib.parse import urlsplit, urlunsplit

from flask import current_app, Blueprint, render_template, request, abort, g, redirect, url_for, flash, jsonify, make_response
from ..db import get_db, fetchall, fetchone, execute
from ..services.auth_service import can_preview_game, login_required, audit
from ..services.creations import external_runtime, CREATION_SECTIONS
from ..services import link_services
from ..services.profile_theme import read_theme, theme_style
from ..services.rate_limit import check_rate_limit, client_ip
from ..services import catalogue, ratings, game_activity, stars, members_only
from ..services.creation_metadata import CLASSROOM_MODES
from ..services.security import iso
from ..services.player_security import player_frame
from ..services.revival_copy import rt
from ..i18n import localized_url_for
from ..storage_paths import StoragePathError, resolve_under_game_version
from .. import config

bp = Blueprint("public", __name__)

# Keep legacy callers aligned with the catalogue's single pagination setting.
PAGE_SIZE = catalogue.PAGE_SIZE


def _current_version(db, game):
    version = None
    if "current_version" in game.keys() and game["current_version"]:
        version = fetchone(
            db,
            "SELECT * FROM game_versions WHERE game_id = ? AND version_number = ?",
            (game["id"], game["current_version"]),
        )
    if not version:
        version = fetchone(
            db,
            "SELECT * FROM game_versions WHERE game_id = ? ORDER BY version_number DESC LIMIT 1",
            (game["id"],),
        )
    return version


def _link_pending(db, game, version):
    """Leave existing public links alone. A private preview must not launch an unreviewed URL."""
    from ..services import link_review
    return (game["status"] != "published" and version is not None
            and link_review.needs_review(db, game["id"], version["version_number"]))


def _preview_runtime(db, game, version):
    pending = _link_pending(db, game, version)
    runtime = external_runtime(version)
    if pending and runtime:
        runtime = dict(runtime, url="", origin="")
    return runtime, pending


def _visible_lineage(db, game_id, user):
    """Return parent/root display fields only if the viewer may see that game."""
    if not game_id:
        return None
    row = fetchone(
        db,
        """SELECT g.slug, g.title, g.status, g.owner_id, u.username
           FROM games g JOIN users u ON u.id = g.owner_id
           WHERE g.id = ?""",
        (game_id,),
    )
    if not can_preview_game(user, row):
        return None
    return row


def _published_game_share_url(slug):
    """Use the configured public site, never the request's Host header."""
    base = urlsplit(config.PUBLIC_BASE_URL)
    path = url_for("public.game_detail", slug=slug)
    mount = base.path.rstrip("/")
    if mount and path != mount and not path.startswith(mount + "/"):
        path = mount + path
    return urlunsplit((base.scheme, base.netloc, path, "", ""))


@bp.get("/")
def home():
    with get_db() as db:
        featured = fetchall(
            db,
            """SELECT g.*, u.username, u.display_name, u.avatar_key, u.avatar_path FROM games g
               JOIN users u ON u.id = g.owner_id
               WHERE g.status = 'published'
                 AND NOT EXISTS (SELECT 1 FROM copyright_checks cq WHERE cq.game_id = g.id AND cq.state = 'open')
               ORDER BY g.featured DESC, g.published_at DESC LIMIT 8""",
        )
        popular = fetchall(
            db,
            """SELECT g.*, u.username, u.display_name, u.avatar_key, u.avatar_path FROM games g
               JOIN users u ON u.id = g.owner_id
               WHERE g.status = 'published'
                 AND NOT EXISTS (SELECT 1 FROM copyright_checks cq WHERE cq.game_id = g.id AND cq.state = 'open')
               ORDER BY g.play_count DESC, g.published_at DESC LIMIT 4""",
        )
        cats = fetchall(db, "SELECT * FROM categories WHERE is_active = 1 ORDER BY sort_order")
        count = fetchone(db, "SELECT COUNT(*) AS c FROM games WHERE status = 'published'")["c"]
        teachers = fetchone(
            db,
            "SELECT COUNT(DISTINCT owner_id) AS c FROM games WHERE status = 'published'",
        )["c"]
        plays = fetchone(
            db, "SELECT COALESCE(SUM(play_count),0) AS c FROM games WHERE status = 'published'"
        )["c"]
    return render_template(
        "public/home.html",
        featured=featured, popular=popular, categories=cats,
        game_count=count, teacher_count=teachers, play_total=plays,
    )


@bp.get("/explore")
@bp.get("/games")
def explore():
    filters = catalogue.filters_from(request.args, default_sort="discover")
    if filters["sort"] == "discover":
        seed = request.args.get("seed", "")
        if not catalogue.valid_seed(seed):
            values = {key: value for key, value in filters.items() if value and key != "sort"}
            values.update(sort="discover", seed=catalogue.daily_seed())
            endpoint = "public.explore"
            target = localized_url_for(endpoint, **values)
            if request.path.endswith("/explore"):
                target = target.replace("/games?", "/explore?", 1)
            return redirect(target)
        filters["seed"] = seed
    with get_db() as db:
        result = catalogue.browse(db, filters, request.args.get("page"))
        cats = fetchall(db, "SELECT * FROM categories WHERE is_active = 1 ORDER BY sort_order")
        ages = catalogue.age_levels(db)
    labels = {"q": "common.actions.search", "category": "catalog.filter.category",
              "type": "catalog.filter.creationType", "age": "catalog.filter.ageLevel",
              "mode": "catalog.filter.classroomMode", "subject": "catalog.filter.subject",
              "creator": "catalog.filter.creator"}
    active_chips = []
    for key, label_key in labels.items():
        if filters[key]:
            label = t(label_key) + ": " + filters[key]
            display = next((category_text(cat) for cat in cats if cat["slug"] == filters[key]), filters[key]) if key == "category" else filters[key]
            active_chips.append({"label": display, "aria": rt("Remove the filter {name}", name=label),
                                 "args": {**filters, key: ""}})
    from ..services.lesson_moments import MOMENTS
    if filters["moment"] in MOMENTS:
        name = t("creator.moment." + filters["moment"])
        active_chips.append({"label": name, "aria": rt("Remove the filter {name}", name=name),
                             "args": {**filters, "moment": ""}})
    shuffle_seed = None
    if result["total"] > 1 and filters["sort"] == "discover":
        shuffle_seed = secrets.token_hex(4)
        while shuffle_seed == filters["seed"]:
            shuffle_seed = secrets.token_hex(4)
    return render_template(
        "public/explore.html", **result, categories=cats, filters=filters,
        ages=ages, classroom_modes=CLASSROOM_MODES, q=filters["q"],
        shuffle_seed=shuffle_seed, active_chips=active_chips, active_count=len(active_chips),
    )


@bp.get("/games/<slug>")
def game_detail(slug):
    with get_db() as db:
        game = fetchone(
            db,
            """SELECT g.*, u.username, u.display_name, u.avatar_key, u.avatar_path, u.bio, l.name AS licence_name, l.slug AS licence_slug,
                      l.summary AS licence_summary, l.allows_copy, l.allows_remix, l.requires_attribution
               FROM games g
               JOIN users u ON u.id = g.owner_id
               JOIN licences l ON l.id = g.licence_id
               WHERE g.slug = ?""",
            (slug,),
        )
        if not can_preview_game(g.user, game):
            abort(404)
        cats = fetchall(
            db,
            """SELECT c.* FROM categories c
               JOIN game_categories gc ON gc.category_id = c.id
               WHERE gc.game_id = ?""",
            (game["id"],),
        )
        version = _current_version(db, game)
        if config.CLEAN_INSTANCE:
            from .identity import share_game
            g.share_game = share_game(db, slug)
        if config.CLEAN_INSTANCE and game["creation_type"] == "paper":
            from ..services import paper
            from ..services.publication.control import require_game
            require_game(db, game_id=game["id"])
            activity = paper.unpack(version)
            if not activity:
                abort(404)
            g.paper_detail = True
            return render_template("public/paper.html", game=game, activity=activity, categories=cats,
                share_url=_published_game_share_url(slug) if game["status"] == "published" else None)
        external, link_pending = _preview_runtime(db, game, version)
        locked = members_only.is_members_only(db, game["id"])
        copy_locked = members_only.in_carousel(db, game["id"])
        parent = _visible_lineage(db, game["parent_game_id"], g.user)
        root = None
        if game["root_game_id"] and game["root_game_id"] != game["parent_game_id"]:
            root = _visible_lineage(db, game["root_game_id"], g.user)
        remixes = fetchall(
            db,
            """SELECT g.slug, g.title, u.username FROM games g
               JOIN users u ON u.id = g.owner_id
               WHERE g.parent_game_id = ? AND g.status = 'published' LIMIT 20""",
            (game["id"],),
        )
    return render_template(
        "public/game_detail.html",
        game=game, categories=cats, version=version, parent=parent, root=root, remixes=remixes,
        external=external, link_pending=link_pending,
        share_url=_published_game_share_url(game["slug"]) if game["status"] == "published" else None,
        members_only=locked,
        may_copy=not copy_locked or members_only.may_copy(g.user, game),
    )


@bp.get("/games/<slug>/play")
def game_play(slug):
    with get_db() as db:
        game = fetchone(
            db,
            """SELECT g.*, u.username FROM games g JOIN users u ON u.id = g.owner_id WHERE g.slug = ?""",
            (slug,),
        )
        if not can_preview_game(g.user, game):
            abort(404)
        if game["status"] == "published" and not g.user and members_only.is_members_only(db, game["id"]):
            # The owner's Game carousel games are free for signed-in teachers (6 Nov 2026). Visitors get
            # the sign-in card: no frame or external address, and no play is counted.
            return make_response(render_template("public/play.html", game=game, external=None,
                                                 sign_in_to_play=True), 401)
        version = _current_version(db, game)
        if _link_pending(db, game, version):
            abort(404)
        preview = False
        if config.CLEAN_INSTANCE:
            from .identity import preview_read, share_game
            g.share_game = share_game(db, slug)
            preview = preview_read()
    if game["status"] == "published" and not preview:
        # One open per browser per game per day. A refresh in that browser
        # must not walk the public "Most opened" sort. A new browser still counts.
        # The counter opens a connection of its own, so it is asked only once this request has handed its own back.
        # The clean install gives each process one connection and no overflow: asked while holding one, the counter
        # waited ten seconds for itself and the page failed (VPS practice run, 29 Nov 2026).
        who = stars.session_rater(create=True)
        allowed, _retry = check_rate_limit(
            "play_open", key=f"{game['id']}:{who}", limit=10000, key_limit=1, window_seconds=86400)
        if allowed or g.user:
            with get_db() as db:
                if allowed:
                    db.execute("UPDATE games SET play_count = play_count + 1 WHERE id = ?", (game["id"],))
                if g.user:
                    ratings.record_play(db, g.user["id"], game["id"], version["id"] if version else None)
        # Star ratings need a play first; visitors carry it in the signed session.
        stars.mark_played(game["id"])
    external = external_runtime(version)
    if (config.CLEAN_INSTANCE and external and external["url"] and not preview
            and request.args.get("go") in (("out",) if external["inside"] else ("1", "out"))):
        # Pressing a game opens it at once (the owner, 28 Dec 2026). The address is the game's own, stored and checked;
        # nothing in this request can change where it leads. A game that plays inside our page starts there instead.
        away = redirect(external["url"], 302)
        away.well_destination = external["url"]  # the same mark as in the Game Well, read by security_headers
        away.headers["Referrer-Policy"] = "no-referrer"
        return stars.attach_visitor_cookie(away)
    if external and external["url"] and external["type"] == "external_embed" and not config.CLEAN_INSTANCE:
        g.external_frame_origin = external["origin"]
    frame_url, frame_max_age = ("", 0) if external else player_frame(game)
    return stars.attach_visitor_cookie(make_response(render_template(
        "public/play.html", game=game, external=external, frame_url=frame_url, frame_max_age=frame_max_age)))


def inside_page(title, url):
    """A page of ours with nothing on it but the frame of one game on another website, for a frame of ours.

    So the pages around it keep their own rule (frames from this website only), and the game can reach no address but
    the one its teacher gave: a game that sends its frame on to another website shows nothing.
    """
    response = make_response(render_template("public/inside.html", title=title, url=url))
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'self'; frame-src https://" + urlsplit(url).hostname
        + "; frame-ancestors 'self'; base-uri 'none'; object-src 'none'; form-action 'none'")
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@bp.get("/games/<slug>/inside")
def game_inside(slug):
    """The game of another website that plays inside our page. Every rule of the play page counts here too."""
    if not config.CLEAN_INSTANCE:
        abort(404)
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE slug = ?", (slug,))
        if not can_preview_game(g.user, game):
            abort(404)
        if game["status"] == "published" and not g.user and members_only.is_members_only(db, game["id"]):
            abort(404)
        version = _current_version(db, game)
        if _link_pending(db, game, version):
            abort(404)
    external = external_runtime(version)
    if not external or not external["url"] or not external["inside"]:
        abort(404)
    if request.headers.get("Sec-Fetch-Dest") == "document":
        # Opened by itself, another website would stand under our address with nothing around it.
        return redirect(url_for("public.game_detail", slug=game["slug"]), 302)
    return inside_page(game["title"], external["url"])


@bp.get("/dashboard/link-preview")
@login_required
def link_preview():
    """In the publish form: the teacher sees how the game looks inside our page before it is sent in.

    Only for a frame on our own page and only for the services we know, so that nobody can be sent a link of ours that
    shows another website.
    """
    if (not config.CLEAN_INSTANCE or request.headers.get("Sec-Fetch-Dest") != "iframe"
            or request.headers.get("Sec-Fetch-Site") != "same-origin"):
        abort(404)
    from ..services.creations import public_creation_url
    try:
        url = public_creation_url(request.args.get("url"))
    except ValueError:
        abort(404)
    service = link_services.published(url)
    if not service or not service.inside:
        abort(404)
    return inside_page(service.name, url)


@bp.get("/games/<slug>/source")
def game_source(slug):
    with get_db() as db:
        game = fetchone(
            db,
            """SELECT g.*, u.username, l.allows_copy, l.name AS licence_name, l.requires_attribution
               FROM games g JOIN users u ON u.id = g.owner_id JOIN licences l ON l.id = g.licence_id
               WHERE g.slug = ?""",
            (slug,),
        )
        if not can_preview_game(g.user, game):
            abort(404)
        # The owner's Game carousel games are never shown as code except to their owner and admins;
        # other games' code is for signed-in accounts (6 Nov 2026).
        if members_only.in_carousel(db, game["id"]):
            if not members_only.may_copy(g.user, game):
                abort(404)
        else:
            is_owner = g.user and (
                g.user.get("id") == game["owner_id"] or g.user.get("role") in ("admin", "moderator")
            )
            if not (is_owner or (game["status"] == "published" and game["allows_copy"])):
                abort(404)
            if not g.user:
                return redirect(url_for("auth.login", next=url_for("public.game_source", slug=slug)))
        version = _current_version(db, game)
        if version and version["runtime_type"] != "hosted":
            abort(404)
        source = ""
        if version and version["html_path"]:
            try:
                p = resolve_under_game_version(
                    version["html_path"], game["public_id"], version["version_number"]
                )
                if not p.is_symlink() and p.is_file():
                    source = p.read_text(encoding="utf-8", errors="replace")
            except (OSError, StoragePathError, TypeError, ValueError):
                source = "<!-- source unavailable -->"
    return render_template(
        "public/source.html",
        game=game,
        version=version,
        source=source,
        is_package=bool(version and version["source_zip_path"]),
    )


@bp.get("/avatars/<username>/<filename>")
def profile_photo(username, filename):
    from flask import send_file
    from ..services.avatars import PHOTO_NAME, photo_path
    if not PHOTO_NAME.fullmatch(filename):
        abort(404)
    with get_db() as db:
        user = fetchone(db, """SELECT id FROM users WHERE username = ? COLLATE NOCASE
                AND avatar_path = ? AND status = 'active' AND email_verified_at IS NOT NULL""",
                (username, filename))
    if not user:
        abort(404)
    try:
        path = photo_path(user["id"], filename)
        if not path.is_file():
            abort(404)
        response = send_file(path, mimetype="image/webp", conditional=False)
    except (OSError, StoragePathError):
        abort(404)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.get("/covers/<username>/<filename>")
def profile_cover(username, filename):
    from flask import send_file
    from ..services.avatars import PHOTO_NAME, cover_path
    if not PHOTO_NAME.fullmatch(filename):
        abort(404)
    with get_db() as db:
        user = fetchone(db, """SELECT id FROM users WHERE username = ? COLLATE NOCASE
                AND cover_path = ? AND status = 'active' AND email_verified_at IS NOT NULL""",
                (username, filename))
    if not user:
        abort(404)
    try:
        path = cover_path(user["id"], filename)
        if not path.is_file():
            abort(404)
        response = send_file(path, mimetype="image/webp", conditional=False)
    except (OSError, StoragePathError):
        abort(404)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.get("/teachers/<username>")
@bp.get("/@<username>")
def teacher_profile(username):
    with get_db() as db:
        user = fetchone(
            db,
            "SELECT id, username, display_name, bio, created_at, avatar_key, avatar_path, profile_theme, cover_mode, cover_path, cover_text FROM users WHERE username = ? COLLATE NOCASE AND status = 'active'",
            (username,),
        )
        if not user:
            abort(404)
        filters = catalogue.filters_from(request.args)
        if filters["sort"] == "discover":
            filters["sort"] = "newest"
        result = catalogue.browse(db, filters, request.args.get("page"), owner_id=user["id"])
        totals = catalogue.creator_totals(db, user["id"])
        plays = sum(row["plays"] for row in totals)
        creation_total = sum(row["count"] for row in totals)
    sections = [(kind, label, [game for game in result["games"] if game["creation_type"] == kind])
                for kind, label in CREATION_SECTIONS.items()]
    section_counts = {row["creation_type"]: row["count"] for row in totals}
    from ..services.avatars import cover_details
    return render_template("public/teacher.html", teacher=user, **result, plays=plays,
                           creation_total=creation_total, filters=filters, section_counts=section_counts,
                           sections=sections, cover=cover_details(user), profile_style=theme_style(read_theme(user["profile_theme"])))


@bp.get("/categories/<slug>")
def category_page(slug):
    with get_db() as db:
        cat = fetchone(db, "SELECT * FROM categories WHERE slug = ? AND is_active = 1", (slug,))
        if not cat:
            abort(404)
        filters = catalogue.filters_from(request.args, category=cat["slug"])
        if filters["sort"] == "discover":
            seed = request.args.get("seed", "")
            if not catalogue.valid_seed(seed):
                return redirect(localized_url_for("public.category_page", slug=slug, sort="discover",
                                                  seed=catalogue.daily_seed()))
            filters["seed"] = seed
        result = catalogue.browse(db, filters, request.args.get("page"))
    return render_template("public/category.html", category=cat, filters=filters, **result)


@bp.get("/about")
def about():
    return render_template("public/about.html")


@bp.get("/how-it-works")
def how_it_works():
    return render_template("public/how_it_works.html")


@bp.get("/publish-guide")
def publish_guide():
    return render_template("public/publish_guide.html")


@bp.get("/terms")
def terms():
    return render_template("public/terms.html")


@bp.get("/privacy")
def privacy():
    return render_template("public/privacy.html")


@bp.get("/community-guidelines")
def community_guidelines():
    return render_template("public/community_guidelines.html")


REPORT_REASONS = {
    "unsafe": "Unsafe or inappropriate content",
    "copyright": "Copyright or licence concern",
    "privacy": "Privacy or personal information",
    "broken": "Broken or misleading game",
    "incorrect": "Incorrect educational content",
    "other": "Other concern",
}

def _report_revision(db, game_id):
    from ..services.publication_inventory import DIGEST

    values = request.args.getlist("release")
    if not values:
        return None
    if len(values) != 1 or request.args.getlist("from") != ["cbg"] or not DIGEST.fullmatch(values[0]):
        abort(404)
    revision = fetchone(db, """SELECT r.version_number,r.release_digest FROM publication_revisions r
        JOIN catalogue_listings l ON l.listed_sha256=r.revision_sha256 AND l.game_id=r.game_id
        WHERE r.game_id=? AND r.release_digest=?""", (game_id, values[0]))
    if not revision:
        from ..services.publication.files import bounded

        state = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?",
                         (f"grace:{game_id}",))
        grace = json.loads(state["value_bytes"]) if state else {}
        roots = current_app.extensions.get("publication_paths")
        if (roots and grace.get("release") == values[0] and grace["until"] > iso()
                and bounded(roots.public, "r/" + values[0]).is_dir()):
            revision = fetchone(db, """SELECT version_number,release_digest FROM publication_revisions
                WHERE game_id=? AND release_digest=? ORDER BY created_at DESC LIMIT 1""",
                (game_id, values[0]))
    if not revision:
        abort(404)
    return revision


@bp.get("/games/<slug>/report")
def report_page(slug):
    with get_db() as db:
        game = fetchone(db, """SELECT g.id,g.title FROM games g JOIN users u ON u.id=g.owner_id
            WHERE g.slug=? AND g.status='published' AND u.status='active'""", (slug,))
        if not game:
            abort(404)
        revision = _report_revision(db, game["id"])
    query = {"release": revision["release_digest"], "from": "cbg"} if revision else {}
    return render_template("public/report.html", game=game, revision=revision, reasons=REPORT_REASONS,
                           action=url_for("public.report_game", slug=slug, **query))


@bp.post("/games/<slug>/report")
def report_game(slug):
    """Create one actionable moderation report without exposing reporter data."""
    reason_key = (request.form.get("reason") or "").strip().lower()
    details = (request.form.get("details") or "").strip()[:1200]
    if request.form.get("website"):
        abort(400)
    if reason_key not in REPORT_REASONS:
        abort(400, t('errors.reportReason'))
    if reason_key == "other" and len(details) < 10:
        abort(400, t('errors.reportDetails'))

    allowed, retry_after = check_rate_limit(
        "game_report", key=game_activity.visitor_key(g.user), limit=12, window_seconds=3600
    )
    if not allowed:
        abort(429, t('errors.tooManyReports', minutes=(max(1, retry_after // 60))))
    if not g.user:
        for action, limit, window, key in (
            ("anonymous_report_hour", 5, 3600, ""),
            ("anonymous_report_day", 20, 86400, ""),
            # The shared key limit is half the IP limit: 20 across networks.
            ("anonymous_report_game", 40, 3600, "game:" + slug),
        ):
            allowed, retry_after = check_rate_limit(action, key=key, limit=limit, window_seconds=window)
            if not allowed:
                abort(429, t('errors.tooManyReports', minutes=max(1, retry_after // 60)))

    with get_db() as db:
        # Serialize on the game for anonymous and authenticated submissions.
        if getattr(db, "dialect_name", "sqlite") == "mysql":
            game = fetchone(db, "SELECT id,slug,status FROM games WHERE slug=? FOR UPDATE", (slug,))
        else:
            db.execute("BEGIN IMMEDIATE")
            game = fetchone(db, "SELECT id, slug, status FROM games WHERE slug = ?", (slug,))
        if not game or game["status"] != "published":
            abort(404)
        revision = _report_revision(db, game["id"])
        release = revision["release_digest"] if revision else None
        version = revision["version_number"] if revision else None
        reporter_id = g.user["id"] if g.user else None
        if reporter_id:
            duplicate = fetchone(db, """SELECT id FROM reports WHERE game_id=? AND reporter_id=?
                AND COALESCE(release_digest,'')=? AND status IN ('open','reviewing')""", (game["id"], reporter_id, release or ''))
        else:
            # Collapse identical anonymous reports for an hour. Return the
            # same acknowledgement; never reveal whether someone else reported.
            from datetime import timedelta
            from ..services.security import utcnow
            duplicate = fetchone(db, """SELECT id FROM reports WHERE game_id=? AND reporter_id IS NULL
                AND reason=? AND details=? AND created_at>=? AND COALESCE(release_digest,'')=? AND status IN ('open','reviewing')""",
                (game["id"], REPORT_REASONS[reason_key], details, iso(utcnow() - timedelta(hours=1)), release or ""))
        if duplicate:
            if request.accept_mimetypes.best == "application/json":
                return jsonify(ok=True), 202
            flash(t('flash.reportDuplicate' if reporter_id else 'flash.reportReceived'),
                  "warn" if reporter_id else "success")
            return redirect(url_for("public.game_detail", slug=slug))
        cur = execute(
            db,
            """INSERT INTO reports(game_id,reporter_id,reason,details,status,created_at,version_number,release_digest)
               VALUES (?,?,?,?,?,?,?,?)""",
            (game["id"], reporter_id, REPORT_REASONS[reason_key], details, "open", iso(), version, release),
        )
        report_meta = {"game_id": game["id"], "reason": reason_key}
        if reason_key in {"unsafe", "privacy"} and fetchone(db, """SELECT 1 FROM catalogue_listings
                 WHERE game_id=? AND listed_sha256 IS NOT NULL""", (game["id"],)):
            import hmac

            prefix = game_activity.network_prefix(client_ip())
            secret = current_app.secret_key
            if isinstance(secret, str):
                secret = secret.encode()
            report_meta["publication_network"] = hmac.digest(
                secret, ("publication-report:" + prefix).encode(), "sha256").hex()
        audit(
            db,
            reporter_id,
            "game.report",
            "report",
            str(cur.lastrowid),
            report_meta,
        )
    if request.accept_mimetypes.best == "application/json":
        return jsonify(ok=True), 202
    flash(t('flash.reportReceived'), "success")
    return redirect(url_for("public.game_detail", slug=slug))


@bp.get("/g/<code>")
def short_game(code):
    game_id = game_activity.decode_short_code(code)
    if not game_id:
        abort(404)
    with get_db() as db:
        game = fetchone(db, """SELECT gm.slug FROM games gm JOIN users u ON u.id=gm.owner_id
            WHERE gm.id=? AND gm.status='published' AND u.status='active'""", (game_id,))
    if not game:
        abort(404)
    # Temporary redirect so an unpublish or slug change takes effect immediately.
    return redirect(url_for("public.game_detail", slug=game["slug"]))


@bp.post("/api/community/game/<slug>/activity")
def record_game_activity(slug):
    event = request.form.get("event")
    if event not in game_activity.EVENTS:
        abort(400)
    allowed, retry = check_rate_limit("game_activity_ip", limit=60, window_seconds=3600)
    if not allowed:
        return jsonify(error="Too many requests."), 429, {"Retry-After": str(retry)}
    visitor = game_activity.visitor_key(g.user)
    allowed, retry = check_rate_limit("game_activity", key=visitor, limit=1200, window_seconds=3600)
    if not allowed:
        return jsonify(error="Too many requests."), 429, {"Retry-After": str(retry)}
    with get_db() as db:
        lock = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
        if not lock:
            db.execute("BEGIN IMMEDIATE")
        game = fetchone(db, """SELECT gm.id,gm.owner_id,gm.status,u.status AS owner_status FROM games gm
            JOIN users u ON u.id=gm.owner_id WHERE gm.slug=?""" + lock, (slug,))
        if not game or game["status"] != "published" or game["owner_status"] != "active":
            abort(404)
        # Creators reviewing their own games should not climb their own chart, and visitors cannot play
        # members-only games, so their play starts there are not counted either.
        counted = not g.user or g.user["id"] != game["owner_id"]
        if counted and not g.user and members_only.is_members_only(db, game["id"]):
            counted = False
        if counted:
            game_activity.record(db, game, event, visitor, network=game_activity.network_prefix(client_ip()))
    # Do not reveal whether the visitor's event changed a public count.
    return jsonify(ok=True)


@bp.get("/health")
def health():
    """Plain JSON for deployment checks. Not linked in public navigation."""
    return {
        "ok": True,
        "service": "classboard-games-creator-portal",
        "base": "/",
        "version": config.PORTAL_VERSION,
    }


@bp.get("/health/ready")
def readiness():
    """Dependency-aware readiness check without exposing credentials or paths."""
    checks = {"database": False, "schema": False, "storage": False}
    try:
        from ..migrations import MIGRATIONS

        required_schema = max(version for version, _name, _fn in MIGRATIONS)
        with get_db() as db:
            row = fetchone(db, "SELECT 1 AS ok")
            migrated = fetchone(db, """SELECT MAX(version) AS version,
                MAX(CASE WHEN version=22 AND name='publication' THEN 1 ELSE 0 END) AS publication
                FROM schema_migrations""")
            checks["database"] = bool(row and row["ok"] == 1)
            checks["schema"] = bool(
                migrated and migrated["version"] is not None
                and migrated["version"] >= required_schema and migrated["publication"]
            )
    except Exception:
        checks["database"] = False
        checks["schema"] = False

    try:
        checks["storage"] = config.STORAGE.is_dir() and os.access(config.STORAGE, os.R_OK | os.W_OK)
    except (OSError, AttributeError):
        checks["storage"] = False

    ready = all(checks.values())
    return {
        "ok": ready,
        "service": "classboard-games-creator-portal",
        "version": config.PORTAL_VERSION,
        "checks": checks,
    }, 200 if ready else 503
