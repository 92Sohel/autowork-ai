"""Multi-Resume Intelligence Engine: conflict detection, career matrix, searchable index, comparison."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.models import ProfileConflict, Resume, ResumeProfile


def _norm_str(val: str) -> str:
    return re.sub(r"\s+", " ", (val or "").strip().lower())


def _norm_phone(val: str) -> str:
    digits = re.sub(r"\D", "", val or "")
    return digits[-10:] if len(digits) >= 10 else digits


def detect_and_persist_conflicts(db: Session) -> list[dict[str, Any]]:
    """
    Compare ALL uploaded resumes pairwise to detect overlapping and conflicting facts.
    Never silently mixes conflicting data — flags every discrepancy for manual verification.
    """
    resumes = db.query(Resume).order_by(Resume.id.asc()).all()
    profiles: dict[int, ResumeProfile] = {
        r.id: r.profile for r in resumes if r.profile is not None
    }

    # Clear unresolved auto-generated conflicts and recompute cleanly while keeping resolved notes
    existing_resolved = {
        (c.field_name, min(c.resume_a_id, c.resume_b_id), max(c.resume_a_id, c.resume_b_id))
        for c in db.query(ProfileConflict).filter(ProfileConflict.resolved.is_(True)).all()
    }
    db.query(ProfileConflict).filter(ProfileConflict.resolved.is_(False)).delete()

    created: list[ProfileConflict] = []
    resume_list = [r for r in resumes if r.id in profiles]

    for i in range(len(resume_list)):
        for j in range(i + 1, len(resume_list)):
            ra, rb = resume_list[i], resume_list[j]
            pa, pb = profiles[ra.id], profiles[rb.id]
            pair_key_base = (min(ra.id, rb.id), max(ra.id, rb.id))

            def add_conflict(field: str, severity: str, va: str, vb: str, desc: str) -> None:
                if (field, pair_key_base[0], pair_key_base[1]) in existing_resolved:
                    return
                c = ProfileConflict(
                    field_name=field,
                    severity=severity,
                    resume_a_id=ra.id,
                    resume_a_label=ra.label,
                    value_a=va,
                    resume_b_id=rb.id,
                    resume_b_label=rb.label,
                    value_b=vb,
                    description=desc,
                )
                db.add(c)
                created.append(c)

            # 1. Identity fields
            if _norm_str(pa.full_name) and _norm_str(pb.full_name) and _norm_str(pa.full_name) != _norm_str(pb.full_name):
                add_conflict(
                    "full_name", "critical", pa.full_name, pb.full_name,
                    f"Candidate name differs between '{ra.label}' and '{rb.label}'. Confirm whether both resumes belong to the same individual.",
                )
            if _norm_str(pa.email) and _norm_str(pb.email) and _norm_str(pa.email) != _norm_str(pb.email):
                add_conflict(
                    "email", "warning", pa.email, pb.email,
                    f"Email address differs between '{ra.label}' and '{rb.label}'. Verify which email should be used for applications.",
                )
            if _norm_phone(pa.phone) and _norm_phone(pb.phone) and _norm_phone(pa.phone) != _norm_phone(pb.phone):
                add_conflict(
                    "phone", "warning", pa.phone, pb.phone,
                    f"Phone number differs between '{ra.label}' and '{rb.label}'.",
                )
            if _norm_str(pa.location) and _norm_str(pb.location) and _norm_str(pa.location) != _norm_str(pb.location):
                add_conflict(
                    "location", "warning", pa.location, pb.location,
                    f"Stated location differs between '{ra.label}' ({pa.location}) and '{rb.label}' ({pb.location}). Crucial for remote India eligibility!",
                )

            # 2. Total experience gap
            ya = float(pa.total_experience_years or 0)
            yb = float(pb.total_experience_years or 0)
            if ya > 0 and yb > 0 and abs(ya - yb) >= 1.5:
                add_conflict(
                    "total_experience_years", "warning", f"{ya:g} years", f"{yb:g} years",
                    f"Reported total experience differs by {abs(ya - yb):g} years between '{ra.label}' and '{rb.label}'.",
                )

            # 3. Overlapping employers with conflicting titles or dates
            for ea in (pa.experience or []):
                comp_a = _norm_str(ea.get("company", ""))
                if not comp_a or len(comp_a) < 3:
                    continue
                for eb in (pb.experience or []):
                    comp_b = _norm_str(eb.get("company", ""))
                    if not comp_b or comp_a != comp_b:
                        continue
                    title_a, title_b = _norm_str(ea.get("title", "")), _norm_str(eb.get("title", ""))
                    if title_a and title_b and title_a != title_b:
                        add_conflict(
                            "experience.title", "warning",
                            f"{ea.get('title')} @ {ea.get('company')}",
                            f"{eb.get('title')} @ {eb.get('company')}",
                            f"Different job title reported for employer '{ea.get('company')}' across resumes.",
                        )
                    sa, sb = ea.get("start_year"), eb.get("start_year")
                    ea_y, eb_y = ea.get("end_year"), eb.get("end_year")
                    if (sa and sb and sa != sb) or (ea_y and eb_y and ea_y != eb_y):
                        add_conflict(
                            "experience.dates", "critical",
                            f"{ea.get('company')}: {ea.get('duration') or f'{sa}-{ea_y}'}",
                            f"{eb.get('company')}: {eb.get('duration') or f'{sb}-{eb_y}'}",
                            f"Employment dates conflict for '{ea.get('company')}'. Never submit inconsistent employment dates.",
                        )

            # 4. Education conflicts (same institution or degree, different year)
            for eda in (pa.education or []):
                deg_a = _norm_str(eda.get("degree", ""))
                ya_ed = eda.get("year")
                for edb in (pb.education or []):
                    deg_b = _norm_str(edb.get("degree", ""))
                    yb_ed = edb.get("year")
                    if deg_a and deg_b and (deg_a in deg_b or deg_b in deg_a):
                        if ya_ed and yb_ed and ya_ed != yb_ed:
                            add_conflict(
                                "education.year", "critical",
                                f"{eda.get('degree')} ({ya_ed})",
                                f"{edb.get('degree')} ({yb_ed})",
                                f"Graduation year differs for similar degree across '{ra.label}' and '{rb.label}'.",
                            )

    db.commit()
    return [
        {
            "id": c.id,
            "field_name": c.field_name,
            "severity": c.severity,
            "resume_a_id": c.resume_a_id,
            "resume_a_label": c.resume_a_label,
            "value_a": c.value_a,
            "resume_b_id": c.resume_b_id,
            "resume_b_label": c.resume_b_label,
            "value_b": c.value_b,
            "description": c.description,
            "resolved": c.resolved,
        }
        for c in created
    ]


def build_intelligence_overview(db: Session) -> dict[str, Any]:
    """Generate full Multi-Resume Intelligence summary, career compatibility matrix, and searchable skills index."""
    resumes = db.query(Resume).order_by(Resume.is_default.desc(), Resume.id.asc()).all()
    conflicts = db.query(ProfileConflict).order_by(ProfileConflict.resolved.asc(), ProfileConflict.id.desc()).all()

    profiles_summary: list[dict[str, Any]] = []
    skill_index: dict[str, dict[str, Any]] = {}
    all_categories: dict[str, list[str]] = {}
    all_freelance: dict[str, list[str]] = {}

    for r in resumes:
        p = r.profile
        skills = (p.skills if p else []) or []
        track = (p.career_track if p else r.career_track) or "General"
        for sk in skills:
            key = sk.lower()
            if key not in skill_index:
                skill_index[key] = {"skill": sk, "resumes": [], "tracks": []}
            skill_index[key]["resumes"].append({"id": r.id, "label": r.label})
            if track not in skill_index[key]["tracks"]:
                skill_index[key]["tracks"].append(track)

        for cat in (p.remote_categories if p else []) or []:
            all_categories.setdefault(cat, []).append(r.label)
        for svc in (p.freelance_services if p else []) or []:
            all_freelance.setdefault(svc, []).append(r.label)

        profiles_summary.append({
            "resume_id": r.id,
            "label": r.label,
            "original_filename": r.original_filename,
            "career_track": track,
            "is_default": r.is_default,
            "is_sample": r.is_sample,
            "seniority_level": p.seniority_level if p else "entry",
            "total_experience_years": p.total_experience_years if p else 0.0,
            "headline": p.headline if p else "",
            "summary": p.summary if p else "",
            "skill_count": len(skills),
            "skills": skills,
            "experience_count": len((p.experience if p else []) or []),
            "education_count": len((p.education if p else []) or []),
            "project_count": len((p.projects if p else []) or []),
            "certifications": (p.certifications if p else []) or [],
            "remote_categories": (p.remote_categories if p else []) or [],
            "freelance_services": (p.freelance_services if p else []) or [],
            "skill_recommendations": (p.skill_recommendations if p else []) or [],
            "extraction_status": r.extraction_status,
            "extraction_method": r.extraction_method,
        })

    # Career Compatibility Matrix (pairwise skill overlap & specialization complementarity)
    matrix: list[dict[str, Any]] = []
    for a in profiles_summary:
        sa = {s.lower() for s in a["skills"]}
        row_cells: list[dict[str, Any]] = []
        for b in profiles_summary:
            sb = {s.lower() for s in b["skills"]}
            union = sa | sb
            inter = sa & sb
            overlap_pct = round((len(inter) / len(union)) * 100, 1) if union else 0.0
            row_cells.append({
                "other_resume_id": b["resume_id"],
                "other_label": b["label"],
                "overlap_pct": overlap_pct,
                "shared_skills": sorted(inter)[:10],
                "unique_to_this": sorted(sa - sb)[:8],
                "same_track": a["career_track"] == b["career_track"],
            })
        matrix.append({
            "resume_id": a["resume_id"],
            "label": a["label"],
            "career_track": a["career_track"],
            "comparisons": row_cells,
        })

    # Identify overlapping skills across multiple resumes
    overlapping_skills = sorted(
        [v for v in skill_index.values() if len(v["resumes"]) > 1],
        key=lambda x: (-len(x["resumes"]), x["skill"].lower()),
    )

    return {
        "total_resumes": len(resumes),
        "distinct_tracks": sorted({p["career_track"] for p in profiles_summary}),
        "profiles": profiles_summary,
        "career_matrix": matrix,
        "skills_database": sorted(skill_index.values(), key=lambda x: (-len(x["resumes"]), x["skill"].lower())),
        "overlapping_skills": overlapping_skills,
        "recommended_remote_categories": [
            {"category": k, "supported_by": v} for k, v in sorted(all_categories.items())
        ],
        "recommended_freelance_services": [
            {"service": k, "supported_by": v} for k, v in sorted(all_freelance.items())
        ],
        "unresolved_conflict_count": sum(1 for c in conflicts if not c.resolved),
        "conflicts": [
            {
                "id": c.id,
                "field_name": c.field_name,
                "severity": c.severity,
                "resume_a_id": c.resume_a_id,
                "resume_a_label": c.resume_a_label,
                "value_a": c.value_a,
                "resume_b_id": c.resume_b_id,
                "resume_b_label": c.resume_b_label,
                "value_b": c.value_b,
                "description": c.description,
                "resolved": c.resolved,
                "resolution_note": c.resolution_note,
            }
            for c in conflicts
        ],
    }


def search_skills_and_experience(db: Session, query: str) -> dict[str, Any]:
    """Search across all uploaded resumes' skills, experience, projects, and certifications."""
    q = (query or "").strip().lower()
    resumes = db.query(Resume).all()
    results: list[dict[str, Any]] = []
    for r in resumes:
        p = r.profile
        if not p:
            continue
        matched_skills = [s for s in (p.skills or []) if not q or q in s.lower()]
        matched_exp = [
            e for e in (p.experience or [])
            if not q
            or q in str(e.get("title", "")).lower()
            or q in str(e.get("company", "")).lower()
            or any(q in str(h).lower() for h in (e.get("highlights") or []))
        ]
        matched_proj = [
            pr for pr in (p.projects or [])
            if not q
            or q in str(pr.get("name", "")).lower()
            or q in str(pr.get("description", "")).lower()
            or any(q in str(t).lower() for t in (pr.get("technologies") or []))
        ]
        matched_certs = [c for c in (p.certifications or []) if not q or q in c.lower()]
        if matched_skills or matched_exp or matched_proj or matched_certs:
            results.append({
                "resume_id": r.id,
                "label": r.label,
                "career_track": p.career_track,
                "matched_skills": matched_skills,
                "matched_experience": matched_exp,
                "matched_projects": matched_proj,
                "matched_certifications": matched_certs,
            })
    return {"query": query, "count": len(results), "results": results}
