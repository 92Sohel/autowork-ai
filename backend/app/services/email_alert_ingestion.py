"""Legitimate Gmail IMAP Job-Alert Reader.

Reads official job-alert emails sent by LinkedIn, Indeed, Wellfound, Naukri, Upwork,
Freelancer, Glassdoor, Internshala, Instahyre, Cutshort, Outlier, DataAnnotation, etc.
(zero scraping, zero account-ban risk, strictly read-only IMAP using your Google App Password).
"""
from __future__ import annotations

import email
import imaplib
import re
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from typing import Any, Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from app.core.logging import log_activity, logger
from app.core.security import sanitize_untrusted_text, sha256_text
from app.services.discovery.base import DiscoveredJob
from app.services.discovery.service import _persist_discovered_job
from app.services.notification_service import _get_smtp_config
from app.services.skills_taxonomy import extract_skills_from_text

# Sender domain/keyword -> (platform_slug, url_must_contain_substrings, is_freelance)
# Strict job-listing URL markers ONLY (never bare domain catch-alls that grab footer/article links!)
PLATFORM_ALERT_RULES: list[tuple[str, tuple[str, ...], tuple[str, ...], bool]] = [
    ("linkedin", ("linkedin.com",), ("/jobs/view/", "/comm/jobs/view/"), False),
    ("indeed", ("indeed.com", "indeedemail.com"), ("/viewjob", "/rc/clk", "jk="), False),
    ("wellfound", ("wellfound.com", "angel.co"), ("/jobs/", "/role/"), False),
    ("naukri", ("naukri.com",), ("/job-listings-", "/job-listing-"), False),
    ("foundit", ("foundit.in", "monsterindia.com"), ("/job/", "/seeker/job"), False),
    ("glassdoor", ("glassdoor.com", "glassdoor.co.in"), ("/job-listing/", "/partner/joblisting", "jl="), False),
    ("upwork", ("upwork.com",), ("/jobs/", "/freelance-jobs/"), True),
    ("freelancer", ("freelancer.com",), ("/projects/",), True),
    ("internshala", ("internshala.com",), ("/internship/detail/", "/job/detail/"), False),
    ("instahyre", ("instahyre.com",), ("/job-", "/opportunities/"), False),
    ("cutshort", ("cutshort.io",), ("/job/", "/jobs/"), False),
    ("hirist", ("hirist.com", "hirist.tech"), ("/j/", "/job/"), False),
    ("outlier", ("outlier.ai",), ("/project", "/task", "/opportunities", "/jobs", "/roles"), True),
    ("dataannotation", ("dataannotation.tech",), ("/projects", "/tasks", "/worker"), True),
    ("oneforma", ("oneforma.com",), ("/jobs/", "/project", "/opportunities"), True),
    ("crowdgen", ("crowdgen.com", "appen.com"), ("/projects/", "/opportunities", "/jobs/"), True),
    ("telus_ai", ("telusdigital.com", "telusinternational.com"), ("/careers/", "/jobs/", "/job/"), True),
    ("utest", ("utest.com",), ("/projects/",), True),
]

# Subject patterns that are NOT new job-alert emails (confirmations, recruiter messages, receipts, etc.)
_SKIP_SUBJECT_RE = re.compile(
    r"(indeed application:|you applied|application submitted|application received|thank you for applying|"
    r"new message from|message from|replied to your|interview invite|password reset|verify your email|"
    r"security alert|sign[- ]in attempt|receipt|invoice|subscription|terms of service|privacy update|"
    r"how to avoid scams|career advice|weekly digest blog|newsletter|account notification|profile view)",
    re.I,
)

# URL substrings that are articles, footers, confirmations, messages, company pages, or UI buttons — NEVER jobs
_SKIP_URL_SUBSTRINGS = (
    "unsubscribe", "preferences", "privacy", "optout", "mailto:", "/help", "/helpcenter",
    "/legal", "terms-of-service", "/tos", "cookies", "security.", "support.",
    "indeed.com/legal", "indeed.com/help",
    "/confirmemail/", "fraudlink", "contactus", "contact-us", "engage.indeed.com",
    "/cmp/", "/reviews", "/salaries", "/career-advice", "/career/", "/articles/",
    "/article/", "/blog/", "/blogs/", "/guide/", "/guides/", "/news/", "/story/",
    "/faq", "/feedback", "/report", "/messages/", "/message/", "/notifications",
    "/settings", "/profile", "/resume", "/myjobs", "/account", "/pause",
    "linkedin.com/pulse/", "linkedin.com/feed/", "linkedin.com/in/", "linkedin.com/learning/",
    "upwork.com/resources/", "upwork.com/blog/", "upwork.com/hire/",
    "outlier.ai/blog", "naukri.com/blog", "glassdoor.com/blog",
    "campaignid=iaconfirm", "campaignid=ia",
)

_SKIP_LINK_TEXT = {
    "unsubscribe", "manage alerts", "manage your alerts", "view all jobs", "see all jobs",
    "privacy policy", "privacy", "terms", "terms of service", "terms and conditions",
    "cookie policy", "cookies", "legal", "security", "help", "help center", "help centre",
    "support", "settings", "account settings", "turn off", "learn more", "sign in", "log in",
    "here", "click here", "update preferences", "download app", "linkedin", "indeed",
    "naukri", "glassdoor", "upwork", "wellfound", "edit alert", "accessibility",
    "indeed terms of service", "user agreement", "about us", "contact us", "contact indeed",
    "learn how to avoid scams", "avoid scams", "this is a bad match", "bad match",
    "good match", "indeed resume", "recent work experience", "minimum base pay",
    "location", "pause these emails", "view message", "reply", "report this message",
    "report this message on indeed.", "report job", "apply now", "view job", "see job",
    "read more", "view article", "read article", "get started", "rate your experience",
    "my applications", "my jobs", "update resume", "upload resume", "edit profile",
}

_SKIP_TITLE_RE = re.compile(
    r"(^(\d+\s+)?reviews?$|^contact\s+|^learn\s+how\s+to\b|^report\s+this\b|^pause\s+these\b|"
    r"^view\s+(message|all|more|article|job|details)$|^read\s+(more|article|guide)$|"
    r"^this\s+is\s+a\s+(bad|good)\s+match$|^unsubscribe|^manage\s+|^edit\s+(alert|profile)|"
    r"^update\s+(resume|preferences|profile)|^minimum\s+base\s+pay$|^recent\s+work\s+experience$|"
    r"^indeed\s+resume$|^help\s+cent(er|re)$|^location$|^fraud\s+alert|^scam\s+warning|"
    r"^how\s+to\s+avoid\s+scams|^career\s+advice|^see\s+all\s+|^click\s+here)",
    re.I,
)


def _decode_mime_str(val: str) -> str:
    if not val:
        return ""
    parts = decode_header(val)
    out: list[str] = []
    for text, enc in parts:
        if isinstance(text, bytes):
            out.append(text.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(text))
    return " ".join(out).strip()


def _detect_platform(sender: str, subject: str, html_or_text: str) -> Optional[tuple[str, tuple[str, ...], bool]]:
    low_sender = (sender or "").lower()
    low_subj = (subject or "").lower()
    for slug, sender_keys, url_hints, is_free in PLATFORM_ALERT_RULES:
        if any(k in low_sender for k in sender_keys):
            return slug, url_hints, is_free
    # Mild fallback for forwarded alert emails
    for slug, sender_keys, url_hints, is_free in PLATFORM_ALERT_RULES:
        if slug in low_subj and any(k in (html_or_text or "").lower() for k in sender_keys):
            return slug, url_hints, is_free
    return None


def _is_job_url(url: str, url_hints: tuple[str, ...]) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    low = url.lower()
    if any(skip in low for skip in _SKIP_URL_SUBSTRINGS):
        return False
    return any(hint.lower() in low for hint in url_hints)


def _is_valid_job_title(title: str) -> bool:
    t = (title or "").strip()
    if len(t) < 4:
        return False
    if t.lower() in _SKIP_LINK_TEXT:
        return False
    if _SKIP_TITLE_RE.search(t):
        return False
    # Reject bare punctuation/numbers or single short acronym noise like "ADV"
    if len(t.split()) == 1 and len(t) < 5:
        return False
    return True


def parse_job_alert_email(
    sender: str,
    subject: str,
    html_body: str = "",
    text_body: str = "",
    max_items: int = 12,
) -> list[DiscoveredJob]:
    """Extract clean DiscoveredJob leads from an official job-alert email (pure function, testable offline)."""
    if subject and _SKIP_SUBJECT_RE.search(subject):
        return []
    detected = _detect_platform(sender, subject, html_body or text_body)
    if not detected:
        return []
    slug, url_hints, is_freelance = detected
    jobs: list[DiscoveredJob] = []
    seen_urls: set[str] = set()

    if html_body:
        soup = BeautifulSoup(html_body, "html.parser")
        for a in soup.find_all("a", href=True):
            href = (a.get("href") or "").strip()
            if href in seen_urls or not _is_job_url(href, url_hints):
                continue
            title = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
            if not _is_valid_job_title(title):
                continue
            if len(title) > 160:
                title = title[:160]

            # Best-effort surrounding snippet for company/location/skills
            parent = a.parent
            snippet = ""
            if parent:
                snippet = re.sub(r"\s+", " ", parent.get_text(" ", strip=True))
                if len(snippet) < 40 and parent.parent:
                    snippet = re.sub(r"\s+", " ", parent.parent.get_text(" ", strip=True))
            snippet = sanitize_untrusted_text(snippet, max_chars=800)

            company = slug.title()
            # Try "Title - Company" or "Title · Company" or "Title at Company"
            m_at = re.search(r"\bat\s+([A-Z][A-Za-z0-9 &.,'-]{1,60})", snippet)
            if m_at:
                company = m_at.group(1).strip(" .,|-")
            elif " - " in title:
                parts = [p.strip() for p in title.split(" - ", 1)]
                if len(parts[1]) <= 60:
                    title, company = parts[0], parts[1]

            loc_hint = "Remote (check eligibility)" if "remote" in f"{title} {snippet}".lower() else f"See {slug.title()} listing"
            # Do NOT inject raw email subject into description (avoids matching footer/safety links on subject keywords)
            desc = snippet or title
            seen_urls.add(href)
            jobs.append(
                DiscoveredJob(
                    platform=slug,
                    external_id=f"email-{sha256_text(href)[:16]}",
                    source_url=href,
                    company=company,
                    title=title,
                    description=desc,
                    location_raw=loc_hint,
                    employment_type="freelance" if is_freelance else "full_time",
                    is_freelance=is_freelance,
                    category=f"{slug.title()} Email Alert",
                    skills_required=extract_skills_from_text(f"{title} {snippet}")[:20],
                    raw_payload={"source": "gmail_imap_alert", "email_subject": subject, "sender": sender},
                )
            )
            if len(jobs) >= max_items:
                break

    # Fallback: plain-text URL extraction if no HTML links matched
    if not jobs and text_body:
        clean_subj = re.sub(r"^(fwd:|re:)\s*", "", subject or "", flags=re.I).strip()
        if not _is_valid_job_title(clean_subj):
            return []
        urls = re.findall(r"https?://[^\s<>\"')]+", text_body)
        for u in urls:
            if u in seen_urls or not _is_job_url(u, url_hints):
                continue
            seen_urls.add(u)
            jobs.append(
                DiscoveredJob(
                    platform=slug,
                    external_id=f"email-{sha256_text(u)[:16]}",
                    source_url=u,
                    company=slug.title(),
                    title=clean_subj[:180] or f"{slug.title()} Opportunity",
                    description=sanitize_untrusted_text(text_body, max_chars=2500),
                    location_raw="Remote (verify in link)" if "remote" in text_body.lower() else f"See {slug.title()} listing",
                    employment_type="freelance" if is_freelance else "full_time",
                    is_freelance=is_freelance,
                    category=f"{slug.title()} Email Alert",
                    skills_required=extract_skills_from_text(text_body)[:20],
                    raw_payload={"source": "gmail_imap_alert", "email_subject": subject, "sender": sender},
                )
            )
            if len(jobs) >= max_items:
                break
    return jobs


def ingest_job_alerts_from_imap(
    db: Session,
    imap_host: str = "imap.gmail.com",
    imap_port: int = 993,
    days_back: int = 7,
    max_emails: int = 40,
) -> dict[str, Any]:
    """Read recent official job-alert emails from Gmail via IMAP (read-only) and save them into AutoWork AI."""
    smtp = _get_smtp_config(db)
    if not smtp or not smtp["username"] or not smtp["password"]:
        return {
            "ok": False,
            "error": "Gmail username and Google App Password are not saved yet. Configure them in Notifications first.",
            "emails_scanned": 0,
            "jobs_extracted": 0,
            "new_jobs": 0,
            "duplicates": 0,
        }

    # Automatically derive IMAP host when user uses non-Gmail SMTP
    host = imap_host
    if smtp["host"] and "outlook" in smtp["host"].lower() or "office365" in smtp["host"].lower():
        host = "outlook.office365.com"

    since_str = (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%d-%b-%Y")
    summary: dict[str, Any] = {
        "ok": True,
        "imap_host": host,
        "emails_scanned": 0,
        "alert_emails_matched": 0,
        "jobs_extracted": 0,
        "new_jobs": 0,
        "duplicates": 0,
        "platforms_seen": {},
        "error": "",
    }

    mail: Optional[imaplib.IMAP4_SSL] = None
    try:
        mail = imaplib.IMAP4_SSL(host, imap_port, timeout=20)
        mail.login(smtp["username"], smtp["password"])
        mail.select("INBOX", readonly=True)

        status, data = mail.search(None, f'(SINCE "{since_str}")')
        if status != "OK" or not data or not data[0]:
            return summary

        msg_ids = data[0].split()[-max_emails:]
        for mid in reversed(msg_ids):
            st, msg_data = mail.fetch(mid, "(RFC822)")
            if st != "OK" or not msg_data or not msg_data[0]:
                continue
            raw_bytes = msg_data[0][1]
            if not isinstance(raw_bytes, bytes):
                continue
            msg = email.message_from_bytes(raw_bytes)
            summary["emails_scanned"] += 1

            sender = _decode_mime_str(msg.get("From", ""))
            subject = _decode_mime_str(msg.get("Subject", ""))
            # Fast skip if sender doesn't match any job platform
            if not _detect_platform(sender, subject, ""):
                continue

            html_body = ""
            text_body = ""
            if msg.is_multipart():
                for part in msg.walk():
                    ctype = part.get_content_type()
                    disp = str(part.get("Content-Disposition") or "")
                    if "attachment" in disp.lower():
                        continue
                    payload = part.get_payload(decode=True)
                    if not payload:
                        continue
                    decoded = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                    if ctype == "text/html" and not html_body:
                        html_body = decoded
                    elif ctype == "text/plain" and not text_body:
                        text_body = decoded
            else:
                payload = msg.get_payload(decode=True)
                if payload:
                    decoded = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
                    if msg.get_content_type() == "text/html":
                        html_body = decoded
                    else:
                        text_body = decoded

            extracted = parse_job_alert_email(sender, subject, html_body, text_body)
            if not extracted:
                continue
            summary["alert_emails_matched"] += 1
            for djob in extracted:
                summary["jobs_extracted"] += 1
                summary["platforms_seen"][djob.platform] = summary["platforms_seen"].get(djob.platform, 0) + 1
                _, is_new, is_dup = _persist_discovered_job(db, djob)
                if is_new:
                    summary["new_jobs"] += 1
                if is_dup:
                    summary["duplicates"] += 1

        log_activity(
            db, "email_ingestion", "imap_sync",
            f"Scanned {summary['emails_scanned']} email(s), matched {summary['alert_emails_matched']} job-alert email(s): "
            f"{summary['new_jobs']} new job(s), {summary['duplicates']} duplicate(s).",
            metadata=summary,
        )
        return summary
    except Exception as exc:
        logger.warning("Gmail IMAP job-alert ingestion failed: %s", exc)
        summary["ok"] = False
        summary["error"] = str(exc)
        log_activity(db, "email_ingestion", "imap_error", f"IMAP job-alert sync failed: {exc}", level="WARNING")
        return summary
    finally:
        if mail is not None:
            try:
                mail.logout()
            except Exception:
                pass
