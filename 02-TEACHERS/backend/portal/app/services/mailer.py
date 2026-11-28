"""SMTP mailer with fail-closed TLS. Never logs passwords or raw tokens."""
import logging
import re
import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage

from .. import config
from ..i18n import t

log = logging.getLogger("cbg.mail")
TOKEN_RE = re.compile(r"(token=)[A-Za-z0-9_\-]+")


def _redact(text: str) -> str:
    if not text:
        return ""
    return TOKEN_RE.sub(r"\1[REDACTED]", text)


def _private_log(status: str, to_email: str, subject: str, reason: str = ""):
    log_dir = config.STORAGE / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "mail.log"
    stamp = datetime.now(timezone.utc).isoformat()
    line = (
        f"\n--- {stamp} ---\nSTATUS: {status}\nTO: [REDACTED]\nSUBJECT: {subject}\n"
        f"REASON: {_redact(reason)}\n"
    )
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(line)


def send_mail(to_email: str, subject: str, text_body: str, html_body: str = None) -> dict:
    if not config.mail_ready():
        reason = "MAIL_ENABLED/SMTP not fully configured"
        _private_log("not_sent", to_email, subject, reason)
        log.warning("Mail not sent: %s", reason)
        return {"ok": False, "error": reason}

    msg = EmailMessage()
    msg["From"] = config.SMTP_FROM
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()

    try:
        if config.SMTP_USE_SSL or config.SMTP_PORT == 465:
            with smtplib.SMTP_SSL(
                config.SMTP_HOST, config.SMTP_PORT, timeout=25, context=context
            ) as smtp:
                if config.SMTP_USERNAME:
                    smtp.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=25) as smtp:
                smtp.ehlo()
                if config.SMTP_REQUIRE_STARTTLS:
                    if not smtp.has_extn("starttls"):
                        raise smtplib.SMTPException("Server does not support STARTTLS")
                    smtp.starttls(context=context)
                    smtp.ehlo()
                if config.SMTP_USERNAME:
                    smtp.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
                smtp.send_message(msg)
    except Exception as exc:
        reason = f"{type(exc).__name__}"
        _private_log("failed", to_email, subject, reason)
        log.error("Mail send failed: %s", reason)
        return {"ok": False, "error": reason}

    _private_log("sent", to_email, subject, "")
    return {"ok": True, "mode": "smtp"}


def verification_email(to_email, username, link, *, locale="en"):
    return send_mail(to_email, t("email.verify.subject", _locale=locale),
                     t("email.verify.body", _locale=locale, username=username, link=link))


def reset_email(to_email, username, link, *, locale="en"):
    return send_mail(to_email, t("email.reset.subject", _locale=locale),
                     t("email.reset.body", _locale=locale, username=username, link=link))
