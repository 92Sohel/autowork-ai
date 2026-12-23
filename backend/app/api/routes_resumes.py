"""Multiple Resume Management & Multi-Resume Intelligence Engine API routes."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.logging import log_activity
from app.core.security import sha256_bytes, validate_resume_upload
from app.models.models import ProfileConflict, Resume, ResumeProfile, User
from app.schemas.schemas import ResumeMetaUpdate, ResumeProfileUpdate
from app.services.matching_engine import rematch_all_jobs
from app.services.ollama_service import OllamaService
from app.services.resume_intelligence import (
    build_intelligence_overview,
    detect_and_persist_conflicts,
    search_skills_and_experience,
)
from app.services.resume_parser import (
    enrich_with_ollama,
    extract_raw_text,
    parse_resume_deterministic,
)

router = APIRouter(prefix="/api/resumes", tags=["Resumes & Intelligence"])


def _serialize_resume(r: Resume, include_raw: bool = False) -> dict[str, Any]:
    p = r.profile
    data: dict[str, Any] = {
        "id": r.id,
        "label": r.label,
        "original_filename": r.original_filename,
        "file_ext": r.file_ext,
        "file_size_bytes": r.file_size_bytes,
        "career_track": r.career_track,
        "is_default": r.is_default,
        "is_sample": r.is_sample,
        "extraction_status": r.extraction_status,
        "extraction_method": r.extraction_method,
        "extraction_warnings": r.extraction_warnings or [],
        "version": r.version,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        "profile": {
            "full_name": p.full_name if p else "",
            "headline": p.headline if p else "",
            "summary": p.summary if p else "",
            "email": p.email if p else "",
            "phone": p.phone if p else "",
            "location": p.location if p else "",
            "linkedin_url": p.linkedin_url if p else "",
            "github_url": p.github_url if p else "",
            "portfolio_url": p.portfolio_url if p else "",
            "skills": (p.skills if p else []) or [],
            "experience": (p.experience if p else []) or [],
            "education": (p.education if p else []) or [],
            "projects": (p.projects if p else []) or [],
            "certifications": (p.certifications if p else []) or [],
            "achievements": (p.achievements if p else []) or [],
            "languages": (p.languages if p else []) or [],
            "total_experience_years": p.total_experience_years if p else 0.0,
            "seniority_level": p.seniority_level if p else "entry",
            "career_track": p.career_track if p else r.career_track,
            "remote_categories": (p.remote_categories if p else []) or [],
            "freelance_services": (p.freelance_services if p else []) or [],
            "skill_recommendations": (p.skill_recommendations if p else []) or [],
            "manually_edited": p.manually_edited if p else False,
        },
    }
    if include_raw:
        data["raw_text"] = r.raw_text
    return data


async def _ingest_resume_file(
    db: Session,
    filename: str,
    content: bytes,
    label: str,
    use_ollama: bool,
    existing: Optional[Resume] = None,
) -> Resume:
    ext, safe_name = validate_resume_upload(filename, content)
    settings = get_settings()
    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}_{safe_name}"
    file_path = upload_dir / stored_name
    file_path.write_bytes(content)

    raw_text, warnings = extract_raw_text(content, ext)
    status = "extracted" if len(raw_text.strip()) >= 40 else ("partial" if raw_text.strip() else "failed")
    parsed = parse_resume_deterministic(raw_text, label or safe_name)

    if use_ollama and raw_text.strip():
        ollama = OllamaService.from_db(db)
        parsed, enriched = await enrich_with_ollama(raw_text, parsed, ollama)
        if not enriched:
            warnings.append("Ollama unavailable; deterministic grounded extraction used.")

    if existing:
        # Remove old stored file safely
        old_path = Path(existing.file_path)
        if old_path.exists():
            try:
                old_path.unlink()
            except OSError:
                pass
        existing.original_filename = safe_name
        existing.stored_filename = stored_name
        existing.file_path = str(file_path)
        existing.file_ext = ext
        existing.file_hash = sha256_bytes(content)
        existing.file_size_bytes = len(content)
        existing.raw_text = raw_text
        existing.career_track = parsed["career_track"]
        existing.extraction_status = status
        existing.extraction_method = parsed["extraction_method"]
        existing.extraction_warnings = warnings
        existing.version += 1
        existing.updated_at = datetime.now(timezone.utc)
        if label:
            existing.label = label
        resume = existing
    else:
        has_any = db.query(Resume).count() > 0
        resume = Resume(
            label=label.strip() or Path(safe_name).stem.replace("_", " ").title(),
            original_filename=safe_name,
            stored_filename=stored_name,
            file_path=str(file_path),
            file_ext=ext,
            file_hash=sha256_bytes(content),
            file_size_bytes=len(content),
            raw_text=raw_text,
            career_track=parsed["career_track"],
            is_default=not has_any,
            is_sample=False,
            extraction_status=status,
            extraction_method=parsed["extraction_method"],
            extraction_warnings=warnings,
        )
        db.add(resume)
    db.commit()
    db.refresh(resume)

    prof = db.query(ResumeProfile).filter(ResumeProfile.resume_id == resume.id).first()
    if not prof:
        prof = ResumeProfile(resume_id=resume.id)
        db.add(prof)
    for field in (
        "full_name", "headline", "summary", "email", "phone", "location",
        "linkedin_url", "github_url", "portfolio_url", "skills", "experience",
        "education", "projects", "certifications", "achievements", "languages",
        "total_experience_years", "seniority_level", "career_track",
        "remote_categories", "freelance_services", "skill_recommendations",
    ):
        setattr(prof, field, parsed.get(field))
    prof.manually_edited = False
    db.commit()
    db.refresh(resume)
    return resume


@router.get("")
def list_resumes(
    include_raw: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    rows = db.query(Resume).order_by(Resume.is_default.desc(), Resume.id.asc()).all()
    return {"items": [_serialize_resume(r, include_raw=include_raw) for r in rows], "total": len(rows)}


@router.post("/upload")
async def upload_resumes(
    files: list[UploadFile] = File(...),
    label: str = Form(""),
    use_ollama: bool = Form(True),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    uploaded: list[dict[str, Any]] = []
    for idx, f in enumerate(files):
        content = await f.read()
        item_label = label if (label and len(files) == 1) else (f"{label} #{idx + 1}" if label else "")
        resume = await _ingest_resume_file(db, f.filename or "resume.txt", content, item_label, use_ollama)
        uploaded.append(_serialize_resume(resume))

    conflicts = detect_and_persist_conflicts(db)
    rematch_all_jobs(db)
    log_activity(
        db, "resumes", "upload",
        f"Uploaded {len(uploaded)} resume(s). Detected {len(conflicts)} cross-resume conflict(s).",
    )
    return {"uploaded": uploaded, "conflicts_detected": len(conflicts)}


@router.get("/intelligence")
def get_intelligence_overview(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return build_intelligence_overview(db)


@router.get("/skills/search")
def search_skills_db(
    q: str = Query("", description="Search query across skills, experience, projects, certifications"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return search_skills_and_experience(db, q)


@router.get("/compare")
def compare_resumes(
    ids: str = Query(..., description="Comma-separated resume IDs to compare"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    try:
        id_list = [int(x.strip()) for x in ids.split(",") if x.strip()]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid resume IDs.") from exc
    rows = db.query(Resume).filter(Resume.id.in_(id_list)).all()
    if len(rows) < 2:
        raise HTTPException(status_code=400, detail="Select at least 2 resumes to compare.")
    serialized = [_serialize_resume(r) for r in rows]
    skill_sets = {r["id"]: {s.lower() for s in r["profile"]["skills"]} for r in serialized}
    shared = sorted(set.intersection(*skill_sets.values())) if skill_sets else []
    return {
        "resumes": serialized,
        "shared_skills": shared,
        "unique_skills_by_resume": {
            str(r["id"]): sorted(skill_sets[r["id"]] - set(shared)) for r in serialized
        },
    }


@router.post("/conflicts/{conflict_id}/resolve")
def resolve_conflict(
    conflict_id: int,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    c = db.query(ProfileConflict).filter(ProfileConflict.id == conflict_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Conflict not found.")
    c.resolved = True
    c.resolution_note = str(payload.get("note", "Manually verified"))[:500]
    db.commit()
    return {"ok": True, "id": c.id, "resolved": True}


@router.get("/{resume_id}")
def get_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found.")
    return _serialize_resume(r, include_raw=True)


@router.get("/{resume_id}/download")
def download_original_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found.")
    if not Path(r.file_path).exists():
        raise HTTPException(status_code=404, detail="Original file not found on disk.")
    return FileResponse(r.file_path, filename=r.original_filename)


@router.patch("/{resume_id}")
def update_resume_meta(
    resume_id: int,
    body: ResumeMetaUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found.")
    if body.label is not None:
        r.label = body.label.strip() or r.label
    if body.career_track is not None:
        r.career_track = body.career_track.strip()
        if r.profile:
            r.profile.career_track = r.career_track
    if body.is_default is True:
        db.query(Resume).update({Resume.is_default: False})
        r.is_default = True
    db.commit()
    db.refresh(r)
    return _serialize_resume(r)


@router.put("/{resume_id}/profile")
def update_resume_profile(
    resume_id: int,
    body: ResumeProfileUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r or not r.profile:
        raise HTTPException(status_code=404, detail="Resume profile not found.")
    updates = body.model_dump(exclude_unset=True)
    for k, v in updates.items():
        setattr(r.profile, k, v)
    if "career_track" in updates and updates["career_track"]:
        r.career_track = updates["career_track"]
    r.profile.manually_edited = True
    db.commit()
    detect_and_persist_conflicts(db)
    rematch_all_jobs(db)
    db.refresh(r)
    log_activity(db, "resumes", "profile_edited", f"Updated structured profile for '{r.label}'.")
    return _serialize_resume(r)


@router.post("/{resume_id}/replace")
async def replace_resume(
    resume_id: int,
    file: UploadFile = File(...),
    label: str = Form(""),
    use_ollama: bool = Form(True),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found.")
    content = await file.read()
    updated = await _ingest_resume_file(db, file.filename or r.original_filename, content, label, use_ollama, existing=r)
    detect_and_persist_conflicts(db)
    rematch_all_jobs(db)
    log_activity(db, "resumes", "replace", f"Replaced resume '{updated.label}' (v{updated.version}).")
    return _serialize_resume(updated)


@router.post("/{resume_id}/reanalyze")
async def reanalyze_resume(
    resume_id: int,
    use_ollama: bool = True,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found.")
    parsed = parse_resume_deterministic(r.raw_text, r.label)
    if use_ollama and r.raw_text.strip():
        ollama = OllamaService.from_db(db)
        parsed, _ = await enrich_with_ollama(r.raw_text, parsed, ollama)
    r.career_track = parsed["career_track"]
    r.extraction_method = parsed["extraction_method"]
    prof = r.profile
    if prof:
        for field in (
            "full_name", "headline", "summary", "email", "phone", "location",
            "skills", "experience", "education", "projects", "certifications",
            "achievements", "languages", "total_experience_years", "seniority_level",
            "career_track", "remote_categories", "freelance_services", "skill_recommendations",
        ):
            setattr(prof, field, parsed.get(field))
        prof.manually_edited = False
    db.commit()
    detect_and_persist_conflicts(db)
    rematch_all_jobs(db)
    db.refresh(r)
    return _serialize_resume(r)


@router.delete("/{resume_id}")
def delete_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found.")
    label = r.label
    fpath = Path(r.file_path)
    was_default = r.is_default
    db.delete(r)
    db.commit()
    if fpath.exists():
        try:
            fpath.unlink()
        except OSError:
            pass
    if was_default:
        nxt = db.query(Resume).order_by(Resume.id.asc()).first()
        if nxt:
            nxt.is_default = True
            db.commit()
    detect_and_persist_conflicts(db)
    rematch_all_jobs(db)
    log_activity(db, "resumes", "delete", f"Deleted resume '{label}'.")
    return {"ok": True, "deleted_id": resume_id}
