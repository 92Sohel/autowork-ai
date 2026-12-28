"""Playwright browser automation engine with safety guardrails, CAPTCHA pause, and verified submission."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import logger
from app.models.models import Application, AutomationSettings, Job, MasterProfile, Resume

# Indicators of CAPTCHAs / anti-bot challenges (ALWAYS pause immediately — NEVER bypass!)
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
    if "first name" in low:
        return profile_map["first_name"]
    if "last name" in low:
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


async def run_application_automation(
    db: Session,
    application: Application,
    target_url: str,
    allow_submit: bool = False,
) -> dict[str, Any]:
    """
    Open the target application page in Playwright, detect safety gates (CAPTCHA, legal, paid credits),
    map and fill verified candidate fields, attach the selected resume, capture a screenshot & snapshot,
    and submit ONLY when explicitly permitted by automation mode & safety checks.
    """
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
        db.commit()
        return {"ok": False, "status": application.status, "reason": application.blocked_reason}

    master = db.query(MasterProfile).first()
    profile_map = _build_profile_map(resume, master, application.cover_letter or application.proposal_text)

    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        application.status = "prepared"
        application.blocked_reason = f"Playwright package not installed: {exc}"
        db.commit()
        return {"ok": False, "status": application.status, "reason": application.blocked_reason}

    screenshot_dir = Path(settings.SCREENSHOT_DIR)
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    screenshot_path = screenshot_dir / f"app_{application.id}_{int(datetime.now(timezone.utc).timestamp())}.png"

    filled_fields: list[dict[str, str]] = []
    unmatched_fields: list[str] = []
    blocked_reasons: list[str] = []
    submitted = False
    verification_evidence = ""
    external_ref = ""

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=settings.PLAYWRIGHT_HEADLESS)
            context = await browser.new_context()
            page = await context.new_page()
            page.set_default_timeout(settings.PLAYWRIGHT_TIMEOUT_MS)

            await page.goto(target_url, wait_until="domcontentloaded")
            body_text = await page.inner_text("body")
            html_text = await page.content()

            # Safety Gate 1: CAPTCHA / anti-bot check (NEVER bypass!)
            has_captcha = bool(_CAPTCHA_RE.search(body_text) or _CAPTCHA_RE.search(html_text))
            has_login = bool(_LOGIN_RE.search(body_text)) or bool(await page.query_selector('input[type="password"]'))
            if has_captcha:
                blocked_reasons.append("CAPTCHA or bot verification detected — paused for manual completion.")
            if has_login:
                blocked_reasons.append("Login / authentication required — sign in and apply manually.")

            # Safety Gate 2: Paid credits / payment check
            if _PAYMENT_RE.search(body_text) and not (cfg and cfg.allow_paid_credits):
                blocked_reasons.append("Paid application credits or payment prompt detected — blocked by policy.")

            # Safety Gate 3: Legal declaration check
            if _LEGAL_RE.search(body_text) and (not cfg or cfg.require_approval_for_legal):
                blocked_reasons.append("Legal declaration / signature detected — requires explicit manual approval.")

            if blocked_reasons:
                await page.screenshot(path=str(screenshot_path), full_page=True)
                await browser.close()
                if has_captcha:
                    job.opportunity_status = "CAPTCHA_BLOCKED"
                    job.manual_action_required = "Open the direct application URL in your browser, solve the CAPTCHA, upload your recommended resume, and submit."
                elif has_login:
                    job.opportunity_status = "LOGIN_REQUIRED"
                    job.manual_action_required = "Log into your account on the employer portal and complete the application manually."
                else:
                    job.opportunity_status = "MANUAL_APPLICATION_REQUIRED"
                    job.manual_action_required = "Review the paused safety gate (legal declaration / paid credits) and submit manually if approved."
                job.failure_reason = " | ".join(blocked_reasons)
                job.direct_application_url = job.direct_application_url or target_url
                application.status = "awaiting_approval"
                application.blocked_reason = job.failure_reason
                application.screenshot_path = str(screenshot_path)
                db.commit()
                return {
                    "ok": False,
                    "status": application.status,
                    "opportunity_status": job.opportunity_status,
                    "blocked_reasons": blocked_reasons,
                    "manual_action_required": job.manual_action_required,
                    "screenshot_path": str(screenshot_path),
                }

            # Read and map form inputs
            async def _collect_visible_controls(pg):
                all_c = await pg.query_selector_all("input, textarea, select")
                vis = []
                for el in all_c:
                    it = (await el.get_attribute("type") or "text").lower()
                    if it in {"hidden", "submit", "button", "reset", "search"}:
                        continue
                    if await el.is_visible():
                        vis.append(el)
                return vis

            controls = await _collect_visible_controls(page)

            # Smart 1-hop follow: if landed on a job description page with no form inputs,
            # follow a clear "Apply" link to the real employer ATS form (Greenhouse, Lever, Ashby, etc.)
            if not controls:
                apply_link = await page.evaluate("""() => {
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
                if apply_link and apply_link != target_url:
                    logger.info("Following Apply link from %s -> %s", target_url, apply_link)
                    await page.goto(apply_link, wait_until="domcontentloaded")
                    target_url = page.url
                    body_text = await page.inner_text("body")
                    html_text = await page.content()
                    has_captcha = bool(_CAPTCHA_RE.search(body_text) or _CAPTCHA_RE.search(html_text))
                    has_login = bool(_LOGIN_RE.search(body_text)) or bool(await page.query_selector('input[type="password"]'))
                    if has_captcha:
                        blocked_reasons.append("CAPTCHA or bot verification detected on application portal — paused for manual completion.")
                    if has_login:
                        blocked_reasons.append("Login / authentication required on application portal — sign in and apply manually.")
                    if _PAYMENT_RE.search(body_text) and not (cfg and cfg.allow_paid_credits):
                        blocked_reasons.append("Paid application credits or payment prompt detected — blocked by policy.")
                    if _LEGAL_RE.search(body_text) and (not cfg or cfg.require_approval_for_legal):
                        blocked_reasons.append("Legal declaration / signature detected — requires explicit manual approval.")
                    if blocked_reasons:
                        await page.screenshot(path=str(screenshot_path), full_page=True)
                        await browser.close()
                        job.opportunity_status = "CAPTCHA_BLOCKED" if has_captcha else ("LOGIN_REQUIRED" if has_login else "MANUAL_APPLICATION_REQUIRED")
                        job.failure_reason = " | ".join(blocked_reasons)
                        job.direct_application_url = target_url
                        job.manual_action_required = "Open the direct application URL in your browser and complete the blocked step manually."
                        application.status = "awaiting_approval"
                        application.blocked_reason = job.failure_reason
                        application.screenshot_path = str(screenshot_path)
                        db.commit()
                        return {
                            "ok": False,
                            "status": application.status,
                            "opportunity_status": job.opportunity_status,
                            "blocked_reasons": blocked_reasons,
                            "manual_action_required": job.manual_action_required,
                            "screenshot_path": str(screenshot_path),
                        }
                    controls = await _collect_visible_controls(page)

            for el in controls:
                tag = await el.evaluate("el => el.tagName.toLowerCase()")
                itype = (await el.get_attribute("type") or "text").lower()
                name_attr = await el.get_attribute("name") or ""
                id_attr = await el.get_attribute("id") or ""
                aria_attr = await el.get_attribute("aria-label") or ""
                placeholder = await el.get_attribute("placeholder") or ""
                label_text = ""
                if id_attr:
                    lbl = await page.query_selector(f'label[for="{id_attr}"]')
                    if lbl:
                        label_text = (await lbl.inner_text()).strip()
                hint = " ".join([label_text, aria_attr, name_attr, placeholder, id_attr]).strip()

                if itype == "file":
                    if Path(resume.file_path).exists():
                        await el.set_input_files(resume.file_path)
                        filled_fields.append({"field": hint or "resume_upload", "value": resume.original_filename})
                    continue

                if itype == "checkbox":
                    # Never auto-check unknown legal/consent boxes
                    unmatched_fields.append(hint or "checkbox")
                    continue

                val = _match_field_value(hint, profile_map)
                if val:
                    if tag == "select":
                        try:
                            await el.select_option(label=val)
                        except Exception:
                            unmatched_fields.append(hint)
                            continue
                    else:
                        await el.fill(val)
                    filled_fields.append({"field": hint or name_attr, "value": val[:120]})
                else:
                    unmatched_fields.append(hint or f"{tag}:{itype}")

            await page.screenshot(path=str(screenshot_path), full_page=True)

            # Submit ONLY if explicitly allowed AND no unmatched required legal gates AND mode allows
            mode_allows = allow_submit and cfg is not None and cfg.global_mode == "autonomous" and not cfg.emergency_stop
            if mode_allows and not (job.is_freelance and cfg.require_approval_for_freelance):
                submit_btn = await page.query_selector('button[type="submit"], input[type="submit"]')
                if submit_btn:
                    await submit_btn.click()
                    await page.wait_for_load_state("domcontentloaded", timeout=10000)
                    confirm_text = await page.inner_text("body")
                    confirm_shot = screenshot_dir / f"app_{application.id}_confirmed.png"
                    await page.screenshot(path=str(confirm_shot), full_page=True)
                    screenshot_path = confirm_shot
                    if re.search(r"(application\s+(?:submitted|received|complete)|thank\s+you\s+for\s+(?:applying|your\s+application)|we\s+have\s+received\s+your\s+application|successfully\s+applied|confirmation\s*#)", confirm_text, re.I):
                        submitted = True
                        ref_m = re.search(r"(?:reference|confirmation)\s*(?:#|id|code)?\s*[:#]?\s*([A-Z0-9-]{5,30})", confirm_text, re.I)
                        external_ref = ref_m.group(1) if ref_m else ""
                        verification_evidence = confirm_text[:300].strip()

            await browser.close()

        application.form_snapshot = {
            "target_url": target_url,
            "filled_fields": filled_fields,
            "unmatched_fields": unmatched_fields,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
        application.screenshot_path = str(screenshot_path)

        if submitted:
            application.status = "submitted"
            application.verified_submission = True
            application.verification_evidence = verification_evidence
            application.external_reference = external_ref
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
                "(likely a job description page with an external Apply button)."
            )
            job.opportunity_status = "UNSUPPORTED_APPLICATION"
            job.failure_reason = application.blocked_reason
            job.manual_action_required = "Open the direct application URL, click Apply on the job board, and submit using your recommended resume."
        else:
            application.status = "awaiting_approval"
            application.verified_submission = False
            application.blocked_reason = (
                "Form prepared and saved for review. Auto-submission skipped "
                "(requires AUTONOMOUS mode + verified confirmation)."
            )
            job.opportunity_status = "RESUME_READY"
            job.manual_action_required = "Review the prepared form snapshot and submit manually using the direct application link."
        db.commit()
        return {
            "ok": True,
            "status": application.status,
            "opportunity_status": job.opportunity_status,
            "submitted": submitted,
            "filled_count": len(filled_fields),
            "unmatched_fields": unmatched_fields,
            "external_reference": external_ref,
            "screenshot_path": str(screenshot_path),
        }
    except Exception as exc:
        logger.warning("Playwright automation error for application #%s: %s", application.id, exc)
        application.status = "application_failed"
        application.blocked_reason = str(exc)
        job.opportunity_status = "APPLICATION_FAILED"
        job.failure_reason = str(exc)[:500]
        job.manual_action_required = "Open the direct application URL and submit manually; automation encountered an error."
        db.commit()
        return {"ok": False, "status": application.status, "opportunity_status": job.opportunity_status, "reason": str(exc)}
