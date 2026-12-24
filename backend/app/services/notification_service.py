"""In-app notification centre + SMTP email delivery (attachments, immediate alerts & daily Gmail digest)."""
from __future__ import annotations

import mimetypes
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import logger
from app.core.security import decrypt_secret
from app.models.models import AutomationSettings, Job, JobMatch, Notification, Resume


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


def send_email_detailed(
    db: Session,
    subject: str,
    body: str,
    force: bool = False,
    attachment_path: Optional[str] = None,
    attachment_name: Optional[str] = None,
) -> tuple[bool, str]:
    """Send an email via configured SMTP (with optional resume attachment) and return (ok, error_message)."""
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

        if attachment_path:
            fpath = Path(attachment_path)
            if fpath.is_file() and fpath.stat().st_size <= 10 * 1024 * 1024:
                ctype, _ = mimetypes.guess_type(str(fpath))
                maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
                msg.add_attachment(
                    fpath.read_bytes(),
                    maintype=maintype,
                    subtype=subtype,
                    filename=attachment_name or fpath.name,
                )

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


def send_email_if_enabled(
    db: Session,
    subject: str,
    body: str,
    attachment_path: Optional[str] = None,
    attachment_name: Optional[str] = None,
) -> bool:
    ok, _ = send_email_detailed(
        db, subject, body, force=False, attachment_path=attachment_path, attachment_name=attachment_name
    )
    return ok


def create_notification(
    db: Session,
    title: str,
    message: str,
    category: str = "system",
    severity: str = "info",
    link: str = "",
    also_email: bool = False,
    attachment_path: Optional[str] = None,
    attachment_name: Optional[str] = None,
) -> Notification:
    email_sent = False
    if also_email:
        email_sent = send_email_if_enabled(
            db, title, message, attachment_path=attachment_path, attachment_name=attachment_name
        )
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


def notify_manual_application_required(
    db: Session,
    job: Job,
    match: Optional[JobMatch],
    resume: Optional[Resume],
    why_not_auto: str,
    exact_action: str,
) -> Notification:
    """
    Send a rich high-priority manual application alert containing ALL 12 required fields
    + attaching the recommended resume file when present on disk.
    """
    deadline_str = (
        job.deadline_at.strftime("%Y-%m-%d %H:%M UTC")
        if job.deadline_at
        else (job.expires_at.strftime("%Y-%m-%d %H:%M UTC") if job.expires_at else "Not specified")
    )
    match_score = f"{match.overall_score}%" if match else "Pending"
    auth_score = f"{match.authenticity_score}% ({match.authenticity_status})" if match else "Pending"
    resume_label = resume.label if resume else "Upload/select a resume"
    orig_url = job.source_url or "Not provided"
    direct_url = job.direct_application_url or job.source_url or "Not provided"
    desc_excerpt = (job.description or "")[:2500]
    attachment_path = resume.file_path if (resume and resume.file_path and Path(resume.file_path).is_file()) else None
    attachment_name = resume.original_filename if resume else None

    body = "\n".join([
        f"1. Job Title: {job.title}",
        f"2. Company: {job.company}",
        f"3. Original Job URL: {orig_url}",
        f"4. Direct Application URL: {direct_url}",
        f"5. Match Score: {match_score} (fit score — NOT a probability of getting hired)",
        f"6. Authenticity Score: {auth_score}",
        f"7. Opportunity Status: {job.opportunity_status}",
        f"8. Recommended Resume: {resume_label}" + (f" (attached: {attachment_name})" if attachment_name else ""),
        f"9. Application Deadline: {deadline_str}",
        f"10. Why Agent Could Not Apply: {why_not_auto}",
        f"11. Exact Action Required: {exact_action}",
        "",
        "12. Job Description:",
        "-------------------",
        desc_excerpt,
    ])
    return create_notification(
        db,
        title=f"Manual Action Required ({job.opportunity_status}): {job.title} @ {job.company}",
        message=body,
        category="manual_application_required",
        severity="warning",
        link="/jobs",
        also_email=True,
        attachment_path=attachment_path,
        attachment_name=attachment_name,
    )


def notify_issue(
    db: Session,
    title: str,
    details: str,
    category: str = "system_error",
    link: str = "/logs",
) -> Notification:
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


def build_daily_digest(db: Session, hours: int = 24) -> dict:
    """Build the comprehensive Daily Gmail Digest covering all 9 required sections."""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    all_jobs = db.query(Job).order_by(Job.discovered_at.desc()).all()
    new_jobs = [j for j in all_jobs if j.discovered_at and (j.discovered_at.replace(tzinfo=timezone.utc) if j.discovered_at.tzinfo is None else j.discovered_at) >= since]

    def _fmt(j: Job) -> str:
        ms = f"{j.match.overall_score}%" if j.match else "—"
        au = f"{j.match.authenticity_score}%" if j.match else "—"
        url = j.direct_application_url or j.source_url or ""
        return f"  - {j.title} @ {j.company} [{j.platform}] | Match {ms} | Auth {au} | {url}"

    verified = [j for j in all_jobs if j.match and j.match.authenticity_status == "VERIFIED"]
    strong_matches = [j for j in all_jobs if j.match and j.match.overall_score >= 70]
    submitted = [j for j in all_jobs if j.opportunity_status == "SUCCESSFULLY_SUBMITTED"]
    captcha = [j for j in all_jobs if j.opportunity_status == "CAPTCHA_BLOCKED"]
    unsupported = [j for j in all_jobs if j.opportunity_status == "UNSUPPORTED_APPLICATION"]
    suspicious = [j for j in all_jobs if j.opportunity_status == "SUSPICIOUS"]
    expired = [j for j in all_jobs if j.opportunity_status == "EXPIRED" or j.is_expired]
    manual_queue = [
        j for j in all_jobs
        if j.opportunity_status in {"MANUAL_APPLICATION_REQUIRED", "CAPTCHA_BLOCKED", "LOGIN_REQUIRED", "UNSUPPORTED_APPLICATION", "RESUME_READY"}
    ]

    sections = [
        f"AutoWork AI — Daily Opportunities Digest (last {hours}h)",
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "Note: Match scores measure resume-to-JD fit — NOT a probability of getting hired.",
        "",
        f"1. Newly Discovered Opportunities ({len(new_jobs)}):",
        *([_fmt(j) for j in new_jobs[:20]] or ["  (None in this window)"]),
        "",
        f"2. Verified Opportunities ({len(verified)}):",
        *([_fmt(j) for j in verified[:15]] or ["  (None)"]),
        "",
        f"3. Strong & Excellent Matches >=70% ({len(strong_matches)}):",
        *([_fmt(j) for j in strong_matches[:20]] or ["  (None)"]),
        "",
        f"4. Applications Successfully Submitted ({len(submitted)}):",
        *([_fmt(j) for j in submitted[:20]] or ["  (None)"]),
        "",
        f"5. CAPTCHA-Blocked Applications ({len(captcha)}):",
        *([_fmt(j) for j in captcha[:20]] or ["  (None)"]),
        "",
        f"6. Unsupported Applications ({len(unsupported)}):",
        *([_fmt(j) for j in unsupported[:20]] or ["  (None)"]),
        "",
        f"7. Suspicious Opportunities — Use Caution ({len(suspicious)}):",
        *([_fmt(j) for j in suspicious[:20]] or ["  (None)"]),
        "",
        f"8. Expired Listings ({len(expired)}):",
        *([_fmt(j) for j in expired[:20]] or ["  (None)"]),
        "",
        f"9. Outstanding Manual Applications Queue ({len(manual_queue)}):",
        *([_fmt(j) for j in manual_queue[:30]] or ["  (None)"]),
    ]

    return {
        "counts": {
            "newly_discovered": len(new_jobs),
            "verified": len(verified),
            "strong_matches": len(strong_matches),
            "submitted": len(submitted),
            "captcha_blocked": len(captcha),
            "unsupported": len(unsupported),
            "suspicious": len(suspicious),
            "expired": len(expired),
            "manual_queue": len(manual_queue),
        },
        "subject": f"Daily Digest: {len(new_jobs)} new, {len(strong_matches)} strong, {len(manual_queue)} manual",
        "body": "\n".join(sections),
    }


def send_daily_digest(db: Session, hours: int = 24, force: bool = False) -> dict:
    digest = build_daily_digest(db, hours=hours)
    ok, err = send_email_detailed(db, digest["subject"], digest["body"], force=force)
    notif = Notification(
        category="daily_digest",
        severity="info",
        title=digest["subject"],
        message=digest["body"],
        link="/jobs",
        email_sent=ok,
    )
    db.add(notif)
    db.commit()
    return {"ok": ok, "error": err, "counts": digest["counts"], "subject": digest["subject"], "body": digest["body"]}
