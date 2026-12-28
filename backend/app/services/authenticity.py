"""Independent Opportunity Authenticity Scoring Engine & 18-status taxonomy."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

OPPORTUNITY_STATUSES: list[str] = [
    "DISCOVERED",
    "AUTHENTICITY_CHECK_PENDING",
    "VERIFIED",
    "ADDITIONAL_VERIFICATION_REQUIRED",
    "SUSPICIOUS",
    "MATCHED",
    "EXCELLENT_MATCH",
    "RESUME_READY",
    "AUTOMATIC_APPLICATION_AVAILABLE",
    "APPLICATION_IN_PROGRESS",
    "SUCCESSFULLY_SUBMITTED",
    "CAPTCHA_BLOCKED",
    "LOGIN_REQUIRED",
    "UNSUPPORTED_APPLICATION",
    "MANUAL_APPLICATION_REQUIRED",
    "APPLICATION_FAILED",
    "EXPIRED",
    "DUPLICATE_REFERENCE",
]

# Known legitimate remote/job/freelance board domains
_TRUSTED_DOMAINS = {
    "remotive.com", "remoteok.com", "jobicy.com", "himalayas.app", "weworkremotely.com",
    "workingnomads.com", "jobspresso.co", "wellfound.com", "linkedin.com", "indeed.com",
    "glassdoor.com", "ziprecruiter.com", "greenhouse.io", "lever.co", "ashbyhq.com",
    "workday.com", "myworkdayjobs.com", "smartrecruiters.com", "breezy.hr", "bamboohr.com",
    "naukri.com", "foundit.in", "internshala.com", "instahyre.com", "cutshort.io",
    "hirist.com", "upwork.com", "fiverr.com", "freelancer.com", "contra.com",
    "toptal.com", "usebraintrust.com", "outlier.ai", "dataannotation.tech", "oneforma.com",
    "crowdgen.com", "telusdigital.com", "rws.com", "clickworker.com", "toloka.ai",
    "prolific.com", "utest.com", "testbirds.com", "testlio.com", "ycombinator.com",
    "workatastartup.com", "google.com", "arc.dev", "flexiple.com", "gun.io",
    "truelancer.com", "guru.com", "peopleperhour.com", "workana.com", "remote.co",
    "dynamitejobs.com", "nodesk.co", "justremote.co", "crossover.com", "hiring.cafe",
    "4dayweek.io", "arbeitnow.com", "realworkfromanywhere.com", "cryptojobslist.com",
    "python.org", "authenticjobs.com", "golangprojects.com", "jobs.wordpress.net",
    "landing.jobs", "news.ycombinator.com", "job-boards.greenhouse.io", "jobs.ashbyhq.com",
    "gitlab.com", "canonical.com", "supabase.com", "linear.app", "openai.com",
}

_SHORTENER_DOMAINS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "cutt.ly", "is.gd", "rb.gy"}

_SUSPICIOUS_PATTERNS = [
    (re.compile(r"\b(registration\s+fee|security\s+deposit|pay\s+to\s+apply|training\s+fee|joining\s+fee)\b", re.I), "Asks applicant to pay a fee", 45),
    (re.compile(r"\b(wire\s+transfer|western\s+union|crypto\s+deposit|gift\s*card|buy\s+(?:your\s+own\s+)?equipment\s+via\s+check)\b", re.I), "Requests risky payment/check transfer", 50),
    (re.compile(r"\b(send\s+(?:your\s+)?otp|bank\s+password|atm\s+pin|seed\s+phrase|credit\s+card\s+number\s+to\s+apply)\b", re.I), "Requests sensitive OTP/banking credentials", 60),
    (re.compile(r"\b(whatsapp\s+only|telegram\s+only|dm\s+on\s+telegram|contact\s+hr\s+on\s+telegram)\b", re.I), "Redirects exclusively to WhatsApp/Telegram", 25),
    (re.compile(r"\b(guaranteed\s+income|earn\s+\$\d{4,}\s+(?:per|a)\s+(?:day|week)\s+no\s+experience|easy\s+money)\b", re.I), "Unrealistic guaranteed-income claim", 30),
    (re.compile(r"\b(ssn\s+required\s+before\s+interview|passport\s+scan\s+before\s+interview)\b", re.I), "Requests ID/SSN prematurely", 35),
]


@dataclass
class AuthenticityResult:
    score: float  # 0..100
    status: str  # VERIFIED, ADDITIONAL_VERIFICATION_REQUIRED, SUSPICIOUS
    breakdown: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    red_flags: list[str] = field(default_factory=list)


def _extract_host(url: str) -> str:
    if not url or url.startswith("/"):
        return ""
    try:
        host = urlparse(url).netloc.lower()
        return host.removeprefix("www.")
    except Exception:
        return ""


def _is_trusted_domain(host: str) -> bool:
    if not host:
        return False
    return any(host == d or host.endswith(f".{d}") for d in _TRUSTED_DOMAINS)


def evaluate_opportunity_authenticity(
    company: str,
    title: str,
    description: str,
    source_url: str = "",
    direct_application_url: str = "",
    platform: str = "",
    is_expired: bool = False,
    injection_warning: bool = False,
    is_sample: bool = False,
) -> AuthenticityResult:
    """
    Calculate an independent Authenticity Score (0-100) separate from Job Match Score.
    Never discards the job — flags suspicious listings for caution & review.
    """
    reasons: list[str] = []
    red_flags: list[str] = []

    # 1. Company Identity (0-20)
    comp = (company or "").strip()
    comp_low = comp.lower()
    if not comp or comp_low in {"unknown", "confidential", "n/a", "hiring company", "stealth"}:
        company_score = 8.0
        reasons.append("Company identity is unlisted or confidential — verify employer before sharing personal info.")
    elif len(comp) >= 2:
        company_score = 20.0
        reasons.append(f"Employer name listed: '{comp}'.")
    else:
        company_score = 10.0

    # 2. Official Website / Application Domain (0-25)
    apply_url = direct_application_url or source_url
    host = _extract_host(apply_url)
    if is_sample or platform == "mock_portal":
        domain_score = 20.0
        reasons.append("Local fictional test listing (mock_portal) — not a real employer vacancy.")
    elif not apply_url:
        domain_score = 8.0
        reasons.append("No direct application URL preserved yet — verify original vacancy before applying.")
    elif host in _SHORTENER_DOMAINS:
        domain_score = 4.0
        red_flags.append(f"Uses URL shortener ({host}) — inspect final destination carefully.")
    elif re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host):
        domain_score = 2.0
        red_flags.append("Application link uses a raw IP address instead of an official domain.")
    elif _is_trusted_domain(host):
        domain_score = 25.0
        reasons.append(f"Application domain '{host}' matches a known job board or ATS.")
    elif apply_url.startswith("https://"):
        domain_score = 18.0
        reasons.append(f"Uses HTTPS domain '{host}' (not in built-in trusted list — confirm company website).")
    else:
        domain_score = 8.0
        red_flags.append("Application URL does not use HTTPS.")

    # 3. Listing Consistency & Detail (0-20)
    desc_len = len((description or "").strip())
    if desc_len >= 220:
        consistency_score = 20.0
        reasons.append("Detailed job description provided.")
    elif desc_len >= 80:
        consistency_score = 14.0
        reasons.append("Moderate description detail; review role specifics before applying.")
    else:
        consistency_score = 7.0
        reasons.append("Very short or sparse description — additional verification recommended.")

    # 4. Suspicious Requests Check (0-25)
    susp_score = 25.0
    combined = f"{title}\n{description}"
    for pattern, msg, penalty in _SUSPICIOUS_PATTERNS:
        if pattern.search(combined):
            susp_score = max(0.0, susp_score - penalty)
            red_flags.append(msg)
    if injection_warning:
        susp_score = max(0.0, susp_score - 15.0)
        red_flags.append("Listing contains prompt-injection / instruction-override text.")

    # 5. Vacancy Availability (0-10)
    if is_expired:
        avail_score = 0.0
        reasons.append("Vacancy appears expired or closed.")
    else:
        avail_score = 10.0

    total = company_score + domain_score + consistency_score + susp_score + avail_score
    # Additional severe penalty when multiple scam red flags stack up so scores stay honest
    if len(red_flags) >= 2:
        total -= min(40.0, (len(red_flags) - 1) * 15.0)
    if susp_score == 0.0:
        total = min(total, 30.0)
    total = round(max(0.0, min(100.0, total)), 1)

    if red_flags and (susp_score <= 10.0 or total < 45.0):
        status = "SUSPICIOUS"
    elif total >= 75.0 and not red_flags:
        status = "VERIFIED"
    else:
        status = "ADDITIONAL_VERIFICATION_REQUIRED"

    all_reasons = [f"RED FLAG: {f}" for f in red_flags] + reasons
    return AuthenticityResult(
        score=total,
        status=status,
        breakdown={
            "company_identity": company_score,
            "official_domain": domain_score,
            "listing_consistency": consistency_score,
            "suspicious_requests": susp_score,
            "vacancy_availability": avail_score,
        },
        reasons=all_reasons,
        red_flags=red_flags,
    )
