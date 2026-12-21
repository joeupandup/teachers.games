"""Curriculum folder HTTP boundary. Public adapters never accept credentials."""
import os
import stat

from flask import Blueprint, g, jsonify, request, send_file

from .. import config
from ..db import fetchall, fetchone, get_db
from ..services import collections as folders
from ..services.copyright_check import not_quiet_sql

bp = Blueprint("collections", __name__)


def read(resource, *, public_only=False, approved_games=None):
    user = None if public_only else g.user
    try:
        with get_db() as db:
            if resource == "collections":
                return jsonify(folders.browse(db, username=request.args.get("creator", ""),
                    query=request.args.get("q", ""), page=request.args.get("page", 1), approved_games=approved_games))
            if resource == "my-folders":
                if not user:
                    raise folders.CollectionError("Sign in to organise your folders.", 401)
                return jsonify(collections=folders.list_owned(db, user))
            if resource == "my-folder-tree":
                if not user:
                    raise folders.CollectionError("Sign in to organise your folders.", 401)
                rows = folders.tree(db, user["id"])
                return jsonify(folders=[{"public_id": r["public_id"], "title": r["title"], "revision": r["revision"],
                    "depth": len(folders.ancestors(r, rows))} for r in rows.values()
                    if not any(c["archived"] for c in folders.ancestors(r, rows))])
            if resource.startswith("collection-weeks/"):
                return jsonify(folders.weeks(db, resource[len("collection-weeks/"):], user, public_only=public_only))
            if resource.startswith("collections/"):
                return jsonify(folders.detail(db, resource[12:], user, public_only=public_only, approved_games=approved_games))
            if resource == "collection-choices":
                if not user:
                    raise folders.CollectionError("Sign in to organise your folders.", 401)
                needle = "%" + request.args.get("q", "")[:200].replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
                games = fetchall(db, f"""SELECT gm.id,gm.slug,gm.title,gm.creation_type,gm.status,u.username,u.display_name
                    FROM games gm JOIN users u ON u.id=gm.owner_id AND u.status='active'
                    WHERE ((gm.status='published' AND {not_quiet_sql("gm")})
                           OR (gm.owner_id=? AND gm.status IN ('published','draft','unpublished','pending_review')))
                    AND (gm.title LIKE ? ESCAPE '!' OR gm.language_focus LIKE ? ESCAPE '!')
                    ORDER BY CASE WHEN gm.owner_id=? THEN 0 ELSE 1 END,gm.title,gm.id LIMIT 40""",
                    (user["id"], needle, needle, user["id"]))
                from . import community
                recipes = fetchall(db, community.SELECT + " WHERE (" + community.LISTED +
                    " OR r.owner_id=?) AND r.title LIKE ? ESCAPE '!' ORDER BY r.updated_at DESC,r.id DESC LIMIT 40",
                    (user["id"], needle))
                return jsonify(games=[dict(r) for r in games], recipes=[community.serialize(r) for r in recipes])
        folders.unavailable()
    except folders.CollectionError as error:
        return jsonify(error=str(error)), error.status


@bp.post("/api/community/collections")
@bp.post("/api/community/collections/<public_id>")
@bp.post("/api/community/collections/<public_id>/<action>")
@bp.post("/api/community/collections/<public_id>/items/<int:item_id>/<action>")
def mutate(public_id=None, action=None, item_id=None):
    new_path = None
    try:
        with get_db() as db:
            folders.lock_owner(db, g.user)
            if public_id is None:
                public_id = folders.create(db, g.user, request.form)
            elif item_id is not None:
                if action == "edit":
                    _, new_path = folders.save_item(db, g.user, public_id, request.form, item_id=item_id)
                else:
                    folders.change_item(db, g.user, public_id, item_id, request.form, action)
            elif action is None:
                folders.update(db, g.user, public_id, request.form)
            elif action in ("archive", "restore"):
                folders.archive(db, g.user, public_id, request.form, restore=action == "restore")
            elif action == "items":
                _, new_path = folders.save_item(db, g.user, public_id, request.form, upload=request.files.get("file"))
            elif action == "reorder":
                folders.reorder(db, g.user, public_id, request.form)
            else:
                folders.unavailable()
            from ..services.auth_service import audit
            audit(db, g.user["id"], "collection." + (action or ("create" if request.view_args.get("public_id") is None else "update")),
                  "collection", public_id, {"item_id": item_id} if item_id else None)
        # Confirm only after the transaction has committed successfully.
        return jsonify(public_id=public_id), 201 if request.view_args.get("public_id") is None else 200
    except Exception as error:
        if new_path:
            new_path.unlink(missing_ok=True)
        if isinstance(error, folders.CollectionError):
            return jsonify(error=str(error)), error.status
        raise


@bp.post("/api/community/lessons")
def save_lesson():
    """Save a lesson bag as one private folder, atomically, under the owner lock."""
    from ..services import lessons
    try:
        with get_db() as db:
            folders.lock_owner(db, g.user)
            public_id, saved, dropped = lessons.save(db, g.user, request.form)
            from ..services.auth_service import audit
            audit(db, g.user["id"], "collection.lesson", "collection", public_id, {"games": saved})
        # Confirm only after the transaction has committed successfully.
        return jsonify(public_id=public_id, games=saved, dropped=dropped), 201
    except folders.CollectionError as error:
        return jsonify(error=str(error)), error.status


@bp.get("/collection-files/<int:item_id>")
def resource_file(item_id):
    try:
        with get_db() as db:
            item = fetchone(db, """SELECT i.*,c.public_id FROM curriculum_items i
                JOIN curriculum_collections c ON c.id=i.collection_id
                WHERE i.id=? AND i.kind='file' AND i.removed=0""", (item_id,))
            if not item:
                folders.unavailable()
            folders.resolve(db, item["public_id"], g.user)
            path = folders.resource_path(item)
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                os.close(fd)
                folders.unavailable()
            stream = os.fdopen(fd, "rb")
            try:
                response = send_file(stream, as_attachment=True, download_name=item["file_name"],
                                     mimetype="application/octet-stream", conditional=False, etag=False)
            except Exception:
                stream.close()
                raise
            response.call_on_close(stream.close)
        response.headers["Content-Length"] = str(info.st_size)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.vary.add("Cookie")
        return response
    except (folders.CollectionError, OSError, ValueError):
        from flask import abort
        abort(404)


def register(app):
    app.register_blueprint(bp, url_prefix=config.BASE_PATH or None)
