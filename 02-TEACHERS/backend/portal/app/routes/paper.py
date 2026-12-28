"""Teacher-authored activities. No user-supplied runtime, uploads or remote assets."""
from flask import abort, flash, g, redirect, render_template, request, url_for

from .. import config
from ..db import execute, fetchall, fetchone, get_db
from ..i18n import t
from ..services import case_review, copyright_check, game_activity, paper, publication_queue
from ..services.auth_service import audit, login_required
from ..services.paper_copy import at
from ..services.publication import register
from ..services.security import iso, slugify
from . import dashboard as dash


def register_routes(app, prefix):
    # Register only on this Teachers.games app, without changing the shared dashboard blueprint.
    for route, view in (("new", paper_new), ("<int:game_id>/edit", paper_edit),
                        ("<int:game_id>/case-study", case_study)):
        app.add_url_rule(f"{prefix}/dashboard/activities/{route}", "dashboard." + view.__name__,
                         view, methods=["GET", "POST"])


@login_required
def paper_new():
    return _editor(None)


@login_required
def paper_edit(game_id):
    return _editor(game_id)


@login_required
def case_study(game_id):
    return _editor(game_id, reviewing=True)


def _editor(game_id, *, reviewing=False):
    if not config.CLEAN_INSTANCE:
        abort(404)
    posting = request.method == "POST"
    with get_db() as db:
        game = None
        form = {"activity_format": "paper", "categories": []}
        if game_id:
            game = (dash._lock_game_for_version(db, game_id) if posting
                    else fetchone(db, "SELECT * FROM games WHERE id=?", (game_id,)))
            dash._require_editable_game(game)
            if reviewing:
                if game["creation_type"] == "paper" and not posting:
                    return redirect(url_for("public.game_detail", slug=game["slug"]))
                form = case_review.current(db, game)
                if not form:
                    abort(409 if posting else 404)
                if posting and (request.form.get("serial", type=int) != game["status_serial"]
                                or request.form.get("action") != "publish"
                                or request.form.get("activity_format") != "case_study"
                                or request.form.get("licence_id") != str(game["licence_id"])):
                    abort(409)
            else:
                if game["creation_type"] != "paper":
                    abort(404)
                version = fetchone(db, "SELECT * FROM game_versions WHERE game_id=? AND version_number=?",
                                   (game_id, game["current_version"]))
                form = paper.unpack(version)
                if not form:
                    abort(409)
            if posting and request.form.get("version") != str(game["current_version"]):
                abort(409, at("This activity has changed. Refresh before editing."))
            form["licence_id"] = str(game["licence_id"])
            form["categories"] = [str(row["category_id"]) for row in fetchall(
                db, "SELECT category_id FROM game_categories WHERE game_id=?", (game_id,))]

        licences = fetchall(db, "SELECT * FROM licences WHERE is_active=1 ORDER BY is_default DESC,id")
        categories = fetchall(db, "SELECT * FROM categories WHERE is_active=1 ORDER BY sort_order")
        if not game and licences:
            form["licence_id"] = str(licences[0]["id"])
        if reviewing:
            licences = [item for item in licences if item["id"] == game["licence_id"]]
            if not licences:
                abort(409)
        errors = []
        if posting:
            action = request.form.get("action")
            if action not in (("save", "publish", "unpublish") if game else ("draft", "publish")):
                abort(400)
            if action == "unpublish":
                if game["status"] not in ("published", "pending_review"):
                    abort(409)
                execute(db, "UPDATE games SET status='unpublished',featured=0,updated_at=? WHERE id=?",
                        (iso(), game_id))
                publication_queue.withdraw(db, game_id, "game_status")
                audit(db, g.user["id"], "paper.unpublish", "game", str(game_id))
                flash(at("Activity unpublished."), "success")
                return redirect(url_for("dashboard.paper_edit", game_id=game_id))

            if request.files or any(k in request.form for k in
                    ("external_url", "runtime_type", "ingest_path", "html", "creation_type", "package")):
                abort(400)
            fields = paper.read(request.form)
            publishing = action == "publish" or bool(game and game["status"] == "published")
            if not publishing and not fields["activity_format"]:
                fields["activity_format"] = "paper"
            errors = paper.errors(fields, publishing=publishing)
            if publishing and not request.form.get("ownership_attested"):
                errors.append(t("val.confirmRights"))
            form = dict(fields, licence_id=request.form.get("licence_id", ""),
                        categories=form["categories"] if reviewing else request.form.getlist("categories"),
                        ownership_attested=bool(request.form.get("ownership_attested")))
            licence = dash._validated_licence_id(form["licence_id"], licences, errors)
            selected = dash._validated_category_ids(form["categories"], categories, errors)
            if not errors:
                item, status = _save(db, game, fields, licence, selected, publishing)
                if status == "published":
                    flash(at("Activity published."), "success")
                    return redirect(url_for("public.game_detail", slug=item["slug"]))
                flash(t("flash.gameSubmittedReview") if status == "pending_review"
                      else at("Activity saved."), "success")
                return redirect(url_for("dashboard.paper_edit", game_id=item["id"]))

    return render_template("dashboard/paper_form.html", form=form, game=game, reviewing=reviewing,
                           categories=categories, licences=licences, errors=errors)


def _save(db, game, fields, licence, selected, publishing):
    """Commit the structured fields and an offline, escaped snapshot as one version."""
    now, owner = iso(), g.user["id"]
    # The selected version can precede the newest immutable upload after a rollback.
    number = fetchone(db, "SELECT MAX(version_number) AS latest FROM game_versions WHERE game_id=?",
                      (game["id"],))["latest"] + 1 if game else 1
    converting = game is not None and game["creation_type"] != "paper"
    status = "unpublished" if game and game["status"] == "unpublished" else "draft"
    if publishing:
        status = "pending_review" if config.PUBLISH_MODE == "review" else "published"
    public_id = game["public_id"] if game else dash._new_game_public_id(db)
    slug = game["slug"] if game else dash._unique_slug(db, slugify(fields["title"], "activity"))
    # Keep the catalogue's searchable description in ordinary plain text.
    description = "\n\n".join(fields[k] for k in ("materials", "steps", "prompts", "scoring"))
    values = (fields["title"], fields["summary"], description, fields["language_focus"],
              fields["learning_objective"], fields["activity_format"], licence, number,
              status, int(publishing), now)
    published = now if status == "published" else None
    if game:
        item_id = game["id"]
        execute(db, """UPDATE games SET creation_type='paper',ingest_path='paste',
                title=?,summary=?,description=?,language_focus=?,
                learning_objective=?,classroom_mode=?,licence_id=?,current_version=?,status=?,
                ownership_attested=?,updated_at=?,published_at=COALESCE(published_at,?),thumbnail_path=NULL
                WHERE id=?""", (*values, published, item_id))
        if converting:
            case_review.accepted(db, game, number)
        else:
            execute(db, "DELETE FROM game_categories WHERE game_id=?", (item_id,))
        publication_queue.withdraw(db, item_id, "game_status")
    else:
        item_id = execute(db, """INSERT INTO games
                (title,summary,description,language_focus,learning_objective,classroom_mode,licence_id,
                 current_version,status,ownership_attested,updated_at,published_at,created_at,owner_id,
                 public_id,slug,creation_type,ingest_path)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'paper','paste')""",
                (*values, published, now, owner, public_id, slug)).lastrowid
        register.reserve(register.app_paths(), "game", item_id, slug)
    for category_id in (() if converting else selected):
        execute(db, "INSERT INTO game_categories(game_id,category_id) VALUES (?,?)", (item_id, category_id))
    if publishing:
        dash._record_rights_attestation(db, item_id, owner, now)
    snapshot = render_template("public/paper_snapshot.html", activity=fields,
                               teacher=g.user["display_name"] or g.user["username"])
    payload = {"ingest_path": "paste", "html": snapshot}
    validation = {"ok": True, "errors": [], "warnings": [], "paper": fields}
    identity = dash._version_fingerprint(payload, None)
    paths = dash._store_version_files(public_id, number, payload, None, validation)
    try:
        dash._insert_version_row(db, item_id, number, "Paper activity", *paths, validation, owner)
        item = fetchone(db, "SELECT * FROM games WHERE id=?", (item_id,))
        if publishing:
            level = copyright_check.check_version(db, item, number, wanted_status="published")
            if copyright_check.holds(level):
                copyright_check.hold(db, item_id)
                status = "pending_review"
        audit(db, owner, "paper.update" if game else "paper.create", "game", str(item_id),
              {"status": status, "version": number})
        game_activity.record_publication(db, item_id, already_public=bool(game and game["status"] == "published"))
    except Exception:
        dash._remove_uncommitted_version(public_id, number, identity)
        raise
    # As with ordinary uploads, retain the storage marker on an ambiguous commit.
    db.commit()
    dash._clear_pending_marker(public_id, number, identity)
    return item, status
