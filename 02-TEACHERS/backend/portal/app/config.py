"""Application configuration.

IMPORTANT: `.env` is loaded at the top of this module so local development can
supply SECRET_KEY before validation runs. Existing process/cPanel environment
variables always win (dotenv does not override them by default).
"""
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]

# Load local .env before any config evaluation. Does not override real env vars.
# CBG_ENV_FILE may point at an alternate .env path (tests / special setups).
try:
    from dotenv import load_dotenv

    if os.environ.get("CBG_SKIP_DOTENV", "0").strip() not in ("1", "true", "True"):
        _env_file = os.environ.get("CBG_ENV_FILE", "").strip()
        load_dotenv(Path(_env_file) if _env_file else (ROOT / ".env"), override=False)
except ImportError:
    pass

from .services.upload_limits import (  # noqa: E402 - dotenv must load first
    EXTRACTED_GAME_MAX_BYTES,
    EXTRACTED_GAME_MAX_FILES,
    GAME_PACKAGE_MAX_BYTES,
    INDIVIDUAL_FILE_MAX_BYTES,
    MAX_COMPRESSION_RATIO,
    GamePackageUploadLimit,
    UploadLimitConfigurationError,
)

try:
    GAME_PACKAGE_LIMIT = GamePackageUploadLimit.from_environ()
except UploadLimitConfigurationError as exc:
    print(f"FATAL: {exc}", file=sys.stderr)
    raise SystemExit(2) from exc

_publication_owner_id = os.environ.get("PUBLICATION_OWNER_ID", "").strip()
PUBLICATION_OWNER_ID = int(_publication_owner_id) if re.fullmatch(r"[1-9][0-9]{0,17}", _publication_owner_id) else None

STORAGE = Path(os.environ.get("STORAGE_ROOT", ROOT / "storage")).resolve()
DB_PATH = Path(os.environ.get("DATABASE_PATH", STORAGE / "portal.sqlite3")).resolve()

# Database selection
# ------------------
# Local development and existing installations continue to use DATABASE_PATH
# (SQLite).  Production may opt into MariaDB/MySQL with DATABASE_URL.  Keeping
# the URL out of source control is important because it normally contains the
# cPanel database password.
_raw_database_url = os.environ.get("DATABASE_URL", "").strip()


def _normalise_database_url(raw: str) -> str:
    """Return a SQLAlchemy URL using the pure-Python PyMySQL driver.

    cPanel examples commonly use ``mysql://``.  SQLAlchemy interprets that as
    the optional mysqlclient driver, which is often unavailable on shared
    hosting, so v3.2 selects PyMySQL explicitly.  MariaDB speaks the same wire
    protocol and is supported by the mariadb+pymysql dialect.
    """
    if raw.startswith("mysql://"):
        return "mysql+pymysql://" + raw[len("mysql://"):]
    if raw.startswith("mariadb://"):
        return "mariadb+pymysql://" + raw[len("mariadb://"):]
    return raw


DATABASE_URL = _normalise_database_url(_raw_database_url)
if DATABASE_URL:
    _database_scheme = urlsplit(DATABASE_URL).scheme.lower()
    if _database_scheme not in ("mysql+pymysql", "mariadb+pymysql"):
        print(
            "FATAL: DATABASE_URL must use mysql://, mysql+pymysql://, "
            "mariadb://, or mariadb+pymysql://.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    DATABASE_BACKEND = "mysql"
else:
    DATABASE_BACKEND = "sqlite"


def redacted_database_url(raw: str = None) -> str:
    """Return a diagnostic database target without username or password."""
    value = DATABASE_URL if raw is None else _normalise_database_url(raw.strip())
    if not value:
        return f"sqlite:///{DB_PATH}"
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urlunsplit((parsed.scheme, host, parsed.path, "", ""))


# Conservative defaults for a shared-host Passenger process.  These values are
# per process; multiplying them by the number of Passenger workers must remain
# below the cPanel database user's connection allowance.
DB_POOL_SIZE = max(1, int(os.environ.get("DB_POOL_SIZE", "2")))
DB_MAX_OVERFLOW = max(0, int(os.environ.get("DB_MAX_OVERFLOW", "1")))
DB_POOL_TIMEOUT_SECONDS = max(1, int(os.environ.get("DB_POOL_TIMEOUT_SECONDS", "10")))
DB_POOL_RECYCLE_SECONDS = max(30, int(os.environ.get("DB_POOL_RECYCLE_SECONDS", "240")))
DB_CONNECT_TIMEOUT_SECONDS = max(1, int(os.environ.get("DB_CONNECT_TIMEOUT_SECONDS", "10")))

# SQLite remains useful for tests and single-process development.  A busy
# timeout avoids needless transient lock failures; WAL can be disabled for a
# filesystem that does not support it reliably.
SQLITE_BUSY_TIMEOUT_MS = max(0, int(os.environ.get("SQLITE_BUSY_TIMEOUT_MS", "5000")))
SQLITE_ENABLE_WAL = os.environ.get("SQLITE_ENABLE_WAL", "1").strip() in (
    "1", "true", "True", "yes", "YES",
)

# v3.2 still writes local files.  Database rows should contain paths relative
# to STORAGE so a later R2/object-storage move does not depend on one server's
# absolute directory.  See app/storage_paths.py and docs/DATABASE_V32.md.
STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "local").strip().lower() or "local"
if STORAGE_BACKEND != "local":
    print(
        "FATAL: v3.2 supports STORAGE_BACKEND=local only. Configure object "
        "storage after its route integration is installed.",
        file=sys.stderr,
    )
    raise SystemExit(2)
# Optional comma-separated absolute roots for a controlled server-path
# transition. Usually blank: legacy v3.1 paths already live under STORAGE.
LEGACY_STORAGE_ROOTS = tuple(
    Path(part.strip()).resolve()
    for part in os.environ.get("LEGACY_STORAGE_ROOTS", "").split(",")
    if part.strip()
)

# Handoff: BASE_PATH must exist and be completely blank in production.
_raw_base = os.environ.get("BASE_PATH", "")
if _raw_base is None:
    _raw_base = ""
BASE_PATH = str(_raw_base).strip().rstrip("/")
if BASE_PATH == "/":
    BASE_PATH = ""

_raw_public_base_url = os.environ.get(
    "PUBLIC_BASE_URL",
    "https://portal.classboardgames.com",
)
PUBLIC_BASE_URL = _raw_public_base_url.rstrip("/")

# Blank means the existing same-origin player routes.  Set this to a dedicated,
# cookie-less origin (for example https://play.classboardgames.com) only after
# that hostname and its player-serving integration are deployed.
PLAYER_BASE_URL = os.environ.get("PLAYER_BASE_URL", "").strip().rstrip("/")
try:
    PLAYER_PREVIEW_TOKEN_TTL = int(os.environ.get("PLAYER_PREVIEW_TOKEN_TTL", "300"))
except (TypeError, ValueError):
    PLAYER_PREVIEW_TOKEN_TTL = 300
PLAYER_PREVIEW_TOKEN_TTL = max(60, min(PLAYER_PREVIEW_TOKEN_TTL, 1800))
# Members-only games (the owner's Game carousel, 6 Nov 2026): how long a play page's address can be
# opened, and how long an opened game keeps loading its files (a lesson, not a day).
try:
    PLAYER_MEMBER_BOOTSTRAP_TTL = int(os.environ.get("PLAYER_MEMBER_BOOTSTRAP_TTL", "1800"))
except (TypeError, ValueError):
    PLAYER_MEMBER_BOOTSTRAP_TTL = 1800
PLAYER_MEMBER_BOOTSTRAP_TTL = max(60, min(PLAYER_MEMBER_BOOTSTRAP_TTL, 3600))
try:
    PLAYER_MEMBER_SESSION_TTL = int(os.environ.get("PLAYER_MEMBER_SESSION_TTL", "10800"))
except (TypeError, ValueError):
    PLAYER_MEMBER_SESSION_TTL = 10800
PLAYER_MEMBER_SESSION_TTL = max(600, min(PLAYER_MEMBER_SESSION_TTL, 43200))
# Comma-separated exact staging portal origins. Blank allows only 'self' and
# the origin derived from PUBLIC_BASE_URL; wildcards are discarded by the
# player security helper.
PLAYER_FRAME_ANCESTORS = os.environ.get("PLAYER_FRAME_ANCESTORS", "").strip()
TERMS_VERSION = os.environ.get("TERMS_VERSION", "2026-08-09").strip() or "2026-08-09"

# Development only when explicitly flagged
IS_DEV = os.environ.get("CBG_DEV", "0").strip() in ("1", "true", "True", "yes", "YES")
FLASK_ENV = os.environ.get("FLASK_ENV", "").strip().lower()
if FLASK_ENV == "development":
    IS_DEV = True


def _fatal(message):
    print(f"FATAL: {message}", file=sys.stderr)
    raise SystemExit(2)


if BASE_PATH:
    _base_parts = [part for part in BASE_PATH.split("/") if part != ""]
    if (
        not BASE_PATH.startswith("/")
        or "//" in BASE_PATH
        or "%" in BASE_PATH
        or not _base_parts
        or any(part in (".", "..") for part in _base_parts)
        or any(ord(ch) < 33 or ch in "\\?#@" for ch in BASE_PATH)
    ):
        _fatal("BASE_PATH must be a simple absolute prefix starting with / (or blank).")


def _strict_bool(name, default="0"):
    raw = os.environ.get(name, default)
    if raw in ("1", "true", "True", "yes", "YES"):
        return True
    if raw in ("0", "false", "False", "no", "NO", ""):
        return False
    _fatal(f"{name} must be a boolean 0/1 value.")


def _canonical_origin(value):
    if not isinstance(value, str) or not value or value.strip() != value:
        _fatal("Portal/Terminal origins must be exact canonical HTTPS origins.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except (TypeError, ValueError):
        _fatal("Portal/Terminal origins must be exact canonical HTTPS origins.")
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
        or port not in (None, 443)
        or value != f"https://{parsed.hostname}"
    ):
        _fatal("Portal/Terminal origins must be exact canonical HTTPS origins.")
    return value


def _canonical_loopback_origin(value):
    """Allow an exact loopback origin only for explicit local development."""
    if not isinstance(value, str) or not value or value.strip() != value:
        _fatal("Local development origin must be an exact loopback origin.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except (TypeError, ValueError):
        _fatal("Local development origin must be an exact loopback origin.")
    expected = f"{parsed.scheme}://{parsed.hostname}"
    if port is not None:
        expected += f":{port}"
    if (
        parsed.scheme not in ("http", "https")
        or parsed.hostname not in ("127.0.0.1", "localhost")
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
        or value != expected
    ):
        _fatal("Local development origin must be an exact loopback origin.")
    return value


# Enable only after the site's scheduled screenshot worker passes its actual
# browser preflight. App workers never execute an uploaded game.
AUTO_SCREENSHOTS_ENABLED = _strict_bool("AUTO_SCREENSHOTS_ENABLED", "0")
AUTO_SCREENSHOT_BACKEND = os.environ.get("AUTO_SCREENSHOT_BACKEND", "local").strip().lower()
if AUTO_SCREENSHOT_BACKEND not in ("local", "cloudflare"):
    _fatal("AUTO_SCREENSHOT_BACKEND must be local or cloudflare.")
AUTO_SCREENSHOT_CF_ACCOUNT_ID = os.environ.get("AUTO_SCREENSHOT_CF_ACCOUNT_ID", "").strip()
AUTO_SCREENSHOT_CF_API_TOKEN = os.environ.get("AUTO_SCREENSHOT_CF_API_TOKEN", "").strip()
AUTO_SCREENSHOT_EXECUTABLE = os.environ.get("AUTO_SCREENSHOT_EXECUTABLE", "").strip()
AUTO_SCREENSHOT_BROWSERS_PATH = os.environ.get("AUTO_SCREENSHOT_BROWSERS_PATH", "").strip()
# The owner, 27 Nov 2026: a game's picture is taken during play, not of its menu. The worker's browser starts a
# hosted game first, as a player would (scripts/screenshot_play.py).
AUTO_SCREENSHOT_PLAY = _strict_bool("AUTO_SCREENSHOT_PLAY", "1")
# A game whose start could not be got past: "0" gives it no automatic picture (the teacher's own picture, or none);
# "1" takes its title screen instead.
AUTO_SCREENSHOT_MENU_PICTURES = _strict_bool("AUTO_SCREENSHOT_MENU_PICTURES", "0")

# Enable after the main site's reserved-route-aware profile facade is live.
SHORT_PROFILE_URLS_ENABLED = _strict_bool("SHORT_PROFILE_URLS_ENABLED", "0")

from . import clean_instance

CBG_ENVIRONMENT = os.environ.get("CBG_ENVIRONMENT", "production")
CLEAN_INSTANCE = CBG_ENVIRONMENT in clean_instance.PROFILES
PORTAL_VERSION = "3.5.4" if CLEAN_INSTANCE else "3.2"
if not CLEAN_INSTANCE and CBG_ENVIRONMENT not in ("production", "staging", "demo"):
    _fatal("CBG_ENVIRONMENT must be exactly production, staging, demo, clean or clean-local.")
CLEAN_SIGNUP_OPEN = _strict_bool("TEACHERS_SIGNUP_OPEN", "0") if CLEAN_INSTANCE else False
CLEAN_SEARCH_INDEX = _strict_bool("TEACHERS_SEARCH_INDEX", "0") if CLEAN_INSTANCE else False
# D87: the Game Party belongs to ClassboardGames.com; closed here by default.
# D90 (owner, 22 Nov 2026): a teacher can build a lesson here too, "the same one with classboardgames.com": the
# maker and My lessons are open. The library of ready-made and listed lessons stays closed, so the site holds
# nothing its owner did not post.
CLEAN_LESSONS_OPEN = _strict_bool("TEACHERS_LESSONS_OPEN", "1") if CLEAN_INSTANCE else True
CLEAN_LESSON_LIBRARY_OPEN = (_strict_bool("TEACHERS_LESSON_LIBRARY_OPEN", "0") and CLEAN_LESSONS_OPEN) if CLEAN_INSTANCE else True
CLEAN_GAME_PARTY_OPEN = _strict_bool("TEACHERS_GAME_PARTY_OPEN", "0") if CLEAN_INSTANCE else True
# The Game Well's own address (the owner, 28 Dec 2026). Empty: the Well stays at /game-well/ of the website. A server
# sets the exact address in clean_instance.WELL_ORIGIN, once its name, its certificate and its nginx file are in
# place (deploy/vps/GAME-WELL-ADDRESS.md). From then on /game-well/ of the website leads there.
GAME_WELL_ORIGIN = os.environ.get("GAME_WELL_ORIGIN", "").strip() if CLEAN_INSTANCE else ""
# The connector (the owner, 28 Dec 2026): the tool a teacher makes games with can post them here in the teacher's name.
# "0": none of its addresses exists, and no page speaks of it (routes/connector.py, docs/CONNECTOR.md).
CLEAN_CONNECTOR_OPEN = _strict_bool("TEACHERS_CONNECTOR_OPEN", "0") if CLEAN_INSTANCE else False
if CBG_ENVIRONMENT == "staging" and IS_DEV:
    _fatal("Staging cannot run with CBG_DEV or FLASK_ENV=development enabled.")

PRODUCTION_PORTAL_ORIGIN = "https://portal.classboardgames.com"
LEGACY_PRODUCTION_PORTAL_ORIGIN = "https://classboardgames.com"
PRODUCTION_PORTAL_ORIGINS = (PRODUCTION_PORTAL_ORIGIN, LEGACY_PRODUCTION_PORTAL_ORIGIN)
PRODUCTION_TERMINAL_ORIGIN = "https://terminal.classboardgames.com"
STAGING_PORTAL_ORIGIN = "https://portal-staging.classboardgames.com"
STAGING_TERMINAL_ORIGINS = (
    "https://classboard-terminal-worker-staging.joeupandup.workers.dev",
    "https://terminal-staging.classboardgames.com",
)

_derived_public_origin = urlunsplit(
    (urlsplit(PUBLIC_BASE_URL).scheme, urlsplit(PUBLIC_BASE_URL).netloc, "", "", "")
)
_raw_portal_origin = os.environ.get("PORTAL_ORIGIN", "")
PORTAL_ORIGIN = _raw_portal_origin or _derived_public_origin
TERMINAL_ORIGIN = os.environ.get("TERMINAL_ORIGIN", "")
_raw_portal_release = os.environ.get("PORTAL_RELEASE", "")
PORTAL_RELEASE = _raw_portal_release or "portal-v3.2"
TERMINAL_LAUNCH_ENABLED = _strict_bool("TERMINAL_LAUNCH_ENABLED", "0")
# The Portal-side handoff is implemented and contract-tested, but this source
# tree still has no authenticated Terminal lifecycle reconciliation path. Keep
# the live gate mechanically closed until that state-transition boundary is
# implemented and reviewed in a later code release.
TERMINAL_LIFECYCLE_IMPLEMENTED = False

HSTS_MAX_AGE = max(
    0,
    int(os.environ.get("HSTS_MAX_AGE", "0" if IS_DEV else "86400")),
)

_DEFAULT_SECRET = "dev-only-change-me-classboard-games-portal"
_WEAK_SECRET_EXACT = frozenset(
    {
        _DEFAULT_SECRET.lower(),
        "change-me",
        "secret",
        "changeme",
        "password",
        "passwordpasswordpassword",
        "secretsecretsecretsecret",
        "changemechangemechangeme1",
        "aaaaaaaaaaaaaaaaaaaaaaaa",
        "123456789012345678901234",
        "classboardgamesclassboard",
    }
)
_WEAK_SECRET_WORDS = ("changeme", "password", "secret", "admin")


def _secret_key_is_weak(secret: str) -> bool:
    """Reject leftover guessable 24-char keys that the length check allowed."""
    if not secret or len(secret) < 24:
        return True
    lowered = secret.lower()
    if lowered in _WEAK_SECRET_EXACT:
        return True
    if secret.isdigit() or len(set(secret)) < 8:
        return True
    for word in _WEAK_SECRET_WORDS:
        if len(word) < 5:
            continue
        repeats = len(lowered) // len(word)
        if repeats >= 2 and lowered == word * repeats:
            return True
    return False


SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
# Never install a hardcoded default. CBG_DEV=1 / FLASK_ENV=development used to
# mint a well-known secret that forged sessions on any origin that started
# in "dev" mode. Round-3 leftovers: all-digit / low-uniqueness / repeated
# dictionary words that still met the 24-character floor.
if not SECRET_KEY:
    _fatal(
        "SECRET_KEY environment variable is missing. "
        "Set a long random secret before starting."
    )
if SECRET_KEY == _DEFAULT_SECRET or _secret_key_is_weak(SECRET_KEY):
    _fatal("SECRET_KEY is missing, default, or too weak.")

SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "14"))
# Every publishing route uses this policy. Never let a misspelled review mode
# fall through to immediate publication. Preserve the documented default and
# the existing "instant" spelling used by older installations/tests.
PUBLISH_MODE = os.environ.get("PUBLISH_MODE", "immediate").strip().lower()
if PUBLISH_MODE == "instant":
    PUBLISH_MODE = "immediate"
if PUBLISH_MODE not in ("immediate", "review"):
    _fatal("PUBLISH_MODE must be immediate (or instant) or review.")

# The owner, 28 Dec 2026: a game that waits for a decision is nowhere on the website. "0" goes back to the older
# rule for a possible copyright sign: the game plays from its link and stands on its teacher's page.
HOLD_FLAGGED_GAMES = _strict_bool("HOLD_FLAGGED_GAMES", "1") if CLEAN_INSTANCE else False
# Game comments are checked by a moderator before they appear ("pre"). The
# optional "trusted" mode lets accounts with three approved comments and no
# hidden ones skip the queue; contact details and links are refused in both.
COMMENT_MODERATION = os.environ.get("COMMENT_MODERATION", "pre").strip().lower()
if COMMENT_MODERATION not in ("pre", "trusted"):
    _fatal("COMMENT_MODERATION must be pre or trusted.")
MAX_GAME_PACKAGE_BYTES = GAME_PACKAGE_MAX_BYTES
MAX_EXTRACTED_GAME_BYTES = EXTRACTED_GAME_MAX_BYTES
MAX_EXTRACTED_GAME_FILES = EXTRACTED_GAME_MAX_FILES
MAX_INDIVIDUAL_GAME_FILE_BYTES = INDIVIDUAL_FILE_MAX_BYTES
MAX_GAME_COMPRESSION_RATIO = MAX_COMPRESSION_RATIO

MAIL_ENABLED = os.environ.get("MAIL_ENABLED", "0").strip() in ("1", "true", "True", "yes", "YES")
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USERNAME = (
    os.environ.get("SMTP_USERNAME") or os.environ.get("SMTP_USER") or ""
).strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").strip()
SMTP_FROM = os.environ.get("SMTP_FROM", "").strip()
SMTP_USE_SSL = os.environ.get("SMTP_USE_SSL", "0").strip() in ("1", "true", "True", "yes", "YES")
SMTP_REQUIRE_STARTTLS = os.environ.get("SMTP_REQUIRE_STARTTLS", "1").strip() in (
    "1", "true", "True", "yes", "YES",
)

if not CLEAN_INSTANCE and not MAIL_ENABLED and os.environ.get("MAIL_LOG_ONLY", "1") == "0" and SMTP_HOST:
    MAIL_ENABLED = True

# __Host- requires Secure. Default from the public URL scheme, not IS_DEV:
# CBG_DEV=1 / FLASK_ENV=development on an https production origin used to
# emit tossable `cbg_portal_session` without Secure. Loopback HTTP still
# defaults off because browsers will not store a Secure/__Host- cookie there.
SESSION_COOKIE_SECURE = _strict_bool(
    "SESSION_COOKIE_SECURE",
    "1" if PUBLIC_BASE_URL.lower().startswith("https://") else "0",
)
# __Host- requires Secure, Path=/, and no Domain. Local HTTP development
# cannot satisfy that, so the legacy host-only name remains a loopback-only
# fallback. Non-dev production/staging must never emit the unprefixed name.
SESSION_COOKIE_NAME = (
    "__Host-cbg_portal_staging"
    if CBG_ENVIRONMENT == "staging"
    else (
        "__Host-cbg_portal_demo" if CBG_ENVIRONMENT == "demo" else "__Host-cbg_portal_session"
        if SESSION_COOKIE_SECURE
        else "cbg_portal_session"
    )
)
if CLEAN_INSTANCE:
    SESSION_COOKIE_NAME = "__Host-cbg_teachers_clean" if SESSION_COOKIE_SECURE else "cbg_teachers_clean"
SESSION_COOKIE_DOMAIN = None
SESSION_COOKIE_PATH = "/"


def _parse_launch_keyring(raw):
    if not raw:
        return {}
    if len(raw.encode("utf-8")) > 16_384:
        _fatal("LAUNCH_HMAC_KEYRING is too large.")
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        _fatal("LAUNCH_HMAC_KEYRING must be a JSON object.")
    if not isinstance(value, dict) or not 1 <= len(value) <= 4:
        _fatal("LAUNCH_HMAC_KEYRING must contain between one and four keys.")
    for kid, secret in value.items():
        if not isinstance(kid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", kid):
            _fatal("LAUNCH_HMAC_KEYRING contains an invalid key id.")
        if not isinstance(secret, str) or not 32 <= len(secret.encode("utf-8")) <= 4096:
            _fatal("LAUNCH_HMAC_KEYRING contains an invalid key.")
        if secret == SECRET_KEY:
            _fatal("The launch HMAC key must be separate from Flask SECRET_KEY.")
    return value


LAUNCH_HMAC_KEYRING = _parse_launch_keyring(
    os.environ.get("LAUNCH_HMAC_KEYRING", "").strip()
)
LAUNCH_HMAC_ACTIVE_KID = os.environ.get("LAUNCH_HMAC_ACTIVE_KID", "").strip()
try:
    TERMINAL_LAUNCH_TTL_SECONDS = int(
        os.environ.get("TERMINAL_LAUNCH_TTL_SECONDS", "300")
    )
    TERMINAL_RUN_LIFETIME_SECONDS = int(
        os.environ.get("TERMINAL_RUN_LIFETIME_SECONDS", "28800")
    )
except (TypeError, ValueError):
    _fatal("Terminal launch/run lifetimes must be integer seconds.")
if not 1 <= TERMINAL_LAUNCH_TTL_SECONDS <= 300:
    _fatal("TERMINAL_LAUNCH_TTL_SECONDS must be between 1 and 300.")
if not 600 <= TERMINAL_RUN_LIFETIME_SECONDS <= 86_400:
    _fatal("TERMINAL_RUN_LIFETIME_SECONDS must be between 600 and 86400.")

if LAUNCH_HMAC_KEYRING:
    if LAUNCH_HMAC_ACTIVE_KID not in LAUNCH_HMAC_KEYRING:
        _fatal("LAUNCH_HMAC_ACTIVE_KID must select a configured launch key.")
elif LAUNCH_HMAC_ACTIVE_KID:
    _fatal("LAUNCH_HMAC_ACTIVE_KID requires LAUNCH_HMAC_KEYRING.")

CLEAN_IDENTITY = None
if CLEAN_INSTANCE:
    hosted = CBG_ENVIRONMENT == "clean"
    wanted = clean_instance.ORIGIN if hosted else _canonical_loopback_origin(_raw_public_base_url)
    if (not wanted or _raw_public_base_url != wanted or _raw_portal_origin != wanted
            or hosted == IS_DEV or hosted != SESSION_COOKIE_SECURE or hosted != bool(DATABASE_URL)):
        _fatal("Use the exact Teachers.games HTTPS origin, or the clean-local loopback profile for rehearsal.")
    if GAME_WELL_ORIGIN and (GAME_WELL_ORIGIN == wanted or GAME_WELL_ORIGIN != (
            clean_instance.WELL_ORIGIN if hosted else _canonical_loopback_origin(GAME_WELL_ORIGIN))):
        _fatal("GAME_WELL_ORIGIN must be the exact address of the Game Well, or empty.")
    incompatible = ("CBG_PUBLICATION_SETTINGS", "PUBLICATION_CONTROL_ROOT", "ADMIN_BOOTSTRAP_EMAIL",
                    "ADMIN_BOOTSTRAP_USERNAME", "ADMIN_BOOTSTRAP_PASSWORD", "LESSON_BOARD_LINK_ORIGIN",
                    "PLAYER_FRAME_ANCESTORS", "AUTO_SCREENSHOT_CF_ACCOUNT_ID", "AUTO_SCREENSHOT_CF_API_TOKEN")
    # Automatic pictures may run on Teachers.games' own server (the owner, 27 Nov 2026), with its own browser
    # only: a remote browser service never receives a teacher's game.
    if (BASE_PATH or PLAYER_BASE_URL or TERMINAL_ORIGIN or TERMINAL_LAUNCH_ENABLED or LEGACY_STORAGE_ROOTS
            or AUTO_SCREENSHOT_BACKEND != "local" or SHORT_PROFILE_URLS_ENABLED
            or any(os.environ.get(key) for key in incompatible)):
        _fatal("The clean instance cannot use the old portal, the board, bootstrap accounts or remote renders.")
    if CLEAN_SIGNUP_OPEN and not (MAIL_ENABLED and SMTP_HOST and SMTP_FROM):
        _fatal("Sign-up can open only after verification mail has a sender.")
    try:
        root = Path(os.environ["TEACHERS_CLEAN_ROOT"])
        if Path(os.environ["STORAGE_ROOT"]) != STORAGE or Path(os.environ["DATABASE_PATH"]) != DB_PATH:
            raise ValueError("Clean storage and database paths must be absolute and canonical.")
        CLEAN_IDENTITY = clean_instance.identity(root, STORAGE, DATABASE_URL, DB_PATH)
    except (KeyError, OSError, ValueError) as exc:
        _fatal(str(exc) if isinstance(exc, ValueError) else "The private Teachers.games install settings are incomplete.")
elif ((STORAGE / clean_instance.MARKER).exists() or os.environ.get("TEACHERS_CLEAN_ROOT")
      or (DATABASE_URL and clean_instance.DATABASE_NAME.fullmatch(urlsplit(DATABASE_URL).path.removeprefix("/")))
      or (DB_PATH.parent / "storage" / clean_instance.MARKER).exists()):
    _fatal("The old portal settings cannot use a Teachers.games clean installation.")
elif CBG_ENVIRONMENT == "staging":
    if not _raw_portal_origin or not _raw_portal_release:
        _fatal("Staging requires explicit PORTAL_ORIGIN and PORTAL_RELEASE values.")
    if _raw_public_base_url != STAGING_PORTAL_ORIGIN:
        _fatal("Staging PUBLIC_BASE_URL must be the exact staging Portal origin.")
    if _canonical_origin(PORTAL_ORIGIN) != STAGING_PORTAL_ORIGIN:
        _fatal("Staging PORTAL_ORIGIN is not allowlisted.")
    if _canonical_origin(TERMINAL_ORIGIN) not in STAGING_TERMINAL_ORIGINS:
        _fatal("Staging TERMINAL_ORIGIN is not allowlisted.")
    if not re.fullmatch(r"[A-Za-z0-9._-]{7,128}", PORTAL_RELEASE):
        _fatal("PORTAL_RELEASE must be an immutable 7-128 character identifier.")
    if BASE_PATH != "":
        _fatal("Staging BASE_PATH must be blank under Passenger.")
    if not SESSION_COOKIE_SECURE:
        _fatal("Staging requires a Secure host-only session cookie.")
elif CBG_ENVIRONMENT == "demo":
    _fatal("A demo can run only through the local loopback runner.")
else:
    if not IS_DEV and BASE_PATH != "":
        _fatal("Production BASE_PATH must be blank under Passenger.")
    if not IS_DEV and not SESSION_COOKIE_SECURE:
        _fatal("Production requires a Secure host-only session cookie.")
    if IS_DEV and PORTAL_ORIGIN not in PRODUCTION_PORTAL_ORIGINS:
        if _canonical_loopback_origin(PUBLIC_BASE_URL) != PORTAL_ORIGIN:
            _fatal("Local PUBLIC_BASE_URL and PORTAL_ORIGIN must match exactly.")
        if TERMINAL_ORIGIN:
            _fatal("Terminal launch is unavailable in local production-mode development.")
    else:
        if _canonical_origin(PORTAL_ORIGIN) not in PRODUCTION_PORTAL_ORIGINS:
            _fatal("Production PORTAL_ORIGIN is not allowlisted.")
        if PORTAL_ORIGIN == PRODUCTION_PORTAL_ORIGIN and PUBLIC_BASE_URL != PRODUCTION_PORTAL_ORIGIN:
            _fatal("The dedicated production portal must use its exact root HTTPS URL.")
        if PORTAL_ORIGIN == LEGACY_PRODUCTION_PORTAL_ORIGIN and PUBLIC_BASE_URL != LEGACY_PRODUCTION_PORTAL_ORIGIN + "/upload":
            _fatal("Legacy production configuration must use the main site's /upload URL.")
        if TERMINAL_ORIGIN and _canonical_origin(TERMINAL_ORIGIN) != PRODUCTION_TERMINAL_ORIGIN:
            _fatal("Production TERMINAL_ORIGIN is not allowlisted.")

if TERMINAL_LAUNCH_ENABLED:
    if CBG_ENVIRONMENT != "staging":
        _fatal("Terminal launch is restricted to the isolated staging environment.")
    if not TERMINAL_ORIGIN:
        _fatal("TERMINAL_LAUNCH_ENABLED requires TERMINAL_ORIGIN.")
    if not LAUNCH_HMAC_KEYRING or not LAUNCH_HMAC_ACTIVE_KID:
        _fatal("TERMINAL_LAUNCH_ENABLED requires the dedicated launch HMAC keyring.")
    if not TERMINAL_LIFECYCLE_IMPLEMENTED:
        _fatal(
            "TERMINAL_LAUNCH_ENABLED must remain 0 until authenticated "
            "Terminal lifecycle reconciliation is implemented."
        )

# Trust X-Forwarded-For only when explicitly enabled AND REMOTE_ADDR is allowlisted.
# Do not enable merely because the app runs under Passenger.
TRUST_PROXY = os.environ.get("TRUST_PROXY", "0").strip() in ("1", "true", "True", "yes", "YES")
# Comma-separated IPs or CIDRs of the immediate reverse proxy (e.g. 127.0.0.1,10.0.0.0/8).
TRUSTED_PROXY_IPS = os.environ.get("TRUSTED_PROXY_IPS", "").strip()


def parse_trusted_proxy_ips(raw: str = None):
    """Parse TRUSTED_PROXY_IPS into a list of validated IP/CIDR strings."""
    import ipaddress

    raw = TRUSTED_PROXY_IPS if raw is None else raw
    out = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "/" in part:
                out.append(ipaddress.ip_network(part, strict=False))
            else:
                out.append(ipaddress.ip_address(part))
        except ValueError:
            print(
                f"WARNING: ignoring invalid TRUSTED_PROXY_IPS entry: {part!r}",
                file=sys.stderr,
            )
    return out


TRUSTED_PROXY_NETWORKS = parse_trusted_proxy_ips()

ADMIN_BOOTSTRAP_USERNAME = os.environ.get("ADMIN_BOOTSTRAP_USERNAME", "").strip()
ADMIN_BOOTSTRAP_EMAIL = os.environ.get("ADMIN_BOOTSTRAP_EMAIL", "").strip()
ADMIN_BOOTSTRAP_PASSWORD = os.environ.get("ADMIN_BOOTSTRAP_PASSWORD", "").strip()

RESEND_COOLDOWN_SECONDS = int(os.environ.get("RESEND_COOLDOWN_SECONDS", "60"))
RESEND_MAX_PER_HOUR = int(os.environ.get("RESEND_MAX_PER_HOUR", "5"))

RATE_LOGIN_PER_IP = int(os.environ.get("RATE_LOGIN_PER_IP", "20"))
RATE_REGISTER_PER_IP = int(os.environ.get("RATE_REGISTER_PER_IP", "8"))
RATE_RESET_PER_IP = int(os.environ.get("RATE_RESET_PER_IP", "8"))
RATE_RESEND_PER_IP = int(os.environ.get("RATE_RESEND_PER_IP", "10"))
RATE_WINDOW_SECONDS = int(os.environ.get("RATE_WINDOW_SECONDS", "900"))

def initialize_storage():
    """Create runtime directories at application startup, never on import."""
    # Portal ingest is synchronous and fail-closed. Rejected bytes are never
    # persisted. quarantine is a Dynamic Engine R2 prefix, not a Portal folder;
    # games.status='quarantined' is a database moderation state only.
    for sub in ("uploads", "games", "sources", "logs", "backups"):
        (STORAGE / sub).mkdir(parents=True, exist_ok=True)


def mail_ready() -> bool:
    return bool(MAIL_ENABLED and SMTP_HOST and SMTP_FROM)
