"""Application Tracker, Document Generation (Cover Letter / Proposal / Q&A), and Playwright Automation routes."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.logging import log_activity
from app.models.models import Application, AutomationSettings, Job, Resume, User
from app.schemas.schemas import ApplicationCreate, ApplicationUpdate, GenerateDocRequest
from app.services.browser_automation import run_application_automation
from app.services.discovery.registry import PLATFORM_CATALOG
from app.services.document_generator import (
    answer_application_questions,
    generate_cover_letter,
    generate_freelance_proposal,
)
from app.services.duplicate_detector import has_duplicate_application
from app.services.notification_service import (
    create_notification,
    notify_application_submitted,
    notify_issue,
    notify_manual_application_required,
)

router = APIRouter(prefix="/api", tags=["Applications & Documents"])

VALID_STATUSES = {
    "discovered", "analysed", "eligible", "rejected", "prepared",
    "awaiting_approval", "submitted", "application_failed", "interview",
    "assessment", "offer", "rejected_by_employer", "withdrawn",
}


_CATALOG_URLS = {p["slug"]: p["base_url"] for p in PLATFORM_CATALOG}


def _serialize_app(a: Application) -> dict[str, Any]:
    job = a.job
    apply_url = ""
    if job:
        apply_url = job.source_url if job.source_url else _CATALOG_URLS.get(job.platform, "")
    return {
        "id": a.id,
        "job_id": a.job_id,
        "resume_id": a.resume_id,
        "resume_label": a.resume.label if a.resume else "",
        "status": a.status,
        "mode_used": a.mode_used,
        "cover_letter": a.cover_letter,
        "proposal_intro": a.proposal_intro,
        "proposal_text": a.proposal_text,
        "rate_recommendation": a.rate_recommendation,
        "answered_questions": a.answered_questions or {},
        "form_snapshot": a.form_snapshot or {},
        "screenshot_path": a.screenshot_path,
        "blocked_reason": a.blocked_reason,
        "verified_submission": a.verified_submission,
        "verification_evidence": a.verification_evidence,
        "external_reference": a.external_reference,
        "recruiter_contact": a.recruiter_contact,
        "notes": a.notes,
        "follow_up_date": a.follow_up_date.isoformat() if a.follow_up_date else None,
        "applied_at": a.applied_at.isoformat() if a.applied_at else None,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "updated_at": a.updated_at.isoformat() if a.updated_at else None,
        "job": {
            "id": job.id,
            "platform": job.platform,
            "company": job.company,
            "title": job.title,
            "source_url": job.source_url,
            "apply_url": apply_url,
            "platform_url": _CATALOG_URLS.get(job.platform, ""),
            "location_raw": job.location_raw,
            "salary_raw": job.salary_raw or job.budget_raw,
            "is_freelance": job.is_freelance,
            "is_sample": job.is_sample,
            "match_score": job.match.overall_score if job.match else 0.0,
            "match_category": job.match.category if job.match else "unknown",
            "opportunity_status": job.opportunity_status or "DISCOVERED",
            "failure_reason": job.failure_reason or "",
        } if job else None,
    }


@router.get("/applications/autonomous-history")
def get_autonomous_history(
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Dedicated history of autonomous application attempts, verified submissions, and blockers."""
    rows = (
        db.query(Application)
        .join(Job, Application.job_id == Job.id)
        .filter(Application.mode_used == "autonomous")
        .order_by(desc(Application.updated_at))
        .limit(limit)
        .all()
    )
    auto_submitted = sum(1 for a in rows if a.status == "submitted" and a.verified_submission)
    submitted_any = sum(1 for a in rows if a.status == "submitted")
    captcha_blocked = sum(1 for a in rows if a.job and a.job.opportunity_status == "CAPTCHA_BLOCKED")
    login_required = sum(1 for a in rows if a.job and a.job.opportunity_status == "LOGIN_REQUIRED")
    unsupported = sum(1 for a in rows if a.job and a.job.opportunity_status == "UNSUPPORTED_APPLICATION")
    failed = sum(1 for a in rows if a.status == "application_failed" or (a.job and a.job.opportunity_status == "APPLICATION_FAILED"))
    awaiting = sum(1 for a in rows if a.status in ("prepared", "awaiting_approval"))

    return {
        "summary": {
            "total_auto_attempted": len(rows),
            "auto_submitted_verified": auto_submitted,
            "auto_submitted_total": submitted_any,
            "captcha_blocked": captcha_blocked,
            "login_required": login_required,
            "unsupported": unsupported,
            "failed": failed,
            "awaiting_or_prepared": awaiting,
        },
        "items": [_serialize_app(a) for a in rows],
    }


@router.get("/applications")
def list_applications(
    status: str = "",
    mode_used: str = "",
    q: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(Application).join(Job, Application.job_id == Job.id)
    if status:
        query = query.filter(Application.status == status)
    if mode_used:
        query = query.filter(Application.mode_used == mode_used)
    if q:
        like = f"%{q}%"
        query = query.filter((Job.title.ilike(like)) | (Job.company.ilike(like)) | (Job.platform.ilike(like)))
    total = query.count()
    items = query.order_by(desc(Application.updated_at)).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [_serialize_app(a) for a in items], "total": total, "page": page, "page_size": page_size}


@router.post("/applications")
async def create_or_prepare_application(
    body: ApplicationCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    job = db.query(Job).filter(Job.id == body.job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.match and job.match.hard_rejected:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot apply — job hard-rejected: {'; '.join(job.match.rejection_reasons or [])}",
        )
    dup = has_duplicate_application(db, job.id)
    if dup:
        raise HTTPException(status_code=409, detail=f"Duplicate application prevented (existing #{dup.id} status={dup.status}).")

    existing = db.query(Application).filter(Application.job_id == job.id).first()
    if existing:
        return _serialize_app(existing)

    resume_id = body.resume_id or (job.match.best_resume_id if job.match else None)
    if not resume_id:
        default_r = db.query(Resume).filter(Resume.is_default.is_(True)).first() or db.query(Resume).first()
        resume_id = default_r.id if default_r else None
    resume = db.query(Resume).filter(Resume.id == resume_id).first() if resume_id else None

    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    app_rec = Application(
        job_id=job.id,
        resume_id=resume.id if resume else None,
        status="prepared",
        mode_used=cfg.global_mode if cfg else "preparation",
        notes=body.notes,
    )
    if resume and (not cfg or cfg.auto_generate_cover_letter):
        if job.is_freelance:
            prop = await generate_freelance_proposal(db, job, resume)
            app_rec.proposal_intro = prop["introduction"]
            app_rec.proposal_text = prop["proposal"]
            app_rec.rate_recommendation = prop["rate_recommendation"]
        else:
            cl = await generate_cover_letter(db, job, resume)
            app_rec.cover_letter = cl["cover_letter"]
    db.add(app_rec)
    db.commit()
    db.refresh(app_rec)
    log_activity(db, "applications", "prepared", f"Prepared application #{app_rec.id} for '{job.title}' ({job.company}).")
    return _serialize_app(app_rec)


@router.patch("/applications/{app_id}")
def update_application(
    app_id: int,
    body: ApplicationUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    a = db.query(Application).filter(Application.id == app_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found.")
    previous_status = a.status
    updates = body.model_dump(exclude_unset=True)
    if "status" in updates:
        new_status = updates["status"]
        if new_status not in VALID_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status '{new_status}'.")
        if new_status == "submitted" and not a.applied_at:
            a.applied_at = datetime.now(timezone.utc)
    for k, v in updates.items():
        setattr(a, k, v)
    db.commit()
    db.refresh(a)

    # Fire in-app + email notifications on meaningful status transitions
    if "status" in updates and updates["status"] != previous_status:
        new_status = updates["status"]
        apply_url = a.job.source_url if (a.job and a.job.source_url) else _CATALOG_URLS.get(a.job.platform if a.job else "", "")
        if new_status == "submitted":
            if a.job:
                a.job.opportunity_status = "SUCCESSFULLY_SUBMITTED"
                a.job.failure_reason = ""
                a.job.manual_action_required = ""
                db.commit()
            notify_application_submitted(
                db,
                job_title=a.job.title if a.job else "Unknown role",
                company=a.job.company if a.job else "Unknown company",
                platform=a.job.platform if a.job else "unknown",
                resume_label=a.resume.label if a.resume else "",
                apply_url=apply_url,
                external_reference=a.external_reference or "",
                method="verified" if a.verified_submission else "manual tracker update",
            )
        elif new_status == "application_failed":
            notify_issue(
                db,
                title=f"Application Failed: {a.job.title if a.job else 'Unknown'}",
                details=f"{a.job.company if a.job else ''} ({a.job.platform if a.job else ''}): {a.blocked_reason or 'Marked as failed in tracker.'}",
                category="application_failed",
                link="/tracker",
            )
        elif new_status == "awaiting_approval":
            create_notification(
                db,
                title=f"Action Needed: {a.job.title if a.job else 'Application'}",
                message=f"{a.job.company if a.job else ''} is awaiting your review/approval. {a.blocked_reason or ''}".strip(),
                category="approval_needed",
                severity="warning",
                link="/tracker",
                also_email=True,
            )
        elif new_status in ("interview", "assessment", "offer"):
            create_notification(
                db,
                title=f"Application Update: {new_status.title()}",
                message=f"{a.job.title} at {a.job.company} moved to '{new_status}'.",
                category="application_update",
                severity="success",
                link="/tracker",
                also_email=True,
            )
    return _serialize_app(a)


@router.delete("/applications/{app_id}")
def delete_application(
    app_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    a = db.query(Application).filter(Application.id == app_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found.")
    db.delete(a)
    db.commit()
    return {"ok": True, "deleted_id": app_id}


@router.post("/documents/generate")
async def generate_document(
    body: GenerateDocRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    job = db.query(Job).filter(Job.id == body.job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    resume_id = body.resume_id or (job.match.best_resume_id if job.match else None)
    resume = db.query(Resume).filter(Resume.id == resume_id).first() if resume_id else db.query(Resume).first()
    if not resume:
        raise HTTPException(status_code=400, detail="Upload a resume before generating application documents.")

    if body.doc_type == "proposal":
        result = await generate_freelance_proposal(db, job, resume, body.custom_instructions)
    elif body.doc_type == "qa_answer":
        result = await answer_application_questions(db, job, resume, body.questions)
    else:
        result = await generate_cover_letter(db, job, resume, body.custom_instructions)
    return {"job_id": job.id, "resume_id": resume.id, "resume_label": resume.label, "doc_type": body.doc_type, **result}


@router.post("/applications/{app_id}/automate")
async def automate_application_form(
    app_id: int,
    payload: dict[str, Any] = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    a = db.query(Application).filter(Application.id == app_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Application not found.")
    data = payload or {}
    target_url = str(data.get("target_url") or a.job.source_url or "")
    if not target_url:
        raise HTTPException(status_code=400, detail="No target URL provided for browser automation.")
    if target_url.startswith("/"):
        target_url = f"http://127.0.0.1:8000{target_url}"
    allow_submit = bool(data.get("allow_submit", False))
    res = await run_application_automation(db, a, target_url, allow_submit=allow_submit)
    apply_url = a.job.source_url if (a.job and a.job.source_url) else _CATALOG_URLS.get(a.job.platform if a.job else "", "")
    if res.get("submitted"):
        notify_application_submitted(
            db,
            job_title=a.job.title,
            company=a.job.company,
            platform=a.job.platform,
            resume_label=a.resume.label if a.resume else "",
            apply_url=apply_url,
            external_reference=res.get("external_reference") or "",
            method="Playwright automated (verified confirmation)",
        )
    elif res.get("status") == "awaiting_approval":
        reason_text = " | ".join(res.get("blocked_reasons") or []) or res.get("reason") or "Prepared and awaiting your review."
        notify_manual_application_required(
            db, a.job, a.job.match, a.resume,
            why_not_auto=reason_text,
            exact_action=res.get("manual_action_required") or "Open the direct application URL and submit manually.",
        )
    elif res.get("status") == "application_failed" or not res.get("ok"):
        err_text = res.get("reason") or " | ".join(res.get("blocked_reasons") or []) or "Unknown Playwright error."
        notify_manual_application_required(
            db, a.job, a.job.match, a.resume,
            why_not_auto=f"Automation failed: {err_text}",
            exact_action="Open the direct application URL and submit manually using the attached recommended resume.",
        )
    return res
