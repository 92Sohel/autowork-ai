"""In-app notification centre + SMTP email delivery for application confirmations and failure alerts."""
from __future__ import annotations

import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import logger
from app.core.security import decrypt_secret
from app.models.models import AutomationSettings, Notification


def _get_smtp_config(db: Session) -> Optional[dict]:
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    s = get_settings()
    enabled = cfg.smtp_enabled if cfg else s.SMTP_ENABLED
    host = (cfg.smtp_host if cfg else "") or s.SMTP_HOST
    port = (cfg.smtp_port if cfg else 0) or s.SMTP_PORT or 587
    username = (cfg.smtp_username if cfg else "") or s.SMTP_USERNAME
    password = decrypt_secret(cfg.smtp_password_encrypted if cfg else "") or s.SMTP_PASSWORD
    from_email = (cfg.smtp_from_email if cfg else "") or s.SMTP_FROM_EMAIL or username or "autowork@localhost"
    to_email = (cfg.smtp_to_email if cfg else "") or s.SMTP_TO_EMAIL
    return {
        "enabled": bool(enabled),
        "host": host.strip(),
        "port": int(port),
        "username": username.strip(),
        "password": password,
        "from_email": from_email.strip(),
        "to_email": to_email.strip(),
    }


def send_email_detailed(db: Session, subject: str, body: str, force: bool = False) -> tuple[bool, str]:
    """Send an email via configured SMTP and return (ok, error_message)."""
    smtp = _get_smtp_config(db)
    if not smtp:
        return False, "SMTP settings not initialized."
    if not force and not smtp["enabled"]:
        return False, "Email notifications are disabled."
    if not smtp["host"]:
        return False, "SMTP host is not configured."
    if not smtp["to_email"]:
        return False, "Recipient email ('To') is not configured."

    try:
        msg = EmailMessage()
        msg["Subject"] = f"[AutoWork AI] {subject}"
        msg["From"] = smtp["from_email"]
        msg["To"] = smtp["to_email"]
        msg.set_content(body)

        if smtp["port"] == 465:
            with smtplib.SMTP_SSL(smtp["host"], smtp["port"], timeout=15) as server:
                if smtp["username"] and smtp["password"]:
                    server.login(smtp["username"], smtp["password"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp["host"], smtp["port"], timeout=15) as server:
                server.ehlo()
                if smtp["port"] in (587, 25):
                    server.starttls()
                    server.ehlo()
                if smtp["username"] and smtp["password"]:
                    server.login(smtp["username"], smtp["password"])
                server.send_message(msg)
        return True, ""
    except Exception as exc:
        logger.warning("SMTP notification failed: %s", exc)
        return False, str(exc)


def send_email_if_enabled(db: Session, subject: str, body: str) -> bool:
    ok, _ = send_email_detailed(db, subject, body, force=False)
    return ok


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


def notify_application_submitted(
    db: Session,
    job_title: str,
    company: str,
    platform: str,
    resume_label: str,
    apply_url: str = "",
    external_reference: str = "",
    method: str = "manual",
) -> Notification:
    """Create an in-app confirmation + send an email receipt whenever an application is submitted."""
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "Your application has been recorded as SUBMITTED in AutoWork AI.",
        "",
        f"Role: {job_title}",
        f"Company: {company}",
        f"Platform: {platform}",
        f"Resume Used: {resume_label or 'Not specified'}",
        f"Submission Method: {method}",
        f"Time: {ts}",
    ]
    if external_reference:
        lines.append(f"Confirmation Reference: {external_reference}")
    if apply_url:
        lines.append(f"Job Link: {apply_url}")
    lines.append("")
    lines.append("Track follow-ups anytime in AutoWork AI -> Application Tracker.")

    return create_notification(
        db,
        title=f"Application Submitted: {job_title} at {company}",
        message="\n".join(lines),
        category="application_submitted",
        severity="success",
        link="/tracker",
        also_email=True,
    )


def notify_issue(
    db: Session,
    title: str,
    details: str,
    category: str = "system_error",
    link: str = "/logs",
) -> Notification:
    """Alert the user both in-app and via email whenever something fails or needs attention."""
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    body = f"AutoWork AI detected an issue that needs your attention.\n\nTime: {ts}\nDetails: {details}"
    return create_notification(
        db,
        title=title,
        message=body,
        category=category,
        severity="error",
        link=link,
        also_email=True,
    )
