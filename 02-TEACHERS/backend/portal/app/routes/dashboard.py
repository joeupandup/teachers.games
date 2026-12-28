"""Creator dashboard: publish, edit, version, remix, settings."""
from ..i18n import t
import json
import hashlib
import os
import secrets
import shutil

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, g, abort,
    session, jsonify, current_app,
)

from .. import config
from ..db import get_db, fetchall, fetchone, execute
from ..services import copyright_check, link_services, publication_queue, link_review
from ..services.auth_service import login_required, audit, change_password, owner_access_frozen
from ..services.creations import (public_creation_url, EXTERNAL_RUNTIMES,
                                  validate_creation_fields, legacy_ingest_path)
from ..services.csrf import rotate_csrf_token
from ..services.folder_upload import package_folder
from ..services.creation_metadata import age_fields, read_age_band, CLASSROOM_MODES
from ..services import comments, game_search_content, stars, members_only, lesson_moments, well_rooms
from ..services.revival_copy import rt
from ..services.security import iso, slugify
from ..services.game_validate import (
    extract_zip_to,
    validate_html_document,
    validate_html_upload,
    validate_thumbnail,
    validate_zip_bytes,
)
from ..storage_paths import (
    StoragePathError,
    game_dir as game_storage_dir,
    game_version_root,
    path_for_database,
    resolve_under_game,
    resolve_under_game_version,
    set_storage_mode,
)

bp = Blueprint("dashboard", __name__)


# --- helpers ----------------------------------------------------------------

def _read_html_upload(upload):
    """The chosen HTML file's bytes, read no further than one byte past the limit."""
    return upload.stream.read(config.MAX_GAME_PACKAGE_BYTES + 1)


def _html_payload(form):
    """The exact bytes a single-HTML version stores (and is fingerprinted by)."""
    payload = form.get("html_bytes")
    if payload is None:
        payload = (form.get("html") or "").encode("utf-8")
    return payload


def _run_ingest_validation(form, files, errors):
    """Validate one HTML, folder or ZIP snapshot without executing it."""
    ingest_path = form.get("ingest_path") or "paste"
    package = files.get("package")
    has_package = bool(package and package.filename)
    # A chosen HTML file arrives as a file part, byte for byte. A text field
    # would reach us with every line break turned into CRLF by the browser.
    html_upload = files.get("html_upload")
    has_html_file = bool(html_upload and html_upload.filename)
    has_pasted_html = bool((form.get("html") or "").strip())
    has_html = has_pasted_html or has_html_file
    folder_files = files.getlist("project_files")
    has_folder = any(item.filename for item in folder_files)
    if has_folder and ingest_path != "folder":
        errors.append(t('val.chooseFolderOption'))

    if ingest_path == "external":
        validation = {"ok": True, "errors": [], "warnings": [], "files": []}
        if has_package or has_html:
            errors.append(t('val.chooseOnePayload'))
        runtime = form.get("runtime_type") or "external_launch"
        if runtime not in EXTERNAL_RUNTIMES:
            errors.append(t('val.chooseHowOpen'))
        try:
            form["external_url"] = public_creation_url(form.get("external_url"))
            if config.CLEAN_INSTANCE:
                maker = link_services.workshop(form["external_url"])
                if maker:
                    # The page where the teacher makes the game: nobody else can play there.
                    errors.append(rt(link_services.WORKSHOP_NOTE, service=maker.name, example=maker.example))
                form["external_url"] = link_services.playable(form["external_url"])
                if runtime == "external_embed" and not link_services.may_play_inside(form["external_url"]):
                    form["runtime_type"] = runtime = "external_launch"
        except ValueError as exc:
            errors.append(str(exc))
        validation.update(runtime_type=runtime, external_url=form.get("external_url", ""))
        return validation, None
    if form.get("external_url"):
        errors.append(t('val.chooseExternalOption'))
    if ingest_path == "paste":
        if has_package:
            errors.append(t('val.notBothHtmlZip'))
        if has_html_file:
            if has_pasted_html:
                errors.append(t('val.htmlFileOrPaste'))
            # The limit applies to these bytes, and they are stored unchanged.
            form["html_bytes"] = _read_html_upload(html_upload)
            validation = validate_html_upload(form["html_bytes"])
        else:
            validation = validate_html_document(form.get("html") or "")
        zip_data = None
    elif ingest_path == "folder":
        validation = {"ok": False, "errors": [], "warnings": [], "files": []}
        zip_data = None
        if has_html or has_package:
            errors.append(t('val.oneUploadOption'))
        else:
            try:
                validation, zip_data = package_folder(folder_files, form.get("folder_paths", ""))
            except ValueError as exc:
                errors.append(str(exc))
    elif ingest_path == "static_zip":
        if has_html:
            errors.append(t('val.notBothHtmlZip'))
            validation = {"ok": False, "errors": [], "warnings": [], "files": []}
            zip_data = None
        elif not has_package:
            errors.append(t('val.chooseZip'))
            validation = {"ok": False, "errors": [], "warnings": [], "files": []}
            zip_data = None
        elif not package.filename.lower().endswith(".zip"):
            errors.append(t('val.mustBeZip'))
            validation = {"ok": False, "errors": [], "warnings": [], "files": []}
            zip_data = None
        else:
            zip_data = package.read()
            validation = validate_zip_bytes(zip_data, mode="static_zip")
    else:
        errors.append(t('val.chooseAnyIngest'))
        validation = {"ok": False, "errors": [], "warnings": [], "files": []}
        zip_data = None

    if not validation.get("ok"):
        errors.extend(validation.get("errors") or [])
    return validation, zip_data


def _forget_submitted_html(form):
    """Never send a submitted game back inside the error page.

    A large page would come back as 50+ MB of HTML for the browser to parse.
    The default upload page keeps its own copy; the classic page shows a note.
    Returns True when HTML (pasted or a file) was submitted and dropped.
    """
    submitted = bool(form.get("html")) or form.get("html_bytes") is not None
    form["html"] = ""
    form.pop("html_bytes", None)
    return submitted


def _version_fingerprint(form, zip_data):
    """Return a non-secret identity for one exact upload payload."""
    if form.get("ingest_path") == "external":
        payload = (form.get("runtime_type", "external_launch") + "\n" + form["external_url"]).encode("utf-8")
        mode = "external"
    elif zip_data is not None:
        payload = zip_data
        mode = "static_zip"
    else:
        payload = _html_payload(form)
        mode = "paste"
    return {"mode": mode, "sha256": hashlib.sha256(payload).hexdigest()}


def _pending_marker_path(public_id, vnum):
    return game_storage_dir(public_id) / f".v{int(vnum)}.pending.json"


def _pending_marker_matches(public_id, vnum, fingerprint):
    marker = _pending_marker_path(public_id, vnum)
    if marker.is_symlink():
        return False
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, UnicodeError, ValueError, TypeError):
        return False
    return payload == {
        "format": 1,
        "mode": fingerprint["mode"],
        "sha256": fingerprint["sha256"],
    }


def _write_pending_marker(public_id, vnum, fingerprint):
    """Atomically mark a version as installed but not yet confirmed committed."""
    marker = _pending_marker_path(public_id, vnum)
    marker.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": 1,
        "mode": fingerprint["mode"],
        "sha256": fingerprint["sha256"],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    try:
        fd = os.open(marker, flags, 0o644)
    except FileExistsError:
        if _pending_marker_matches(public_id, vnum, fingerprint):
            return
        raise FileExistsError("A mismatched pending version marker already exists.") from None
    try:
        os.write(fd, encoded)
    except Exception:
        os.close(fd)
        try:
            marker.unlink()
        except FileNotFoundError:
            pass
        raise
    os.close(fd)
    set_storage_mode(marker)


def _clear_pending_marker(public_id, vnum, fingerprint):
    """Remove only the marker for the exact payload this request installed."""
    if not _pending_marker_matches(public_id, vnum, fingerprint):
        return False
    try:
        _pending_marker_path(public_id, vnum).unlink()
    except FileNotFoundError:
        pass
    return True


def _remove_uncommitted_version(public_id, vnum, fingerprint):
    """Remove only an app-marked version known not to have reached commit."""
    if not _pending_marker_matches(public_id, vnum, fingerprint):
        return False
    try:
        parent = game_storage_dir(public_id)
        version_dir = parent / f"v{int(vnum)}"
    except (StoragePathError, TypeError, ValueError):
        return False
    if version_dir.is_symlink():
        return False
    try:
        shutil.rmtree(version_dir)
    except FileNotFoundError:
        pass
    except OSError:
        # A partial or failed delete must retain the marker. Otherwise the
        # remaining directory would become unowned recovery state that an exact
        # retry could neither reclaim nor safely overwrite.
        return False
    if version_dir.exists() or version_dir.is_symlink():
        return False
    return _clear_pending_marker(public_id, vnum, fingerprint)


def _committed_retry_matches(game, version, fingerprint):
    """Recognise a prior commit whose response was interrupted.

    The pending marker is outside the playable directory. A normal successful
    response removes it, so identical intentional later uploads still create a
    new immutable version. Only an interrupted exact payload can reconcile.
    """
    if not game or not version:
        return False
    if int(game["current_version"] or 0) != int(version["version_number"]):
        return False
    if not _pending_marker_matches(game["public_id"], version["version_number"], fingerprint):
        return False
    try:
        recorded = json.loads(version["validation_json"] or "{}")
    except (TypeError, ValueError):
        return False
    if (
        recorded.get("content_mode") != fingerprint["mode"]
        or recorded.get("content_sha256") != fingerprint["sha256"]
    ):
        return False
    if not version["html_path"] or not version["playable_entry"]:
        return False
    try:
        version_root = game_version_root(game["public_id"], version["version_number"])
        html_path = resolve_under_game_version(
            version["html_path"], game["public_id"], version["version_number"]
        )
        if html_path.is_symlink() or not html_path.is_file():
            return False
        html_path.resolve().relative_to(version_root)
        if html_path.name != version["playable_entry"]:
            return False
        if fingerprint["mode"] == "static_zip":
            if not version["source_zip_path"]:
                return False
            stored = resolve_under_game_version(
                version["source_zip_path"], game["public_id"], version["version_number"]
            )
            if stored.is_symlink() or not stored.is_file():
                return False
            stored.resolve().relative_to(version_root)
        else:
            stored = html_path
        stored_digest = hashlib.sha256(stored.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return False
    return stored_digest == fingerprint["sha256"]


def _store_version_files(public_id, vnum, form, zip_data, validation):
    """Write the immutable on-disk snapshot for one version.

    Layout: storage/games/<public_id>/v<N>/...
    Returns (html_path, source_zip_path, playable_entry, file_count, byte_size).
    """
    if form.get("ingest_path") == "external":
        # A URL version records the address, not an immutable remote copy.
        # Never create a wrapper HTML, fetch remote code, or write source files.
        return None, None, "", 0, 0
    parent = game_storage_dir(public_id)
    parent.mkdir(parents=True, exist_ok=True)
    set_storage_mode(parent)
    version_dir = parent / f"v{int(vnum)}"
    fingerprint = _version_fingerprint(form, zip_data)
    validation["content_mode"] = fingerprint["mode"]
    validation["content_sha256"] = fingerprint["sha256"]
    marker_path = _pending_marker_path(public_id, vnum)
    if version_dir.exists() or version_dir.is_symlink():
        # A retry may reclaim only this application's exact, still-pending
        # payload. Unmarked or mismatched directories are always preserved.
        if _pending_marker_matches(public_id, vnum, fingerprint):
            if not _remove_uncommitted_version(
                public_id, vnum, fingerprint
            ):
                raise OSError("A pending game version could not be safely reclaimed.")
        else:
            raise FileExistsError("An immutable game version already exists at this path.")
    elif marker_path.exists() or marker_path.is_symlink():
        if not _remove_uncommitted_version(public_id, vnum, fingerprint):
            raise FileExistsError("A mismatched pending version marker already exists.")

    if zip_data is not None:
        staged_dir = parent / f".v{vnum}-{secrets.token_hex(6)}.tmp"
        source_name = "source.zip"
        installed = False
        try:
            extract_zip_to(zip_data, staged_dir)
            entry_rel = validation.get("playable_entry") or "index.html"
            staged_entry = staged_dir / entry_rel
            if not staged_entry.is_file():
                raise ValueError("The validated ZIP entry file is missing after extraction.")
            staged_source = staged_dir / source_name
            staged_source.write_bytes(zip_data)
            # The marker is durable before the atomic install. A crash can
            # therefore leave either marker-only state or a marked complete
            # vN, both of which an exact retry can safely reconcile.
            _write_pending_marker(public_id, vnum, fingerprint)
            staged_dir.replace(version_dir)
            installed = True
            html_path = version_dir / entry_rel
            source_zip_path = version_dir / source_name
            if (
                html_path.is_symlink()
                or source_zip_path.is_symlink()
                or not html_path.is_file()
                or source_zip_path.read_bytes() != zip_data
            ):
                raise OSError("The immutable ZIP copy could not be verified.")
            set_storage_mode(version_dir)
            set_storage_mode(html_path)
            set_storage_mode(source_zip_path)
            # html_path names the actual entry file, so the player's root is
            # its parent even when the upload used one wrapper directory.
            playable_entry = html_path.name
            return (
                html_path,
                source_zip_path,
                playable_entry,
                int(validation.get("file_count") or 0),
                int(validation.get("byte_size") or len(zip_data)),
            )
        except Exception:
            shutil.rmtree(staged_dir, ignore_errors=True)
            if _pending_marker_matches(public_id, vnum, fingerprint) and (
                installed or not (version_dir.exists() or version_dir.is_symlink())
            ):
                _remove_uncommitted_version(public_id, vnum, fingerprint)
            raise

    staged_dir = parent / f".v{vnum}-{secrets.token_hex(6)}.tmp"
    html_path = version_dir / "index.html"
    playable_entry = "index.html"
    file_count = 1
    installed = False
    try:
        staged_dir.mkdir(parents=True, exist_ok=False)
        staged_path = staged_dir / "index.html"
        staged_path.write_bytes(_html_payload(form))
        _write_pending_marker(public_id, vnum, fingerprint)
        staged_dir.replace(version_dir)
        installed = True
        byte_size = html_path.stat().st_size
        if html_path.is_symlink() or hashlib.sha256(html_path.read_bytes()).hexdigest() != fingerprint["sha256"]:
            raise OSError("The immutable HTML copy could not be verified.")
        set_storage_mode(version_dir)
        set_storage_mode(html_path)
        return html_path, None, playable_entry, file_count, byte_size
    except Exception:
        shutil.rmtree(staged_dir, ignore_errors=True)
        if _pending_marker_matches(public_id, vnum, fingerprint) and (
            installed or not (version_dir.exists() or version_dir.is_symlink())
        ):
            _remove_uncommitted_version(public_id, vnum, fingerprint)
        raise


def _record_rights_attestation(db, game_id, user_id, attested_at):
    """Persist both the v3.1 flag and the v3.2 accountable attestation."""
    execute(
        db,
        """UPDATE games
           SET ownership_attested = 1, rights_attested_at = ?, rights_attested_by = ?
           WHERE id = ?""",
        (attested_at, user_id, game_id),
    )


def _validated_licence_id(raw_value, licences, errors):
    """Return an active licence id or add a user-facing validation error."""
    try:
        licence_id = int(str(raw_value))
    except (TypeError, ValueError):
        licence_id = None
    active_ids = {int(row["id"]) for row in licences}
    if licence_id not in active_ids:
        errors.append(t('val.validLicence'))
        return None
    return licence_id


def _validated_category_ids(raw_values, categories, errors):
    """Return deduplicated active category ids; malformed ids never reach SQL."""
    active_ids = {int(row["id"]) for row in categories}
    selected = []
    invalid = False
    for raw in raw_values:
        try:
            category_id = int(str(raw))
        except (TypeError, ValueError):
            invalid = True
            continue
        if category_id not in active_ids:
            invalid = True
            continue
        if category_id not in selected:
            selected.append(category_id)
    if invalid:
        errors.append(t('val.categoriesFromList'))
    return selected


def _category_slugs(categories, ids):
    ids = {int(i) for i in ids}
    return [row["slug"] for row in categories if int(row["id"]) in ids]


def _insert_version_row(db, game_id, vnum, changelog, html_path, source_zip_path,
                        playable_entry, file_count, byte_size, validation, user_id):
    game = fetchone(db, "SELECT public_id FROM games WHERE id=?", (game_id,))
    version = {"version_number": vnum, "html_path": html_path, "runtime_type": validation.get("runtime_type", "hosted")}
    validation = game_search_content.indexed_validation(game["public_id"], version, validation)
    # A cartridge-ready game's one line (7 Nov 2026), read once here; it never blocks a publish.
    from ..services import cartridge_ready
    validation = cartridge_ready.declared_validation(game["public_id"], version, validation)
    from ..services import game_lesson_ready
    validation = game_lesson_ready.declared_validation(game["public_id"], version, validation)
    execute(
        db,
        """INSERT INTO game_versions(game_id,version_number,changelog,html_path,source_zip_path,
           playable_entry,file_count,byte_size,validation_json,created_at,created_by,runtime_type,external_url)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            game_id, vnum, changelog,
            path_for_database(html_path, preserve_legacy_absolute=False) if html_path else None,
            path_for_database(source_zip_path, preserve_legacy_absolute=False) if source_zip_path else None,
            playable_entry, file_count, byte_size,
            json.dumps(validation), iso(), user_id,
            validation.get("runtime_type", "hosted"), validation.get("external_url", ""),
        ),
    )
    from ..services import game_revisions
    game_revisions.mark(db, game_id, user_id, vnum)
    well_rooms.look_inside(db, game_id)


def _read_thumbnail(files, errors):
    """Validate an uploaded thumbnail up front. Returns (bytes, ext) or (None, None).
    Appends a clear error BEFORE any database write happens."""
    f = files.get("thumbnail")
    if not f or not f.filename:
        return None, None
    data = f.read()
    res = validate_thumbnail(data, f.filename)
    if not res["ok"]:
        errors.append(res["error"])
        return None, None
    return data, res["ext"]


def _store_thumbnail(public_id, data, ext):
    """Write validated thumbnail bytes. Returns the stored path string."""
    tdir = game_storage_dir(public_id)
    tdir.mkdir(parents=True, exist_ok=True)
    set_storage_mode(tdir)
    # Never delete the currently referenced thumbnail before the database
    # update commits. Unique immutable names make a rollback leave only an
    # orphan, not a broken public image; old objects can be pruned after backup.
    path = tdir / f"thumb-{secrets.token_hex(6)}{ext}"
    path.write_bytes(data)
    set_storage_mode(path)
    return path_for_database(path, preserve_legacy_absolute=False)


def _lock_game_for_version(db, game_id):
    """Serialize owner edits with version allocation and staff moderation."""
    if getattr(db, "dialect_name", "sqlite") == "mysql":
        return fetchone(db, "SELECT * FROM games WHERE id = ? FOR UPDATE", (game_id,))
    # sqlite3 does not support SELECT FOR UPDATE. BEGIN IMMEDIATE obtains the
    # single writer reservation before we calculate and write the next number.
    db.execute("BEGIN IMMEDIATE")
    return fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,))


def _deletion_storage_root(db, game):
    """Validate every stored file before removing this game's private tree.

    A legacy absolute path outside the current game tree, a missing original,
    or a symlink is preservation evidence that needs operator attention. Never
    turn an owner's delete into a broad filesystem cleanup based on a DB path.
    """
    # kind_dir() resolves an in-root kind symlink before checking the game
    # component. For a destructive operation, reject the raw kind path first
    # so games -> sources can never turn this delete into a different tree.
    raw_games = config.STORAGE / "games"
    if raw_games.is_symlink() or not raw_games.is_dir():
        raise StoragePathError("The games storage directory is unsafe.")
    pending_root = raw_games / ".pending-deletion"
    if pending_root.is_symlink() or (pending_root.exists() and not pending_root.is_dir()):
        raise StoragePathError("Pending deletion storage is unsafe.")
    if pending_root.exists() and any(
        path.name.startswith(game["public_id"] + "-") for path in pending_root.iterdir()
    ):
        raise StoragePathError("This game already has pending storage cleanup.")
    root = game_storage_dir(game["public_id"])
    referenced = []
    if game["thumbnail_path"]:
        referenced.append(resolve_under_game(game["thumbnail_path"], game["public_id"]))
    versions = fetchall(
        db,
        "SELECT version_number, runtime_type, html_path, source_zip_path FROM game_versions WHERE game_id = ?",
        (game["id"],),
    )
    if not versions:
        raise StoragePathError("The game has no version record to reconcile.")
    if not any(version["version_number"] == game["current_version"] for version in versions):
        raise StoragePathError("The current game version is missing.")
    for version in versions:
        if version["runtime_type"] == "hosted" and not version["html_path"]:
            raise StoragePathError("A hosted game version is missing its playable file reference.")
        for column in ("html_path", "source_zip_path"):
            if version[column]:
                referenced.append(resolve_under_game_version(
                    version[column], game["public_id"], version["version_number"]
                ))
    if any(not path.is_file() for path in referenced):
        raise StoragePathError("A referenced game file is missing or not a regular file.")
    if not root.exists():
        if referenced or root.is_symlink():
            raise StoragePathError("Game storage is missing or unsafe.")
        return root
    if root.is_symlink() or not root.is_dir():
        raise StoragePathError("Game storage is not a regular directory.")
    def fail_walk(error):
        raise error

    for directory, dirs, files in os.walk(root, followlinks=False, onerror=fail_walk):
        for name in dirs + files:
            if os.path.islink(os.path.join(directory, name)):
                raise StoragePathError("Game storage contains a symbolic link.")
    return root


def _deletion_blocked_reason(db, game):
    # Removing a parent/root would break another creator's attribution, and a
    # Terminal run can retain snapshots and remote resources. Do not mutate
    # either implicitly while deleting this one game.
    if fetchone(db, """SELECT id FROM games
        WHERE id <> ? AND (parent_game_id = ? OR root_game_id = ?) LIMIT 1""",
        (game["id"], game["id"], game["id"]),
    ):
        return "remixes"
    if fetchone(db, "SELECT id FROM sandbox_runs WHERE game_id = ? LIMIT 1", (game["id"],)):
        return "terminal"
    try:
        _deletion_storage_root(db, game)
    except (StoragePathError, OSError, ValueError):
        return "storage"
    return None


def _pending_delete_path(game):
    raw_games = config.STORAGE / "games"
    if raw_games.is_symlink() or not raw_games.is_dir():
        raise StoragePathError("The games storage directory is unsafe.")
    root = game_storage_dir(game["public_id"])
    parent = root.parent / ".pending-deletion"
    if parent.is_symlink():
        raise StoragePathError("Pending deletion storage cannot be a symbolic link.")
    parent.mkdir(mode=0o700, exist_ok=True)
    if parent.is_symlink() or not parent.is_dir():
        raise StoragePathError("Pending deletion storage is unsafe.")
    os.chmod(parent, 0o700)
    destination = parent / f"{game['public_id']}-{secrets.token_hex(12)}"
    if destination.exists() or destination.is_symlink():
        raise StoragePathError("Pending deletion storage collision.")
    return destination


def _clear_game_screenshot_state(public_id):
    """Remove this game's worker progress files, leaving shared worker state."""
    import re
    from ..storage_paths import kind_dir

    raw_logs = config.STORAGE / "logs"
    if raw_logs.is_symlink():
        raise StoragePathError("The logs storage directory is unsafe.")
    state_dir = kind_dir("logs", "automatic-screenshots")
    if not state_dir.exists():
        return
    for path in state_dir.iterdir():
        if path.name.startswith(f"{public_id}-v") and path.name.endswith(".json"):
            version = path.name[len(public_id) + 2:-5].removesuffix(".copyright")
            if re.fullmatch(r"[1-9][0-9]*(?:-r[0-9a-f]{32})?", version):
                if path.is_symlink() or not path.is_file():
                    raise StoragePathError("Screenshot state is unsafe to remove.")
                path.unlink()


def _new_game_public_id(db):
    """Never give a new work the storage identity of a deleted one."""
    for _ in range(10):
        public_id = secrets.token_hex(8)
        if (not fetchone(db, "SELECT id FROM games WHERE public_id = ?", (public_id,))
                and not fetchone(db, "SELECT public_id FROM game_delete_tombstones WHERE public_id = ?",
                                 (public_id,))):
            return public_id
    raise RuntimeError("Could not allocate a unique game storage identity.")


def _finish_pending_game_deletion(db, public_id):
    """Purge active/private files for a committed tombstone; safe to retry.

    The caller holds the screenshot-worker lock. A process death at any point
    leaves a durable pending row and no surviving game row with missing files.
    """
    tombstone = fetchone(db, "SELECT * FROM game_delete_tombstones WHERE public_id = ?", (public_id,))
    if not tombstone or tombstone["storage_cleanup"] != "pending":
        raise StoragePathError("No pending deletion exists for this game storage identity.")
    if fetchone(db, "SELECT id FROM games WHERE public_id = ?", (public_id,)):
        raise StoragePathError("A live game still owns this storage identity.")

    raw_games = config.STORAGE / "games"
    if raw_games.is_symlink() or not raw_games.is_dir():
        raise StoragePathError("The games storage directory is unsafe.")
    active = game_storage_dir(public_id)
    pending_root = raw_games / ".pending-deletion"
    if pending_root.is_symlink():
        raise StoragePathError("Pending deletion storage is unsafe.")
    staged = []
    if pending_root.exists():
        if not pending_root.is_dir():
            raise StoragePathError("Pending deletion storage is unsafe.")
        staged = [path for path in pending_root.iterdir()
                  if path.name.startswith(public_id + "-")]
        if len(staged) > 1 or any(
            path.is_symlink() or not path.is_dir()
            or len(path.name) != len(public_id) + 25
            or any(ch not in "0123456789abcdef" for ch in path.name[len(public_id) + 1:])
            for path in staged
        ):
            raise StoragePathError("Pending deletion storage identity is ambiguous.")
    if active.exists():
        if active.is_symlink() or not active.is_dir() or staged:
            raise StoragePathError("Active and pending deletion storage conflict.")
        destination = _pending_delete_path({"public_id": public_id})
        active.rename(destination)
        staged = [destination]
    elif active.is_symlink():
        raise StoragePathError("Active game storage is unsafe.")
    if staged:
        shutil.rmtree(staged[0])
    _clear_game_screenshot_state(public_id)
    execute(db, """UPDATE game_delete_tombstones
        SET storage_cleanup = 'complete', cleaned_at = ?
        WHERE public_id = ? AND storage_cleanup = 'pending'""", (iso(), public_id))


def _limit_external_changes():
    # Count before taking the game's write lock, since rate limiting has its own transaction.
    if (config.CLEAN_INSTANCE and request.method == "POST" and request.form.get("ingest_path") == "external"
            and (request.endpoint == "dashboard.games_new" or request.form.get("action") == "replace_code")):
        _count_external_change()


def _count_external_change():
    from ..services.rate_limit import check_rate_limit
    accepted, retry = check_rate_limit("external_creation", key=str(g.user["id"]),
                                      key_limit=10, limit=100, window_seconds=600)
    if not accepted:
        from werkzeug.exceptions import TooManyRequests
        raise TooManyRequests(retry_after=retry)


def _status_after_code_change(game):
    # Approval applies to the reviewed bytes. Replacing or rolling back those
    # bytes must cross the review gate again. Quarantine remains staff-owned.
    if config.PUBLISH_MODE == "review" and game["status"] == "published":
        return "pending_review"
    return game["status"]


def _unique_slug(db, base_slug):
    from ..services.publication import register

    roots = register.app_paths()
    slug = base_slug
    i = 2
    while (
        (roots is not None and register.reserved(roots, "game", slug))
        or fetchone(db, "SELECT id FROM games WHERE slug = ?", (slug,))
        or fetchone(db, "SELECT slug_sha256 FROM game_delete_tombstones WHERE slug_sha256 = ?",
                    (hashlib.sha256(slug.encode("utf-8")).hexdigest(),))
    ):
        slug = f"{base_slug}-{i}"
        i += 1
    return slug


def _read_new_game(form, sent, files, licences, categories, errors):
    """Check what a new game was sent with, and fill form with it. Nothing is written yet.

    sent and files are the submitted form and its files. routes/connector_tools.py makes the same from what a
    teacher's tool sends, so a game goes through the same checks whichever way it comes.
    """
    form["title"] = (sent.get("title") or "").strip()
    if len(form["title"]) > 120:
        errors.append(t('val.titleMax120'))
    form["summary"] = (sent.get("summary") or "").strip()[:220]
    form["description"] = (sent.get("description") or "").strip()[:5000]
    form["creation_type"] = sent.get("creation_type", "game")
    form["learning_objective"] = (sent.get("learning_objective") or "").strip()
    form["moments"] = lesson_moments.read(sent)
    form["well_place"] = well_rooms.read(sent)
    validate_creation_fields(form, errors)
    form["external_url"] = sent.get("external_url") or ""
    form["runtime_type"] = sent.get("runtime_type") or ""
    form["ingest_path"] = sent.get("ingest_path") or "paste"
    form["html"] = sent.get("html") or ""
    form["folder_paths"] = sent.get("folder_paths") or ""
    form["licence_id"] = sent.get("licence_id") or ""
    form["age_band"] = read_age_band(sent, errors)
    form.update(age_fields(form["age_band"]))
    for key in ("age_min", "age_max"):
        if key in sent:
            form[key] = sent.get(key, "")
    form["language_focus"] = (sent.get("language_focus") or "").strip()[:180]
    form["classroom_mode"] = (sent.get("classroom_mode") or "").strip()[:180]
    form["made_with"] = (sent.get("made_with") or "").strip()[:60]
    form["categories"] = sent.getlist("categories")
    action = sent.get("action") or "draft"
    attested = bool(sent.get("ownership_attested"))

    if len(form["title"]) < 3:
        errors.append(t('val.titleMin3'))
    if not attested and action == "publish":
        errors.append(t('val.confirmRights'))

    licence_id = _validated_licence_id(form["licence_id"], licences, errors)
    category_ids = _validated_category_ids(form["categories"], categories, errors)

    validation, zip_data = _run_ingest_validation(form, files, errors)
    return {"publish": action == "publish", "attested": attested, "licence_id": licence_id,
            "category_ids": category_ids, "validation": validation, "zip_data": zip_data,
            "thumbnail": _read_thumbnail(files, errors)}


def _store_new_game(form, checked, categories, origin=None):
    """Write a checked game for the signed-in teacher: its id and the status it got.

    origin goes into the audit row when the game did not come from the form.
    """
    publishing, category_ids, validation, zip_data = (
        checked[key] for key in ("publish", "category_ids", "validation", "zip_data"))
    thumb_data, thumb_ext = checked["thumbnail"]
    fingerprint = _version_fingerprint(form, zip_data)
    with get_db() as db:
        public_id = _new_game_public_id(db)
        slug = _unique_slug(db, slugify(form["title"]))

        status = "draft"
        published_at = None
        if publishing:
            if (config.PUBLISH_MODE == "review" or
                    (config.CLEAN_INSTANCE and form["ingest_path"] == "external"
                     and not link_review.published_project(form["external_url"]))):
                status = "pending_review"
            else:
                status = "published"
                published_at = iso()

        thumb_path = _store_thumbnail(public_id, thumb_data, thumb_ext) if thumb_data else None

        now = iso()
        cur = execute(
            db,
            """INSERT INTO games(public_id,slug,owner_id,title,summary,description,status,licence_id,
               ingest_path,age_band,language_focus,classroom_mode,made_with,thumbnail_path,
               current_version,ownership_attested,published_at,created_at,updated_at,creation_type,learning_objective)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                public_id, slug, g.user["id"], form["title"], form["summary"], form["description"],
                status, checked["licence_id"], legacy_ingest_path(form), form["age_band"],
                form["language_focus"], form["classroom_mode"], form["made_with"], thumb_path,
                1, 1 if publishing and checked["attested"] else 0, published_at, now, now,
                form["creation_type"], form["learning_objective"],
            ),
        )
        game_id = cur.lastrowid
        from ..services.publication import register

        register.reserve(register.app_paths(), "game", game_id, slug)
        for cid in category_ids:
            execute(db, "INSERT OR IGNORE INTO game_categories(game_id,category_id) VALUES (?,?)", (game_id, cid))
        lesson_moments.save(db, game_id, form["moments"])
        well_rooms.save(db, game_id, form, _category_slugs(categories, category_ids), form["well_place"])

        stored_version = False
        commit_started = False
        try:
            html_path, source_zip_path, playable_entry, file_count, byte_size = \
                _store_version_files(public_id, 1, form, zip_data, validation)
            stored_version = True
            _insert_version_row(
                db, game_id, 1, "Initial version", html_path, source_zip_path,
                playable_entry, file_count, byte_size, validation, g.user["id"],
            )
            # D94: the copyright check reads the stored files and the game's words. What it flags
            # waits for staff (copyright_check.holds).
            if publishing:
                level = copyright_check.check_version(
                    db, fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,)), 1,
                    wanted_status="published")
                if status == "published" and copyright_check.holds(level):
                    copyright_check.hold(db, game_id)
                    status = "pending_review"
            if publishing:
                _record_rights_attestation(db, game_id, g.user["id"], now)
            audit(db, g.user["id"], "game.create", "game", str(game_id), {"status": status, **(origin or {})})
            from ..services.game_activity import record_publication
            record_publication(db, game_id)
            # Catch ordinary commit failures while compensating the
            # filesystem write. The context manager's later commit is
            # then an empty transaction.
            commit_started = True
            db.commit()
        except Exception:
            # Once COMMIT begins its outcome can be ambiguous if the
            # database persists it but the acknowledgement is lost.
            # Keep marked bytes in that case; an exact retry safely
            # reconciles them. Only a known pre-commit failure cleans.
            if stored_version and not commit_started:
                _remove_uncommitted_version(public_id, 1, fingerprint)
            raise

    _clear_pending_marker(public_id, 1, fingerprint)
    return game_id, status


def _add_version(db, game, sent, files, errors, warnings, origin=None):
    """Make a new immutable version of a game: old bytes stay on disk, the pointer moves.

    The caller holds the game's lock (_lock_game_for_version). Returns the fields as they were sent, and the public
    id, number and fingerprint of the version the game now has, or None when errors say why nothing was stored.
    """
    form = {
        "ingest_path": sent.get("ingest_path") or "paste",
        "html": sent.get("html") or "",
        "external_url": sent.get("external_url") or "",
        "runtime_type": sent.get("runtime_type") or "",
        "folder_paths": sent.get("folder_paths") or "",
    }
    entered = form.copy()
    if form["ingest_path"] == "external" and members_only.in_carousel(db, game["id"]):
        errors.append(t("edit.carouselHostedOnly"))
    replacing_public_code = game["status"] in ("published", "pending_review")
    attested = bool(sent.get("ownership_attested"))
    if replacing_public_code and not attested:
        errors.append(
            "Confirm you have the right to publish this new game version."
        )
    changelog = (sent.get("changelog") or "").strip()[:200] or "Updated game code"
    validation, zip_data = _run_ingest_validation(form, files, errors)
    if form.get("html_bytes") is not None:
        entered["html_bytes"] = form["html_bytes"]
    warnings.extend(validation.get("warnings") or [])
    if errors:
        return entered, None
    fingerprint = _version_fingerprint(form, zip_data)
    latest = fetchone(
        db,
        "SELECT * FROM game_versions WHERE game_id = ? ORDER BY version_number DESC LIMIT 1",
        (game["id"],),
    )
    if _committed_retry_matches(game, latest, fingerprint):
        return entered, (game["public_id"], latest["version_number"], fingerprint)
    next_v = (latest["version_number"] + 1) if latest else 1
    stored_version = False
    commit_started = False
    now = iso()
    try:
        html_path, source_zip_path, playable_entry, file_count, byte_size = \
            _store_version_files(game["public_id"], next_v, form, zip_data, validation)
        stored_version = True
        _insert_version_row(
            db, game["id"], next_v, changelog, html_path, source_zip_path,
            playable_entry, file_count, byte_size, validation, g.user["id"],
        )
        next_status = _status_after_code_change(game)
        if next_status == "published" and link_review.needs_review(db, game["id"], next_v):
            next_status = "pending_review"
        execute(
            db,
            "UPDATE games SET current_version = ?, ingest_path = ?, status = ?, updated_at = ? WHERE id = ?",
            (next_v, legacy_ingest_path(form), next_status, now, game["id"]),
        )
        if next_status != game["status"]:
            publication_queue.withdraw(db, game["id"], "game_status")
        # D94: every new version is checked. A game that is held disappears from the site until staff decide.
        if game["status"] in ("published", "pending_review"):
            was_held = copyright_check.held_for_publishing(db, game["id"])
            level = copyright_check.check_version(
                db, fetchone(db, "SELECT * FROM games WHERE id = ?", (game["id"],)), next_v,
                wanted_status="published")
            if copyright_check.holds(level):
                copyright_check.hold(db, game["id"])
            elif was_held and config.PUBLISH_MODE != "review":
                # The teacher replaced what was held: the clean version goes live as asked.
                copyright_check.release(db, game["id"], game["owner_id"])
        if replacing_public_code:
            _record_rights_attestation(db, game["id"], g.user["id"], now)
        audit(db, g.user["id"], "game.new_version", "game", str(game["id"]), {"version": next_v, **(origin or {})})
        commit_started = True
        db.commit()
    except Exception:
        if stored_version and not commit_started:
            _remove_uncommitted_version(
                game["public_id"], next_v, fingerprint
            )
        raise
    return entered, (game["public_id"], next_v, fingerprint)


# --- dashboard pages --------------------------------------------------------

def _require_editable_game(game):
    """Apply the same hold to every owner action, including previous versions."""
    if not game or game["owner_id"] != g.user["id"]:
        abort(404)
    if owner_access_frozen(game):
        abort(403 if request.method == "POST" else 404)


def _dashboard_row(db, game):
    if owner_access_frozen(game):
        return quarantine_row(db, game)
    from ..services import case_review
    if case_review.current(db, game):
        return dict(game, case_review_url=url_for("dashboard.case_study", game_id=game["id"]))
    if game["status"] != "published" and link_review.needs_review(db, game["id"]):
        return dict(game, link_pending=True)
    return game


def quarantine_row(db, game):
    """The owner sees the status and any ban notice, never a staff review note."""
    notice = copyright_check.ban_summary(db, game["id"])
    if notice:
        from .admin import BAN_REASON_LABELS
        label = dict(BAN_REASON_LABELS).get(notice["reason"], "Other copyright reason")
        notice = dict(notice, state="banned", label=label)
    return {"id": game["id"], "title": game["title"], "status": game["status"], "copyright": notice,
            "creation_type": game["creation_type"]}


@bp.get("/dashboard")
@login_required
def home():
    with get_db() as db:
        games = fetchall(
            db,
            "SELECT * FROM games WHERE owner_id = ? ORDER BY updated_at DESC",
            (g.user["id"],),
        )
        plays = sum(x["play_count"] for x in games)
        stats = {
            "total": len(games),
            "published": sum(1 for x in games if x["status"] == "published"),
            "drafts": sum(1 for x in games if x["status"] == "draft"),
            "plays": plays,
        }
        if config.CLEAN_INSTANCE:
            games = [_dashboard_row(db, row) for row in games[:10]]
    return render_template("dashboard/home.html", games=games, stats=stats)


@bp.get("/dashboard/games")
@login_required
def games_list():
    with get_db() as db:
        games = fetchall(
            db,
            """SELECT g.*,
                      CASE WHEN v.html_path IS NOT NULL AND v.html_path <> '' THEN 1 ELSE 0 END
                        AS has_downloadable_html
               FROM games g
               LEFT JOIN game_versions v ON v.game_id = g.id AND v.version_number = COALESCE(
                   (SELECT current_v.version_number FROM game_versions current_v
                    WHERE current_v.game_id = g.id AND current_v.version_number = g.current_version
                    LIMIT 1),
                   (SELECT MAX(latest_v.version_number) FROM game_versions latest_v
                    WHERE latest_v.game_id = g.id)
               )
               WHERE g.owner_id = ? ORDER BY g.updated_at DESC""",
            (g.user["id"],),
        )
        if config.CLEAN_INSTANCE:
            games = [_dashboard_row(db, row) for row in games]
    return render_template("dashboard/games.html", games=games)


@bp.route("/dashboard/games/new", methods=["GET", "POST"])
@login_required
def games_new():
    _limit_external_changes()
    with get_db() as db:
        licences = fetchall(db, "SELECT * FROM licences WHERE is_active = 1")
        categories = fetchall(db, "SELECT * FROM categories WHERE is_active = 1 ORDER BY sort_order")
        default_licence = fetchone(db, "SELECT id FROM licences WHERE is_default = 1 AND is_active = 1")

    errors = []
    warnings = []
    form = {
        "title": "", "summary": "", "description": "", "ingest_path": "folder",
        "html": "", "licence_id": str(default_licence["id"]) if default_licence else "",
        "age_band": "", "language_focus": "", "classroom_mode": "", "made_with": "",
        "categories": [], "creation_type": "game", "learning_objective": "", "moments": [],
        "external_url": "", "runtime_type": "external_launch",
        "folder_paths": "", "age_min": "", "age_max": "", "legacy_age_band": "", "well_place": "",
    }

    if request.method == "POST":
        checked = _read_new_game(form, request.form, request.files, licences, categories, errors)
        warnings.extend(checked["validation"].get("warnings") or [])

        if not errors:
            game_id, status = _store_new_game(form, checked, categories)
            for warning in warnings:
                flash(warning, "warn")
            flash({
                "draft": t('flash.gameDraft'),
                "pending_review": t('flash.gamePending'),
                "published": t('flash.gamePublished'),
            }[status], "success")
            return redirect(url_for("dashboard.game_edit", game_id=game_id))

        errors = list(dict.fromkeys(errors))

    html_not_kept = _forget_submitted_html(form)
    return render_template(
        "dashboard/game_new.html",
        licences=licences, categories=categories, errors=errors, warnings=warnings, form=form,
        classroom_modes=CLASSROOM_MODES, html_not_kept=html_not_kept,
    )


@bp.post("/dashboard/games/<int:game_id>/copyright-note")
@login_required
def copyright_note(game_id):
    """D94: the teacher answers a copyright flag (for example, "I drew these pictures myself")."""
    note = (request.form.get("note") or "").strip()
    if not 3 <= len(note) <= 1000:
        abort(400)
    with get_db() as db:
        game = (_lock_game_for_version(db, game_id) if config.CLEAN_INSTANCE else
                fetchone(db, "SELECT id, owner_id FROM games WHERE id = ?", (game_id,)))
        _require_editable_game(game)
        if not copyright_check.teacher_note(db, game_id, note):
            abort(409)
        audit(db, g.user["id"], "game.copyright_note", "game", str(game_id))
    if request.accept_mimetypes.best == "application/json":
        return jsonify(ok=True)
    return redirect(url_for("dashboard.game_edit", game_id=game_id))


@bp.route("/dashboard/games/<int:game_id>/edit", methods=["GET", "POST"])
@login_required
def game_edit(game_id):
    _limit_external_changes()
    errors = []
    warnings = []
    completed_version = None
    replace_form = {"ingest_path": "paste", "html": "", "external_url": "", "runtime_type": "external_launch"}
    with get_db() as db:
        game = (
            _lock_game_for_version(db, game_id)
            if request.method == "POST"
            else fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,))
        )
        _require_editable_game(game)
        if config.CLEAN_INSTANCE and game["creation_type"] == "paper":
            if request.method == "POST":
                abort(400)
            return redirect(url_for("dashboard.paper_edit", game_id=game_id))
        licences = fetchall(db, "SELECT * FROM licences WHERE is_active = 1")
        categories = fetchall(db, "SELECT * FROM categories WHERE is_active = 1 ORDER BY sort_order")
        selected = {r["category_id"] for r in fetchall(db, "SELECT category_id FROM game_categories WHERE game_id = ?", (game_id,))}
        versions = fetchall(
            db,
            "SELECT * FROM game_versions WHERE game_id = ? ORDER BY version_number DESC",
            (game_id,),
        )
        version = versions[0] if versions else None
        current = next((v for v in versions if v["version_number"] == game["current_version"]), version)
        link_pending = game["status"] != "published" and link_review.needs_review(db, game_id)
        details = {**dict(game), **age_fields(game["age_band"])}
        details["moments"] = lesson_moments.for_game(db, game_id)
        well_home = well_rooms.home(db, game_id)
        details["well_place"] = well_home["room"] if well_home and well_home["chosen"] else ""
        if current and current["runtime_type"] in EXTERNAL_RUNTIMES:
            replace_form.update(ingest_path="external", external_url=current["external_url"], runtime_type=current["runtime_type"])

        if request.method == "POST":
            action = request.form.get("action") or "save"
            now = iso()
            if game["status"] == "quarantined" and action in {"publish", "unpublish", "archive"}:
                # Allow repairs while preventing archive/unpublish -> publish
                # sequences from erasing a moderator's restriction.
                abort(403)

            if action == "replace_code":
                replace_form, completed_version = _add_version(db, game, request.form, request.files, errors, warnings)

            elif action == "rollback":
                target = request.form.get("version_number") or ""
                row = fetchone(
                    db,
                    "SELECT version_number, source_zip_path, runtime_type FROM game_versions WHERE game_id = ? AND version_number = ?",
                    (game_id, target),
                )
                if row and row["runtime_type"] in EXTERNAL_RUNTIMES and members_only.in_carousel(db, game_id):
                    flash(t("edit.carouselHostedOnly"), "error")
                    return redirect(url_for("dashboard.game_edit", game_id=game_id))
                if row:
                    rollback_ingest_path = "static_zip" if row["source_zip_path"] else "paste"
                    status = (
                        _status_after_code_change(game)
                        if row["version_number"] != game["current_version"]
                        else game["status"]
                    )
                    if (row["version_number"] != game["current_version"]
                            and game["status"] in ("published", "pending_review")):
                        # D94: the version that goes back up is checked like a new one.
                        was_held = copyright_check.held_for_publishing(db, game_id)
                        level = copyright_check.check_version(db, game, row["version_number"],
                                                              wanted_status="published")
                        if copyright_check.holds(level):
                            status = "pending_review"
                        elif was_held and config.PUBLISH_MODE != "review":
                            status = "published"
                    if status == "published" and link_review.needs_review(db, game_id, row["version_number"]):
                        status = "pending_review"
                    execute(
                        db,
                        "UPDATE games SET current_version = ?, ingest_path = ?, status = ?, updated_at = ? WHERE id = ?",
                        (row["version_number"], rollback_ingest_path, status, now, game_id),
                    )
                    if status == "published":
                        game_search_content.ensure_current_index(db, game_id)
                    if status != game["status"]:
                        publication_queue.withdraw(db, game_id, "game_status")
                    from ..services import game_revisions
                    game_revisions.mark(db, game_id, g.user["id"], row["version_number"])
                    audit(db, g.user["id"], "game.rollback", "game", str(game_id), {"version": row["version_number"]})
                    flash(
                        t('flash.versionSelected', version=(row['version_number']))
                        + (" Awaiting moderator review." if status == "pending_review" else ""),
                        "success",
                    )
                else:
                    flash(t('flash.versionMissing'), "error")
                return redirect(url_for("dashboard.game_edit", game_id=game_id))

            else:
                # Metadata save / publish state changes
                creation_type = request.form.get("creation_type", game["creation_type"])
                learning_objective = request.form.get("learning_objective", game["learning_objective"]).strip()
                age_band = read_age_band(request.form, errors, game["age_band"])
                details.update({key: request.form.get(key, details.get(key, "")) for key in (
                    "title", "summary", "description", "made_with", "language_focus", "classroom_mode",
                    "creation_type", "learning_objective", "age_min", "age_max")})
                # Forms that show the moments say so; other clients never erase them by leaving them out.
                if request.form.get("moments_present"):
                    details["moments"] = lesson_moments.read(request.form)
                if request.form.get("well_place_present"):
                    details["well_place"] = well_rooms.read(request.form)
                validate_creation_fields({"creation_type": creation_type, "learning_objective": learning_objective}, errors)
                if creation_type != "game" and members_only.in_carousel(db, game_id):
                    errors.append(t("edit.carouselHostedOnly"))
                title = (request.form.get("title") or "").strip()
                if len(title) < 3:
                    errors.append(t('val.titleMin3'))
                if len(title) > 120:
                    errors.append(t('val.titleMax120'))
                status = game["status"]
                published_at = game["published_at"]
                if action == "publish":
                    if not request.form.get("ownership_attested"):
                        errors.append(t('val.confirmRights'))
                    status = "pending_review" if config.PUBLISH_MODE == "review" else "published"
                    published_at = published_at or now
                elif action == "unpublish":
                    status = "unpublished"
                elif action == "archive":
                    status = "archived"

                licence_id = _validated_licence_id(
                    request.form.get("licence_id") or game["licence_id"], licences, errors
                )
                # Partial metadata clients must not silently erase categories.
                # The full editor marks its field so unchecking all can clear.
                category_ids = (_validated_category_ids(request.form.getlist("categories"), categories, errors)
                                if "categories" in request.form or "categories_present" in request.form
                                else sorted(selected))
                selected = set(category_ids)
                thumb_data, thumb_ext = _read_thumbnail(request.files, errors)
                thumb_path = (
                    _store_thumbnail(game["public_id"], thumb_data, thumb_ext)
                    if thumb_data and not errors else None
                )

                if not errors and status == "published":
                    # D94: what goes public is checked with the words as they will be saved.
                    level = copyright_check.check_version(db, {
                        **dict(game), "title": title,
                        "summary": (request.form.get("summary") or "").strip()[:220],
                        "description": (request.form.get("description") or "").strip()[:5000],
                        "language_focus": (request.form.get("language_focus") or "").strip()[:180],
                        "learning_objective": learning_objective,
                    }, game["current_version"], wanted_status="published")
                    if copyright_check.holds(level) or link_review.needs_review(db, game_id):
                        status = "pending_review"
                        published_at = game["published_at"]
                if not errors:
                    if action == "publish":
                        game_search_content.ensure_current_index(db, game_id)
                    execute(
                        db,
                        """UPDATE games SET title=?, summary=?, description=?, age_band=?, language_focus=?,
                           classroom_mode=?, made_with=?, licence_id=?, thumbnail_path=COALESCE(?, thumbnail_path),
                           status=?, published_at=?, updated_at=?, creation_type=?, learning_objective=? WHERE id=?""",
                        (
                            title,
                            (request.form.get("summary") or "").strip()[:220],
                            (request.form.get("description") or "").strip()[:5000],
                            age_band,
                            (request.form.get("language_focus") or "").strip()[:180],
                            (request.form.get("classroom_mode") or "").strip()[:180],
                            (request.form.get("made_with") or "").strip()[:60],
                            licence_id, thumb_path,
                            status, published_at, now, creation_type, learning_objective, game_id,
                        ),
                    )
                    execute(db, "DELETE FROM game_categories WHERE game_id = ?", (game_id,))
                    for cid in category_ids:
                        execute(db, "INSERT OR IGNORE INTO game_categories(game_id,category_id) VALUES (?,?)", (game_id, cid))
                    if request.form.get("moments_present"):
                        lesson_moments.save(db, game_id, details["moments"])
                    # An automatic home follows the new words. A room the teacher picked stays.
                    well_rooms.save(db, game_id, {**details, "title": title, "learning_objective": learning_objective},
                                    _category_slugs(categories, category_ids),
                                    details["well_place"] if request.form.get("well_place_present") else None)
                    if action == "publish":
                        _record_rights_attestation(db, game_id, g.user["id"], now)
                    if status != game["status"]:
                        publication_queue.withdraw(db, game_id, "game_status")
                    from ..services import game_revisions
                    game_revisions.mark(db, game_id, g.user["id"], game["current_version"])
                    audit(db, g.user["id"], "game.update", "game", str(game_id), {"status": status})
                    from ..services.game_activity import record_publication
                    record_publication(db, game_id, already_public=game["status"] == "published")
                    if action == "publish":
                        flash(t('flash.gameSubmittedReview')
                              if status == "pending_review" else
                              t('flash.gamePublished'), "success")
                    else:
                        flash(t('flash.gameUpdated'), "success")
                    return redirect(url_for("dashboard.game_edit", game_id=game_id))

    if completed_version:
        public_id, completed_vnum, fingerprint = completed_version
        _clear_pending_marker(public_id, completed_vnum, fingerprint)
        for warning in warnings:
            flash(warning, "warn")
        with get_db() as db:
            updated = fetchone(db, "SELECT status FROM games WHERE id=?", (game_id,))
        flash(
            t('flash.versionSaved', version=(completed_vnum))
            + (" " + t('flash.gamePending') if updated and updated["status"] == "pending_review" else ""),
            "success",
        )
        return redirect(url_for("dashboard.game_edit", game_id=game_id))

    html_not_kept = _forget_submitted_html(replace_form)
    return render_template(
        "dashboard/game_edit.html",
        game=game, link_pending=link_pending, licences=licences, categories=categories, selected=selected,
        version=version, versions=versions, errors=errors, warnings=warnings,
        replace_form=replace_form, current=current, details=details, classroom_modes=CLASSROOM_MODES,
        html_not_kept=html_not_kept,
    )


@bp.route("/dashboard/games/<int:game_id>/delete", methods=["GET", "POST"])
@login_required
def game_delete(game_id):
    """Permanently remove one creator-owned work after an exact confirmation.

    Descendant remixes and Terminal workspaces retain their own data and block
    deletion. The DB transaction commits first, with a durable pending cleanup
    record. A process death can leave private files to retry, never a surviving
    game row whose original files were moved before commit.
    """
    if request.method == "GET":
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,))
            _require_editable_game(game)
            blocked_reason = _deletion_blocked_reason(db, game)
        return render_template("dashboard/game_delete.html", game=game, blocked_reason=blocked_reason)

    from ..services.automatic_screenshots import worker_lock

    try:
        # The thumbnail worker holds this same lock throughout rendering and
        # saving. It cannot recreate a removed game's directory mid-delete.
        with worker_lock():
            with get_db() as db:
                game = _lock_game_for_version(db, game_id)
                _require_editable_game(game)
                if request.form.get("confirm_title", "") != game["title"]:
                    flash(t('flash.deleteTitleMismatch'), "error")
                    return redirect(url_for("dashboard.game_delete", game_id=game_id))
                blocked_reason = _deletion_blocked_reason(db, game)
                if blocked_reason:
                    flash(t('flash.deleteBlocked'), "error")
                    return render_template(
                        "dashboard/game_delete.html", game=game,
                        blocked_reason=blocked_reason,
                    ), 409

                slug_sha256 = hashlib.sha256(game["slug"].encode("utf-8")).hexdigest()
                execute(db, """INSERT INTO game_delete_tombstones
                    (slug_sha256,public_id,game_id,storage_cleanup,deleted_at)
                    VALUES (?,?,?,'pending',?)""",
                    (slug_sha256, game["public_id"], game_id, iso()))
                execute(db, "UPDATE reports SET deleted_game_id = ? WHERE game_id = ?",
                        (game_id, game_id))
                rating_ids = [row["id"] for row in fetchall(db, "SELECT id FROM game_ratings WHERE game_id=?", (game_id,))]
                if rating_ids:
                    marks = ",".join("?" for _ in rating_ids)
                    execute(db, f"DELETE FROM game_rating_tags WHERE rating_id IN ({marks})", rating_ids)
                execute(db, "DELETE FROM game_ratings WHERE game_id=?", (game_id,))
                execute(db, "DELETE FROM game_rating_totals WHERE game_id=?", (game_id,))
                execute(db, "DELETE FROM game_plays WHERE game_id=?", (game_id,))
                stars.delete_for_game(db, game_id)
                execute(db, "DELETE FROM game_carousel WHERE game_id=?", (game_id,))
                from ..services import owner_holds
                owner_holds.forget_game(db, game_id)
                # D94: a deleted game leaves nothing for staff to decide; its checks and any ban stay on record.
                execute(db, "UPDATE copyright_checks SET state='replaced' WHERE game_id=? AND state='open'",
                        (game_id,))
                lesson_moments.delete_for_game(db, game_id)
                well_rooms.delete_for_game(db, game_id)
                comments.delete_for_game(db, game_id)
                publication_queue.withdraw(db, game_id, "game_deleted")
                execute(db, "DELETE FROM catalogue_listings WHERE game_id=?", (game_id,))
                execute(db, """DELETE FROM publication_revisions WHERE game_id=? AND release_digest NOT IN
                    (SELECT SUBSTR(state_key,12) FROM publication_state WHERE state_key LIKE 'legal-hold:%')""",
                    (game_id,))
                if config.CLEAN_INSTANCE:
                    execute(db, "DELETE FROM publication_state WHERE state_key IN (?,?,?)",
                            (f"game-edit:{game_id}", f"bench-save:{game_id}", f"well-cover:{game_id}"))
                deleted = execute(
                    db, "DELETE FROM games WHERE id = ? AND owner_id = ?",
                    (game_id, g.user["id"]),
                )
                if deleted.rowcount != 1:
                    raise RuntimeError("Confirmed game deletion lost its owner row.")
                if game["parent_game_id"]:
                    execute(db, """UPDATE games SET remix_count = CASE
                        WHEN remix_count > 0 THEN remix_count - 1 ELSE 0 END
                        WHERE id = ?""", (game["parent_game_id"],))
                audit(db, g.user["id"], "game.delete", "game", str(game_id),
                      {"public_id": game["public_id"], "slug_sha256": slug_sha256})

            cleanup_failed = False
            try:
                with get_db() as db:
                    _finish_pending_game_deletion(db, game["public_id"])
            except Exception:
                cleanup_failed = True
                current_app.logger.exception(
                    "Game deletion needs pending storage cleanup: id=%s public_id=%s",
                    game_id, game["public_id"],
                )
    except BlockingIOError:
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,))
            _require_editable_game(game)
        flash(t('flash.deleteBlocked'), "error")
        response = render_template("dashboard/game_delete.html", game=game, blocked_reason="busy")
        return response, 409, {"Retry-After": "5"}

    flash(t('flash.gameDeleteCleanupPending') if cleanup_failed else t('flash.gameDeleted'),
          "warn" if cleanup_failed else "success")
    return redirect(url_for("dashboard.games_list"))


@bp.post("/dashboard/well-room")
@login_required
def well_room():
    """The room that fits the words of a game that is still being written. Nothing is stored."""
    from ..services.rate_limit import check_rate_limit
    allowed, _ = check_rate_limit("well_room", key=str(g.user["id"]), limit=6000, key_limit=600, window_seconds=900)
    if not allowed:
        abort(429)
    words = {key: (request.form.get(key) or "")[:600] for key in
             ("title", "summary", "learning_objective", "language_focus")}
    ids = {int(i) for i in request.form.getlist("categories")[:40] if i.isascii() and i.isdigit()}
    game_id = request.form.get("game_id", 0, type=int)
    with get_db() as db:
        slugs = _category_slugs(fetchall(db, "SELECT id, slug FROM categories WHERE is_active = 1"), ids)
        home = ""
        if game_id:
            _require_editable_game(fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,)))
            saved = well_rooms.home(db, game_id)
            home = saved["room"] if saved and not saved["chosen"] else ""
        result = well_rooms.suggest(words, slugs, well_rooms.living(db, game_id), home)
    response = jsonify(result)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.get("/dashboard/games/<int:game_id>/well")
@login_required
def well_status(game_id):
    """How far this game is on its way into the 3D world, for its own teacher."""
    from .game_well import arrival
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,))
        _require_editable_game(game)
    response = jsonify(arrival(game))
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.route("/dashboard/games/<int:game_id>/screenshot", methods=["GET", "POST"])
@login_required
def automatic_screenshot(game_id):
    from ..services import automatic_screenshots as screenshots
    with get_db() as db:
        game = fetchone(db, "SELECT * FROM games WHERE id = ?", (game_id,))
    _require_editable_game(game)
    if config.CLEAN_INSTANCE and game["creation_type"] == "paper":
        abort(404)
    if request.method == "POST":
        from ..services.rate_limit import check_rate_limit
        allowed, _ = check_rate_limit("screenshot_retry", key=str(g.user["id"]), limit=10, window_seconds=900)
        if not allowed:
            abort(429)
        try:
            if not screenshots.retry(game):
                return jsonify(state="unchanged"), 409
        except BlockingIOError:
            return jsonify(state="processing"), 409
    result = screenshots.status(game)
    if game["thumbnail_path"]:
        result["image_url"] = url_for("play_api.game_thumb", slug=game["slug"])
    response = jsonify(result)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.post("/dashboard/games/<int:game_id>/remix-from")
@login_required
def remix_create(game_id):
    """Create a credited remix draft from a published game's current version."""
    with get_db() as db:
        parent = fetchone(
            db,
            """SELECT g.*, l.allows_remix FROM games g JOIN licences l ON l.id = g.licence_id
               WHERE g.id = ? AND g.status = 'published'""",
            (game_id,),
        )
        if not parent or not parent["allows_remix"] or parent["creation_type"] == "paper":
            abort(404)
        if members_only.in_carousel(db, game_id) and not members_only.may_copy(g.user, parent):
            abort(404)
        version = fetchone(
            db,
            "SELECT * FROM game_versions WHERE game_id = ? AND version_number = ?",
            (game_id, parent["current_version"]),
        ) or fetchone(
            db,
            "SELECT * FROM game_versions WHERE game_id = ? ORDER BY version_number DESC LIMIT 1",
            (game_id,),
        )
        if not version or version["runtime_type"] != "hosted":
            abort(404)
        source = b""
        zip_data = None
        if version["source_zip_path"]:
            try:
                zip_data = resolve_under_game_version(
                    version["source_zip_path"],
                    parent["public_id"],
                    version["version_number"],
                ).read_bytes()
            except (OSError, ValueError):
                abort(400)
            validation = validate_zip_bytes(zip_data, mode="static_zip")
            if not validation.get("ok"):
                abort(400)
            remix_ingest_path = "static_zip"
        else:
            if not version["html_path"]:
                abort(400)
            try:
                # A remix starts as an exact copy of the parent's stored bytes.
                source = resolve_under_game_version(
                    version["html_path"],
                    parent["public_id"],
                    version["version_number"],
                ).read_bytes()
            except (OSError, ValueError):
                abort(400)
            validation = validate_html_upload(source)
            if not validation.get("ok"):
                abort(400)
            remix_ingest_path = "paste"
        public_id = _new_game_public_id(db)
        slug = _unique_slug(db, slugify(f"{parent['title']}-remix"))
        now = iso()
        root_id = parent["root_game_id"] or parent["id"]
        cur = execute(
            db,
            """INSERT INTO games(public_id,slug,owner_id,title,summary,description,status,licence_id,ingest_path,
               age_band,language_focus,classroom_mode,made_with,current_version,parent_game_id,root_game_id,
               ownership_attested,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                public_id, slug, g.user["id"], f"{parent['title']} (Remix)",
                f"Remixed from {parent['title']}", parent["description"], "draft", parent["licence_id"], remix_ingest_path,
                parent["age_band"], parent["language_focus"], parent["classroom_mode"], parent["made_with"],
                1, parent["id"], root_id, 0, now, now,
            ),
        )
        new_id = cur.lastrowid
        from ..services.publication import register

        register.reserve(register.app_paths(), "game", new_id, slug)
        execute(db, "UPDATE games SET creation_type=?, learning_objective=? WHERE id=?",
                (parent["creation_type"], parent["learning_objective"], new_id))
        lesson_moments.save(db, new_id, lesson_moments.for_game(db, game_id))
        # A remix starts in the room its words point to. Its own teacher can choose another one.
        well_rooms.save(db, new_id, dict(parent), well_rooms.categories_of(db, [game_id]).get(game_id, []), picked="")
        stored_version = False
        remix_form = {"html": "", "html_bytes": source, "ingest_path": remix_ingest_path}
        fingerprint = _version_fingerprint(remix_form, zip_data)
        commit_started = False
        try:
            html_path, source_zip_path, playable_entry, file_count, byte_size = \
                _store_version_files(
                    public_id,
                    1,
                    remix_form,
                    zip_data,
                    validation,
                )
            stored_version = True
            remix_validation = dict(validation)
            remix_validation["remix"] = True
            _insert_version_row(
                db,
                new_id,
                1,
                f"Remix of {parent['title']} (v{version['version_number']})",
                html_path,
                source_zip_path,
                playable_entry,
                file_count,
                byte_size,
                remix_validation,
                g.user["id"],
            )
            execute(db, "UPDATE games SET remix_count = remix_count + 1 WHERE id = ?", (parent["id"],))
            for row in fetchall(db, "SELECT category_id FROM game_categories WHERE game_id = ?", (parent["id"],)):
                execute(db, "INSERT OR IGNORE INTO game_categories(game_id,category_id) VALUES (?,?)", (new_id, row["category_id"]))
            audit(db, g.user["id"], "game.remix", "game", str(new_id), {"parent": parent["id"]})
            commit_started = True
            db.commit()
        except Exception:
            if stored_version and not commit_started:
                _remove_uncommitted_version(public_id, 1, fingerprint)
            raise
    _clear_pending_marker(public_id, 1, fingerprint)
    for warning in validation.get("warnings") or []:
        flash(warning, "warn")
    flash(t('flash.remixDraft'), "success")
    return redirect(url_for("dashboard.game_edit", game_id=new_id))


@bp.route("/settings/profile", methods=["GET", "POST"])
@login_required
def settings_profile():
    from ..services.avatars import update_profile, AvatarError, AVATAR_CHOICES, selected_avatar, cover_details
    from ..services.rate_limit import check_rate_limit
    from ..services.profile_theme import read_theme, theme_from_form, theme_style, THEME_LABELS, THEME_PRESETS
    form = dict(g.user)
    theme = read_theme(form.get("profile_theme"))
    cover = cover_details(form)
    cover_action = "keep"
    errors = []
    if request.method == "POST":
        form["display_name"] = request.form.get("display_name") or ""
        form["bio"] = request.form.get("bio") or ""
        cover_action = request.form.get("cover_action", "keep")
        cover["text"] = request.form.get("cover_text", cover["text"])
        allowed, _ = check_rate_limit("profile_edit", key=str(g.user["id"]), limit=30, window_seconds=900)
        if not allowed:
            errors.append(t('val.profile.tooMany'))
        else:
            try:
                theme = theme_from_form(request.form, theme)
                update_profile(g.user["id"], form["display_name"], form["bio"],
                               request.form.get("avatar_action", "keep"),
                               request.form.get("avatar_choice", ""), request.files.get("avatar"), theme=theme,
                               cover_action=cover_action, cover_text=request.form.get("cover_text"),
                               cover_upload=request.files.get("cover"))
            except (AvatarError, ValueError) as exc:
                errors.append(str(exc))
            except OSError:
                errors.append(t('val.profile.pictureSave'))
            else:
                flash(t('flash.profileUpdated'), "success")
                return redirect(url_for("dashboard.settings_profile"))
    return render_template("dashboard/settings_profile.html", form=form, errors=errors,
                           avatar_choices=AVATAR_CHOICES, selected_avatar=selected_avatar(g.user),
                           theme=theme, theme_labels=THEME_LABELS, theme_presets=THEME_PRESETS,
                           cover=cover, cover_action=cover_action,
                           profile_style=theme_style(theme)), (400 if errors else 200)


@bp.route("/settings/security", methods=["GET", "POST"])
@login_required
def settings_security():
    errors = []
    if request.method == "POST":
        current = request.form.get("current_password") or ""
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""
        result = change_password(g.user["id"], current, password, password2)
        if result["ok"]:
            # Keep this browser signed in at the new generation. Every other
            # signed cookie carries the old auth_v/sid and is rejected next use.
            session["auth_v"] = result["auth_version"]
            session["sid"] = result["sid"]
            session.permanent = True
            rotate_csrf_token()
            flash(t('flash.passwordChanged'), "success")
            return redirect(url_for("dashboard.settings_security"))
        errors = result.get("errors") or ["Password could not be changed."]
    return render_template("dashboard/settings_security.html", errors=errors)
