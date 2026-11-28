"""Issue and verify short-lived Portal-to-Terminal launch capabilities."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping


CLAIM_VERSION = 1
MAX_LAUNCH_TTL_SECONDS = 300
MAX_TOKEN_BYTES = 4096
TOKEN_TYPE = "JWT"
DEFAULT_LAUNCH_SCOPES = frozenset(
    {
        "preview:authorize",
        "snapshot:write",
        "terminal:connect",
        "workspace:control",
    }
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_RUN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{15,79}$")
# This is deliberately identical to the deployed Terminal Worker's key-id rule.
_KID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_SCOPE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}:[a-z][a-z0-9_-]{0,47}$")
_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_HEADER_KEYS = frozenset({"alg", "kid", "typ"})
_CLAIM_KEYS = frozenset(
    {"v", "iss", "aud", "sub", "project_id", "run_id", "scopes", "iat", "exp", "jti"}
)


class InvalidCapability(ValueError):
    """A capability must not authorize a launch."""


@dataclass(frozen=True)
class LaunchClaims:
    version: int
    key_id: str
    issuer: str
    audience: str
    subject: str
    project_id: str
    run_id: str
    scopes: tuple[str, ...]
    issued_at: int
    expires_at: int
    jti: str

    def to_payload(self) -> dict[str, object]:
        return {
            "v": self.version,
            "iss": self.issuer,
            "aud": self.audience,
            "sub": self.subject,
            "project_id": self.project_id,
            "run_id": self.run_id,
            "scopes": list(self.scopes),
            "iat": self.issued_at,
            "exp": self.expires_at,
            "jti": self.jti,
        }


@dataclass(frozen=True)
class IssuedCapability:
    token: str
    claims: LaunchClaims


def hash_jti(jti: str) -> str:
    """Persist only a one-way launch identifier."""

    return hashlib.sha256(jti.encode("utf-8")).hexdigest()


class LaunchCapabilityService:
    """Strict HMAC issuer/verifier interoperable with the Terminal Worker."""

    def __init__(
        self,
        *,
        keys: Mapping[str, bytes | str],
        active_kid: str,
        issuer: str,
        audience: str,
        clock: Callable[[], float] = time.time,
    ) -> None:
        normalized: dict[str, bytes] = {}
        for kid, material in keys.items():
            if not isinstance(kid, str) or not _KID_RE.fullmatch(kid):
                raise ValueError("every launch key id must match the Terminal Worker contract")
            if isinstance(material, str):
                key = material.encode("utf-8")
            elif isinstance(material, (bytes, bytearray, memoryview)):
                key = bytes(material)
            else:
                raise ValueError("every launch signing key must be bytes or text")
            if len(key) < 32:
                raise ValueError("every launch signing key must contain at least 32 bytes")
            normalized[kid] = key
        if active_kid not in normalized:
            raise ValueError("active launch key id must select a configured key")
        if not issuer or not audience:
            raise ValueError("issuer and audience are required")
        self._keys = normalized
        self._active_kid = active_kid
        self._issuer = issuer
        self._audience = audience
        self._clock = clock

    def issue(
        self,
        *,
        subject: str,
        project_id: str,
        run_id: str,
        scopes: Iterable[str] = DEFAULT_LAUNCH_SCOPES,
        ttl_seconds: int = MAX_LAUNCH_TTL_SECONDS,
        jti: str | None = None,
    ) -> IssuedCapability:
        _validate_identifier(subject)
        _validate_identifier(project_id)
        if not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
            raise ValueError("run_id is malformed")
        token_jti = jti or secrets.token_urlsafe(24)
        _validate_identifier(token_jti)
        normalized_scopes = _normalize_scopes(scopes)
        if not normalized_scopes or set(normalized_scopes) - DEFAULT_LAUNCH_SCOPES:
            raise ValueError("launch scopes are missing or unsupported")
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= MAX_LAUNCH_TTL_SECONDS:
            raise ValueError("ttl_seconds must be between 1 and 300")

        now = int(self._clock())
        claims = LaunchClaims(
            version=CLAIM_VERSION,
            key_id=self._active_kid,
            issuer=self._issuer,
            audience=self._audience,
            subject=subject,
            project_id=project_id,
            run_id=run_id,
            scopes=normalized_scopes,
            issued_at=now,
            expires_at=now + ttl_seconds,
            jti=token_jti,
        )
        header_segment = _encode_json({"alg": "HS256", "kid": self._active_kid, "typ": TOKEN_TYPE})
        payload_segment = _encode_json(claims.to_payload())
        signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
        signature = hmac.new(self._keys[self._active_kid], signing_input, hashlib.sha256).digest()
        token = f"{header_segment}.{payload_segment}.{_b64url_encode(signature)}"
        if len(token.encode("ascii")) > MAX_TOKEN_BYTES:
            raise ValueError("serialized launch capability exceeds the size limit")
        return IssuedCapability(token=token, claims=claims)

    def verify(self, token: str, *, now: int | None = None) -> LaunchClaims:
        """Strict verifier used by contract tests; replay authority stays at the edge."""

        if not isinstance(token, str) or not token or len(token.encode("utf-8")) > MAX_TOKEN_BYTES:
            raise InvalidCapability("invalid launch capability")
        parts = token.split(".")
        if len(parts) != 3:
            raise InvalidCapability("invalid launch capability")
        header_segment, payload_segment, signature_segment = parts
        header = _decode_json_object(header_segment)
        if set(header) != _HEADER_KEYS or header.get("alg") != "HS256" or header.get("typ") != TOKEN_TYPE:
            raise InvalidCapability("invalid launch capability")
        kid = header.get("kid")
        if not isinstance(kid, str) or not _KID_RE.fullmatch(kid) or kid not in self._keys:
            raise InvalidCapability("invalid launch capability")
        expected = hmac.new(
            self._keys[kid], f"{header_segment}.{payload_segment}".encode("ascii"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(_b64url_decode(signature_segment), expected):
            raise InvalidCapability("invalid launch capability")
        payload = _decode_json_object(payload_segment)
        if set(payload) != _CLAIM_KEYS or payload.get("v") != CLAIM_VERSION:
            raise InvalidCapability("invalid launch capability")
        if payload.get("iss") != self._issuer or payload.get("aud") != self._audience:
            raise InvalidCapability("invalid launch capability")
        try:
            _validate_identifier(payload.get("sub"))
            _validate_identifier(payload.get("project_id"))
            _validate_identifier(payload.get("jti"))
        except ValueError as exc:
            raise InvalidCapability("invalid launch capability") from exc
        if not isinstance(payload.get("run_id"), str) or not _RUN_ID_RE.fullmatch(payload["run_id"]):
            raise InvalidCapability("invalid launch capability")
        try:
            scopes = _normalize_scopes(payload.get("scopes", ()))
        except (TypeError, ValueError) as exc:
            raise InvalidCapability("invalid launch capability") from exc
        if list(scopes) != payload.get("scopes") or not scopes or set(scopes) - DEFAULT_LAUNCH_SCOPES:
            raise InvalidCapability("invalid launch capability")
        issued_at = payload.get("iat")
        expires_at = payload.get("exp")
        if type(issued_at) is not int or type(expires_at) is not int:
            raise InvalidCapability("invalid launch capability")
        if not 1 <= expires_at - issued_at <= MAX_LAUNCH_TTL_SECONDS:
            raise InvalidCapability("invalid launch capability")
        check_now = int(self._clock()) if now is None else now
        if issued_at > check_now + 30 or expires_at <= check_now:
            raise InvalidCapability("invalid launch capability")
        return LaunchClaims(
            version=CLAIM_VERSION,
            key_id=kid,
            issuer=str(payload["iss"]),
            audience=str(payload["aud"]),
            subject=str(payload["sub"]),
            project_id=str(payload["project_id"]),
            run_id=str(payload["run_id"]),
            scopes=scopes,
            issued_at=issued_at,
            expires_at=expires_at,
            jti=str(payload["jti"]),
        )


def _validate_identifier(value: object) -> None:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise ValueError("opaque identifier is malformed")


def _normalize_scopes(scopes: Iterable[str]) -> tuple[str, ...]:
    values = list(scopes)
    if len(values) > 32:
        raise ValueError("too many scopes")
    for scope in values:
        if not isinstance(scope, str) or not _SCOPE_RE.fullmatch(scope):
            raise ValueError("invalid scope")
    return tuple(sorted(set(values)))


def _encode_json(value: Mapping[str, object]) -> str:
    raw = json.dumps(
        value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return _b64url_encode(raw)


def _decode_json_object(segment: str) -> dict[str, object]:
    try:
        value = json.loads(_b64url_decode(segment).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, InvalidCapability) as exc:
        raise InvalidCapability("invalid launch capability") from exc
    if not isinstance(value, dict):
        raise InvalidCapability("invalid launch capability")
    return value


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    if not segment or not _SEGMENT_RE.fullmatch(segment):
        raise InvalidCapability("invalid launch capability")
    try:
        return base64.b64decode(
            (segment + "=" * (-len(segment) % 4)).encode("ascii"),
            altchars=b"-_",
            validate=True,
        )
    except (ValueError, binascii.Error) as exc:
        raise InvalidCapability("invalid launch capability") from exc
