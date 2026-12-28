"""Hybrid Autonomous Execution Engine.

Runs automatically after every discovery cycle (or on demand):
1. Manual-only / login / anti-bot platforms (LinkedIn, Indeed, Wellfound, Upwork, Fiverr,
   Outlier, DataAnnotation, Naukri, etc.):
   - Whenever match_score > manual_alert_min_score (default 50%), prepares the best resume +
     tailored cover letter/proposal, preserves the opportunity in MANUAL_APPLICATION_REQUIRED,
     and sends an immediate 12-field email alert WITH the recommended resume attached (once per job).
2. Open / automated-eligible platforms (no login/CAPTCHA/payment/legal gate):
   - In AUTONOMOUS mode when verified & match_score >= min_auto_apply_score (under daily cap),
     launches Playwright to fill, upload resume, submit, and verify confirmation.
   - If CAPTCHA, login wall, legal declaration, paid credit prompt, or error occurs, preserves the
     exact status/URL and immediately sends the 12-field manual email alert with resume attached.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, desc, or_
from sqlalchemy.orm import Session

from app.core.logging import log_activity, logger
from app.models.models import (
    Application,
    AutomationSettings,
    Job,
    JobMatch,
    PlatformIntegration,
    Resume,
)

_CYCLE_LOCK = asyncio.Lock()
from app.services.browser_automation import run_application_automation
from app.services.document_generator import generate_cover_letter, generate_freelance_proposal
from app.services.notification_service import (
    notify_application_submitted,
    notify_manual_application_required,
)


def _today_submitted_count(db: Session) -> int:
    start_of_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = db.query(Application).filter(Application.status == "submitted", Application.applied_at.is_not(None)).all()
    count = 0
    for r in rows:
        ts = r.applied_at
        if ts and (ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts) >= start_of_day:
            count += 1
    return count


async def _ensure_prepared_application(db: Session, job: Job, resume: Resume | None, mode: str) -> Application:
    app_rec = db.query(Application).filter(Application.job_id == job.id).first()
    if app_rec:
        if not app_rec.resume_id and resume:
            app_rec.resume_id = resume.id
            db.commit()
        return app_rec

    app_rec = Application(
        job_id=job.id,
        resume_id=resume.id if resume else None,
        status="prepared",
        mode_used=mode,
    )
    if resume:
        try:
            if job.is_freelance:
                prop = await generate_freelance_proposal(db, job, resume)
                app_rec.proposal_intro = prop["introduction"]
                app_rec.proposal_text = prop["proposal"]
                app_rec.rate_recommendation = prop["rate_recommendation"]
            else:
                cl = await generate_cover_letter(db, job, resume)
                app_rec.cover_letter = cl["cover_letter"]
        except Exception as exc:
            logger.warning("Draft generation skipped for job #%s: %s", job.id, exc)
    db.add(app_rec)
    db.commit()
    db.refresh(app_rec)
    return app_rec


async def run_hybrid_autonomous_cycle(
    db: Session,
    limit: int = 40,
    include_samples: bool = False,
) -> dict[str, Any]:
    """Execute one full hybrid autonomous evaluation, auto-apply, and manual-alert cycle."""
    if _CYCLE_LOCK.locked():
        return {"ok": False, "error": "An autonomous cycle is already running — skipping overlapping run."}
    async with _CYCLE_LOCK:
        return await _run_hybrid_autonomous_cycle_inner(db, limit=limit, include_samples=include_samples)


def _select_jobs_round_robin_by_platform(candidates: list[Job], limit: int) -> list[Job]:
    """Pick highest-scoring jobs fairly across EVERY platform so no single site starves the rest."""
    buckets: dict[str, list[Job]] = {}
    for j in candidates:
        buckets.setdefault(j.platform or "unknown", []).append(j)
    # Order platforms by their single best candidate's match score first
    plat_order = sorted(
        buckets.keys(),
        key=lambda slug: float(buckets[slug][0].match.overall_score or 0.0) if buckets[slug][0].match else 0.0,
        reverse=True,
    )
    selected: list[Job] = []
    idx = 0
    while len(selected) < limit:
        added_any = False
        for slug in plat_order:
            b = buckets[slug]
            if idx < len(b):
                selected.append(b[idx])
                added_any = True
                if len(selected) >= limit:
                    break
        if not added_any:
            break
        idx += 1
    return selected


async def _run_hybrid_autonomous_cycle_inner(
    db: Session,
    limit: int = 40,
    include_samples: bool = False,
) -> dict[str, Any]:
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    if not cfg:
        return {"ok": False, "error": "Automation settings not initialized."}
    if cfg.emergency_stop:
        return {"ok": False, "error": "Emergency STOP is active. Autonomous cycle halted."}

    manual_threshold = float(cfg.manual_alert_min_score if cfg.manual_alert_min_score is not None else 50.0)
    auto_threshold = float(cfg.min_auto_apply_score if cfg.min_auto_apply_score is not None else 85.0)
    max_daily = int(cfg.max_daily_applications if cfg.max_daily_applications is not None else 15)
    submitted_today = _today_submitted_count(db)

    plat_map = {p.slug: p for p in db.query(PlatformIntegration).all()}

    # Never re-starve the batch with already-submitted, expired, duplicate, suspicious, or already-blocked listings
    skip_statuses = {
        "SUCCESSFULLY_SUBMITTED",
        "EXPIRED",
        "DUPLICATE_REFERENCE",
        "SUSPICIOUS",
        "CAPTCHA_BLOCKED",
        "LOGIN_REQUIRED",
        "UNSUPPORTED_APPLICATION",
    }
    notified_q = (
        db.query(Job)
        .join(JobMatch, Job.id == JobMatch.job_id)
        .filter(
            Job.opportunity_status == "MANUAL_APPLICATION_REQUIRED",
            Job.manual_alert_sent_at.is_not(None),
        )
    )
    if not include_samples:
        notified_q = notified_q.filter(Job.is_sample.is_(False))
    already_notified_count = notified_q.count()

    base_q = (
        db.query(Job)
        .join(JobMatch, Job.id == JobMatch.job_id)
        .filter(~Job.opportunity_status.in_(skip_statuses))
        .filter(
            or_(
                Job.opportunity_status != "MANUAL_APPLICATION_REQUIRED",
                Job.manual_alert_sent_at.is_(None),
            )
        )
    )
    if not include_samples:
        base_q = base_q.filter(Job.is_sample.is_(False))
    low_score_count = base_q.filter(JobMatch.overall_score <= manual_threshold).count()
    # Pull eligible (> manual_threshold) pool ordered highest match score first, then round-robin across ALL platforms!
    pool = (
        base_q.filter(and_(JobMatch.overall_score > manual_threshold))
        .order_by(desc(JobMatch.overall_score), desc(Job.discovered_at))
        .limit(max(limit * 6, 200))
        .all()
    )
    jobs = _select_jobs_round_robin_by_platform(pool, limit)

    summary: dict[str, Any] = {
        "ok": True,
        "mode": cfg.global_mode,
        "manual_alert_threshold": manual_threshold,
        "auto_apply_threshold": auto_threshold,
        "inspected": len(jobs),
        "platforms_attempted": [],
        "auto_submitted": 0,
        "manual_alerts_sent": 0,
        "blocked_captcha": 0,
        "blocked_login": 0,
        "failed": 0,
        "prepared_only": 0,
        "skipped_low_score": low_score_count,
        "skipped_already_notified": already_notified_count,
        "skipped_daily_cap": 0,
    }
    seen_platforms: set[str] = set()

    for job in jobs:
        if job.platform:
            seen_platforms.add(job.platform)
        match = job.match
        if not match:
            continue
        score = float(match.overall_score or 0.0)

        # Ignore jobs below the user's >50% manual alert threshold
        if score <= manual_threshold:
            summary["skipped_low_score"] += 1
            continue

        resume = (
            db.query(Resume).filter(Resume.id == match.best_resume_id).first()
            if match.best_resume_id
            else (db.query(Resume).filter(Resume.is_default.is_(True)).first() or db.query(Resume).first())
        )
        plat = plat_map.get(job.platform)
        is_manual_platform = (plat is None) or (plat.integration_status == "manual_only")

        # --- Path A: Protected / Manual-Only Platforms (LinkedIn, Indeed, Wellfound, Upwork, Fiverr, Outlier, DataAnnotation, Naukri, etc.) ---
        if is_manual_platform:
            if job.manual_alert_sent_at is not None:
                summary["skipped_already_notified"] += 1
                continue
            await _ensure_prepared_application(db, job, resume, "manual_queue")
            if job.opportunity_status not in {"CAPTCHA_BLOCKED", "LOGIN_REQUIRED", "APPLICATION_FAILED"}:
                job.opportunity_status = "MANUAL_APPLICATION_REQUIRED"
            plat_name = plat.name if plat else job.platform
            job.failure_reason = (
                job.failure_reason
                or f"{plat_name} requires manual submission (login, CAPTCHA, assessment, paid credits, or Terms of Service restrictions)."
            )
            job.manual_action_required = (
                f"Match score {score}% (> {manual_threshold:g}%). Open the direct application link, "
                f"upload your recommended resume ({resume.label if resume else 'attach resume'}), review the drafted cover letter/proposal in AutoWork AI Tracker, and submit manually."
            )
            job.manual_alert_sent_at = datetime.now(timezone.utc)
            db.commit()
            notify_manual_application_required(
                db, job, match, resume,
                why_not_auto=job.failure_reason,
                exact_action=job.manual_action_required,
            )
            summary["manual_alerts_sent"] += 1
            continue

        # --- Path B: Open / Supported Auto-Apply Platforms ---
        can_auto = (
            cfg.global_mode == "autonomous"
            and not match.hard_rejected
            and (match.authenticity_status == "VERIFIED" or job.platform == "mock_portal")
            and score >= auto_threshold
            and not (job.is_freelance and cfg.require_approval_for_freelance)
        )

        if can_auto:
            if submitted_today >= max_daily:
                summary["skipped_daily_cap"] += 1
                if job.manual_alert_sent_at is None:
                    job.manual_alert_sent_at = datetime.now(timezone.utc)
                    db.commit()
                    notify_manual_application_required(
                        db, job, match, resume,
                        why_not_auto=f"Daily auto-apply limit ({max_daily}/day) reached.",
                        exact_action="Apply manually via direct link or wait for tomorrow's autonomous cycle.",
                    )
                    summary["manual_alerts_sent"] += 1
                continue

            app_rec = await _ensure_prepared_application(db, job, resume, "autonomous")
            target_url = job.direct_application_url or job.source_url or ""
            if target_url.startswith("/"):
                target_url = f"http://127.0.0.1:8000{target_url}"
            if not target_url:
                job.opportunity_status = "UNSUPPORTED_APPLICATION"
                job.failure_reason = "No direct application URL available."
                job.manual_action_required = "Locate the employer vacancy page and submit manually."
                job.manual_alert_sent_at = datetime.now(timezone.utc)
                db.commit()
                notify_manual_application_required(db, job, match, resume, job.failure_reason, job.manual_action_required)
                summary["manual_alerts_sent"] += 1
                continue

            job.opportunity_status = "APPLICATION_IN_PROGRESS"
            db.commit()
            res = await run_application_automation(db, app_rec, target_url, allow_submit=True)
            if res.get("submitted"):
                submitted_today += 1
                summary["auto_submitted"] += 1
                notify_application_submitted(
                    db,
                    job_title=job.title,
                    company=job.company,
                    platform=job.platform,
                    resume_label=resume.label if resume else "",
                    apply_url=target_url,
                    external_reference=res.get("external_reference") or "",
                    method="Autonomous Playwright (verified confirmation)",
                )
            else:
                ost = res.get("opportunity_status") or job.opportunity_status
                if ost == "CAPTCHA_BLOCKED":
                    summary["blocked_captcha"] += 1
                elif ost == "LOGIN_REQUIRED":
                    summary["blocked_login"] += 1
                else:
                    summary["failed"] += 1
                if job.manual_alert_sent_at is None:
                    job.manual_alert_sent_at = datetime.now(timezone.utc)
                    db.commit()
                    notify_manual_application_required(
                        db, job, match, resume,
                        why_not_auto=res.get("reason") or " | ".join(res.get("blocked_reasons") or []) or "Could not complete automated submission.",
                        exact_action=res.get("manual_action_required") or "Open the direct application URL and submit manually.",
                    )
                    summary["manual_alerts_sent"] += 1
            continue

        # --- Path C: Open Platform, Below Auto-Apply Score or in Preparation Mode (still alert if >50%!) ---
        await _ensure_prepared_application(db, job, resume, cfg.global_mode)
        summary["prepared_only"] += 1
        if job.manual_alert_sent_at is None:
            job.manual_alert_sent_at = datetime.now(timezone.utc)
            db.commit()
            reason = (
                f"Mode is '{cfg.global_mode}' (switch to 'autonomous' to enable auto-submit)."
                if cfg.global_mode != "autonomous"
                else f"Match score {score}% is above {manual_threshold:g}% alert threshold but below auto-apply threshold ({auto_threshold:g}%) or requires verification."
            )
            notify_manual_application_required(
                db, job, match, resume,
                why_not_auto=reason,
                exact_action="Review the drafted application in AutoWork AI Tracker and apply via the direct link if suitable.",
            )
            summary["manual_alerts_sent"] += 1

    summary["platforms_attempted"] = sorted(seen_platforms)
    log_activity(
        db, "autonomous", "cycle_complete",
        f"Hybrid autonomous cycle across {len(seen_platforms)} platform(s) "
        f"({', '.join(summary['platforms_attempted']) or 'none'}): "
        f"{summary['auto_submitted']} auto-submitted, "
        f"{summary['manual_alerts_sent']} manual alert(s) emailed, "
        f"{summary['blocked_captcha']} CAPTCHA, {summary['blocked_login']} login, {summary['failed']} failed.",
        metadata=summary,
    )
    return summary
