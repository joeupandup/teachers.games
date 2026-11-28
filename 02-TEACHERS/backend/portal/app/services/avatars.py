"""Bounded, decoded profile photos and first-party ClassBoard avatar choices."""
from ..i18n import t
import hashlib
import io
import re
import secrets
import warnings

from flask import url_for
from PIL import Image, ImageOps, UnidentifiedImageError

from ..db import get_db, fetchone, execute
from ..storage_paths import resolve_storage_path, StoragePathError
from .auth_service import audit
from .security import iso

MAX_AVATAR_BYTES = 2 * 1024 * 1024
MAX_COVER_BYTES = 5 * 1024 * 1024
MAX_AVATAR_PIXELS = 12_000_000
# The owner's 40 "pocket console" avatars (D95, 26 Nov 2026), in his order. Sources (256 px PNG) are in
# 04-DESIGN/avatars/pocket-console-40-avatars; the site serves 256 px WebP copies from static/img/avatars.
# A key that is no longer here (the four avatars of v2.2.2.0) falls back to the avatar chosen by user name.
AVATAR_CHOICES = (
    ("sunbeam", "Sunbeam"),
    ("crescent", "Crescent"),
    ("comet", "Comet"),
    ("orbit", "Orbit"),
    ("nimbus", "Nimbus"),
    ("drizzle", "Drizzle"),
    ("bolt", "Bolt"),
    ("flurry", "Flurry"),
    ("fox", "Fox"),
    ("panda", "Panda"),
    ("frog", "Frog"),
    ("owl", "Owl"),
    ("penguin", "Penguin"),
    ("axolotl", "Axolotl"),
    ("bee", "Bee"),
    ("octopus", "Octopus"),
    ("aloe", "Aloe"),
    ("sprout", "Sprout"),
    ("mushroom", "Mushroom"),
    ("petal", "Petal"),
    ("ember", "Ember"),
    ("ripple", "Ripple"),
    ("pebble", "Pebble"),
    ("coral", "Coral"),
    ("bookworm", "Bookworm"),
    ("sketch", "Sketch"),
    ("melody", "Melody"),
    ("palette", "Palette"),
    ("puzzle", "Puzzle"),
    ("knight", "Knight"),
    ("dice", "Dice"),
    ("hourglass", "Hourglass"),
    ("heart", "Heart"),
    ("key", "Key"),
    ("crown", "Crown"),
    ("diamond", "Diamond"),
    ("trophy", "Trophy"),
    ("rocket", "Rocket"),
    ("saucer", "Saucer"),
    ("ghost", "Ghost"),
)
CHOICE_KEYS = tuple(key for key, _ in AVATAR_CHOICES)
PHOTO_NAME = re.compile(r"^[a-f0-9]{32}\.webp$")
FORMATS = {"JPEG": ("image/jpeg", {"jpg", "jpeg"}),
           "PNG": ("image/png", {"png"}), "WEBP": ("image/webp", {"webp"})}


class AvatarError(ValueError):
    pass


def selected_avatar(user):
    user = dict(user)
    if user.get("avatar_key") in CHOICE_KEYS:
        return user["avatar_key"]
    # No email addresses or third-party avatar service. Stable for existing
    # accounts without a database backfill or generated files per request.
    identity = str(user.get("username") or user.get("id") or "classboard")
    return CHOICE_KEYS[int(hashlib.sha256(identity.lower().encode()).hexdigest()[:8], 16) % len(CHOICE_KEYS)]


def avatar_url(user):
    user = dict(user)
    photo = user.get("avatar_path") or ""
    if PHOTO_NAME.fullmatch(photo) and user.get("username"):
        return url_for("public.profile_photo", username=user["username"], filename=photo)
    return url_for("static", filename=f"img/avatars/{selected_avatar(user)}.webp")


def optimise_photo(upload, *, is_cover=False):
    """Never persist original bytes, metadata, animation, or active content."""
    limit = MAX_COVER_BYTES if is_cover else MAX_AVATAR_BYTES
    raw = upload.stream.read(limit + 1)
    if len(raw) > limit:
        raise AvatarError(t('val.avatar.cover5') if is_cover else t('val.avatar.pic2'))
    if not raw:
        raise AvatarError(t('val.avatar.chooseImage'))
    extension = (upload.filename or "").rsplit(".", 1)[-1].lower()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw), formats=list(FORMATS)) as probe:
                mime, extensions = FORMATS[probe.format]
                if extension not in extensions or upload.mimetype != mime:
                    raise AvatarError(t('val.avatar.typeMismatch'))
                if probe.width * probe.height > MAX_AVATAR_PIXELS or max(probe.size) > 8192:
                    raise AvatarError(t('val.avatar.pixels'))
                if getattr(probe, "n_frames", 1) != 1:
                    raise AvatarError(t('val.avatar.still'))
                probe.verify()
            with Image.open(io.BytesIO(raw), formats=list(FORMATS)) as original:
                original.load()
                oriented = ImageOps.exif_transpose(original)
                size = (1600, 520) if is_cover else (256, 256)
                square = ImageOps.fit(oriented.convert("RGBA"), size, method=Image.Resampling.LANCZOS)
                # Paste pixels into a new image to discard EXIF, ICC, XMP,
                # comments and any decoder-specific metadata.
                clean = Image.new("RGB", size, "#eaf3ff")
                clean.paste(square, mask=square.getchannel("A"))
                output = io.BytesIO()
                clean.save(output, format="WEBP", quality=85, method=4)
                return output.getvalue()
    except AvatarError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise AvatarError(t('val.avatar.unreadable')) from exc


def photo_path(user_id, filename):
    if not PHOTO_NAME.fullmatch(filename):
        raise StoragePathError("Invalid profile photo key.")
    return resolve_storage_path(f"profiles/{int(user_id)}/{filename}", legacy_roots=())


def cover_path(user_id, filename):
    if not PHOTO_NAME.fullmatch(filename):
        raise StoragePathError("Invalid cover photo key.")
    return resolve_storage_path(f"profiles/{int(user_id)}/covers/{filename}", legacy_roots=())


def cover_details(user):
    user = dict(user)
    message = user.get("cover_text") or t('cover.defaultHello', name=(user.get('display_name') or user['username']))
    photo = user.get("cover_path") or ""
    return {
        "text": message,
        "mode": "photo" if user.get("cover_mode") == "photo" and PHOTO_NAME.fullmatch(photo) else "board",
        "url": url_for("public.profile_cover", username=user["username"], filename=photo) if PHOTO_NAME.fullmatch(photo) else "",
    }


def update_profile(user_id, display_name, bio, action="keep", choice="", upload=None, theme=None,
                   cover_action="keep", cover_text=None, cover_upload=None):
    if theme is not None:
        import json
        from .profile_theme import theme_from_form, THEME_DEFAULTS
        try:
            checked = theme_from_form({"theme_" + key: value for key, value in theme.items()}, THEME_DEFAULTS)
        except (ValueError, AttributeError) as exc:
            raise AvatarError(str(exc)) from exc
        theme_json = json.dumps(checked, separators=(",", ":"))
    display_name, bio = display_name.strip(), bio.strip()
    if len(display_name) > 80 or len(bio) > 800:
        raise AvatarError(t('val.avatar.nameBioLen'))
    if action not in {"keep", "upload", "choose", "generate"}:
        raise AvatarError(t('val.avatar.pictureOption'))
    if action == "choose" and choice not in CHOICE_KEYS:
        raise AvatarError(t('val.avatar.chooseCharacter'))
    if cover_action not in {"keep", "board", "photo", "upload"}:
        raise AvatarError(t('val.avatar.coverOption'))
    if cover_text is not None:
        cover_text = cover_text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if len(cover_text) > 240 or len(cover_text.splitlines()) > 5:
            raise AvatarError(t('val.avatar.boardLen'))
        if any(ord(char) < 32 and char not in "\n\t" for char in cover_text):
            raise AvatarError(t('val.avatar.plainText'))
    cover_bytes = None
    if cover_action == "upload":
        if not cover_upload or not cover_upload.filename:
            raise AvatarError(t('val.avatar.chooseCoverPhoto'))
        cover_bytes = optimise_photo(cover_upload, is_cover=True)
    image_bytes = None
    if action == "upload":
        if not upload or not upload.filename:
            raise AvatarError(t('val.avatar.chooseUpload'))
        image_bytes = optimise_photo(upload)
    new_photo = ""
    target = None
    created = False
    cover_target = None
    cover_created = False
    commit_started = False
    try:
        # Write lock first: concurrent edits must read the current photo only
        # after acquiring the same user row (SQLite writer / InnoDB row lock).
        with get_db() as db:
            execute(db, "UPDATE users SET updated_at = updated_at WHERE id = ?", (user_id,))
            user = fetchone(db, "SELECT * FROM users WHERE id = ?", (user_id,))
            if not user or user["status"] != "active":
                raise AvatarError(t('val.avatar.signInAgain'))
            old_photo = user["avatar_path"] or ""
            current_cover = user["cover_path"] or ""
            cover_mode = user["cover_mode"]
            if cover_action == "photo" and not PHOTO_NAME.fullmatch(current_cover):
                raise AvatarError(t('val.avatar.needPhotoOrBoard'))
            if cover_action == "upload":
                current_cover = secrets.token_hex(16) + ".webp"
                cover_target = cover_path(user_id, current_cover)
                cover_target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with cover_target.open("xb") as output:
                    cover_created = True
                    output.write(cover_bytes)
                cover_target.chmod(0o600)
                cover_mode = "photo"
            elif cover_action in {"board", "photo"}:
                cover_mode = cover_action
            avatar_key = user["avatar_key"] or ""
            current_photo = old_photo
            if action == "upload":
                new_photo = secrets.token_hex(16) + ".webp"
                target = photo_path(user_id, new_photo)
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with target.open("xb") as output:
                    created = True
                    output.write(image_bytes)
                target.chmod(0o600)
                current_photo = new_photo
            elif action in {"choose", "generate"}:
                current_photo = ""
                avatar_key = choice if action == "choose" else secrets.choice(
                    [key for key in CHOICE_KEYS if key != selected_avatar(user)])
            execute(db, """UPDATE users SET display_name = ?, bio = ?, avatar_key = ?,
                    avatar_path = ?, updated_at = ? WHERE id = ?""",
                    (display_name, bio, avatar_key, current_photo, iso(), user_id))
            if theme is not None:
                execute(db, "UPDATE users SET profile_theme = ? WHERE id = ?", (theme_json, user_id))
            execute(db, "UPDATE users SET cover_mode = ?, cover_path = ?, cover_text = ? WHERE id = ?",
                    (cover_mode, current_cover, user["cover_text"] if cover_text is None else cover_text, user_id))
            audit(db, user_id, "user.update_profile", "user", str(user_id), {"picture_action": action, "cover_action": cover_action})
            commit_started = True
    except Exception:
        # Definite pre-commit failures can safely remove just this request's
        # new file. An ambiguous commit failure retains bytes for reconciliation.
        if created and not commit_started:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        if cover_created and not commit_started:
            try:
                cover_target.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    # Previous cover files remain private in storage for preservation; only the
    # current photo can be served. Switching to the board retains that photo.
    # Delete superseded avatar bytes only after the database commit succeeds. On an
    # ambiguous commit failure retain the new file for later reconciliation.
    if old_photo and old_photo != current_photo:
        try:
            photo_path(user_id, old_photo).unlink(missing_ok=True)
        except (OSError, StoragePathError):
            pass  # old URLs are already unavailable via the current-row check
