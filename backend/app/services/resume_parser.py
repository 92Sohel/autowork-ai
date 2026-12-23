"""Multi-format resume parser (PDF, DOCX, DOC, TXT) with grounded Ollama enrichment."""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any, Optional

from app.core.logging import logger
from app.schemas.schemas import ResumeExtractionLLM
from app.services.ollama_service import OllamaService, OllamaUnavailableError
from app.services.skills_taxonomy import (
    TRACK_FREELANCE_SERVICES,
    TRACK_REMOTE_CATEGORIES,
    build_recommendations,
    classify_career_track,
    extract_skills_from_text,
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3,5}\)?[\s.-]?)?\d{3,5}[\s.-]?\d{4,6}")
URL_RE = re.compile(r"(?:https?://)?(?:www\.)?(linkedin\.com/in/[\w-]+|github\.com/[\w-]+)", re.IGNORECASE)
YEAR_RANGE_RE = re.compile(r"(20\d{2}|19\d{2})\s*[-–—to]+\s*(20\d{2}|19\d{2}|present|current|now)", re.IGNORECASE)
SINGLE_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")

SECTION_HEADERS = {
    "summary": {"summary", "professional summary", "profile", "objective", "about", "career summary"},
    "skills": {"skills", "technical skills", "core competencies", "key skills", "competencies", "tools", "technologies"},
    "experience": {"experience", "work experience", "employment history", "professional experience", "career history", "work history"},
    "education": {"education", "academic background", "qualifications", "academics"},
    "projects": {"projects", "key projects", "selected projects", "personal projects", "portfolio"},
    "certifications": {"certifications", "certificates", "licenses", "licenses & certifications", "credentials"},
    "achievements": {"achievements", "awards", "honors", "accomplishments", "highlights"},
    "languages": {"languages", "spoken languages"},
}

DEGREE_KEYWORDS = (
    "b.tech", "btech", "b.e", "bachelor", "b.sc", "bsc", "bca", "bba", "b.com", "bcom",
    "m.tech", "mtech", "m.e", "master", "m.sc", "msc", "mca", "mba", "m.com", "ph.d", "phd",
    "diploma", "pgdm", "associate",
)


def extract_raw_text(content: bytes, file_ext: str) -> tuple[str, list[str]]:
    """Extract readable plain text from PDF, DOCX, DOC, or TXT."""
    warnings: list[str] = []
    ext = file_ext.lower()

    if ext == ".txt":
        try:
            return content.decode("utf-8"), warnings
        except UnicodeDecodeError:
            warnings.append("TXT decoded using latin-1 fallback.")
            return content.decode("latin-1", errors="replace"), warnings

    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(content))
            pages = [(page.extract_text() or "") for page in reader.pages]
            text = "\n\n".join(pages).strip()
            if len(text) < 40:
                warnings.append("PDF appears scanned or image-based; very little embedded text was extracted.")
            return text, warnings
        except Exception as exc:
            logger.warning("PDF extraction error: %s", exc)
            warnings.append(f"PDF extraction failed: {exc}")
            return "", warnings

    if ext == ".docx":
        try:
            from docx import Document
            doc = Document(io.BytesIO(content))
            parts: list[str] = []
            for p in doc.paragraphs:
                if p.text.strip():
                    parts.append(p.text.strip())
            for table in doc.tables:
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_text:
                        parts.append(row_text)
            return "\n".join(parts), warnings
        except Exception as exc:
            logger.warning("DOCX extraction error: %s", exc)
            warnings.append(f"DOCX extraction failed: {exc}")
            return "", warnings

    if ext == ".doc":
        # Try text/RTF extraction first; binary legacy .doc requires LibreOffice/antiword in production
        if content.startswith(b"{\\rtf"):
            raw = content.decode("latin-1", errors="ignore")
            stripped = re.sub(r"\\[a-z]+\d*\s?", " ", raw)
            stripped = re.sub(r"[{}]", " ", stripped)
            warnings.append("Legacy RTF-formatted .DOC parsed with basic stripping; verify extracted fields.")
            return re.sub(r"\s{2,}", " ", stripped).strip(), warnings
        if b"\x00" not in content[:512]:
            warnings.append("Plain-text .DOC parsed directly; verify extracted fields.")
            return content.decode("utf-8", errors="replace"), warnings
        # Extract printable ASCII runs from binary OLE .doc as best-effort fallback
        runs = re.findall(rb"[A-Za-z0-9@.,:;()/\-+ \t\r\n]{6,}", content)
        text = "\n".join(r.decode("latin-1", errors="ignore").strip() for r in runs if r.strip())
        warnings.append(
            "Binary legacy .DOC format detected. Best-effort text extraction used; "
            "convert to DOCX or PDF (or install LibreOffice on server) for highest accuracy."
        )
        return text, warnings

    warnings.append(f"Unsupported extension '{ext}'.")
    return "", warnings


def _split_sections(raw_text: str) -> dict[str, list[str]]:
    """Split resume text into canonical sections based on heading lines."""
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        norm = re.sub(r"[:\-–—_]+$", "", stripped).strip().lower()
        matched_section: Optional[str] = None
        if len(norm) <= 40:
            for sec, aliases in SECTION_HEADERS.items():
                if norm in aliases:
                    matched_section = sec
                    break
        if matched_section:
            current = matched_section
            sections.setdefault(current, [])
        else:
            sections.setdefault(current, []).append(stripped)
    return sections


def _parse_experience(lines: list[str]) -> tuple[list[dict[str, Any]], float]:
    """Extract structured employment history blocks and estimate total years of experience."""
    items: list[dict[str, Any]] = []
    current: Optional[dict[str, Any]] = None
    now_year = datetime.now().year
    intervals: list[tuple[int, int]] = []

    for line in lines:
        is_bullet = bool(re.match(r"^[-•*▪●]\s*", line))
        yr_match = YEAR_RANGE_RE.search(line)
        if not is_bullet and (yr_match or ("|" in line) or (" at " in line.lower()) or (" - " in line and len(line) < 110)):
            if current and (current["title"] or current["company"]):
                items.append(current)
            start_y: Optional[int] = None
            end_y: Optional[int] = None
            duration = ""
            clean_line = line
            if yr_match:
                duration = yr_match.group(0).strip()
                start_y = int(yr_match.group(1))
                end_raw = yr_match.group(2).lower()
                end_y = now_year if end_raw in {"present", "current", "now"} else int(end_raw)
                if 1970 <= start_y <= now_year and start_y <= end_y <= now_year + 1:
                    intervals.append((start_y, end_y))
                clean_line = re.sub(r"[|(]?\s*" + re.escape(duration) + r"\s*[|)]?", "", clean_line).strip(" |-–—")

            parts = [p.strip() for p in re.split(r"\s*[|–—]\s*|\s+-\s+|\s+at\s+", clean_line, maxsplit=2) if p.strip()]
            title = parts[0] if parts else clean_line
            company = parts[1] if len(parts) > 1 else ""
            current = {
                "title": title[:160],
                "company": company[:160],
                "duration": duration,
                "start_year": start_y,
                "end_year": end_y,
                "highlights": [],
            }
        elif current is not None:
            cleaned = re.sub(r"^[-•*▪●]\s*", "", line).strip()
            if cleaned:
                current["highlights"].append(cleaned[:300])
        else:
            # Create initial fallback role block
            current = {
                "title": line[:160],
                "company": "",
                "duration": "",
                "start_year": None,
                "end_year": None,
                "highlights": [],
            }

    if current and (current["title"] or current["company"]):
        items.append(current)

    # Merge overlapping year intervals so total experience isn't double-counted
    total_years = 0.0
    if intervals:
        intervals.sort()
        merged: list[tuple[int, int]] = [intervals[0]]
        for s, e in intervals[1:]:
            ps, pe = merged[-1]
            if s <= pe:
                merged[-1] = (ps, max(pe, e))
            else:
                merged.append((s, e))
        total_years = round(sum(max(1, e - s) for s, e in merged), 1)
    return items, total_years


def _parse_education(lines: list[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in lines:
        cleaned = re.sub(r"^[-•*▪●]\s*", "", line).strip()
        if not cleaned:
            continue
        yr_m = SINGLE_YEAR_RE.search(cleaned)
        year = int(yr_m.group(1)) if yr_m else None
        low = cleaned.lower()
        has_degree = any(k in low for k in DEGREE_KEYWORDS)
        if has_degree or not items:
            parts = [p.strip() for p in re.split(r"\s*[|–—]\s*|\s+-\s+|,\s*", cleaned) if p.strip()]
            degree = parts[0] if parts else cleaned
            institution = ""
            if len(parts) > 1:
                inst_candidates = [p for p in parts[1:] if not re.fullmatch(r"\d{4}(\s*[-–]\s*\d{4})?", p)]
                institution = ", ".join(inst_candidates[:2])
            items.append({"degree": degree[:180], "institution": institution[:180], "year": year, "raw": cleaned[:260]})
        else:
            # Append institution detail line to previous education item
            if not items[-1]["institution"]:
                items[-1]["institution"] = cleaned[:180]
            if not items[-1]["year"] and year:
                items[-1]["year"] = year
    return items


def _parse_projects(lines: list[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    current: Optional[dict[str, Any]] = None
    for line in lines:
        is_bullet = bool(re.match(r"^[-•*▪●]\s*", line))
        if not is_bullet and len(line) < 90 and (":" in line or "|" in line or not current):
            if current:
                items.append(current)
            name, _, desc = line.partition(":") if ":" in line else (line, "", "")
            techs = extract_skills_from_text(line)
            current = {
                "name": name.strip()[:150],
                "description": desc.strip()[:400],
                "technologies": techs,
            }
        elif current:
            cleaned = re.sub(r"^[-•*▪●]\s*", "", line).strip()
            current["description"] = (current["description"] + " " + cleaned).strip()[:500]
            techs = set(current["technologies"]) | set(extract_skills_from_text(cleaned))
            current["technologies"] = sorted(techs)
    if current:
        items.append(current)
    return items


def _infer_seniority(years: float, raw_text: str) -> str:
    low = raw_text[:800].lower()
    if "intern" in low and years <= 1.0:
        return "intern"
    if years >= 8 or any(w in low for w in ("principal", "staff ", "director", "head of", "vp ")):
        return "lead"
    if years >= 5 or "senior" in low:
        return "senior"
    if years >= 2:
        return "mid"
    return "entry"


def _parse_languages(lines: list[str]) -> list[str]:
    known = ["English", "Hindi", "Urdu", "Marathi", "Tamil", "Telugu", "Bengali", "Kannada", "Malayalam", "Gujarati", "Punjabi", "French", "German", "Spanish", "Arabic", "Japanese"]
    joined = " ".join(lines).lower()
    found = [lang for lang in known if re.search(r"\b" + lang.lower() + r"\b", joined)]
    return found


def parse_resume_deterministic(raw_text: str, label: str = "") -> dict[str, Any]:
    """Deterministically parse resume text into a structured candidate profile (never fabricates)."""
    sections = _split_sections(raw_text)
    header_lines = sections.get("header", [])

    # Contact info
    email_m = EMAIL_RE.search(raw_text)
    email = email_m.group(0) if email_m else ""

    phone = ""
    for line in header_lines[:8]:
        pm = PHONE_RE.search(line)
        if pm and len(re.sub(r"\D", "", pm.group(0))) >= 10:
            phone = pm.group(0).strip()
            break

    linkedin_url = ""
    github_url = ""
    for m in URL_RE.finditer(raw_text):
        u = m.group(1)
        if "linkedin.com" in u.lower() and not linkedin_url:
            linkedin_url = f"https://{u}"
        elif "github.com" in u.lower() and not github_url:
            github_url = f"https://{u}"

    full_name = ""
    headline = ""
    location = ""
    for line in header_lines[:5]:
        if EMAIL_RE.search(line) or "http" in line.lower() or "linkedin" in line.lower():
            continue
        if not full_name and 2 <= len(line.split()) <= 5 and not re.search(r"\d{3,}", line):
            full_name = line.strip()[:120]
            continue
        if not headline and full_name and len(line) <= 120 and not re.search(r"\bindia\b", line, re.I):
            headline = line.strip()[:200]
            continue
        if not location and re.search(r"\b(india|mumbai|delhi|bengaluru|bangalore|hyderabad|pune|chennai|kolkata|noida|gurgaon|remote|usa|uk|uae|singapore)\b", line, re.I):
            loc_clean = EMAIL_RE.sub("", line).split("|")
            for seg in loc_clean:
                if re.search(r"\b(india|mumbai|delhi|bengaluru|bangalore|hyderabad|pune|chennai|kolkata|noida|gurgaon|remote|usa|uk|uae|singapore)\b", seg, re.I):
                    location = seg.strip()[:160]
                    break

    # Skills: combine taxonomy match across entire resume + explicit skills list tokens
    skills = extract_skills_from_text(raw_text)

    # Experience & Years
    experience, total_years = _parse_experience(sections.get("experience", []))
    if total_years == 0.0:
        exp_m = re.search(r"(\d+(?:\.\d+)?)\+?\s*years?\s+(?:of\s+)?experience", raw_text, re.I)
        if exp_m:
            total_years = float(exp_m.group(1))

    education = _parse_education(sections.get("education", []))
    projects = _parse_projects(sections.get("projects", []))
    certifications = [
        re.sub(r"^[-•*▪●]\s*", "", l).strip()[:200]
        for l in sections.get("certifications", [])
        if len(l.strip()) >= 4
    ]
    achievements = [
        re.sub(r"^[-•*▪●]\s*", "", l).strip()[:260]
        for l in sections.get("achievements", [])
        if len(l.strip()) >= 4
    ]
    languages = _parse_languages(sections.get("languages", []) or [raw_text])

    # Summary
    summary_lines = sections.get("summary", [])
    summary = " ".join(summary_lines).strip()[:900]
    track, _scores = classify_career_track(skills, f"{label} {headline} {summary} {raw_text[:600]}")
    if not summary:
        top_skills = ", ".join(skills[:6]) if skills else "cross-functional skills"
        yr_text = f"~{total_years:g} years of documented experience" if total_years > 0 else "documented project/academic background"
        summary = f"Profile focused on {track} with {yr_text}. Verified skills from resume: {top_skills}."

    seniority = _infer_seniority(total_years, f"{headline} {raw_text}")
    remote_categories = TRACK_REMOTE_CATEGORIES.get(track, ["Remote Associate"])
    freelance_services = TRACK_FREELANCE_SERVICES.get(track, ["General Remote Consulting"])
    skill_recommendations = build_recommendations(track, skills)

    return {
        "full_name": full_name,
        "headline": headline or f"{track} Profile",
        "summary": summary,
        "email": email,
        "phone": phone,
        "location": location,
        "linkedin_url": linkedin_url,
        "github_url": github_url,
        "portfolio_url": "",
        "skills": skills,
        "experience": experience,
        "education": education,
        "projects": projects,
        "certifications": certifications,
        "achievements": achievements,
        "languages": languages or ["English"],
        "total_experience_years": total_years,
        "seniority_level": seniority,
        "career_track": track,
        "remote_categories": remote_categories,
        "freelance_services": freelance_services,
        "skill_recommendations": skill_recommendations,
        "extraction_method": "deterministic",
    }


async def enrich_with_ollama(
    raw_text: str,
    base_profile: dict[str, Any],
    ollama: OllamaService,
) -> tuple[dict[str, Any], bool]:
    """
    Optionally enrich extracted profile using Ollama while enforcing strict grounding:
    any skill/certification/achievement not supported by the source text is discarded.
    """
    if not raw_text.strip():
        return base_profile, False
    system_prompt = (
        "You are a strict resume analyst. Extract and summarize ONLY facts explicitly present in the resume text. "
        "NEVER invent skills, degrees, certifications, job titles, companies, years of experience, or achievements. "
        "Identify the primary career track, suitable remote job categories, and realistic freelance services "
        "supported by the resume's actual skills."
    )
    user_prompt = (
        f"Resume text:\n\"\"\"\n{raw_text[:8000]}\n\"\"\"\n\n"
        f"Baseline extracted fields:\n"
        f"Name: {base_profile.get('full_name')}\n"
        f"Skills found: {', '.join(base_profile.get('skills', []))}\n"
        f"Estimated experience years: {base_profile.get('total_experience_years')}\n"
        f"Current track: {base_profile.get('career_track')}\n"
        "Refine the summary, career_track, remote_categories, freelance_services, and skill_recommendations."
    )
    try:
        llm_data = await ollama.generate_structured(system_prompt, user_prompt, ResumeExtractionLLM, retries=1)
    except (OllamaUnavailableError, ValueError) as exc:
        logger.info("Skipping Ollama resume enrichment: %s", exc)
        return base_profile, False

    enriched = dict(base_profile)
    raw_low = raw_text.lower()

    # Grounded update: only accept LLM-suggested skills if text literally contains them
    grounded_skills = set(base_profile.get("skills", []))
    for sk in llm_data.skills:
        sk_clean = sk.strip()
        if sk_clean and sk_clean.lower() in raw_low:
            grounded_skills.add(sk_clean)
    enriched["skills"] = sorted(grounded_skills, key=lambda s: s.lower())

    # Preserve non-empty deterministic identity fields; fill blanks only if present in raw text
    if not enriched["full_name"] and llm_data.full_name and llm_data.full_name.lower() in raw_low:
        enriched["full_name"] = llm_data.full_name
    if llm_data.summary and len(llm_data.summary) >= 30:
        enriched["summary"] = llm_data.summary[:900]
    if llm_data.career_track:
        enriched["career_track"] = llm_data.career_track[:120]
    if llm_data.remote_categories:
        enriched["remote_categories"] = llm_data.remote_categories[:8]
    if llm_data.freelance_services:
        enriched["freelance_services"] = llm_data.freelance_services[:6]
    if llm_data.skill_recommendations:
        enriched["skill_recommendations"] = llm_data.skill_recommendations[:6]
    if not enriched["location"] and llm_data.location and llm_data.location.lower() in raw_low:
        enriched["location"] = llm_data.location

    enriched["extraction_method"] = "ollama_enriched"
    return enriched, True
