"""Intelligent multi-resume job matching engine with configurable weights and hard eligibility overrides."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.models import AutomationSettings, Job, JobMatch, MasterProfile, PlatformIntegration, Resume, ResumeProfile
from app.services.authenticity import evaluate_opportunity_authenticity
from app.services.duplicate_detector import has_duplicate_application
from app.services.eligibility import evaluate_remote_and_india_eligibility
from app.services.skills_taxonomy import extract_skills_from_text

DEGREE_RANK = {
    "": 0,
    "high school": 1,
    "diploma": 2,
    "associate": 2,
    "bachelor": 3, "b.tech": 3, "btech": 3, "b.e": 3, "b.sc": 3, "bsc": 3, "bca": 3, "bba": 3, "b.com": 3,
    "master": 4, "m.tech": 4, "mtech": 4, "m.sc": 4, "msc": 4, "mca": 4, "mba": 4, "pgdm": 4,
    "phd": 5, "ph.d": 5, "doctorate": 5,
}

SENIORITY_YEARS = {
    "intern": (0, 1),
    "entry": (0, 2),
    "junior": (0, 2.5),
    "mid": (2, 5.5),
    "senior": (4.5, 10),
    "lead": (7, 25),
    "unknown": (0, 25),
}


def _degree_level(text: str) -> int:
    low = (text or "").lower()
    best = 0
    for key, rank in DEGREE_RANK.items():
        if key and key in low:
            best = max(best, rank)
    return best


def _extract_required_years(text: str) -> Optional[float]:
    m = re.search(r"(\d+)\s*\+?\s*(?:to\s*\d+\s*)?years?\s+(?:of\s+)?(?:relevant\s+|professional\s+)?experience", text or "", re.I)
    if m:
        return float(m.group(1))
    return None


def _score_single_resume(
    job: Job,
    resume: Resume,
    profile: ResumeProfile,
    master: Optional[MasterProfile],
    location_score: float,
    weights: dict[str, float],
) -> dict[str, Any]:
    """Compute a transparent, resume-isolated score (never mixes data from other resumes)."""
    job_skills = [s.strip() for s in (job.skills_required or []) if s.strip()]
    if not job_skills:
        job_skills = extract_skills_from_text(f"{job.title}\n{job.description}")
    resume_skills = list(profile.skills or [])
    resume_skills_low = {s.lower() for s in resume_skills}

    # 1. Technical Skills (0..100)
    matched_skills = [s for s in job_skills if s.lower() in resume_skills_low]
    missing_skills = [s for s in job_skills if s.lower() not in resume_skills_low]
    if job_skills:
        skill_score = round((len(matched_skills) / len(job_skills)) * 100.0, 1)
    else:
        # Lexical overlap fallback between title and headline/summary/skills
        title_tokens = set(re.findall(r"[a-z]{3,}", job.title.lower())) - {"the", "and", "for", "with", "remote", "senior", "junior"}
        prof_tokens = set(re.findall(r"[a-z]{3,}", f"{profile.headline} {profile.career_track} {' '.join(resume_skills)}".lower()))
        skill_score = round((len(title_tokens & prof_tokens) / max(1, len(title_tokens))) * 85.0, 1) if title_tokens else 50.0

    # 2. Experience Relevance (0..100)
    years = float(profile.total_experience_years or 0.0)
    req_years = _extract_required_years(job.description)
    if req_years is not None and req_years > 0:
        if years >= req_years:
            exp_year_score = 100.0
        elif years >= req_years * 0.7:
            exp_year_score = 78.0
        elif years >= req_years * 0.4:
            exp_year_score = 52.0
        else:
            exp_year_score = 30.0
    else:
        lo, hi = SENIORITY_YEARS.get((job.seniority or "unknown").lower(), (0, 25))
        if lo <= years <= hi:
            exp_year_score = 92.0
        elif years >= lo:
            exp_year_score = 88.0
        elif years + 1 >= lo:
            exp_year_score = 68.0
        else:
            exp_year_score = 40.0

    # Track / title alignment boost inside experience
    relevant_exp: list[str] = []
    job_tokens = set(re.findall(r"[a-z]{3,}", f"{job.title} {job.category}".lower())) - {"remote", "for", "and", "the", "with", "work"}
    for exp in (profile.experience or []):
        exp_text = f"{exp.get('title', '')} {' '.join(exp.get('highlights') or [])}".lower()
        overlap = sum(1 for t in job_tokens if t in exp_text)
        if overlap >= 1:
            label = f"{exp.get('title', 'Role')} @ {exp.get('company', 'Company')} ({exp.get('duration', 'dates unlisted')})"
            relevant_exp.append(label)
    exp_relevance_bonus = min(15.0, len(relevant_exp) * 7.5)
    # Track match penalty if completely unrelated career domain
    track_tokens = set(re.findall(r"[a-z]{3,}", (profile.career_track or "").lower())) - {"and", "the", "for", "support"}
    if job_tokens and track_tokens and not (job_tokens & track_tokens) and not relevant_exp and skill_score < 25:
        exp_score = round(max(15.0, exp_year_score * 0.45), 1)
    else:
        exp_score = round(min(100.0, exp_year_score * 0.85 + exp_relevance_bonus), 1)

    # 3. Education (0..100)
    req_deg = _degree_level(job.education_required)
    if req_deg == 0:
        # Infer from JD text
        edu_m = re.search(r"\b(ph\.?d|doctorate|master(?:'s)?|mba|m\.?tech|bachelor(?:'s)?|b\.?tech|b\.?sc|bca|b\.?com)\s+(?:degree\s+)?(?:is\s+)?required\b", job.description or "", re.I)
        if edu_m:
            req_deg = _degree_level(edu_m.group(1))
    cand_deg = max([_degree_level(e.get("degree", "")) for e in (profile.education or [])] + [0])
    education_missing = False
    if req_deg == 0:
        edu_score = 90.0
    elif cand_deg >= req_deg:
        edu_score = 100.0
    elif cand_deg == 0:
        edu_score = 55.0  # Unstated education — flag gently rather than crash
    else:
        edu_score = 25.0
        education_missing = True

    # 4. Salary Compatibility (0..100)
    sal_score = 75.0
    if master and master.expected_salary_min_usd and job.salary_max:
        if job.salary_currency.upper() == "USD":
            if job.salary_max >= master.expected_salary_min_usd:
                sal_score = 100.0
            elif job.salary_max >= master.expected_salary_min_usd * 0.8:
                sal_score = 72.0
            else:
                sal_score = 35.0
    elif job.salary_min or job.salary_max or job.budget_raw:
        sal_score = 85.0

    # 5. Employment Type (0..100)
    allowed_types = {"full_time", "part_time", "freelance", "contract", "internship", "ai_task", "annotation", "testing", "research"}
    emp_score = 95.0 if (job.employment_type or "full_time").lower() in allowed_types else 70.0

    # Normalize weights so custom weights always sum cleanly to 100
    total_w = sum(weights.values()) or 100.0
    overall = (
        skill_score * weights["skills"]
        + exp_score * weights["experience"]
        + location_score * weights["location"]
        + edu_score * weights["education"]
        + sal_score * weights["salary"]
        + emp_score * weights["employment_type"]
    ) / total_w

    return {
        "resume_id": resume.id,
        "resume_label": resume.label,
        "career_track": profile.career_track,
        "overall_score": round(overall, 1),
        "breakdown": {
            "skills": skill_score,
            "experience": exp_score,
            "location": round(location_score, 1),
            "education": edu_score,
            "salary": sal_score,
            "employment_type": emp_score,
        },
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "relevant_experience": relevant_exp,
        "education_missing": education_missing,
        "required_degree_level": req_deg,
        "candidate_degree_level": cand_deg,
    }


def _category_for_score(score: float, cfg: Optional[AutomationSettings]) -> str:
    exc = cfg.threshold_excellent if cfg else 85.0
    strong = cfg.threshold_strong if cfg else 70.0
    rev = cfg.threshold_review if cfg else 55.0
    if score >= exc:
        return "excellent"
    if score >= strong:
        return "strong"
    if score >= rev:
        return "manual_review"
    return "reject"


def _build_strategy(job: Job, best: dict[str, Any], elig_reasons: list[str], hard_rejected: bool, category: str) -> str:
    if hard_rejected:
        return "Do not apply — blocked by hard eligibility rules (remote-only, India eligibility, duplicate, or expiry)."
    if job.is_freelance:
        return (
            f"Submit a tailored freelance proposal using '{best['resume_label']}' ({best['career_track']}). "
            f"Lead with verified experience in {', '.join(best['matched_skills'][:4]) or best['career_track']}, "
            "propose clear milestones, and avoid purchasing paid proposal credits without approval."
        )
    if category == "excellent":
        return (
            f"Priority application using '{best['resume_label']}'. "
            f"Emphasize matched skills ({', '.join(best['matched_skills'][:5]) or 'core track alignment'}) "
            "and attach a customized cover letter highlighting verified results."
        )
    if category == "strong":
        gaps = ", ".join(best["missing_skills"][:3])
        gap_note = f" Address gaps ({gaps}) honestly with transferable experience." if gaps else ""
        return f"Strong fit using '{best['resume_label']}'.{gap_note} Prepare application for quick review."
    if category == "manual_review":
        return (
            f"Borderline fit ({best['overall_score']}%) with '{best['resume_label']}'. "
            f"Review missing skills ({', '.join(best['missing_skills'][:4]) or 'none listed'}) before investing effort."
        )
    return "Low compatibility score across all uploaded resumes — skip and focus on higher-match remote roles."


def evaluate_job_match(db: Session, job: Job) -> JobMatch:
    """Evaluate a job against EVERY uploaded resume, apply hard eligibility overrides, and persist JobMatch."""
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    master = db.query(MasterProfile).first()
    resumes = [r for r in db.query(Resume).order_by(Resume.id.asc()).all() if r.profile is not None]

    weights = {
        "skills": cfg.weight_skills if cfg else 30.0,
        "experience": cfg.weight_experience if cfg else 25.0,
        "location": cfg.weight_location if cfg else 20.0,
        "education": cfg.weight_education if cfg else 10.0,
        "salary": cfg.weight_salary if cfg else 10.0,
        "employment_type": cfg.weight_employment_type if cfg else 5.0,
    }

    # Check platform remote-only hint
    platform_remote_only = job.platform in {
        "remoteok", "weworkremotely", "remotive", "himalayas", "jobicy",
        "workingnomads", "remote_co", "jobspresso", "dynamitejobs", "nodesk",
        "justremote", "skipthedrive",
    }

    elig = evaluate_remote_and_india_eligibility(
        title=job.title,
        description=job.description,
        location_raw=job.location_raw,
        platform_is_remote_only=platform_remote_only,
    )
    job.remote_status = elig.remote_status
    job.india_eligible = elig.india_eligible
    job.eligibility_tier = elig.eligibility_tier
    job.eligibility_reason = " | ".join(elig.reasons)
    job.eligibility_flagged_for_review = elig.flagged_for_review
    job.countries_eligible = elig.countries_eligible
    job.geographic_restrictions = elig.geographic_restrictions
    job.timezone_requirements = elig.timezone_requirements
    job.work_auth_requirements = elig.work_auth_requirements
    if not job.direct_application_url and job.source_url:
        job.direct_application_url = job.source_url

    # Independent Authenticity Score (NEVER mixed with Job Match Score)
    auth = evaluate_opportunity_authenticity(
        company=job.company,
        title=job.title,
        description=job.description,
        source_url=job.source_url,
        direct_application_url=job.direct_application_url,
        platform=job.platform,
        is_expired=job.is_expired,
        injection_warning=job.injection_warning,
        is_sample=job.is_sample,
    )

    hard_rejected = elig.hard_rejected
    rejection_reasons = list(elig.reasons) if elig.hard_rejected else []
    reasons = list(elig.reasons)

    if job.is_expired:
        hard_rejected = True
        rejection_reasons.append("Rejected: vacancy is marked expired.")

    dup_app = has_duplicate_application(db, job.id)
    if dup_app:
        hard_rejected = True
        rejection_reasons.append(f"Rejected: duplicate application already exists (status: {dup_app.status}).")

    if job.duplicate_of_id:
        hard_rejected = True
        rejection_reasons.append(f"Rejected: duplicate listing of job #{job.duplicate_of_id}.")

    # Evaluate every uploaded resume independently
    resume_scores: list[dict[str, Any]] = []
    for r in resumes:
        sc = _score_single_resume(job, r, r.profile, master, elig.location_score, weights)
        resume_scores.append(sc)
    resume_scores.sort(key=lambda x: x["overall_score"], reverse=True)

    if resume_scores:
        best = resume_scores[0]
        if best["education_missing"]:
            hard_rejected = True
            rejection_reasons.append("Rejected: job requires a higher degree qualification than documented in best resume.")
        best_resume_id = best["resume_id"]
        overall_score = best["overall_score"]
        breakdown = best["breakdown"]
        matched_skills = best["matched_skills"]
        missing_skills = best["missing_skills"]
        relevant_exp = best["relevant_experience"]
        reasons.append(
            f"Best resume: '{best['resume_label']}' ({best['career_track']}) at {overall_score}%."
        )
        if matched_skills:
            reasons.append(f"Matched {len(matched_skills)} skill(s): {', '.join(matched_skills[:6])}.")
        if missing_skills:
            reasons.append(f"Missing {len(missing_skills)} skill(s): {', '.join(missing_skills[:6])}.")
    else:
        best = {
            "resume_label": "None uploaded",
            "career_track": "General",
            "overall_score": 0.0,
            "missing_skills": [],
            "matched_skills": [],
        }
        best_resume_id = None
        overall_score = 0.0
        breakdown = {"skills": 0, "experience": 0, "location": elig.location_score, "education": 0, "salary": 0, "employment_type": 0}
        matched_skills = []
        missing_skills = job.skills_required or []
        relevant_exp = []
        reasons.append("Upload at least one resume to calculate personalized match scores.")

    category = "reject" if hard_rejected else _category_for_score(overall_score, cfg)
    strategy = _build_strategy(job, best, elig.reasons, hard_rejected, category)

    # Determine 18-status Opportunity Preservation lifecycle (preserve EVERYTHING — never discard!)
    plat = db.query(PlatformIntegration).filter(PlatformIntegration.slug == job.platform).first()
    supports_auto = bool(plat and plat.supports_auto_apply)
    preserved_terminal = {
        "SUCCESSFULLY_SUBMITTED", "APPLICATION_IN_PROGRESS", "CAPTCHA_BLOCKED",
        "LOGIN_REQUIRED", "APPLICATION_FAILED",
    }
    if job.opportunity_status not in preserved_terminal:
        if job.duplicate_of_id:
            job.opportunity_status = "DUPLICATE_REFERENCE"
            job.failure_reason = f"Linked duplicate of job #{job.duplicate_of_id}; original source URL preserved."
        elif job.is_expired:
            job.opportunity_status = "EXPIRED"
            job.failure_reason = "Vacancy marked expired."
        elif auth.status == "SUSPICIOUS":
            job.opportunity_status = "SUSPICIOUS"
            job.manual_action_required = "Review red flags carefully before interacting. Never pay fees or share OTP/banking details."
            job.failure_reason = " | ".join(auth.red_flags)
        elif auth.status == "ADDITIONAL_VERIFICATION_REQUIRED" and overall_score < 70:
            job.opportunity_status = "ADDITIONAL_VERIFICATION_REQUIRED"
            job.manual_action_required = "Verify employer domain, vacancy authenticity, and geographic eligibility manually."
        elif supports_auto and not hard_rejected and overall_score >= (cfg.threshold_strong if cfg else 70.0):
            job.opportunity_status = "AUTOMATIC_APPLICATION_AVAILABLE"
            job.manual_action_required = ""
        elif not supports_auto and not hard_rejected and overall_score >= (cfg.threshold_strong if cfg else 70.0):
            job.opportunity_status = "MANUAL_APPLICATION_REQUIRED"
            job.manual_action_required = f"Open direct application link and apply using '{best['resume_label']}'."
            job.failure_reason = f"Platform '{job.platform}' requires manual application (no authorized automated submission)."
        elif overall_score >= (cfg.threshold_excellent if cfg else 85.0):
            job.opportunity_status = "EXCELLENT_MATCH"
        elif overall_score >= (cfg.threshold_review if cfg else 55.0):
            job.opportunity_status = "MATCHED"
        elif elig.flagged_for_review:
            job.opportunity_status = "ADDITIONAL_VERIFICATION_REQUIRED"
            job.manual_action_required = "Check remote eligibility / geographic restrictions manually."
        else:
            job.opportunity_status = "VERIFIED" if auth.status == "VERIFIED" else "UNSUPPORTED_APPLICATION"

    match = db.query(JobMatch).filter(JobMatch.job_id == job.id).first()
    if not match:
        match = JobMatch(job_id=job.id)
        db.add(match)

    match.best_resume_id = best_resume_id
    match.overall_score = overall_score
    match.category = category
    match.authenticity_score = auth.score
    match.authenticity_status = auth.status
    match.authenticity_breakdown = auth.breakdown
    match.authenticity_reasons = auth.reasons
    match.hard_rejected = hard_rejected
    match.rejection_reasons = rejection_reasons
    match.score_breakdown = breakdown
    match.resume_scores = resume_scores
    match.matched_skills = matched_skills
    match.missing_skills = missing_skills
    match.relevant_experience = relevant_exp
    match.reasons = reasons + ["Note: Match score measures resume-to-JD fit — it is NOT a probability of getting hired."]
    match.recommended_strategy = strategy
    match.evaluation_mode = "deterministic"
    match.evaluated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(match)
    return match


def rematch_all_jobs(db: Session) -> dict[str, int]:
    jobs = db.query(Job).all()
    counts = {"total": len(jobs), "excellent": 0, "strong": 0, "manual_review": 0, "reject": 0}
    for job in jobs:
        m = evaluate_job_match(db, job)
        counts[m.category] = counts.get(m.category, 0) + 1
    return counts
