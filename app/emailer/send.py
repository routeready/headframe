"""Operator email (§13.4). Any SMTP; subject pattern [{APP_NAME}] {ticker}: {label}.

The kill switch suppresses SMTP sends only — alerts still record and the feed
still updates (§17.4). State persists as a flag file under DATA_DIR so both
processes (api, worker) see it.
"""
import logging
import smtplib
from email.message import EmailMessage
from pathlib import Path

from app.config import get_settings

logger = logging.getLogger(__name__)


def _kill_switch_path() -> Path:
    return Path(get_settings().DATA_DIR) / "email_kill_switch"


def email_killed() -> bool:
    return _kill_switch_path().exists()


def set_email_kill_switch(on: bool) -> None:
    path = _kill_switch_path()
    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    elif path.exists():
        path.unlink()


def _default_transport(host: str, port: int):
    return smtplib.SMTP_SSL(host, port, timeout=30)


def send_operator_email(subject: str, body: str, transport_factory=None) -> bool:
    """Returns True when a message was handed to SMTP, False when suppressed
    or unconfigured. Failures log and return False — email must never crash
    a pipeline."""
    settings = get_settings()
    if email_killed():
        logger.info("email.suppressed_by_kill_switch subject=%s", subject)
        return False
    if not settings.SMTP_USER or not settings.SMTP_FROM:
        logger.warning("email.not_configured subject=%s", subject)
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{settings.ALERT_FROM_NAME} <{settings.SMTP_FROM}>"
    msg["To"] = settings.OPERATOR_EMAIL
    msg.set_content(body)

    factory = transport_factory or _default_transport
    try:
        with factory(settings.SMTP_HOST, settings.SMTP_PORT) as smtp:
            smtp.login(settings.SMTP_USER, settings.SMTP_PASS)
            smtp.send_message(msg)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("email.send_failed subject=%s", subject)
        return False


def alert_subject(ticker: str, label: str) -> str:
    return f"[{get_settings().APP_NAME}] {ticker}: {label}"
