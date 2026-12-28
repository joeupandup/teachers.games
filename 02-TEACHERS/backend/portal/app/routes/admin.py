import json

from .. import config
from ..services.moderation_copy import mt
from ..services import link_review
from ..services.link_labels import lt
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
            "links": len(link_review.waiting(db)),
            "uploads": fetchone(db, "SELECT COUNT(*) AS c FROM games WHERE status <> 'quarantined'")["c"],
            "published": fetchone(db, "SELECT COUNT(*) AS c FROM games WHERE status='published'")["c"],
            "pending": fetchone(db, "SELECT COUNT(*) AS c FROM games WHERE status='pending_review'")["c"],
            "reports": fetchone(db, "SELECT COUNT(*) AS c FROM reports WHERE status='open'")["c"],
            "quarantined": fetchone(db, "SELECT COUNT(*) AS c FROM games WHERE status='quarantined'")["c"],
            "copyright": fetchone(db, """SELECT COUNT(*) AS c FROM copyright_checks c JOIN games gm ON gm.id=c.game_id
                                         WHERE c.state='open' AND (?=0 OR gm.status<>'quarantined')""", (int(config.CLEAN_INSTANCE),))["c"],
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
    held = config.CLEAN_INSTANCE and request.args.get("status") == "quarantined"
    term = request.args.get("q", "").strip()[:100] if config.CLEAN_INSTANCE else ""
    page = max(1, request.args.get("page", 1, type=int))
    with get_db() as db:
        waiting = link_review.waiting(db)
        if config.CLEAN_INSTANCE and request.args.get("status") == "links":
            query = term.casefold()
            items = [item for item in waiting.values() if not query
                     or query == "#" + str(item["game_id"])
                     or any(query in value.casefold() for value in
                            (item["title"], "@" + item["username"], item["host"]))]
            pages = max(1, (len(items) + 29) // 30)
            page = min(page, pages)
            return render_template("admin/links.html", links=items[30*(page-1):30*page],
                                   total=len(items), term=term, page=page, pages=pages)
        # Search both queues with the same literal query. Keep the old board's controls separate.
        where, bindings = "", ()
        counts = {"uploads": 0, "held": 0}
        pages, limit, offset = 1, 200, 0
        if config.CLEAN_INSTANCE:
            if term.startswith("#") and term[1:].isascii() and term[1:].isdigit() and len(term) <= 19:
                where, bindings = " WHERE g.id=?", (int(term[1:]),)
            elif term:
                where = " WHERE (instr(lower(g.title),lower(?))>0 OR instr(lower(u.username),lower(?))>0)"
                bindings = (term, term.removeprefix("@") or term)
            for row in fetchall(db, """SELECT g.status,COUNT(*) AS n FROM games g
                    JOIN users u ON u.id=g.owner_id""" + where + " GROUP BY g.status", bindings):
                counts["held" if row["status"] == "quarantined" else "uploads"] += row["n"]
            where += " AND " if where else " WHERE "
            where += "g.status='quarantined'" if held else "g.status<>'quarantined'"
            limit = 30
            pages = max(1, (counts["held" if held else "uploads"] + limit - 1) // limit)
            page = min(page, pages)
            offset = (page - 1) * limit
        rows = fetchall(
            db,
            """SELECT g.*, u.username,
                      EXISTS(SELECT 1 FROM game_carousel c WHERE c.game_id = g.id) AS in_carousel,
                      v.version_number AS lesson_version, v.validation_json AS lesson_validation,
                      v.runtime_type, v.external_url,
                      lt.game_version_id IS NOT NULL AS lesson_trusted
               FROM games g JOIN users u ON u.id = g.owner_id
               LEFT JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
               LEFT JOIN lesson_trust lt ON lt.game_version_id=v.id""" + where +
            " ORDER BY g.updated_at DESC, g.id DESC LIMIT ? OFFSET ?", (*bindings, limit, offset))
        records = {}
        if held and rows:
            ids = [str(game["id"]) for game in rows]
            placeholders = ",".join("?" for _ in ids)
            for event in fetchall(db, f"""SELECT a.entity_id, a.created_at, a.meta_json, u.username
                    FROM audit_events a LEFT JOIN users u ON u.id=a.actor_id
                    WHERE a.id IN (SELECT MAX(id) FROM audit_events
                        WHERE action='admin.quarantine' AND entity_type='game'
                        AND entity_id IN ({placeholders}) GROUP BY entity_id)""", tuple(ids)):
                records[int(event["entity_id"])] = dict(event, details=json.loads(event["meta_json"]))
        # D94: a ban that stands, and how many of the owner's games are banned (three strikes).
        banned = {row["game_id"] for row in fetchall(db, "SELECT game_id FROM game_bans WHERE lifted_at IS NULL")}
        strikes = {row["owner_id"]: row["c"] for row in fetchall(
            db, "SELECT owner_id, COUNT(*) AS c FROM game_bans WHERE lifted_at IS NULL GROUP BY owner_id")}
        rows = [dict(row, banned=row["id"] in banned, owner_strikes=strikes.get(row["owner_id"], 0)) for row in rows]
        rows = [dict(row, lesson_declaration=game_lesson_ready.declaration(
            {"validation_json": row["lesson_validation"]})) for row in rows]
        if config.CLEAN_INSTANCE and not held and g.user["role"] == "admin":
            from .game_well import cover_review
            for game in rows:
                if game["id"] not in waiting and not copyright_check.open_check(db, game["id"]):
                    game["well_review"] = cover_review(db, game)
    return render_template("admin/games.html", games=rows, ban_reasons=BAN_REASON_LABELS,
                           held=held, records=records, counts=counts, term=term, page=page, pages=pages,
                           waiting_links=set(waiting))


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
        if config.CLEAN_INSTANCE and (game["status"] == "quarantined"
                                      or ("serial" in request.form and not _same_upload(game))):
            flash(mt("This upload has changed. Refresh and try again."), "error")
            return redirect(url_for("admin.games"))
        if copyright_check.ban(db, game, g.user["id"], reason, note):
            audit(db, g.user["id"], "admin.game_ban", "game", str(game_id), {"reason": reason})
    flash(rt("The game is banned. Its teacher sees why."), "success")
    return _back_to(request.form.get("next"))


@bp.get("/admin/copyright")
@admin_required
def copyright():
    """D94: every game the copyright check flagged, held ones first, with what it found and the teacher's answer."""
    with get_db() as db:
        rows = fetchall(db, """SELECT c.*, gm.title, gm.slug, gm.status AS game_status, gm.owner_id, gm.status_serial, gm.current_version,
                                      u.username, u.display_name
                               FROM copyright_checks c JOIN games gm ON gm.id=c.game_id
                               JOIN users u ON u.id=gm.owner_id
                               WHERE c.state='open' AND (?=0 OR gm.status<>'quarantined')
                               ORDER BY CASE c.level WHEN 'held' THEN 0 ELSE 1 END, c.id DESC LIMIT 200""",
                         (int(config.CLEAN_INSTANCE),))
        strikes = {row["owner_id"]: row["c"] for row in fetchall(
            db, "SELECT owner_id, COUNT(*) AS c FROM game_bans WHERE lifted_at IS NULL GROUP BY owner_id")}
        checks = [dict(row, findings=copyright_check.read_findings(row["findings"]),
                       strikes=strikes.get(row["owner_id"], 0)) for row in rows]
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
    "more_findings": "More findings, left out of this list",
}


@bp.post("/admin/copyright/<int:game_id>/through")
@admin_required
def copyright_through(game_id):
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE id = ?" + publication_queue.write_lock(db), (game_id,))
        if not game:
            abort(404)
        if config.CLEAN_INSTANCE and game["status"] == "quarantined":
            abort(409)
        if copyright_check.let_through(db, game, g.user["id"], request.form.get("check", type=int)):
            audit(db, g.user["id"], "admin.copyright_through", "game", str(game_id))
        elif copyright_check.open_check(db, game_id):
            # A save or the second look found something else while this page was open: show staff that first.
            flash(rt("This changed while you were reviewing"), "error")
            return redirect(url_for("admin.copyright"))
    flash(rt("Let through. The game is no longer flagged."), "success")
    return redirect(url_for("admin.copyright"))


@bp.post("/admin/games/<int:game_id>/unban")
@admin_required
def game_unban(game_id):
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE id = ?" + publication_queue.write_lock(db), (game_id,))
        if not game:
            abort(404)
        if copyright_check.lift_ban(db, game, g.user["id"]):
            audit(db, g.user["id"], "admin.game_unban", "game", str(game_id))
    flash(t("flash.adminGameUpdated"), "success")
    return _back_to(request.form.get("next"))


def _same_upload(game):
    return (request.form.get("serial", type=int) == game["status_serial"]
            and request.form.get("version", type=int) == game["current_version"])


def _quarantine_decision(game_id):
    """Isolate every version in place. Keep the decision and its audit event in one transaction."""
    action = request.form.get("moderation")
    note = request.form.get("note", "").strip()
    if (action not in ("quarantine", "release") or len(note) > 500
            or any(key in request.form for key in ("status", "featured", "carousel"))):
        abort(400)
    release = action == "release"
    if release and g.user["role"] != "admin":
        abort(403)
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE id=?" + publication_queue.write_lock(db), (game_id,))
        if not game:
            abort(404)
        if (not _same_upload(game) or (game["status"] == "quarantined") != release
                or copyright_check.active_ban(db, game_id)):
            flash(mt("This upload has changed. Refresh and try again."), "error")
            return redirect(url_for("admin.games", status="quarantined" if release else None))
        target = "unpublished" if release else "quarantined"
        execute(db, "UPDATE games SET status=?, featured=0, updated_at=? WHERE id=?", (target, iso(), game_id))
        execute(db, "DELETE FROM game_carousel WHERE game_id=?", (game_id,))
        # An account reinstatement must never republish a game on behalf of a reviewer.
        owner_holds.forget_game(db, game_id)
        publication_queue.withdraw(db, game_id, "game_status")
        audit(db, g.user["id"], "admin." + action, "game", str(game_id), {
            "previous": game["status"], "status": target, "version": game["current_version"], "note": note,
        })
    flash(mt("Released as unpublished." if release else "Moved to quarantine."), "success")
    return redirect(url_for("admin.games", status=None if release else "quarantined"))


@bp.post("/admin/games/<int:game_id>/well-picture")
@admin_required
def well_picture(game_id):
    """Verify evidence only. This action cannot publish or release a game."""
    from .game_well import cover_review
    if not config.CLEAN_INSTANCE or g.user["role"] != "admin":
        abort(403)
    choice = request.form.get("decision")
    if choice not in ("verify", "withdraw"):
        abort(400)
    with get_db() as db:
        game = fetchone(db, """SELECT g.*,v.runtime_type,v.external_url,
                        EXISTS(SELECT 1 FROM game_carousel c WHERE c.game_id=g.id) AS in_carousel
                        FROM games g JOIN game_versions v ON g.id=v.game_id AND g.current_version=v.version_number
                        WHERE g.id=?""" + publication_queue.write_lock(db), (game_id,))
        if not game:
            abort(404)
        if (not _same_upload(game) or copyright_check.active_ban(db, game_id)
                or copyright_check.open_check(db, game_id) or link_review.needs_review(db, game_id)):
            abort(409)
        image = cover_review(db, dict(game))
        if (not image or image["stamp"] != request.form.get("stamp")
                or image["approved"] != (choice == "withdraw")):
            abort(409)
        key = "well-cover:" + str(game_id)
        execute(db, "DELETE FROM publication_state WHERE state_key=?", (key,))
        if choice == "verify":
            execute(db, "INSERT INTO publication_state(state_key,value_bytes,issued_at) VALUES (?,?,?)",
                    (key, bytes.fromhex(image["stamp"]), iso()))
        audit(db, g.user["id"], "admin.well_picture." + choice, "game", str(game_id),
              {"version": game["current_version"]})
    return redirect(url_for("admin.games", q="#" + str(game_id)))


def _approve_link(game_id):
    """Authorise this exact link only. Copyright, bans and suspensions remain independent."""
    if g.user["role"] != "admin":
        abort(403)
    if any(name in request.form for name in ("status", "featured", "carousel")):
        abort(400)
    back = url_for("admin.games", status="links")
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE id=?" + publication_queue.write_lock(db), (game_id,))
        if not game:
            abort(404)
        if (not _same_upload(game) or game["status"] not in ("pending_review", "published")
                or copyright_check.active_ban(db, game_id)
                or (game["status"] == "published" and not link_review.needs_review(db, game_id))
                # A game that was public before links were reviewed was accepted under the rules of its day.
                or (game["status"] == "pending_review" and not (game["ownership_attested"] or game["published_at"]))):
            flash(mt("This upload has changed. Refresh and try again."), "error")
            return redirect(back)
        copyright = copyright_check.open_check(db, game_id)
        if copyright and copyright_check.holds(copyright["level"]):
            flash(lt("Resolve the copyright hold first."), "error")
            return redirect(back)
        if not link_review.approve(db, game_id):
            abort(400)
        status = game["status"]
        if status == "pending_review":
            ensure_current_index(db, game_id)
            status = copyright_check.set_status(db, game_id, game["owner_id"], "published", iso())
        audit(db, g.user["id"], "admin.approve_link", "game", str(game_id),
              {"version": game["current_version"], "previous": game["status"], "status": status})
    flash(lt("Link approved."), "success")
    return redirect(back)


@bp.post("/admin/games/<int:game_id>/status")
@admin_required
def game_status(game_id):
    if config.CLEAN_INSTANCE and "moderation" in request.form:
        if request.form["moderation"] == "approve_link":
            return _approve_link(game_id)
        return _quarantine_decision(game_id)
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
        before = fetchone(db, "SELECT id,status,owner_id,status_serial,current_version FROM games WHERE id = ?" + lock, (game_id,))
        if not before:
            abort(404)
        if config.CLEAN_INSTANCE and (
            before["status"] == "quarantined" or status == "quarantined"
            or ("serial" in request.form and not _same_upload(before))
        ):
            flash(mt("This upload has changed. Refresh and try again."), "error")
            return redirect(url_for("admin.games"))
        if config.CLEAN_INSTANCE and status == "published":
            from ..services import paper
            if paper.incomplete(db, game_id):
                abort(409)
        if status == "published" and link_review.needs_review(db, game_id):
            flash(lt("Approve this link in Link review first."), "error")
            return redirect(url_for("admin.games", status="links"))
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
            """SELECT r.*, g.slug AS game_slug, g.title AS game_title, g.status AS game_status,
                      g.status_serial, g.current_version,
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
    decisions = {row["id"]: json.loads(row["meta_json"]) for row in rows
                 if config.CLEAN_INSTANCE and row["action"] in ("admin.quarantine", "admin.release")
                 and row["entity_type"] == "game"}
    return render_template("admin/audit.html", events=rows, decisions=decisions)
