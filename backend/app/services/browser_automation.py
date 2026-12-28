"""Playwright browser automation engine (thread-safe sync_api — works on Windows SelectorEventLoop, Linux & Docker).

Safety guardrails preserved strictly:
- Never bypasses CAPTCHAs / bot verification (marks CAPTCHA_BLOCKED).
- Never bypasses login walls / OTPs (marks LOGIN_REQUIRED).
- Never purchases paid credits or signs legal declarations without explicit approval.
- Follows 1-hop 'Apply' links to real employer ATS forms (Greenhouse, Lever, Ashby, Workable, etc.).
- Submits ONLY when allow_submit=True, global_mode=='autonomous', and emergency_stop is OFF.
- Marks SUCCESSFULLY_SUBMITTED only after verifying confirmation evidence.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import logger
from app.models.models import Application, AutomationSettings, Job, MasterProfile, Resume

_CAPTCHA_RE = re.compile(
    r"(recaptcha|hcaptcha|turnstile|cf-challenge|verify you are human|i am not a robot|captcha)",
    re.IGNORECASE,
)
_LEGAL_RE = re.compile(
    r"(electronic signature|non[- ]compete|arbitration agreement|under penalty of perjury|"
    r"background check consent|legal declaration|terms of employment|nda agreement)",
    re.IGNORECASE,
)
_PAYMENT_RE = re.compile(
    r"(buy connects|purchase credits|upgrade membership|checkout|card number|pay \$\d+)",
    re.IGNORECASE,
)
_LOGIN_RE = re.compile(
    r"(sign\s+in\s+to\s+apply|log\s*in\s+to\s+continue|create\s+an\s+account\s+to\s+apply|"
    r"enter\s+your\s+password|authentication\s+required|session\s+expired)",
    re.IGNORECASE,
)


def _match_field_value(label_text: str, profile_map: dict[str, str]) -> Optional[str]:
    low = (label_text or "").lower()
    if any(k in low for k in ("full name", "your name", "candidate name", "applicant name")) or low.strip() == "name":
        return profile_map["full_name"]
    if "first name" in low or "firstname" in low:
        return profile_map["first_name"]
    if "last name" in low or "lastname" in low:
        return profile_map["last_name"]
    if "email" in low:
        return profile_map["email"]
    if "phone" in low or "mobile" in low or "whatsapp" in low:
        return profile_map["phone"]
    if "linkedin" in low:
        return profile_map["linkedin_url"]
    if "github" in low:
        return profile_map["github_url"]
    if "portfolio" in low or "website" in low:
        return profile_map["portfolio_url"]
    if "location" in low or "city" in low or "country" in low or "reside" in low:
        return profile_map["location"]
    if "cover letter" in low or "proposal" in low or "why should we hire" in low or "message" in low:
        return profile_map["cover_letter"]
    if "experience" in low and ("year" in low or "how many" in low):
        return profile_map["experience_years"]
    if "education" in low or "degree" in low or "university" in low:
        return profile_map["education"]
    if "skill" in low:
        return profile_map["skills"]
    if "notice" in low:
        return profile_map["notice_period"]
    if "timezone" in low or "time zone" in low:
        return profile_map["timezone"]
    return None


def _build_profile_map(resume: Resume, master: Optional[MasterProfile], cover_letter: str) -> dict[str, str]:
    p = resume.profile
    full_name = (p.full_name if p and p.full_name else "") or (master.full_name if master else "")
    parts = full_name.strip().split()
    first = parts[0] if parts else ""
    last = " ".join(parts[1:]) if len(parts) > 1 else ""
    location = (
        f"{master.current_city}, {master.current_country}".strip(", ")
        if (master and (master.current_city or master.current_country))
        else (p.location if p else "India")
    )
    edu_summary = ""
    if p and p.education:
        ed = p.education[0]
        edu_summary = f"{ed.get('degree', '')} - {ed.get('institution', '')} ({ed.get('year', '')})".strip(" -()")
    return {
        "full_name": full_name,
        "first_name": first,
        "last_name": last,
        "email": (p.email if p and p.email else "") or (master.email if master else ""),
        "phone": (p.phone if p and p.phone else "") or (master.phone if master else ""),
        "linkedin_url": (p.linkedin_url if p and p.linkedin_url else "") or (master.linkedin_url if master else ""),
        "github_url": (p.github_url if p and p.github_url else "") or (master.github_url if master else ""),
        "portfolio_url": (p.portfolio_url if p and p.portfolio_url else "") or (master.portfolio_url if master else ""),
        "location": location,
        "cover_letter": cover_letter or "",
        "experience_years": f"{p.total_experience_years:g}" if p else "0",
        "education": edu_summary,
        "skills": ", ".join((p.skills or [])[:15]) if p else "",
        "notice_period": f"{master.notice_period_days} days" if master else "30 days",
        "timezone": master.timezone if master else "Asia/Kolkata",
    }


def _collect_visible_controls(page):
    vis = []
    for el in page.query_selector_all("input, textarea, select"):
        it = (el.get_attribute("type") or "text").lower()
        if it in {"hidden", "submit", "button", "reset", "search"}:
            continue
        if el.is_visible():
            vis.append(el)
    return vis


def _detect_gates(page, body_text: str, html_text: str, allow_paid: bool, require_legal: bool) -> tuple[bool, bool, list[str]]:
    reasons: list[str] = []
    has_captcha = bool(_CAPTCHA_RE.search(body_text) or _CAPTCHA_RE.search(html_text))
    has_login = bool(_LOGIN_RE.search(body_text)) or bool(page.query_selector('input[type="password"]'))
    if has_captcha:
        reasons.append("CAPTCHA or bot verification detected — paused for manual completion.")
    if has_login:
        reasons.append("Login / authentication required — sign in and apply manually.")
    if _PAYMENT_RE.search(body_text) and not allow_paid:
        reasons.append("Paid application credits or payment prompt detected — blocked by policy.")
    if _LEGAL_RE.search(body_text) and require_legal:
        reasons.append("Legal declaration / signature detected — requires explicit manual approval.")
    return has_captcha, has_login, reasons


def _execute_playwright_sync(
    target_url: str,
    profile_map: dict[str, str],
    resume_path: str,
    resume_filename: str,
    screenshot_dir: Path,
    app_id: int,
    headless: bool,
    timeout_ms: int,
    allow_paid: bool,
    require_legal: bool,
    mode_allows_submit: bool,
) -> dict[str, Any]:
    """Run Playwright synchronously inside a worker thread (immune to Windows SelectorEventLoop!)."""
    from playwright.sync_api import sync_playwright

    screenshot_dir.mkdir(parents=True, exist_ok=True)
    screenshot_path = screenshot_dir / f"app_{app_id}_{int(datetime.now(timezone.utc).timestamp())}.png"
    filled_fields: list[dict[str, str]] = []
    unmatched_fields: list[str] = []
    submitted = False
    verification_evidence = ""
    external_ref = ""
    final_url = target_url

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        try:
            context = browser.new_context()
            page = context.new_page()
            page.set_default_timeout(timeout_ms)

            page.goto(target_url, wait_until="domcontentloaded")
            final_url = page.url
            body_text = page.inner_text("body")
            html_text = page.content()

            has_captcha, has_login, blocked = _detect_gates(page, body_text, html_text, allow_paid, require_legal)
            if blocked:
                page.screenshot(path=str(screenshot_path), full_page=True)
                return {
                    "ok": False,
                    "blocked": True,
                    "has_captcha": has_captcha,
                    "has_login": has_login,
                    "blocked_reasons": blocked,
                    "final_url": final_url,
                    "screenshot_path": str(screenshot_path),
                }

            controls = _collect_visible_controls(page)

            # Smart 1-hop follow from job board description page -> real employer ATS form
            if not controls:
                apply_link = page.evaluate("""() => {
                    const re = /^(apply(\\s+now|\\s+for\\s+this\\s+(job|position|role)|\\s+on\\s+company\\s+site|\\s+directly|\\s+here)?|start\\s+application)$/i;
                    const links = Array.from(document.querySelectorAll('a[href]'));
                    for (const a of links) {
                        const txt = (a.innerText || a.getAttribute('aria-label') || '').trim();
                        const href = a.href || '';
                        if (!href.startsWith('http')) continue;
                        if (/mailto:|unsubscribe|privacy|terms|login|signin|signup/i.test(href)) continue;
                        if (re.test(txt) || /greenhouse\\.io|lever\\.co|ashbyhq\\.com|workable\\.com|breezy\\.hr|smartrecruiters\\.com/i.test(href)) {
                            return href;
                        }
                    }
                    return null;
                }""")
                if apply_link and apply_link != final_url:
                    logger.info("Following Apply link from %s -> %s", final_url, apply_link)
                    page.goto(apply_link, wait_until="domcontentloaded")
                    final_url = page.url
                    body_text = page.inner_text("body")
                    html_text = page.content()
                    has_captcha, has_login, blocked = _detect_gates(page, body_text, html_text, allow_paid, require_legal)
                    if blocked:
                        page.screenshot(path=str(screenshot_path), full_page=True)
                        return {
                            "ok": False,
                            "blocked": True,
                            "has_captcha": has_captcha,
                            "has_login": has_login,
                            "blocked_reasons": blocked,
                            "final_url": final_url,
                            "screenshot_path": str(screenshot_path),
                        }
                    controls = _collect_visible_controls(page)

            for el in controls:
                tag = el.evaluate("el => el.tagName.toLowerCase()")
                itype = (el.get_attribute("type") or "text").lower()
                name_attr = el.get_attribute("name") or ""
                id_attr = el.get_attribute("id") or ""
                aria_attr = el.get_attribute("aria-label") or ""
                placeholder = el.get_attribute("placeholder") or ""
                label_text = ""
                if id_attr:
                    lbl = page.query_selector(f'label[for="{id_attr}"]')
                    if lbl:
                        label_text = lbl.inner_text().strip()
                hint = " ".join([label_text, aria_attr, name_attr, placeholder, id_attr]).strip()

                if itype == "file":
                    if resume_path and Path(resume_path).is_file():
                        el.set_input_files(resume_path)
                        filled_fields.append({"field": hint or "resume_upload", "value": resume_filename})
                    continue

                if itype == "checkbox":
                    unmatched_fields.append(hint or "checkbox")
                    continue

                val = _match_field_value(hint, profile_map)
                if val:
                    if tag == "select":
                        try:
                            el.select_option(label=val)
                        except Exception:
                            unmatched_fields.append(hint)
                            continue
                    else:
                        el.fill(val)
                    filled_fields.append({"field": hint or name_attr, "value": val[:120]})
                else:
                    unmatched_fields.append(hint or f"{tag}:{itype}")

            page.screenshot(path=str(screenshot_path), full_page=True)

            if mode_allows_submit and filled_fields:
                submit_btn = page.query_selector('button[type="submit"], input[type="submit"]')
                if submit_btn and submit_btn.is_visible():
                    submit_btn.click()
                    page.wait_for_load_state("domcontentloaded", timeout=10000)
                    confirm_text = page.inner_text("body")
                    confirm_shot = screenshot_dir / f"app_{app_id}_confirmed.png"
                    page.screenshot(path=str(confirm_shot), full_page=True)
                    screenshot_path = confirm_shot
                    if re.search(
                        r"(application\s+(?:submitted|received|complete)|thank\s+you\s+for\s+(?:applying|your\s+application)|"
                        r"we\s+have\s+received\s+your\s+application|successfully\s+applied|confirmation\s*#)",
                        confirm_text,
                        re.I,
                    ):
                        submitted = True
                        ref_m = re.search(
                            r"(?:reference|confirmation)\s*(?:#|id|code)?\s*[:#]?\s*([A-Z0-9-]{5,30})",
                            confirm_text,
                            re.I,
                        )
                        external_ref = ref_m.group(1) if ref_m else ""
                        verification_evidence = confirm_text[:300].strip()

            return {
                "ok": True,
                "blocked": False,
                "submitted": submitted,
                "filled_fields": filled_fields,
                "unmatched_fields": unmatched_fields,
                "final_url": final_url,
                "verification_evidence": verification_evidence,
                "external_reference": external_ref,
                "screenshot_path": str(screenshot_path),
            }
        finally:
            browser.close()


async def run_application_automation(
    db: Session,
    application: Application,
    target_url: str,
    allow_submit: bool = False,
) -> dict[str, Any]:
    """Async wrapper running thread-safe Playwright sync_api cleanly across all OSes & event loops."""
    settings = get_settings()
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    if cfg and cfg.emergency_stop:
        application.status = "awaiting_approval"
        application.blocked_reason = "Emergency STOP is active. Automation halted immediately."
        db.commit()
        return {"ok": False, "status": application.status, "reason": application.blocked_reason}

    job: Job = application.job
    resume: Optional[Resume] = application.resume
    if not resume:
        application.status = "application_failed"
        application.blocked_reason = "No resume selected for this application."
        job.opportunity_status = "APPLICATION_FAILED"
        job.failure_reason = application.blocked_reason
        db.commit()
        return {"ok": False, "status": application.status, "opportunity_status": job.opportunity_status, "reason": application.blocked_reason}

    master = db.query(MasterProfile).first()
    profile_map = _build_profile_map(resume, master, application.cover_letter or application.proposal_text)
    mode_allows_submit = (
        allow_submit
        and cfg is not None
        and cfg.global_mode == "autonomous"
        and not cfg.emergency_stop
        and not (job.is_freelance and cfg.require_approval_for_freelance)
    )

    try:
        res = await asyncio.to_thread(
            _execute_playwright_sync,
            target_url,
            profile_map,
            resume.file_path or "",
            resume.original_filename or "resume.pdf",
            Path(settings.SCREENSHOT_DIR),
            application.id,
            settings.PLAYWRIGHT_HEADLESS,
            settings.PLAYWRIGHT_TIMEOUT_MS,
            bool(cfg and cfg.allow_paid_credits),
            True if (not cfg) else bool(cfg.require_approval_for_legal),
            mode_allows_submit,
        )
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}".strip(": ")
        logger.warning("Playwright automation error for application #%s: %s", application.id, err_msg)
        application.status = "application_failed"
        application.blocked_reason = err_msg[:500]
        job.opportunity_status = "APPLICATION_FAILED"
        job.failure_reason = err_msg[:500]
        job.manual_action_required = "Open the direct application URL and submit manually; automation encountered an error."
        db.commit()
        return {"ok": False, "status": application.status, "opportunity_status": job.opportunity_status, "reason": err_msg}

    if res.get("blocked"):
        blocked_reasons = res.get("blocked_reasons") or []
        if res.get("has_captcha"):
            job.opportunity_status = "CAPTCHA_BLOCKED"
            job.manual_action_required = "Open the direct application URL, solve the CAPTCHA, upload your recommended resume, and submit."
        elif res.get("has_login"):
            job.opportunity_status = "LOGIN_REQUIRED"
            job.manual_action_required = "Log into your account on the employer portal and complete the application manually."
        else:
            job.opportunity_status = "MANUAL_APPLICATION_REQUIRED"
            job.manual_action_required = "Review the paused safety gate (legal declaration / paid credits) and submit manually if approved."
        job.failure_reason = " | ".join(blocked_reasons)
        job.direct_application_url = res.get("final_url") or job.direct_application_url or target_url
        application.status = "awaiting_approval"
        application.blocked_reason = job.failure_reason
        application.screenshot_path = res.get("screenshot_path", "")
        db.commit()
        return {
            "ok": False,
            "status": application.status,
            "opportunity_status": job.opportunity_status,
            "blocked_reasons": blocked_reasons,
            "manual_action_required": job.manual_action_required,
            "screenshot_path": application.screenshot_path,
        }

    filled_fields = res.get("filled_fields") or []
    unmatched_fields = res.get("unmatched_fields") or []
    application.form_snapshot = {
        "target_url": res.get("final_url") or target_url,
        "filled_fields": filled_fields,
        "unmatched_fields": unmatched_fields,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    application.screenshot_path = res.get("screenshot_path", "")
    job.direct_application_url = res.get("final_url") or job.direct_application_url or target_url

    if res.get("submitted"):
        application.status = "submitted"
        application.verified_submission = True
        application.verification_evidence = res.get("verification_evidence", "")
        application.external_reference = res.get("external_reference", "")
        application.applied_at = datetime.now(timezone.utc)
        application.blocked_reason = ""
        job.opportunity_status = "SUCCESSFULLY_SUBMITTED"
        job.failure_reason = ""
        job.manual_action_required = ""
    elif not filled_fields:
        application.status = "awaiting_approval"
        application.verified_submission = False
        application.blocked_reason = (
            "No fillable application form fields found directly on this page "
            "(external ATS button or unsupported portal)."
        )
        job.opportunity_status = "UNSUPPORTED_APPLICATION"
        job.failure_reason = application.blocked_reason
        job.manual_action_required = "Open the direct application URL, click Apply on the employer page, and submit manually."
    else:
        application.status = "awaiting_approval"
        application.verified_submission = False
        application.blocked_reason = (
            "Form filled and saved for review. Auto-submission did not confirm receipt "
            "(verify on the employer portal before marking submitted)."
        )
        job.opportunity_status = "RESUME_READY"
        job.manual_action_required = "Review the prepared form snapshot and complete submission on the direct application URL."

    db.commit()
    return {
        "ok": True,
        "status": application.status,
        "opportunity_status": job.opportunity_status,
        "submitted": bool(res.get("submitted")),
        "filled_count": len(filled_fields),
        "unmatched_fields": unmatched_fields,
        "external_reference": res.get("external_reference", ""),
        "screenshot_path": application.screenshot_path,
    }
