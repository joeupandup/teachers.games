"""Fail-closed staging identity and Portal-to-Terminal launch handoff."""

from __future__ import annotations
from ..i18n import t

import json
import secrets
import uuid
from datetime import datetime, timezone

from flask import Blueprint, abort, g, jsonify, make_response, render_template

from .. import config
from ..db import execute, fetchone, get_db
from ..services.auth_service import audit, login_required, owner_access_frozen
from ..services.csrf import validate_csrf
from ..services.terminal_capability import (
    DEFAULT_LAUNCH_SCOPES,
    LaunchCapabilityService,
    hash_jti,
)


ACTIVE_RUN_STATUSES = (
    "created",
    "launching",
    "running",
    "sleeping",
    "stopping",
    "resetting",
)


def create_terminal_blueprint(
    capability_service: LaunchCapabilityService | None,
) -> Blueprint:
    bp = Blueprint("terminal_integration", __name__)

    @bp.get("/.well-known/classboard-terminal-staging.json")
    def staging_identity():
        if config.CBG_ENVIRONMENT != "staging":
            abort(404)
        payload = {
            "schemaVersion": 1,
            "service": "classboard-games-creator-portal",
            "environment": "staging",
            "portalOrigin": config.PORTAL_ORIGIN,
            "terminalOrigin": config.TERMINAL_ORIGIN,
            "release": config.PORTAL_RELEASE,
            "terminalIntegration": "installed",
            "launchEnabled": bool(config.TERMINAL_LAUNCH_ENABLED),
        }
        response = jsonify(payload)
        response.headers["Cache-Control"] = "no-store, max-age=0"
        response.headers["Pragma"] = "no-cache"
        return response

    @bp.post("/dashboard/games/<int:game_id>/terminal")
    @login_required
    def launch_terminal(game_id: int):
        if not config.TERMINAL_LAUNCH_ENABLED or capability_service is None:
            abort(404)
        # The app-wide POST guard runs first; this explicit call keeps the
        # launch boundary self-contained if route registration changes later.
        validate_csrf()
        _require_verified_teacher()
        user_id = int(g.user["id"])

        with get_db() as db:
            _lock_owner(db, user_id)
            game = fetchone(
                db,
                "SELECT id, public_id, owner_id, title, status FROM games WHERE id = ?",
                (game_id,),
            )
            if not game or int(game["owner_id"]) != user_id or owner_access_frozen(game):
                abort(404)

            placeholders = ",".join("?" for _ in ACTIVE_RUN_STATUSES)
            active = fetchone(
                db,
                "SELECT run_id FROM sandbox_runs "
                f"WHERE owner_id = ? AND status IN ({placeholders}) LIMIT 1",
                (user_id, *ACTIVE_RUN_STATUSES),
            )
            if active:
                abort(409, description=t('terminal.activeExists'))

            run_id = f"run-{uuid.uuid4().hex}"
            user_subject = f"usr_{secrets.token_urlsafe(24)}"
            issued = capability_service.issue(
                subject=user_subject,
                project_id=str(game["public_id"]),
                run_id=run_id,
                scopes=DEFAULT_LAUNCH_SCOPES,
                ttl_seconds=config.TERMINAL_LAUNCH_TTL_SECONDS,
            )
            claims = issued.claims
            created_at = _iso_epoch(claims.issued_at)
            execute(
                db,
                """INSERT INTO sandbox_runs(
                       run_id, owner_id, game_id, user_subject, status,
                       allowed_scopes_json, network_mode, capability_version,
                       launch_kid, launch_jti_hash, launch_issued_at,
                       launch_expires_at, max_expires_at, created_at, updated_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    run_id,
                    user_id,
                    int(game["id"]),
                    user_subject,
                    "created",
                    json.dumps(list(claims.scopes), separators=(",", ":")),
                    "off",
                    claims.version,
                    claims.key_id,
                    hash_jti(claims.jti),
                    created_at,
                    _iso_epoch(claims.expires_at),
                    _iso_epoch(claims.issued_at + config.TERMINAL_RUN_LIFETIME_SECONDS),
                    created_at,
                    created_at,
                ),
            )
            audit(
                db,
                user_id,
                "sandbox.run.create",
                "sandbox_run",
                run_id,
                {"game_id": int(game["id"]), "network_mode": "off"},
            )

        launch_url = f"{config.TERMINAL_ORIGIN}/v1/launch"
        response = make_response(
            render_template(
                "terminal_integration/launch.html",
                launch_url=launch_url,
                capability=issued.token,
                project_name=str(game["title"]),
            )
        )
        response.headers["Cache-Control"] = "no-store, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            f"form-action {config.TERMINAL_ORIGIN}; frame-ancestors 'self'; base-uri 'none'"
        )
        return response

    return bp


def _require_verified_teacher() -> None:
    user = g.user or {}
    if (
        user.get("role") != "teacher"
        or user.get("status") != "active"
        or not user.get("email_verified_at")
    ):
        abort(403)


def _lock_owner(db, user_id: int) -> None:
    if getattr(db, "dialect_name", "sqlite") == "mysql":
        fetchone(db, "SELECT id FROM users WHERE id = ? FOR UPDATE", (user_id,))
    else:
        db.execute("BEGIN IMMEDIATE")


def _iso_epoch(epoch: int) -> str:
    return (
        datetime.fromtimestamp(epoch, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
