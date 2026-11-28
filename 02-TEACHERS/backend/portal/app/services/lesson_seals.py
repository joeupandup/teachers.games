"""Canonical Ed25519 envelopes for shared lessons."""
import base64
import re
import zlib
from datetime import datetime, timedelta, timezone
from typing import Protocol

from ..vendor.pure25519 import eddsa
from ..vendor.rfc8785 import dumps

DOMAIN = b"cbg-lesson-seal/1\n"
SEAL_LIFE = timedelta(days=90)
STANDARD_REF = "starter.standard.questions"
LINK_LIMIT = 2000
KEY_ID = re.compile(r"[a-z0-9-]{1,32}")
TG_SHARE_ID = re.compile(r"tg\.[A-Za-z0-9_-]{22}")


class SigningKey(Protocol):
    """The same signing interface as cryptography's Ed25519PrivateKey."""

    def sign(self, message: bytes) -> bytes: ...


class PureSigningKey:
    def __init__(self, seed: bytes):
        if len(seed) != 32:
            raise ValueError("An Ed25519 seed must be 32 bytes.")
        self._seed = seed
        self.public_key_bytes = eddsa.publickey(seed)

    def sign(self, message: bytes) -> bytes:
        return eddsa.signature(message, self._seed, self.public_key_bytes)


def base64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def seal_message(lesson: dict) -> bytes:
    envelope = {key: value for key, value in lesson["seal"].items() if key != "sig"}
    return DOMAIN + dumps({**lesson, "seal": envelope})


def seal_lesson(lesson: dict, *, kid: str, key: SigningKey, now: datetime) -> dict:
    """Sign a checked shared view. The caller owns eligibility and the seal budget."""
    if not KEY_ID.fullmatch(kid):
        raise ValueError("Invalid lesson signing key id.")
    if not TG_SHARE_ID.fullmatch(lesson["share"]["id"]):
        raise ValueError("A lesson seal requires a Teachers.games share id.")
    if {"meta", "ready", "seal"} & lesson.keys():
        raise ValueError("A lesson seal requires an unsealed shared view.")
    now = now.astimezone(timezone.utc).replace(microsecond=0)
    envelope = {
        "alg": "Ed25519",
        "kid": kid,
        "sealed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires": (now + SEAL_LIFE).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    sealed = {**lesson, "seal": envelope}
    envelope["sig"] = base64url(key.sign(seal_message(sealed)))
    return sealed


def lesson_link(lesson: dict, *, board_origin: str) -> str | None:
    """Return a short, fragment-only link for an eligible sealed export."""
    if "sig" not in lesson.get("seal", {}):
        raise ValueError("A lesson link requires a seal.")
    raw = dumps(lesson)
    compressed = zlib.compress(raw, level=9, wbits=-zlib.MAX_WBITS)
    kind, data = ("z", compressed) if len(compressed) < len(raw) else ("j", raw)
    crc = zlib.crc32(raw)
    link = f"{board_origin.rstrip('/')}/#lesson={kind}.{base64url(data)}.{crc:08x}"
    return link if len(link) <= LINK_LIMIT else None
