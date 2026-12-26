#!/usr/bin/env python3
"""Create the single administrator for an empty isolated staging Portal.

This is the fail-closed database operation used by the interactive staging
launcher, not a web server or a database repair tool.  The cPanel Execute
Python Script runner does not provide the configured bootstrap credential
variables and is not a supported credential handoff.  This module emits one
fixed JSON status object and never prints configuration values, credentials,
identifiers, SQL, or exceptions.
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence


PORTAL = Path(__file__).resolve().parents[1]
if str(PORTAL) not in sys.path:
    sys.path.insert(0, str(PORTAL))

CREDENTIAL_NAMES = (
    "ADMIN_BOOTSTRAP_USERNAME",
    "ADMIN_BOOTSTRAP_EMAIL",
    "ADMIN_BOOTSTRAP_PASSWORD",
)
# Migration 22 is reserved for integration. Keep the exact expected ledger (29: the home room of each game, 22 Dec 2026).
REQUIRED_MIGRATION_VERSIONS = tuple(range(1, 30))
REQUIRED_CLEANUP_MARKER = "legacy_demo_fixture_cleanup_v32"
RESERVED_LEGACY_USERNAMES = frozenset({"demo_teacher"})
AUDIT_ACTION = "admin.bootstrap_staging_once"

STATUS_CREATED = "created"
STATUS_FAILED = "failed"
STATUS_REFUSED_ARGUMENTS = "refused_arguments"
STATUS_REFUSED_BACKEND = "refused_backend"
STATUS_REFUSED_CLEANUP_MARKER = "refused_cleanup_marker"
STATUS_REFUSED_CREDENTIALS = "refused_credentials"
STATUS_REFUSED_DATABASE_VENDOR = "refused_database_vendor"
STATUS_REFUSED_ENVIRONMENT = "refused_environment"
STATUS_REFUSED_MIGRATIONS = "refused_migrations"
STATUS_REFUSED_RESERVED_USERNAME = "refused_reserved_username"
STATUS_REFUSED_USERS_NOT_EMPTY = "refused_users_not_empty"

FIXED_STATUSES = frozenset(
    {
        STATUS_CREATED,
        STATUS_FAILED,
        STATUS_REFUSED_ARGUMENTS,
        STATUS_REFUSED_BACKEND,
        STATUS_REFUSED_CLEANUP_MARKER,
        STATUS_REFUSED_CREDENTIALS,
        STATUS_REFUSED_DATABASE_VENDOR,
        STATUS_REFUSED_ENVIRONMENT,
        STATUS_REFUSED_MIGRATIONS,
        STATUS_REFUSED_RESERVED_USERNAME,
        STATUS_REFUSED_USERS_NOT_EMPTY,
    }
)

EXIT_CREATED = 0
EXIT_REFUSED = 2
EXIT_FAILED = 3


class BootstrapInvariantError(RuntimeError):
    """Raised internally so the surrounding startup transaction rolls back."""


class _DiscardText:
    """Discard dependency output without retaining potentially sensitive text."""

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        return None


@dataclass(frozen=True, repr=False)
class Credentials:
    username: str
    email: str
    password: str


@dataclass(frozen=True)
class Runtime:
    environment: str
    database_backend: str
    migration_versions: tuple[int, ...]
    startup_db: Callable[..., Any]
    fetchone: Callable[..., Any]
    fetchall: Callable[..., Any]
    execute: Callable[..., Any]
    audit: Callable[..., Any]
    hash_password: Callable[[str], str]
    iso: Callable[..., str]
    password_issues: Callable[[str], list[str]]
    valid_email: Callable[[str], bool]
    valid_username: Callable[[str], bool]


@dataclass(frozen=True)
class BootstrapResult:
    status: str
    exit_code: int
    total_users: int | None = None
    admin_count: int | None = None
    ready_admin_count: int | None = None

    def payload(self) -> dict[str, str | int]:
        if self.status not in FIXED_STATUSES:
            return {"status": STATUS_FAILED}
        payload: dict[str, str | int] = {"status": self.status}
        counts = (self.total_users, self.admin_count, self.ready_admin_count)
        if all(isinstance(value, int) for value in counts):
            payload.update(
                {
                    "total_users": int(self.total_users),
                    "admin_count": int(self.admin_count),
                    "ready_admin_count": int(self.ready_admin_count),
                }
            )
        return payload


def _load_runtime() -> Runtime:
    """Load only the existing configuration, database, security, and audit APIs."""
    from app import config
    from app.db import execute, fetchall, fetchone, startup_db
    from app.migrations import MIGRATIONS
    from app.services.auth_service import audit
    from app.services.security import (
        hash_password,
        iso,
        password_issues,
        valid_email,
        valid_username,
    )

    return Runtime(
        environment=config.CBG_ENVIRONMENT,
        database_backend=config.DATABASE_BACKEND,
        migration_versions=tuple(version for version, _name, _fn in MIGRATIONS),
        startup_db=startup_db,
        fetchone=fetchone,
        fetchall=fetchall,
        execute=execute,
        audit=audit,
        hash_password=hash_password,
        iso=iso,
        password_issues=password_issues,
        valid_email=valid_email,
        valid_username=valid_username,
    )


def _snapshot_credentials(environment: Mapping[str, str]) -> dict[str, str | None]:
    """Capture only the three OS-process variables before dotenv can be loaded."""
    return {name: environment.get(name) for name in CREDENTIAL_NAMES}


def _validated_credentials(
    runtime: Runtime, values: Mapping[str, str | None]
) -> tuple[Credentials | None, str | None]:
    raw_username = values.get("ADMIN_BOOTSTRAP_USERNAME")
    raw_email = values.get("ADMIN_BOOTSTRAP_EMAIL")
    raw_password = values.get("ADMIN_BOOTSTRAP_PASSWORD")
    if raw_username is None or raw_email is None or raw_password is None:
        return None, STATUS_REFUSED_CREDENTIALS

    username = raw_username.strip()
    email = raw_email.strip().lower()
    password = raw_password
    if not username or not email or not password:
        return None, STATUS_REFUSED_CREDENTIALS
    if password != password.strip():
        return None, STATUS_REFUSED_CREDENTIALS
    if username.casefold() in RESERVED_LEGACY_USERNAMES:
        return None, STATUS_REFUSED_RESERVED_USERNAME
    if (
        not runtime.valid_username(username)
        or not runtime.valid_email(email)
        or runtime.password_issues(password)
    ):
        return None, STATUS_REFUSED_CREDENTIALS
    return Credentials(username=username, email=email, password=password), None


def _user_counts(runtime: Runtime, db: Any) -> tuple[int, int, int]:
    row = runtime.fetchone(
        db,
        """SELECT
               COUNT(*) AS total_users,
               COALESCE(SUM(CASE WHEN role = 'admin' THEN 1 ELSE 0 END), 0)
                   AS admin_count,
               COALESCE(SUM(CASE
                   WHEN role = 'admin'
                    AND status = 'active'
                    AND email_verified_at IS NOT NULL
                    AND auth_version = 1
                   THEN 1 ELSE 0 END), 0) AS ready_admin_count
           FROM users""",
    )
    if row is None:
        raise BootstrapInvariantError
    return (
        int(row["total_users"]),
        int(row["admin_count"]),
        int(row["ready_admin_count"]),
    )


def bootstrap_once(
    runtime: Runtime, credential_values: Mapping[str, str | None]
) -> BootstrapResult:
    """Create one staging administrator or return a fixed fail-closed result."""
    if runtime.environment != "staging":
        return BootstrapResult(STATUS_REFUSED_ENVIRONMENT, EXIT_REFUSED)
    if runtime.database_backend != "mysql":
        return BootstrapResult(STATUS_REFUSED_BACKEND, EXIT_REFUSED)
    if runtime.migration_versions != REQUIRED_MIGRATION_VERSIONS:
        return BootstrapResult(STATUS_REFUSED_MIGRATIONS, EXIT_REFUSED)

    credentials, refusal = _validated_credentials(runtime, credential_values)
    if credentials is None:
        return BootstrapResult(refusal or STATUS_REFUSED_CREDENTIALS, EXIT_REFUSED)

    result: BootstrapResult | None = None
    with runtime.startup_db() as db:
        server = runtime.fetchone(db, "SELECT VERSION() AS server_version")
        server_version = server["server_version"] if server else None
        if (
            not isinstance(server_version, str)
            or "mariadb" not in server_version.casefold()
        ):
            result = BootstrapResult(
                STATUS_REFUSED_DATABASE_VENDOR, EXIT_REFUSED
            )

        if result is None:
            recorded = tuple(
                int(row["version"])
                for row in runtime.fetchall(
                    db, "SELECT version FROM schema_migrations ORDER BY version"
                )
            )
            if recorded != REQUIRED_MIGRATION_VERSIONS:
                result = BootstrapResult(STATUS_REFUSED_MIGRATIONS, EXIT_REFUSED)

        if result is None:
            marker = runtime.fetchone(
                db,
                "SELECT value FROM site_settings WHERE key = ?",
                (REQUIRED_CLEANUP_MARKER,),
            )
            if marker is None:
                result = BootstrapResult(
                    STATUS_REFUSED_CLEANUP_MARKER, EXIT_REFUSED
                )

        if result is None:
            # Passenger must be stopped operationally. This additional locking
            # read protects the complete user key range while the existing
            # MariaDB startup advisory lock serializes approved invocations.
            runtime.fetchall(db, "SELECT id FROM users ORDER BY id FOR UPDATE")
            before = _user_counts(runtime, db)
            if before[0] != 0:
                result = BootstrapResult(
                    STATUS_REFUSED_USERS_NOT_EMPTY,
                    EXIT_REFUSED,
                    total_users=before[0],
                    admin_count=before[1],
                    ready_admin_count=before[2],
                )

        if result is None:
            now = runtime.iso()
            password_hash = runtime.hash_password(credentials.password)
            inserted = runtime.execute(
                db,
                """INSERT INTO users(
                       username,email,password_hash,display_name,bio,role,status,
                       email_verified_at,auth_version,created_at,updated_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    credentials.username,
                    credentials.email,
                    password_hash,
                    "Administrator",
                    "Platform administrator",
                    "admin",
                    "active",
                    now,
                    1,
                    now,
                    now,
                ),
            )
            user_id = getattr(inserted, "lastrowid", None)
            if not isinstance(user_id, int) or user_id < 1:
                raise BootstrapInvariantError

            runtime.audit(
                db,
                user_id,
                AUDIT_ACTION,
                "user",
                str(user_id),
                {"environment": "staging", "method": "one_time_cli"},
            )
            after = _user_counts(runtime, db)
            audit_row = runtime.fetchone(
                db,
                """SELECT COUNT(*) AS audit_count
                   FROM audit_events
                   WHERE actor_id = ? AND action = ?""",
                (user_id, AUDIT_ACTION),
            )
            audit_count = int(audit_row["audit_count"]) if audit_row else 0
            if after != (1, 1, 1) or audit_count != 1:
                raise BootstrapInvariantError
            result = BootstrapResult(
                STATUS_CREATED,
                EXIT_CREATED,
                total_users=after[0],
                admin_count=after[1],
                ready_admin_count=after[2],
            )

    if result is None:
        raise BootstrapInvariantError
    return result


def _emit(result: BootstrapResult) -> None:
    payload = result.payload()
    print(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def main(
    *,
    runtime_loader: Callable[[], Runtime] | None = None,
    environment: Mapping[str, str] | None = None,
    arguments: Sequence[str] = (),
) -> int:
    """Run once and constrain all observable output to a fixed JSON object."""
    if arguments:
        _emit(BootstrapResult(STATUS_REFUSED_ARGUMENTS, EXIT_REFUSED))
        return EXIT_REFUSED

    source_environment = os.environ if environment is None else environment
    sink = _DiscardText()
    try:
        credential_values = _snapshot_credentials(source_environment)
        with redirect_stdout(sink), redirect_stderr(sink):
            loader = _load_runtime if runtime_loader is None else runtime_loader
            runtime = loader()
            result = bootstrap_once(runtime, credential_values)
    except BaseException:
        result = BootstrapResult(STATUS_FAILED, EXIT_FAILED)

    _emit(result)
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main(arguments=tuple(sys.argv[1:])))
