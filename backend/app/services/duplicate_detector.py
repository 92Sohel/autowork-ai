"""Duplicate job & application detection using canonical URLs, hashes, and text similarity."""
from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy.orm import Session

from app.models.models import Application, Job

_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "gh_jid", "source"}


def canonicalize_url(url: str) -> str:
    if not url:
        return ""
    try:
        parsed = urlparse(url.strip())
        query = [(k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in _TRACKING_PARAMS]
        clean = parsed._replace(
            scheme=parsed.scheme.lower() or "https",
            netloc=parsed.netloc.lower().removeprefix("www."),
            path=parsed.path.rstrip("/"),
            query=urlencode(sorted(query)),
            fragment="",
        )
        return urlunparse(clean)
    except Exception:
        return url.strip().lower()


def compute_job_content_hash(company: str, title: str, url: str = "") -> str:
    comp = re.sub(r"[^a-z0-9]+", " ", (company or "").lower()).strip()
    ttl = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    canon_url = canonicalize_url(url)
    base = f"{comp}|{ttl}" if (comp and ttl) else canon_url
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def _token_set(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", (text or "").lower()))


def jaccard_similarity(a: str, b: str) -> float:
    sa, sb = _token_set(a), _token_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def find_duplicate_job(db: Session, company: str, title: str, source_url: str, exclude_job_id: int | None = None) -> Job | None:
    """Detect whether an equivalent job already exists in the database."""
    content_hash = compute_job_content_hash(company, title, source_url)
    q = db.query(Job).filter(Job.content_hash == content_hash)
    if exclude_job_id:
        q = q.filter(Job.id != exclude_job_id)
    exact = q.first()
    if exact:
        return exact

    canon = canonicalize_url(source_url)
    if canon:
        candidates = db.query(Job).filter(Job.source_url != "").limit(300).all()
        for c in candidates:
            if exclude_job_id and c.id == exclude_job_id:
                continue
            if canonicalize_url(c.source_url) == canon:
                return c

    # Fuzzy company + title check
    comp_norm = (company or "").strip().lower()
    if comp_norm and comp_norm != "unknown":
        same_company = db.query(Job).filter(Job.company.ilike(comp_norm)).all()
        for c in same_company:
            if exclude_job_id and c.id == exclude_job_id:
                continue
            if jaccard_similarity(title, c.title) >= 0.82:
                return c
    return None


def has_duplicate_application(db: Session, job_id: int) -> Application | None:
    """Check if this job or any marked duplicate of it already has an active/submitted application."""
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        return None
    related_ids = {job.id}
    if job.duplicate_of_id:
        related_ids.add(job.duplicate_of_id)
    # Also any jobs sharing the exact same content_hash
    siblings = db.query(Job.id).filter(Job.content_hash == job.content_hash).all()
    related_ids.update(s[0] for s in siblings)
    return (
        db.query(Application)
        .filter(
            Application.job_id.in_(related_ids),
            Application.status.in_(["submitted", "interview", "assessment", "offer"]),
        )
        .first()
    )
