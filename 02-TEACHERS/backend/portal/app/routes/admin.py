from .. import config
from ..i18n import t
from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort, current_app
from ..db import get_db, fetchall, fetchone, execute
from ..services.auth_service import admin_required, audit
from ..services.ratings import RatingError, moderate
from ..services import comments as comment_service, stars as star_service
from ..services.security import iso
from ..services.game_search_content import ensure_current_index
from ..services.game_activity import record_publication, totals as activity_totals
from ..services.creations import external_runtime
from ..services import copyright_check, owner_holds, publication_queue
from ..services.revival_copy import rt
from .public import _current_version

bp = Blueprint("admin", __name__)


@bp.get("/admin")
@admin_required
def home():
    with get_db() as db:
        stats = {
            "users": fetchone(db, "SELECT COUNT(*) AS c FROM users")["c"],
            "published": fetchone(db, "SELECT COUNT(*) AS c FROM games WHERE status='published'")["c"],
            "pending": fetchone(db, "SELECT COUNT(*) AS c FROM games WHERE status='pending_review'")["c"],
            "reports": fetchone(db, "SELECT COUNT(*) AS c FROM reports WHERE status='open'")["c"],
            "quarantined": fetchone(db, "SELECT COUNT(*) AS c FROM games WHERE status='quarantined'")["c"],
            "copyright": fetchone(db, """SELECT COUNT(*) AS c FROM copyright_checks c JOIN games gm ON gm.id=c.game_id
                                         WHERE c.state='open'""")["c"],
        }
        recent = fetchall(
            db,
            """SELECT a.*, u.username FROM audit_events a
               LEFT JOIN users u ON u.id = a.actor_id
               ORDER BY a.id DESC LIMIT 15""",
        )
        activity = activity_totals(db)
    return render_template("admin/home.html", stats=stats, recent=recent, activity=activity)


@bp.get("/admin/users")
@admin_required
def users():
    with get_db() as db:
        rows = fetchall(db, "SELECT id,username,email,role,status,created_at,last_login_at FROM users ORDER BY id DESC")
    return render_template("admin/users.html", users=rows)


@bp.post("/admin/users/<int:user_id>/status")
@admin_required
def user_status(user_id):
    status = request.form.get("status")
    if status not in ("active", "suspended", "pending"):
        abort(400)
    with get_db() as db:
        current = fetchone(db, "SELECT id,status FROM users WHERE id = ?", (user_id,))
        if not current:
            abort(404)
        if status != "active":
            # A temporary suspension must not make a copied session usable
            # again when staff restores the account. Revoke in this transaction.
            execute(db, """UPDATE users SET status = ?, updated_at = ?,
                        auth_version = COALESCE(auth_version, 1) + 1 WHERE id = ?""",
                    (status, iso(), user_id))
            execute(db, "DELETE FROM sessions WHERE user_id = ?", (user_id,))
        else:
            execute(db, "UPDATE users SET status = ?, updated_at = ? WHERE id = ?", (status, iso(), user_id))
        update = current_app.extensions.get("lesson_account_visibility")
        if update and (current["status"] == "active") != (status == "active"):
            update(db, user_id, status == "active")
        # D94: a suspended teacher's games leave every public page; reinstating puts exactly those back.
        games_hidden = games_restored = 0
        if current["status"] == "active" and status != "active":
            games_hidden = owner_holds.hide_games(db, user_id)
        elif current["status"] != "active" and status == "active":
            games_restored = owner_holds.restore_games(db, user_id)
        if current["status"] != status:
            if status != "active":
                publication_queue.outbox(db, "creator_card", user_id, "owner_status")
            for row in fetchall(db, """SELECT g.id FROM games g JOIN catalogue_listings l
                ON l.game_id=g.id WHERE g.owner_id=?""", (user_id,)):
                publication_queue.withdraw(db, row["id"], "owner_status")
        audit(db, g.user["id"], "admin.user_status", "user", str(user_id),
              {"status": status, "games_hidden": games_hidden, "games_restored": games_restored})
    flash(t('flash.userUpdated'), "success")
    return redirect(url_for("admin.users"))


@bp.get("/admin/games")
@admin_required
def games():
    from ..services import game_lesson_ready
    with get_db() as db:
        rows = fetchall(
            db,
            """SELECT g.*, u.username,
                      EXISTS(SELECT 1 FROM game_carousel c WHERE c.game_id = g.id) AS in_carousel,
                      v.version_number AS lesson_version, v.validation_json AS lesson_validation,
                      lt.game_version_id IS NOT NULL AS lesson_trusted
               FROM games g JOIN users u ON u.id = g.owner_id
               LEFT JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
               LEFT JOIN lesson_trust lt ON lt.game_version_id=v.id
               ORDER BY g.updated_at DESC LIMIT 200""",
        )
        # D94: a ban that stands, and how many of the owner's games are banned (three strikes).
        banned = {row["game_id"] for row in fetchall(db, "SELECT game_id FROM game_bans WHERE lifted_at IS NULL")}
        strikes = {row["owner_id"]: row["c"] for row in fetchall(
            db, "SELECT owner_id, COUNT(*) AS c FROM game_bans WHERE lifted_at IS NULL GROUP BY owner_id")}
        rows = [dict(row, banned=row["id"] in banned, owner_strikes=strikes.get(row["owner_id"], 0)) for row in rows]
        rows = [dict(row, lesson_declaration=game_lesson_ready.declaration(
            {"validation_json": row["lesson_validation"]})) for row in rows]
    return render_template("admin/games.html", games=rows, ban_reasons=BAN_REASON_LABELS)


# D94: why a game was banned, as staff choose it and as its teacher reads it.
BAN_REASON_LABELS = (
    ("copied_game", "Copied game"),
    ("pictures", "Other people's pictures"),
    ("music", "Other people's music or sounds"),
    ("fonts", "Unlicensed fonts"),
    ("characters", "Famous characters or brands"),
    ("other", "Other copyright reason"),
)


def _back_to(where):
    if where == "copyright" and "admin.copyright" in current_app.view_functions:
        return redirect(url_for("admin.copyright"))
    return redirect(url_for("admin.games"))


@bp.post("/admin/games/<int:game_id>/ban")
@admin_required
def game_ban(game_id):
    reason = (request.form.get("reason") or "").strip()
    note = (request.form.get("note") or "").strip()[:1000]
    if reason not in copyright_check.BAN_REASONS:
        abort(400)
    with get_db() as db:
        if getattr(db, "dialect_name", "sqlite") != "mysql":
            db.execute("BEGIN IMMEDIATE")
        game = fetchone(db, "SELECT * FROM games WHERE id = ?" + (
            " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""), (game_id,))
        if not game:
            abort(404)
        if copyright_check.ban(db, game, g.user["id"], reason, note):
            audit(db, g.user["id"], "admin.game_ban", "game", str(game_id), {"reason": reason})
    flash(rt("The game is banned. Its teacher sees why."), "success")
    return _back_to(request.form.get("next"))


@bp.get("/admin/copyright")
@admin_required
def copyright():
    """D94: every game the copyright check flagged, held ones first, with what it found and the teacher's answer."""
    import json
    with get_db() as db:
        rows = fetchall(db, """SELECT c.*, gm.title, gm.slug, gm.status AS game_status, gm.owner_id,
                                      u.username, u.display_name
                               FROM copyright_checks c JOIN games gm ON gm.id=c.game_id
                               JOIN users u ON u.id=gm.owner_id
                               WHERE c.state='open'
                               ORDER BY CASE c.level WHEN 'held' THEN 0 ELSE 1 END, c.id DESC LIMIT 200""")
        strikes = {row["owner_id"]: row["c"] for row in fetchall(
            db, "SELECT owner_id, COUNT(*) AS c FROM game_bans WHERE lifted_at IS NULL GROUP BY owner_id")}
        checks = [dict(row, findings=json.loads(row["findings"]), strikes=strikes.get(row["owner_id"], 0))
                  for row in rows]
    return render_template("admin/copyright.html", checks=checks, ban_reasons=BAN_REASON_LABELS,
                           sign_labels=SIGN_LABELS)


# D94: what each sign means, as staff read it (the teacher reads a fuller sentence in the page script).
SIGN_LABELS = {
    "banned_file": "Same file as a banned game",
    "banned_picture": "Same picture as a banned game",
    "portal_code": "Code from a commercial games website",
    "music_code": "Music with a recording code",
    "store_purchase": "Bought from an online store",
    "stock_photo": "Stock photo agency tag",
    "font_vendor": "Font that is not free to share",
    "famous_name": "Famous character or brand named",
    "search_picture": "Picture loaded from search results",
    "copyright_line": "Someone else's copyright line",
    "unreadable": "Part of the game could not be checked",
}


@bp.post("/admin/copyright/<int:game_id>/through")
@admin_required
def copyright_through(game_id):
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,))
        if not game:
            abort(404)
        if copyright_check.let_through(db, game, g.user["id"]):
            audit(db, g.user["id"], "admin.copyright_through", "game", str(game_id))
    flash(rt("Let through. The game is no longer flagged."), "success")
    return redirect(url_for("admin.copyright"))


@bp.post("/admin/games/<int:game_id>/unban")
@admin_required
def game_unban(game_id):
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,))
        if not game:
            abort(404)
        if copyright_check.lift_ban(db, game, g.user["id"]):
            audit(db, g.user["id"], "admin.game_unban", "game", str(game_id))
    flash(rt("The ban is lifted and the game is public again."), "success")
    return _back_to(request.form.get("next"))


@bp.post("/admin/games/<int:game_id>/status")
@admin_required
def game_status(game_id):
    status = request.form.get("status")
    featured = request.form.get("featured")
    # The Game carousel: the owner's selection of games for the Class Cup (6 Nov 2026).
    carousel = request.form.get("carousel")
    statuses = ("published", "unpublished", "quarantined", "archived", "pending_review", "draft")
    if ((status is not None and status not in statuses)
            or (featured is not None and featured not in ("0", "1"))
            or (carousel is not None and carousel not in ("0", "1"))
            or (status is None and featured is None and carousel is None)):
        abort(400)
    if carousel is not None and (config.CLEAN_INSTANCE or g.user["role"] != "admin"):
        # The Game carousel is the owner's own selection; moderators keep the other controls.
        abort(403)
    with get_db() as db:
        lock = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
        if not lock:
            db.execute("BEGIN IMMEDIATE")
        before = fetchone(db, "SELECT id,status,owner_id FROM games WHERE id = ?" + lock, (game_id,))
        if not before:
            abort(404)
        if status is not None and status != before["status"] and copyright_check.active_ban(db, game_id):
            # D94: a banned game changes only through "Lift the ban", which is for admins.
            flash(rt("This game is banned. Lift the ban first."), "error")
            return redirect(url_for("admin.games"))
        owner = fetchone(db, "SELECT status FROM users WHERE id = ?", (before["owner_id"],))
        if status == "published" and (not owner or owner["status"] != "active"):
            # D94: never public while its teacher is suspended; it comes back with the account.
            copyright_check.set_status(db, game_id, before["owner_id"], "published", iso())
            execute(db, """UPDATE copyright_checks SET state='cleared', decided_by=?, decided_at=?
                           WHERE game_id=? AND state='open'""", (g.user["id"], iso(), game_id))
            audit(db, g.user["id"], "admin.game_status", "game", str(game_id),
                  {"status": status, "owner_hold": True})
            flash(rt("Its teacher is suspended, so the game waits and comes back with the account."), "success")
            return redirect(url_for("admin.games"))
        was_member = carousel is not None and bool(fetchone(db, "SELECT game_id FROM game_carousel WHERE game_id = ?", (game_id,)))
        joining = carousel == "1" and not was_member
        if joining:
            # Carousel games are kept for signed-in teachers, which only works for games that play on
            # ClassBoard itself: one that opens on its creator's site cannot be kept (6 Nov 2026). The rule
            # guards joining only: the same form keeps a game that is already in the carousel there.
            row = fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,))
            if row["creation_type"] != "game" or external_runtime(_current_version(db, row)):
                flash(t("admin.carouselOnlyGames"), "error")
                return redirect(url_for("admin.games"))
        if status in statuses:
            published_at = iso() if status == "published" else None
            if status == "published":
                ensure_current_index(db, game_id)
                execute(
                    db,
                    "UPDATE games SET status = ?, published_at = COALESCE(published_at, ?), updated_at = ? WHERE id = ?",
                    (status, published_at, iso(), game_id),
                )
                record_publication(db, game_id, already_public=before["status"] == "published")
                # D94: staff putting a game up decide its open copyright check.
                execute(db, """UPDATE copyright_checks SET state='cleared', decided_by=?, decided_at=?
                               WHERE game_id=? AND state='open'""", (g.user["id"], iso(), game_id))
            else:
                execute(db, "UPDATE games SET status = ?, updated_at = ? WHERE id = ?", (status, iso(), game_id))
        if featured in ("0", "1"):
            execute(db, "UPDATE games SET featured = ?, updated_at = ? WHERE id = ?", (int(featured), iso(), game_id))
        if carousel == "1":
            if not fetchone(db, "SELECT game_id FROM game_carousel WHERE game_id = ?", (game_id,)):
                execute(db, "INSERT INTO game_carousel (game_id, added_by, added_at) VALUES (?, ?, ?)",
                        (game_id, g.user["id"], iso()))
        elif carousel == "0":
            execute(db, "DELETE FROM game_carousel WHERE game_id = ?", (game_id,))
        if joining or (carousel == "0" and was_member):
            publication_queue.withdraw(db, game_id, "carousel_change", force=True)
        elif status is not None and status != before["status"]:
            publication_queue.withdraw(db, game_id, "game_status")
        audit(db, g.user["id"], "admin.game_status", "game", str(game_id),
              {"status": status, "featured": featured, "carousel": carousel})
    flash(t('flash.adminGameUpdated'), "success")
    return redirect(url_for("admin.games"))


@bp.get("/admin/categories")
@admin_required
def categories():
    with get_db() as db:
        rows = fetchall(db, "SELECT * FROM categories ORDER BY sort_order")
    return render_template("admin/categories.html", categories=rows)


@bp.post("/admin/categories")
@admin_required
def categories_add():
    from ..services.security import slugify

    name = (request.form.get("name") or "").strip()[:80]
    raw_slug = (request.form.get("slug") or name).strip()
    slug = slugify(raw_slug)[:60]
    if name and slug:
        try:
            sort_order = max(-10000, min(10000, int(request.form.get("sort_order") or 200)))
        except (TypeError, ValueError):
            sort_order = 200
        with get_db() as db:
            execute(
                db,
                "INSERT OR IGNORE INTO categories(slug,name,description,sort_order,is_active) VALUES (?,?,?,?,1)",
                (slug, name, (request.form.get("description") or "").strip()[:500], sort_order),
            )
            audit(db, g.user["id"], "admin.category_add", "category", slug)
        flash(t('flash.categoryAdded'), "success")
    return redirect(url_for("admin.categories"))


@bp.get("/admin/reports")
@admin_required
def reports():
    with get_db() as db:
        rows = fetchall(
            db,
            """SELECT r.*, g.slug AS game_slug, g.title AS game_title,
                      reporter.username AS reporter_username,
                      resolver.username AS resolver_username
               FROM reports r
               LEFT JOIN games g ON g.id = r.game_id
               LEFT JOIN users reporter ON reporter.id = r.reporter_id
               LEFT JOIN users resolver ON resolver.id = r.resolved_by
               ORDER BY CASE r.status WHEN 'open' THEN 0 WHEN 'reviewing' THEN 1 ELSE 2 END,
                        r.id DESC LIMIT 200""",
        )
        from .publication import preview_capability
        import json

        rows = [dict(row) for row in rows]
        for report in rows:
            if report["release_digest"] and report["game_slug"]:
                version = fetchone(db, """SELECT revision_sha256,manifest_bytes
                    FROM publication_revisions WHERE game_id=? AND release_digest=?
                    ORDER BY created_at DESC LIMIT 1""", (report["game_id"], report["release_digest"]))
                if version:
                    report["preview_cap"] = preview_capability(report["game_id"], version["revision_sha256"])
                    report["preview_entry"] = json.loads(version["manifest_bytes"])["entry"]
    return render_template("admin/reports.html", reports=rows)


@bp.post("/admin/reports/<int:report_id>/status")
@admin_required
def report_status(report_id):
    status = (request.form.get("status") or "").strip()
    if status not in ("open", "reviewing", "resolved", "dismissed"):
        abort(400)
    now = iso()
    resolved = status in ("resolved", "dismissed")
    with get_db() as db:
        report = fetchone(db, "SELECT id FROM reports WHERE id = ?", (report_id,))
        if not report:
            abort(404)
        execute(
            db,
            """UPDATE reports SET status = ?, resolved_at = ?, resolved_by = ?
               WHERE id = ?""",
            (status, now if resolved else None, g.user["id"] if resolved else None, report_id),
        )
        audit(db, g.user["id"], "report.status", "report", str(report_id), {"status": status})
    flash(t('flash.reportStatusUpdated'), "success")
    return redirect(url_for("admin.reports"))


def _rating_queue(db, where, limit=80):
    return fetchall(db, f"""SELECT r.*, u.username, u.display_name, g.slug AS game_slug, g.title AS game_title
                            FROM game_ratings r
                            JOIN users u ON u.id=r.user_id
                            LEFT JOIN games g ON g.id=r.game_id
                            WHERE {where}
                            ORDER BY r.updated_at DESC, r.id DESC LIMIT {int(limit)}""")


@bp.get("/admin/ratings")
@admin_required
def ratings():
    with get_db() as db:
        pending = _rating_queue(db, "r.comment_status='pending'")
        visible = _rating_queue(db, "r.comment_status='visible'")
        hidden = _rating_queue(db, "r.status='hidden'")
    return render_template("admin/ratings.html", pending=pending, visible=visible, hidden=hidden)


@bp.post("/admin/ratings/<int:rating_id>")
@admin_required
def rating_action(rating_id):
    with get_db() as db:
        try:
            found = moderate(db, g.user, rating_id, (request.form.get("action") or "").strip())
        except RatingError:
            abort(400)
        if not found:
            abort(404)
    flash(t("admin.ratings.updated"), "success")
    return redirect(url_for("admin.ratings"))


@bp.get("/admin/feedback")
@admin_required
def feedback():
    with get_db() as db:
        pending = comment_service.queue(db, "pending")
        visible = comment_service.queue(db, "visible", limit=40)
        hidden = comment_service.queue(db, "hidden", limit=40)
        votes = star_service.admin_overview(db)
    return render_template("admin/feedback.html", pending=pending, visible=visible, hidden=hidden, votes=votes)


@bp.post("/admin/feedback/comments/<int:comment_id>")
@admin_required
def feedback_comment(comment_id):
    with get_db() as db:
        try:
            found = comment_service.moderate(db, g.user, comment_id, (request.form.get("action") or "").strip())
        except comment_service.CommentError:
            abort(400)
        if not found:
            abort(404)
    flash(t("admin.feedback.updated"), "success")
    return redirect(url_for("admin.feedback"))


@bp.post("/admin/feedback/stars/<int:game_id>")
@admin_required
def feedback_stars(game_id):
    with get_db() as db:
        try:
            star_service.moderate(db, g.user, game_id, (request.form.get("action") or "").strip(),
                                  since=request.form.get("since", ""))
        except RatingError:
            abort(404)
        except star_service.StarError:
            abort(400)
    flash(t("admin.feedback.updated"), "success")
    return redirect(url_for("admin.feedback"))


@bp.get("/admin/audit")
@admin_required
def audit_log():
    with get_db() as db:
        rows = fetchall(
            db,
            """SELECT a.*, u.username FROM audit_events a
               LEFT JOIN users u ON u.id = a.actor_id
               ORDER BY a.id DESC LIMIT 200""",
        )
    return render_template("admin/audit.html", events=rows)
