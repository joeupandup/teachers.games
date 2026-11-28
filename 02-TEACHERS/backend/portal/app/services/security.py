from ..i18n import t
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash

USERNAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{2,29}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def utcnow():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt=None):
    dt = dt or utcnow()
    if isinstance(dt, datetime):
        return dt.isoformat().replace("+00:00", "Z")
    return utcnow().isoformat().replace("+00:00", "Z")


def parse_iso(s):
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def hash_password(password: str) -> str:
    return generate_password_hash(password, method="pbkdf2:sha256", salt_length=16)


def verify_password(password_hash: str, password: str) -> bool:
    # Retired or malformed encodings must fail closed and must not be rewritten.
    try:
        if not isinstance(password_hash, str) or not isinstance(password, str):
            return False
        return check_password_hash(password_hash, password)
    except (AttributeError, OverflowError, TypeError, ValueError):
        return False


def password_issues(password: str):
    issues = []
    if len(password) > 256:
        return [t('auth.password.max256')]
    if len(password) < 10:
        issues.append(t('auth.password.min10'))
    if not re.search(r"[A-Z]", password):
        issues.append(t('auth.password.uppercase'))
    if not re.search(r"[a-z]", password):
        issues.append(t('auth.password.lowercase'))
    if not re.search(r"\d", password):
        issues.append(t('auth.password.number'))
    if not re.search(r"[^A-Za-z0-9]", password):
        issues.append(t('auth.password.symbol'))
    common = {"password", "password1", "1234567890", "qwertyuiop", "changemeadmin!23"}
    if password.lower() in common:
        issues.append(t('auth.password.common'))
    return issues


def password_strength(password: str):
    score = 0
    if len(password) >= 10:
        score += 1
    if len(password) >= 14:
        score += 1
    if re.search(r"[A-Z]", password) and re.search(r"[a-z]", password):
        score += 1
    if re.search(r"\d", password):
        score += 1
    if re.search(r"[^A-Za-z0-9]", password):
        score += 1
    labels = {0: t('auth.strength.tooShort'), 1: "weak", 2: "fair", 3: "good", 4: "strong", 5: "excellent"}
    return {"score": score, "label": labels.get(score, "weak"), "ok": score >= 3 and not password_issues(password)}


def valid_username(username: str) -> bool:
    return bool(USERNAME_RE.match(username or ""))


def valid_email(email: str) -> bool:
    return bool(EMAIL_RE.match(email or "")) and len(email) <= 190


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_session_id() -> str:
    return secrets.token_urlsafe(48)


def slugify(text: str, fallback: str = "game") -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = text.strip("-")[:60] or fallback
    return text


def constant_time_eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a or "", b or "")


def expires_in(hours=24):
    return iso(utcnow() + timedelta(hours=hours))
