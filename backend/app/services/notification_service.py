"""In-app notification centre + optional SMTP email delivery."""
from __future__ import annotations

import smtplib
from email.message import EmailMessage

from sqlalchemy.orm import Session

from app.core.logging import logger
from app.core.security import decrypt_secret
from app.models.models import AutomationSettings, Notification


def send_email_if_enabled(db: Session, subject: str, body: str) -> bool:
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    if not cfg or not cfg.smtp_enabled or not cfg.smtp_host or not cfg.smtp_to_email:
        return False
    password = decrypt_secret(cfg.smtp_password_encrypted)
    try:
        msg = EmailMessage()
        msg["Subject"] = f"[AutoWork AI] {subject}"
        msg["From"] = cfg.smtp_from_email or cfg.smtp_username or "autowork@localhost"
        msg["To"] = cfg.smtp_to_email
        msg.set_content(body)
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=15) as server:
            server.ehlo()
            if cfg.smtp_port in (587, 25):
                server.starttls()
            if cfg.smtp_username and password:
                server.login(cfg.smtp_username, password)
            server.send_message(msg)
        return True
    except Exception as exc:
        logger.warning("SMTP notification failed: %s", exc)
        return False


def create_notification(
    db: Session,
    title: str,
    message: str,
    category: str = "system",
    severity: str = "info",
    link: str = "",
    also_email: bool = False,
) -> Notification:
    email_sent = False
    if also_email:
        email_sent = send_email_if_enabled(db, title, message)
    notif = Notification(
        category=category,
        severity=severity,
        title=title[:255],
        message=message,
        link=link,
        email_sent=email_sent,
    )
    db.add(notif)
    db.commit()
    db.refresh(notif)
    return notif
