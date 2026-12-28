"""Discovery orchestration: runs platform adapters, deduplicates, checks prompt injection, matches resumes."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.logging import log_activity, logger
from app.core.security import sha256_bytes
from app.models.models import (
    Application,
    AutomationSettings,
    Job,
    PlatformIntegration,
    Resume,
    ResumeProfile,
)
from app.services.discovery.adapters import get_adapter
from app.services.discovery.base import DiscoveredJob
from app.services.discovery.sample_fixtures import SAMPLE_JOBS, SAMPLE_RESUMES
from app.services.duplicate_detector import compute_job_content_hash, find_duplicate_job
from app.services.matching_engine import evaluate_job_match, rematch_all_jobs
from app.services.notification_service import (
    create_notification,
    notify_issue,
    notify_manual_application_required,
)
from app.services.resume_intelligence import detect_and_persist_conflicts
from app.services.resume_parser import parse_resume_deterministic
from app.core.config import get_settings
from pathlib import Path


def _persist_discovered_job(db: Session, item: DiscoveredJob) -> tuple[Optional[Job], bool, bool]:
    """Sanitize, deduplicate, save a DiscoveredJob, and evaluate match. Returns (job, is_new, is_dup)."""
    clean, injection_flagged = item.sanitize()
    existing_ext = (
        db.query(Job)
        .filter(Job.platform == clean.platform, Job.external_id == clean.external_id)
        .first()
    )
    if existing_ext:
        return existing_ext, False, True

    dup = find_duplicate_job(db, clean.company, clean.title, clean.source_url)
    chash = compute_job_content_hash(clean.company, clean.title, clean.source_url)
    job = Job(
        platform=clean.platform,
        external_id=clean.external_id,
        content_hash=chash,
        duplicate_of_id=dup.id if dup else None,
        source_url=clean.source_url,
        direct_application_url=clean.source_url,
        company=clean.company,
        title=clean.title,
        description=clean.description,
        employment_type=clean.employment_type,
        is_freelance=clean.is_freelance,
        category=clean.category,
        opportunity_status="AUTHENTICITY_CHECK_PENDING",
        remote_status="unknown",
        location_raw=clean.location_raw,
        salary_min=clean.salary_min,
        salary_max=clean.salary_max,
        salary_currency=clean.salary_currency,
        salary_raw=clean.salary_raw,
        budget_raw=clean.budget_raw,
        skills_required=clean.skills_required,
        education_required=clean.education_required,
        seniority=clean.seniority,
        language_required=clean.language_required,
        posted_at=clean.posted_at,
        expires_at=clean.expires_at,
        is_sample=clean.is_sample,
        injection_warning=injection_flagged,
        raw_payload=clean.raw_payload,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    match = evaluate_job_match(db, job)
    if injection_flagged:
        log_activity(
            db, "security", "prompt_injection_flagged",
            f"Suspicious instruction text flagged in job '{job.title}' ({job.platform}). Treated strictly as data.",
            level="WARNING",
            metadata={"job_id": job.id},
        )
    if not clean.is_sample:
        rec_resume = db.query(Resume).filter(Resume.id == match.best_resume_id).first() if match.best_resume_id else None
        if job.opportunity_status == "SUSPICIOUS":
            notify_issue(
                db,
                title=f"Suspicious Listing Flagged: {job.title} @ {job.company}",
                details=f"Authenticity score: {match.authenticity_score}%. Red flags: {job.failure_reason}\nURL: {job.source_url}",
                category="suspicious_listing",
                link="/jobs",
            )
        elif match.category == "excellent" and job.opportunity_status in {
            "MANUAL_APPLICATION_REQUIRED", "UNSUPPORTED_APPLICATION", "CAPTCHA_BLOCKED", "LOGIN_REQUIRED"
        }:
            notify_manual_application_required(
                db, job, match, rec_resume,
                why_not_auto=job.failure_reason or f"Platform '{job.platform}' requires manual submission.",
                exact_action=job.manual_action_required or "Open the direct application URL and submit your recommended resume.",
            )
        elif match.category == "excellent":
            create_notification(
                db,
                title=f"Excellent-Match Remote Opportunity ({match.overall_score}% | Auth {match.authenticity_score}%)",
                message=f"{job.title} at {job.company} ({job.location_raw})\nApply Link: {job.direct_application_url or job.source_url}\nNote: Match score is resume-to-JD fit, not hiring probability.",
                category="high_match",
                severity="success",
                link="/matching",
                also_email=True,
            )
    return job, True, dup is not None


async def run_discovery_cycle(
    db: Session,
    platform_slugs: Optional[list[str]] = None,
    query: str = "",
    limit_per_platform: int = 15,
) -> dict[str, Any]:
    """Run permitted discovery adapters for enabled platforms with live status recording."""
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    if cfg and cfg.emergency_stop:
        return {"ok": False, "error": "Emergency STOP is active. Discovery aborted.", "platforms": {}}

    q = db.query(PlatformIntegration).filter(
        (PlatformIntegration.enabled.is_(True))
        | (PlatformIntegration.integration_status.in_(["working_api", "working_rss"]))
    )
    if platform_slugs:
        q = db.query(PlatformIntegration).filter(PlatformIntegration.slug.in_(platform_slugs))
    platforms = q.all()

    summary: dict[str, Any] = {"new_jobs": 0, "duplicates": 0, "errors": [], "platforms": {}}
    for plat in platforms:
        if plat.slug == "mock_portal":
            continue
        adapter = get_adapter(plat.slug)
        if not adapter:
            plat.last_sync_status = "manual_only"
            plat.last_error = "No automated public API/RSS adapter; use manual import."
            db.commit()
            summary["platforms"][plat.slug] = {"status": "manual_only", "new": 0}
            continue
        try:
            settings = get_settings()
            if settings.RESPECT_ROBOTS_TXT and not await adapter.check_robots_allowed(plat.base_url):
                plat.last_sync_status = "blocked_robots"
                plat.last_error = "Discovery paused: robots.txt disallows automated access."
                db.commit()
                summary["platforms"][plat.slug] = {"status": "blocked_robots", "new": 0}
                continue

            discovered = await adapter.discover(query=query, limit=limit_per_platform)
            added = 0
            dups = 0
            for djob in discovered:
                _, is_new, is_dup = _persist_discovered_job(db, djob)
                if is_new:
                    added += 1
                    summary["new_jobs"] += 1
                if is_dup:
                    dups += 1
                    summary["duplicates"] += 1
            plat.last_sync_at = datetime.now(timezone.utc)
            plat.last_sync_status = "ok"
            plat.last_sync_count = added
            plat.last_error = ""
            db.commit()
            summary["platforms"][plat.slug] = {"status": "ok", "fetched": len(discovered), "new": added, "duplicates": dups}
        except Exception as exc:
            logger.warning("Discovery failed for %s: %s", plat.slug, exc)
            plat.last_sync_at = datetime.now(timezone.utc)
            plat.last_sync_status = "error"
            plat.last_error = str(exc)[:500]
            db.commit()
            summary["errors"].append(f"{plat.name}: {exc}")
            summary["platforms"][plat.slug] = {"status": "error", "error": str(exc)}

    if cfg:
        cfg.last_successful_run_at = datetime.now(timezone.utc)
        db.commit()

    log_activity(
        db, "discovery", "cycle_complete",
        f"Discovery finished: {summary['new_jobs']} new, {summary['duplicates']} duplicates, {len(summary['errors'])} error(s).",
        level="WARNING" if summary["errors"] else "INFO",
        metadata=summary,
    )
    if summary["errors"]:
        notify_issue(
            db,
            title=f"Job Discovery Error ({len(summary['errors'])} platform(s) failed)",
            details="\n".join(f"- {e}" for e in summary["errors"]),
            category="discovery_error",
            link="/platforms",
        )
    return {"ok": True, **summary}


def seed_fictional_demo_data(db: Session) -> dict[str, Any]:
    """
    Seed clearly-labeled FICTIONAL sample resumes and mock job listings for safe E2E demonstration.
    Never mixes fictional data with real listings without `is_sample=True` flags.
    """
    settings = get_settings()
    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)

    resumes_added = 0
    for idx, sr in enumerate(SAMPLE_RESUMES):
        existing = db.query(Resume).filter(Resume.label == sr["label"]).first()
        if existing:
            continue
        raw_bytes = sr["text"].encode("utf-8")
        stored_name = f"sample_{idx + 1}_{sr['filename']}"
        fpath = upload_dir / stored_name
        fpath.write_bytes(raw_bytes)
        parsed = parse_resume_deterministic(sr["text"], sr["label"])
        r = Resume(
            label=sr["label"],
            original_filename=sr["filename"],
            stored_filename=stored_name,
            file_path=str(fpath),
            file_ext=".txt",
            file_hash=sha256_bytes(raw_bytes),
            file_size_bytes=len(raw_bytes),
            raw_text=sr["text"],
            career_track=parsed["career_track"],
            is_default=(idx == 0 and db.query(Resume).count() == 0),
            is_sample=True,
            extraction_status="extracted",
            extraction_method="deterministic",
        )
        db.add(r)
        db.commit()
        db.refresh(r)

        prof = ResumeProfile(
            resume_id=r.id,
            full_name=parsed["full_name"],
            headline=parsed["headline"],
            summary=parsed["summary"],
            email=parsed["email"],
            phone=parsed["phone"],
            location=parsed["location"],
            linkedin_url=parsed["linkedin_url"],
            github_url=parsed["github_url"],
            skills=parsed["skills"],
            experience=parsed["experience"],
            education=parsed["education"],
            projects=parsed["projects"],
            certifications=parsed["certifications"],
            achievements=parsed["achievements"],
            languages=parsed["languages"],
            total_experience_years=parsed["total_experience_years"],
            seniority_level=parsed["seniority_level"],
            career_track=parsed["career_track"],
            remote_categories=parsed["remote_categories"],
            freelance_services=parsed["freelance_services"],
            skill_recommendations=parsed["skill_recommendations"],
        )
        db.add(prof)
        db.commit()
        resumes_added += 1

    conflicts = detect_and_persist_conflicts(db)

    jobs_added = 0
    for sj in SAMPLE_JOBS:
        dj = DiscoveredJob(
            platform=sj["platform"],
            external_id=sj["external_id"],
            source_url=sj["source_url"],
            company=sj["company"],
            title=sj["title"],
            description=sj["description"],
            location_raw=sj["location_raw"],
            employment_type=sj["employment_type"],
            is_freelance=sj.get("is_freelance", False),
            category=sj.get("category", "General"),
            salary_min=sj.get("salary_min"),
            salary_max=sj.get("salary_max"),
            salary_currency=sj.get("salary_currency", "USD"),
            salary_raw=sj.get("salary_raw", ""),
            budget_raw=sj.get("budget_raw", ""),
            skills_required=sj.get("skills_required", []),
            education_required=sj.get("education_required", ""),
            seniority=sj.get("seniority", "unknown"),
            is_sample=True,
        )
        _, is_new, _ = _persist_discovered_job(db, dj)
        if is_new:
            jobs_added += 1

    match_counts = rematch_all_jobs(db)

    log_activity(
        db, "demo", "seed_fictional_data",
        f"Loaded {resumes_added} fictional sample resume(s), {jobs_added} mock job(s), {len(conflicts)} conflict(s) flagged.",
        metadata={"resumes_added": resumes_added, "jobs_added": jobs_added, "conflicts": len(conflicts)},
    )
    return {
        "resumes_added": resumes_added,
        "jobs_added": jobs_added,
        "conflicts_detected": len(conflicts),
        "match_summary": match_counts,
        "note": "All seeded items are clearly labeled FICTIONAL SAMPLE data for testing.",
    }
