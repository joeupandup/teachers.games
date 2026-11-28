#!/usr/bin/env python3
"""Read-only production preflight for Spaceship Passenger deployments."""
import json
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit


PORTAL = Path(__file__).resolve().parents[1]
if str(PORTAL) not in sys.path:
    sys.path.insert(0, str(PORTAL))

from app import config
from app.db import fetchall, fetchone, get_db
from app.migrations import MIGRATIONS
from app.services.player_security import _normalise_base, _origin


def result(name, ok, detail):
    return {"name": name, "ok": bool(ok), "detail": detail}


@contextmanager
def _diagnostic_db():
    """Read SQLite without creating its file or changing its journal mode."""
    if config.DATABASE_BACKEND == "mysql":
        with get_db() as db:
            yield db
        return

    # The application connector creates directories/databases and enables WAL.
    # URI mode=ro forbids writes and fails if the database does not exist.
    # Do not use immutable=1: diagnostics must see committed live WAL changes.
    conn = sqlite3.connect(
        Path(config.DB_PATH).resolve().as_uri() + "?mode=ro",
        uri=True,
        detect_types=sqlite3.PARSE_DECLTYPES,
        timeout=config.SQLITE_BUSY_TIMEOUT_MS / 1000,
    )
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def main():
    checks = []
    checks.append(result("python", sys.version_info >= (3, 12), f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"))
    checks.append(result("base_path", config.BASE_PATH == "", "blank" if config.BASE_PATH == "" else "must be blank under Passenger"))
    checks.append(
        result(
            "environment",
            config.CBG_ENVIRONMENT in ("production", "staging"),
            config.CBG_ENVIRONMENT,
        )
    )

    public = urlsplit(config.PUBLIC_BASE_URL)
    checks.append(result("public_url", public.scheme == "https" and bool(public.netloc), "HTTPS URL" if public.scheme == "https" else "must use HTTPS"))

    player_url = getattr(config, "PLAYER_BASE_URL", "") or ""
    if player_url:
        normalised_player = _normalise_base(player_url)
        isolated = bool(
            normalised_player
            and _origin(normalised_player) != _origin(config.PUBLIC_BASE_URL)
        )
        checks.append(result("player_origin", isolated, "separate HTTPS origin" if isolated else "must differ from the portal origin"))
    else:
        checks.append(result("player_origin", True, "same-origin CSP sandbox mode; separate hostname recommended"))

    htaccess = PORTAL.parent / "upload" / ".htaccess"
    committed_secret = False
    if htaccess.exists():
        for line in htaccess.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and stripped.startswith("SetEnv SECRET_KEY"):
                committed_secret = True
                break
    checks.append(result("release_secrets", not committed_secret, "no SECRET_KEY in upload/.htaccess" if not committed_secret else "remove committed SECRET_KEY"))

    try:
        with _diagnostic_db() as db:
            row = fetchone(db, "SELECT 1 AS ok")
            migrated = fetchall(db, "SELECT version FROM schema_migrations ORDER BY version")
        checks.append(result("database", row and row["ok"] == 1, "connection successful"))
        required_versions = {version for version, _name, _fn in MIGRATIONS}
        recorded_versions = {int(row["version"]) for row in migrated}
        schema_ok = recorded_versions == required_versions
        required_schema = max(required_versions)
        checks.append(
            result(
                "schema",
                schema_ok,
                f"migration {required_schema}" if schema_ok else f"latest migration must be {required_schema}",
            )
        )
    except Exception as exc:
        checks.append(result("database", False, f"connection failed: {type(exc).__name__}"))
        checks.append(result("schema", False, "migration check unavailable"))
    checks.append(
        result(
            "database_backend",
            config.DATABASE_BACKEND == "mysql",
            "MariaDB/MySQL" if config.DATABASE_BACKEND == "mysql" else "SQLite is development/fallback only",
        )
    )

    storage_ok = config.STORAGE.is_dir() and config.STORAGE.exists()
    checks.append(result("storage", storage_ok, "directory present" if storage_ok else "storage directory missing"))
    try:
        config.STORAGE.resolve().relative_to(PORTAL.resolve())
        storage_private = False
    except ValueError:
        storage_private = True
    checks.append(
        result(
            "storage_private",
            storage_private,
            "outside application/web tree" if storage_private else "move STORAGE_ROOT outside the public application tree before launch",
        )
    )
    checks.append(
        result(
            "secure_cookie",
            config.SESSION_COOKIE_SECURE,
            "Secure session cookie enabled" if config.SESSION_COOKIE_SECURE else "SESSION_COOKIE_SECURE must be 1",
        )
    )
    if config.CBG_ENVIRONMENT == "staging":
        checks.append(
            result(
                "staging_portal_origin",
                config.PORTAL_ORIGIN == config.STAGING_PORTAL_ORIGIN,
                "exact staging Portal origin" if config.PORTAL_ORIGIN == config.STAGING_PORTAL_ORIGIN else "not allowlisted",
            )
        )
        checks.append(
            result(
                "staging_terminal_origin",
                config.TERMINAL_ORIGIN in config.STAGING_TERMINAL_ORIGINS,
                "reviewed staging Terminal origin" if config.TERMINAL_ORIGIN in config.STAGING_TERMINAL_ORIGINS else "not allowlisted",
            )
        )
        cookie_isolated = (
            config.SESSION_COOKIE_NAME == "__Host-cbg_portal_staging"
            and config.SESSION_COOKIE_DOMAIN is None
            and config.SESSION_COOKIE_PATH == "/"
            and config.SESSION_COOKIE_SECURE
        )
        checks.append(
            result(
                "staging_cookie_isolation",
                cookie_isolated,
                "Secure host-only staging namespace" if cookie_isolated else "staging cookie is not isolated",
            )
        )
        checks.append(
            result(
                "terminal_launch_gate",
                not config.TERMINAL_LAUNCH_ENABLED,
                (
                    "disabled; lifecycle reconciliation is not implemented"
                    if not config.TERMINAL_LAUNCH_ENABLED
                    else "must remain disabled until lifecycle reconciliation is implemented"
                ),
            )
        )
    checks.append(result("email", config.mail_ready(), "SMTP ready" if config.mail_ready() else "SMTP is not ready; public registration cannot verify accounts"))

    payload = {"ok": all(item["ok"] for item in checks), "service": "classboard-games-creator-portal", "version": "3.2", "checks": checks}
    print(json.dumps(payload, indent=2))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
