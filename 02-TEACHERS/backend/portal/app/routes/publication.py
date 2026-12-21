"""Private staff review and preview of the exact listing revision."""
import json
from io import BytesIO
import mimetypes
from pathlib import Path

from flask import abort, current_app, g, redirect, render_template, request, send_file, url_for
from itsdangerous import BadData, URLSafeTimedSerializer

from ..db import fetchall, fetchone, get_db
from ..services import game_lesson_ready, publication_queue as queue
from ..services.auth_service import admin_required, audit
from ..services.publication.producer import lineage_exclusions
from ..services.publication.records import Catalogue
from ..services.publication.schemas import RecordValidationError
from ..services.publication.files import bounded
from ..services.publication_inventory import contact_review_files, DIGEST, canonical, digest
from ..services.security import iso, utcnow
from ..services.player_security import preview_token_ttl
from ..storage_paths import resolve_under_game_version
from .api_play import SAFE_ASSET_EXT
from .admin import bp


def _ticket(purpose="review"):
    return URLSafeTimedSerializer(current_app.secret_key, salt=f"board-listing-{purpose}-v1")


def preview_capability(game_id, revision_key):
    return _ticket("preview").dumps([game_id, revision_key, g.user["id"], g.user["auth_version"]])


@bp.get("/admin/listings")
@admin_required
def listing_queue():
    after = request.args.get("after", 0, type=int)
    with get_db() as db:
        games = fetchall(db, "SELECT g.id,g.title,u.username " + queue.CANDIDATES +
                         " AND g.id>? ORDER BY g.id LIMIT 101", (max(after, 0),))
        exclusions = {row["game_id"]: row["reason"] for row in lineage_exclusions(db)}
    return render_template("admin/listing_queue.html", games=games[:100], more=len(games) > 100,
                           exclusions=exclusions)


def _retained(db, game_id, listing, revision):
    releases = {row["release_digest"]: dict(row) for row in fetchall(db, """SELECT * FROM publication_revisions
        WHERE game_id=? ORDER BY version_number,created_at""", (game_id,))}
    roots = current_app.extensions.get("publication_paths")
    if roots and g.user["role"] == "admin":
        manifests = bounded(roots.private, "manifests")
        for file in manifests.glob("*.json"):
            blob = bounded(manifests, file.name).read_bytes()
            manifest = json.loads(blob)
            if manifest["game_id"] == game_id and file.stem == digest(blob):
                releases.setdefault(file.stem, {"release_digest": file.stem, "manifest_bytes": blob,
                                               "version_number": manifest["version_number"]})
    if revision:
        releases.setdefault(revision["release_digest"], revision)
    if not releases:
        return {}, None
    if listing:
        for key in ("listed_sha256", "approved_sha256"):
            for row in releases.values():
                if listing[key] and row.get("revision_sha256") == listing[key]:
                    return releases, row["release_digest"]
        if listing["release_digest"] in releases:
            return releases, listing["release_digest"]
    return releases, revision["release_digest"] if revision else next(iter(releases))


def _retention_context(db, game_id, listing, revision):
    releases, default = _retained(db, game_id, listing, revision)
    held = [release for release in releases if fetchone(db,
        "SELECT 1 FROM publication_state WHERE state_key=?", ("legal-hold:" + release,))]
    return releases, default, held


def _offline_review(db, game_id, game, listing, *, unavailable):
    releases, default, held = _retention_context(db, game_id, listing, None)
    if not default:
        if unavailable:
            return render_template("admin/listing_review.html", game=game, unavailable=True), 422
        abort(404)
    identity = [g.user["id"], game_id, default, sorted(releases), sorted(held)]
    ticket = _ticket("offline")
    if request.method == "POST":
        try:
            shown = ticket.loads(request.form.get("review", ""), max_age=3600)
        except BadData:
            shown = None
        if shown != identity:
            abort(409)
        action = request.form.get("action")
        release = request.form.get("retention_release") or default
        if release not in releases:
            abort(400)
        if action in {"purge", "hold", "release_hold"}:
            _retain(db, game_id, release, action)
        elif action == "block" and game and listing and listing["state"] != "blocked":
            _block(db, game, releases[release])
        else:
            abort(409)
        return redirect(url_for("admin.listing_queue"))
    return render_template("admin/listing_review.html", game=game or {"id": game_id, "title": f"Game {game_id}"},
                           unavailable=True, listing=listing, review=ticket.dumps(identity), releases=releases,
                           retention_default=default, held=held, offline=True,
                           can_block=bool(game and listing and listing["state"] != "blocked"))


@bp.route("/admin/listings/<int:game_id>", methods=["GET", "POST"])
@admin_required
def listing_review(game_id):
    with get_db() as db:
        game = queue.game_context(db, game_id, queue.write_lock(db))
        version = queue.eligible_version(db, game)
        previous_listing = fetchone(db, "SELECT * FROM catalogue_listings WHERE game_id=?", (game_id,))
        if not version:
            if game and not previous_listing:
                abort(404)
            if (game and previous_listing and not previous_listing["release_digest"]
                    and fetchone(db, "SELECT 1 FROM game_carousel WHERE game_id=?", (game_id,))):
                abort(404)
            return _offline_review(db, game_id, game, previous_listing, unavailable=False)
        try:
            revision = queue.freeze(db, game, version, SAFE_ASSET_EXT)
        except queue.REVIEW_ERRORS:
            return _offline_review(db, game_id, game, previous_listing, unavailable=True)
        queue.persist_revision(db, revision)
        listing = queue.review_listing(game, revision, previous_listing)
        identity = queue.review_identity(db, game, revision, listing, g.user["id"])
        roots = current_app.extensions.get("publication_settings") or {}
        try:
            Catalogue(roots.get("play_origin", "https://play.example.test"),
                      roots.get("teacher_origin", "https://teachers.games"),
                      fallback=roots.get("fallback_enabled") is True).review(db, game, revision, version, utcnow())
        except RecordValidationError as error:
            validation_issue = str(error)
        else:
            validation_issue = None
        retention = _retention_context(db, game_id, listing, revision)
        if request.method == "POST":
            return _decide(db, game, revision, listing, identity, validation_issue, retention)
        reports = fetchall(db, """SELECT id,version_number,release_digest,reason,details
            FROM reports WHERE game_id=? AND status IN ('open','reviewing') ORDER BY id DESC""", (game_id,))
        reports = [dict(report, preview_revision=fetchone(db, """SELECT revision_sha256,manifest_bytes
            FROM publication_revisions WHERE game_id=? AND release_digest=?
            ORDER BY created_at DESC LIMIT 1""", (game_id, report["release_digest"]))) for report in reports]
        previous = fetchone(db, "SELECT metadata_bytes FROM publication_revisions WHERE revision_sha256=?",
                            (listing["listed_sha256"] or listing["approved_sha256"],))
        fields = {key: "" if revision[key] is None else str(revision[key]) for key in queue.TUPLE}
        trusted = queue.trusted(db, game["owner_id"])
        lesson = game_lesson_ready.block(db, version)
        for report in reports:
            item = report["preview_revision"]
            if item:
                report["preview_entry"] = json.loads(item["manifest_bytes"])["entry"]
                report["preview_cap"] = preview_capability(game_id, item["revision_sha256"])
    manifest = json.loads(revision["manifest_bytes"])
    inner_pages = [item["path"] for item in manifest["files"]
                   if item["path"].startswith("inner/") and Path(item["path"]).suffix.lower() in {".html", ".htm"}]
    evidence = json.loads(revision["inventory_bytes"])
    return render_template("admin/listing_review.html", game=game, revision=revision, listing=listing,
                           contact_files=contact_review_files(evidence),
                           inner_pages=inner_pages,
                           fields=fields, preview_cap=preview_capability(game_id, revision["revision_sha256"]),
                           review=_ticket().dumps(identity), reports=reports, trusted=trusted, owner_account=queue.owner_account(game["owner_id"]),
                           manifest=manifest,
                           releases=retention[0], retention_default=retention[1], held=retention[2],
                           metadata=json.loads(revision["metadata_bytes"]), previous=json.loads(previous["metadata_bytes"]) if previous else {},
                           card=json.loads(revision["creator_card_bytes"]),
                           validation_issue=validation_issue,
                           lesson_text=json.dumps(lesson, ensure_ascii=False, indent=2) if lesson else None,
                           evidence=evidence)


def _retain(db, game_id, release, action):
    actor = g.user["id"]
    reason = request.form.get("retention_reason", "").strip()
    if g.user["role"] != "admin":
        abort(403)
    if not reason or len(reason) > 1000:
        abort(400)
    key = "legal-hold:" + release
    exists = fetchone(db, "SELECT state_key FROM publication_state WHERE state_key=?", (key,))
    if action == "purge":
        if exists:
            abort(409)
        queue.withdraw(db, game_id, "purge_requested")
        db.execute("UPDATE catalogue_listings SET state='blocked' WHERE game_id=?", (game_id,))
        queue.outbox(db, "purge", game_id, "admin_request", release)
    else:
        db.execute("DELETE FROM publication_state WHERE state_key=?", (key,))
        if action == "hold":
            db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)",
                       (key, canonical({"at": iso(), "actor": actor, "reason": reason})))
            queue.withdraw(db, game_id, "legal_hold")
    audit(db, actor, f"publication.{action}", "release", release, {"reason": reason})


def _block(db, game, revision):
    reason = request.form.get("reason", "").strip()
    if reason not in {"unsafe", "rights", "privacy", "other"}:
        abort(400)
    queue.block(db, game, revision, g.user["id"], reason,
                reason == "unsafe" and request.form.get("quarantine") == "1")


def _decide(db, game, revision, listing, identity, validation_issue, retention):
    from ..services.revival_copy import rt

    try:
        shown = _ticket().loads(request.form.get("review", ""), max_age=3600)
    except BadData:
        shown = None
    if shown != identity or any(request.form.getlist(key) != ["" if revision[key] is None else str(revision[key])]
                                for key in queue.TUPLE):
        return render_template("admin/listing_conflict.html", game=game), 409
    action = request.form.get("action")
    actor = g.user["id"]
    game_id = game["id"]
    release = revision["release_digest"]
    if action in {"grant_trust", "revoke_trust", "revoke_card"}:
        if g.user["role"] != "admin":
            abort(403)
        owner_id = game["owner_id"]
        key = f"trusted-uploader:{owner_id}"
        if action == "revoke_card":
            key = f"minimal-creator-card:{owner_id}"
            db.execute("DELETE FROM publication_state WHERE state_key=?", (key,))
            db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)", (key, canonical(iso())))
            queue.outbox(db, "creator_card", owner_id, "card_revoked")
        else:
            if queue.owner_account(owner_id):
                abort(409)
            db.execute("DELETE FROM publication_state WHERE state_key=?", (key,))
            if action == "grant_trust":
                db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES (?,?)", (key, canonical(iso())))
            else:
                for listing_row in fetchall(db, """SELECT g.id FROM games g JOIN catalogue_listings l
                    ON l.game_id=g.id WHERE g.owner_id=?""", (owner_id,)):
                    queue.withdraw(db, listing_row["id"], "uploader_trust_revoked")
        audit(db, actor, f"publication.{action}", "user", str(owner_id))
    elif action in {"purge", "hold", "release_hold"}:
        # The reviewed release may have no ledger row yet.
        if not fetchone(db, "SELECT 1 FROM catalogue_listings WHERE game_id=?", (game_id,)):
            queue.sync_pending(db, game, revision)
        releases, default, _ = retention
        target = request.form.get("retention_release") or default
        if target not in releases:
            abort(400)
        _retain(db, game_id, target, action)
    elif action == "reopen" and listing["state"] in {"blocked", "rejected"}:
        if actor == game["owner_id"]:
            abort(403)
        db.execute("UPDATE catalogue_listings SET state='pending',pending_sha256=? WHERE game_id=?",
                   (revision["revision_sha256"], game_id))
        queue.outbox(db, "review", game_id, "moderator_reopen", release)
        audit(db, actor, "publication.reopen", "game", str(game_id),
              {"revision": revision["revision_sha256"], "previous_state": listing["state"],
               "previous_decider": listing.get("decided_by")})
    elif action in {"approve", "reject", "block"}:
        if (listing["state"] == "blocked" or
                (action != "block" and (listing["state"] == "rejected" or
                 listing["pending_sha256"] != revision["revision_sha256"]))):
            abort(409)
        queue.sync_pending(db, game, revision)
        if action == "block":
            releases, target, _ = retention
            _block(db, game, releases[target])
        elif action == "reject":
            db.execute("UPDATE catalogue_listings SET state='rejected',decided_by=? WHERE game_id=?", (actor, game_id))
            audit(db, actor, "publication.reject", "game", str(game_id), {"revision": revision["revision_sha256"]})
        else:
            if actor == game["owner_id"] and not queue.owner_account(actor):
                abort(403)
            evidence = json.loads(revision["inventory_bytes"])
            interaction = [request.form.get(name, "").strip()[:250] for name in ("start", "move", "play_step")]
            no_picture = revision["picture_bytes"] is None and request.form.get("no_picture") != "1"
            if validation_issue:
                abort(422, rt(validation_issue))
            if evidence["flags"] or not queue.trusted(db, game["owner_id"]) or no_picture or not all(interaction):
                abort(422, rt("This revision is waiting for a listing check."))
            try:
                queue.approve(db, game, revision, actor, request.form.get("remove_previous") == "1", interaction,
                              contact_files=request.form.getlist("contact_file"))
            except queue.InventoryError as exc:
                abort(422, rt(str(exc)))
    else:
        abort(400)
    return redirect(url_for("admin.listing_queue"))


@bp.get("/admin/listings/<int:game_id>/_preview_session/<capability>/<path:asset>")
def listing_preview(game_id, capability, asset):
    try:
        bound_game, revision_key, staff_id, auth_version = _ticket("preview").loads(
            capability, max_age=preview_token_ttl())
    except (BadData, TypeError, ValueError):
        abort(404)
    if bound_game != game_id or not DIGEST.fullmatch(revision_key):
        abort(404)
    document = Path(asset).suffix.lower() in {".html", ".htm"}
    reading = request.args.get("read") == "1"
    # HTML and human inspection require the staff session as well as the capability.
    if g.user:
        if g.user["id"] != staff_id:
            abort(404)
    elif (document or reading or asset.startswith("@")
          or request.headers.get("Origin") != "null"):
        abort(404)
    with get_db() as db:
        staff = fetchone(db, "SELECT role,status,auth_version FROM users WHERE id=?", (staff_id,))
        if (not staff or staff["role"] not in {"admin", "moderator"}
                or staff["status"] != "active" or staff["auth_version"] != auth_version):
            abort(404)
        game = queue.game_context(db, game_id)
        frozen = fetchone(db, "SELECT * FROM publication_revisions WHERE game_id=? AND revision_sha256=?",
                          (game_id, revision_key))
        if not game or not frozen:
            abort(404)
        if asset in {"@picture.webp", "@avatar.webp"}:
            blob = frozen["picture_bytes" if asset == "@picture.webp" else "avatar_bytes"]
            if blob is None:
                abort(404)
            return _preview_response(blob, "image/webp", "sandbox; default-src 'none'")
        version = fetchone(db, "SELECT * FROM game_versions WHERE game_id=? AND version_number=?",
                           (game_id, frozen["version_number"]))
    manifest = json.loads(frozen["manifest_bytes"])
    inventory = json.loads(frozen["inventory_bytes"])["files"]
    member = next((item for item in inventory if item["path"] == asset and "sha256" in item), None)
    if not version or not member:
        abort(404)
    try:
        entry = resolve_under_game_version(version["html_path"], game["public_id"], version["version_number"])
        path = entry.parent / asset
        path = resolve_under_game_version(path, game["public_id"], version["version_number"])
        if not path.is_file() or path.stat().st_size != member["bytes"]:
            abort(404)
        blob = path.read_bytes()
    except queue.REVIEW_ERRORS:
        abort(404)
    if digest(blob) != member["sha256"]:
        abort(404)
    if reading:
        return _preview_response(blob, "text/plain; charset=utf-8", "sandbox; default-src 'none'")
    if asset not in {entry["path"] for entry in manifest["files"]}:
        abort(404)
    if document:
        prefix = url_for("admin.listing_preview", game_id=game_id, capability=capability, asset="sentinel",
                         _external=True).removesuffix("sentinel")
        # D102: the board's box, so a game's own Submit buttons work while a moderator plays it; form-action 'none'
        # keeps every form from sending anything. The review page's frame has the same box (listing_review.html).
        csp = (f"sandbox allow-scripts allow-forms; default-src 'none'; base-uri 'none'; form-action 'none'; "
               f"frame-ancestors 'self'; script-src 'unsafe-inline' {prefix}; style-src 'unsafe-inline' {prefix}; "
               f"img-src {prefix} data:; media-src {prefix}; font-src {prefix}; connect-src {prefix} blob:; "
               f"frame-src {prefix}inner/; child-src {prefix}inner/; webrtc 'block'")
        return _preview_response(blob, "text/html; charset=utf-8", csp)
    media_type = mimetypes.guess_type(asset)[0] or "application/octet-stream"
    response = _preview_response(blob, media_type, "sandbox; default-src 'none'; frame-ancestors 'none'")
    response.headers["Access-Control-Allow-Origin"] = "null"
    return response


def _preview_response(blob, mimetype, csp):
    response = send_file(BytesIO(blob), mimetype=mimetype, conditional=False, etag=False)
    response.headers.update({"Content-Security-Policy": csp, "Cache-Control": "private, no-store",
                             "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
    return response
