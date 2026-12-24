"""Jobs, freelance projects, discovery, matching, sample demo seeding, and safe mock portal routes."""
from __future__ import annotations

import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.models import Job, JobMatch, PlatformIntegration, Resume, User
from app.schemas.schemas import ManualJobImport
from app.services.authenticity import OPPORTUNITY_STATUSES
from app.services.discovery.base import DiscoveredJob
from app.services.discovery.registry import PLATFORM_CATALOG
from app.services.discovery.service import (
    _persist_discovered_job,
    run_discovery_cycle,
    seed_fictional_demo_data,
)
from app.services.matching_engine import evaluate_job_match, rematch_all_jobs
from app.services.skills_taxonomy import extract_skills_from_text

router = APIRouter(tags=["Jobs & Discovery"])


_CATALOG_URLS = {p["slug"]: p["base_url"] for p in PLATFORM_CATALOG}


def _resolve_apply_url(job: Job) -> str:
    """Return the direct job posting URL if present, otherwise the platform's directory URL."""
    if job.source_url and (job.source_url.startswith("http://") or job.source_url.startswith("https://") or job.source_url.startswith("/")):
        return job.source_url
    return _CATALOG_URLS.get(job.platform, "")


def _serialize_job(job: Job) -> dict[str, Any]:
    m = job.match
    best_resume_label = ""
    if m and m.best_resume_id and m.best_resume:
        best_resume_label = m.best_resume.label
    apply_url = _resolve_apply_url(job)
    return {
        "id": job.id,
        "platform": job.platform,
        "external_id": job.external_id,
        "source_url": job.source_url,
        "direct_application_url": job.direct_application_url or apply_url,
        "apply_url": apply_url,
        "platform_url": _CATALOG_URLS.get(job.platform, ""),
        "company": job.company,
        "title": job.title,
        "description": job.description,
        "employment_type": job.employment_type,
        "is_freelance": job.is_freelance,
        "category": job.category,
        "opportunity_status": job.opportunity_status or "DISCOVERED",
        "remote_status": job.remote_status,
        "location_raw": job.location_raw,
        "india_eligible": job.india_eligible,
        "eligibility_tier": job.eligibility_tier,
        "eligibility_reason": job.eligibility_reason,
        "eligibility_flagged_for_review": bool(job.eligibility_flagged_for_review),
        "countries_eligible": job.countries_eligible or [],
        "geographic_restrictions": job.geographic_restrictions or [],
        "timezone_requirements": job.timezone_requirements or "",
        "work_auth_requirements": job.work_auth_requirements or "",
        "manual_action_required": job.manual_action_required or "",
        "failure_reason": job.failure_reason or "",
        "deadline_at": job.deadline_at.isoformat() if job.deadline_at else None,
        "salary_min": job.salary_min,
        "salary_max": job.salary_max,
        "salary_currency": job.salary_currency,
        "salary_raw": job.salary_raw,
        "budget_raw": job.budget_raw,
        "skills_required": job.skills_required or [],
        "education_required": job.education_required,
        "seniority": job.seniority,
        "is_expired": job.is_expired,
        "is_sample": job.is_sample,
        "duplicate_of_id": job.duplicate_of_id,
        "injection_warning": job.injection_warning,
        "discovered_at": job.discovered_at.isoformat() if job.discovered_at else None,
        "posted_at": job.posted_at.isoformat() if job.posted_at else None,
        "match": {
            "overall_score": m.overall_score,
            "category": m.category,
            "match_score_note": "Fit score measuring resume-to-JD alignment — NOT a probability of getting hired.",
            "authenticity_score": m.authenticity_score if m.authenticity_score is not None else 50.0,
            "authenticity_status": m.authenticity_status or "AUTHENTICITY_CHECK_PENDING",
            "authenticity_breakdown": m.authenticity_breakdown or {},
            "authenticity_reasons": m.authenticity_reasons or [],
            "hard_rejected": m.hard_rejected,
            "rejection_reasons": m.rejection_reasons or [],
            "best_resume_id": m.best_resume_id,
            "best_resume_label": best_resume_label,
            "score_breakdown": m.score_breakdown or {},
            "resume_scores": m.resume_scores or [],
            "matched_skills": m.matched_skills or [],
            "missing_skills": m.missing_skills or [],
            "relevant_experience": m.relevant_experience or [],
            "reasons": m.reasons or [],
            "recommended_strategy": m.recommended_strategy,
        } if m else None,
    }


@router.get("/api/jobs/lifecycle/summary")
def jobs_lifecycle_summary(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    counts = {st: db.query(Job).filter(Job.opportunity_status == st).count() for st in OPPORTUNITY_STATUSES}
    counts["TOTAL_PRESERVED"] = db.query(Job).count()
    return {"statuses": OPPORTUNITY_STATUSES, "counts": counts}


@router.get("/api/jobs")
def list_jobs(
    q: str = "",
    platform: str = "",
    category: str = "",
    opportunity_status: str = "",
    manual_queue_only: bool = False,
    employment_type: str = "",
    is_freelance: Optional[bool] = None,
    india_only: bool = False,
    remote_only: bool = False,
    hide_rejected: bool = False,
    hide_sample: bool = False,
    sort: str = Query("score_desc", pattern="^(score_desc|score_asc|newest|company)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(Job).outerjoin(JobMatch, Job.id == JobMatch.job_id)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Job.title.ilike(like), Job.company.ilike(like), Job.description.ilike(like)))
    if platform:
        query = query.filter(Job.platform == platform)
    if opportunity_status:
        query = query.filter(Job.opportunity_status == opportunity_status)
    if manual_queue_only:
        query = query.filter(Job.opportunity_status.in_([
            "MANUAL_APPLICATION_REQUIRED", "CAPTCHA_BLOCKED", "LOGIN_REQUIRED",
            "UNSUPPORTED_APPLICATION", "RESUME_READY", "ADDITIONAL_VERIFICATION_REQUIRED",
        ]))
    if employment_type:
        query = query.filter(Job.employment_type == employment_type)
    if is_freelance is not None:
        query = query.filter(Job.is_freelance.is_(is_freelance))
    if india_only:
        query = query.filter(Job.india_eligible.is_(True))
    if remote_only:
        query = query.filter(Job.remote_status == "remote")
    if hide_sample:
        query = query.filter(Job.is_sample.is_(False))
    if category:
        query = query.filter(JobMatch.category == category)
    if hide_rejected:
        query = query.filter(JobMatch.hard_rejected.is_(False))

    if sort == "score_desc":
        query = query.order_by(desc(JobMatch.overall_score), desc(Job.discovered_at))
    elif sort == "score_asc":
        query = query.order_by(JobMatch.overall_score.asc())
    elif sort == "company":
        query = query.order_by(Job.company.asc())
    else:
        query = query.order_by(desc(Job.discovered_at))

    total = query.count()
    items = query.offset((page - 1) * page_size).limit(page_size).all()
    return {
        "items": [_serialize_job(j) for j in items],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
    }


@router.get("/api/jobs/{job_id}")
def get_job(
    job_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return _serialize_job(job)


@router.post("/api/jobs/import")
def import_job_manually(
    body: ManualJobImport,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    skills = body.skills_required or extract_skills_from_text(f"{body.title}\n{body.description}")
    dj = DiscoveredJob(
        platform=body.platform or "manual_import",
        external_id=f"manual-{uuid.uuid4().hex[:12]}",
        source_url=body.source_url,
        company=body.company,
        title=body.title,
        description=body.description,
        location_raw=body.location_raw,
        employment_type=body.employment_type,
        is_freelance=body.is_freelance or body.employment_type == "freelance",
        salary_raw=body.salary_raw,
        budget_raw=body.budget_raw,
        skills_required=skills,
        education_required=body.education_required,
        seniority=body.seniority,
        language_required=body.language_required,
        is_sample=body.is_sample,
    )
    job, is_new, is_dup = _persist_discovered_job(db, dj)
    return {"job": _serialize_job(job), "is_new": is_new, "duplicate_detected": is_dup}


@router.post("/api/jobs/discover")
async def trigger_discovery(
    payload: dict[str, Any] = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    data = payload or {}
    return await run_discovery_cycle(
        db,
        platform_slugs=data.get("platforms"),
        query=str(data.get("query", "")),
        limit_per_platform=min(50, max(1, int(data.get("limit", 15)))),
    )


@router.post("/api/jobs/rematch")
def trigger_rematch(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return rematch_all_jobs(db)


@router.post("/api/demo/seed")
def seed_demo(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return seed_fictional_demo_data(db)


@router.delete("/api/jobs/{job_id}")
def delete_job(
    job_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    db.delete(job)
    db.commit()
    return {"ok": True, "deleted_id": job_id}


# --- Safe Local Mock Job Portal (for automated Playwright E2E form filling tests) ---
@router.get("/api/mock-portal/jobs/{external_id}", response_class=HTMLResponse)
def mock_portal_form(external_id: str, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.external_id == external_id).first()
    title = job.title if job else f"Sample Remote Role ({external_id})"
    company = job.company if job else "Sample Corp [FICTIONAL]"
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>TEST MOCK PORTAL — {title}</title>
<style>body{{font-family:system-ui;background:#0f172a;color:#e2e8f0;max-width:680px;margin:40px auto;padding:24px;}}
.card{{background:#1e293b;border-radius:12px;padding:24px;border:1px solid #334155;}}
label{{display:block;margin-top:14px;font-size:14px;color:#cbd5e1;}}
input,textarea{{width:100%;padding:10px;border-radius:8px;border:1px solid #475569;background:#0f172a;color:#f8fafc;box-sizing:border-box;margin-top:4px;}}
button{{margin-top:18px;padding:12px 24px;border:none;border-radius:8px;background:#6366f1;color:white;font-weight:600;cursor:pointer;}}
.badge{{display:inline-block;padding:4px 10px;border-radius:99px;background:#f59e0b33;color:#fbbf24;font-size:12px;margin-bottom:10px;}}</style>
</head>
<body><div class="card">
<span class="badge">FICTIONAL MOCK TEST PORTAL — NO REAL APPLICATION</span>
<h1>{title}</h1><p>{company} · 100% Remote (India Eligible)</p>
<form method="post" action="/api/mock-portal/jobs/{external_id}/submit" enctype="multipart/form-data">
  <label for="full_name">Full Name</label><input id="full_name" name="full_name" type="text" required />
  <label for="email">Email Address</label><input id="email" name="email" type="email" required />
  <label for="phone">Phone Number</label><input id="phone" name="phone" type="text" />
  <label for="location">Location / Country</label><input id="location" name="location" type="text" />
  <label for="linkedin">LinkedIn URL</label><input id="linkedin" name="linkedin" type="text" />
  <label for="github">GitHub URL</label><input id="github" name="github" type="text" />
  <label for="experience_years">Years of Experience</label><input id="experience_years" name="experience_years" type="text" />
  <label for="resume">Upload Resume</label><input id="resume" name="resume" type="file" />
  <label for="cover_letter">Cover Letter / Proposal</label><textarea id="cover_letter" name="cover_letter" rows="6"></textarea>
  <button type="submit">Submit Mock Application</button>
</form></div></body></html>"""


@router.post("/api/mock-portal/jobs/{external_id}/submit", response_class=HTMLResponse)
def mock_portal_submit(external_id: str, full_name: str = Form("Candidate")):
    ref = f"MOCK-{uuid.uuid4().hex[:8].upper()}"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Mock Confirmation</title>
<style>body{{font-family:system-ui;background:#0f172a;color:#e2e8f0;max-width:600px;margin:60px auto;padding:24px;}}
.card{{background:#1e293b;border-radius:12px;padding:32px;border:1px solid #10b981;}}</style></head>
<body><div class="card"><h1>Application Submitted (Mock Test)</h1>
<p>Thank you for applying, {full_name}! Your fictional test submission for <b>{external_id}</b> was received.</p>
<p>Confirmation Reference: <strong>{ref}</strong></p></div></body></html>"""
