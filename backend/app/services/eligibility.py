"""Deterministic remote-only and India/global geographical eligibility engine."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


# Hard non-remote patterns (if present without explicit remote override, reject!)
_HYBRID_RE = re.compile(
    r"\b(hybrid|days?\s+(?:a|per)\s+week\s+(?:in|at)\s+(?:the\s+)?office|"
    r"in[- ]office\s+\d+\s+days?|partial(?:ly)?\s+remote|semi[- ]remote|"
    r"\d+\s+days?\s+on[- ]?site)\b",
    re.IGNORECASE,
)
_ONSITE_RE = re.compile(
    r"\b(on[- ]?site\s+only|onsite\s+only|100%\s+on[- ]?site|in[- ]?office\s+only|"
    r"office[- ]based|physical\s+attendance|relocation\s+required|"
    r"must\s+relocate|work\s+from\s+(?:our|the)\s+office|no\s+remote|"
    r"not\s+(?:a\s+)?remote|in[- ]person\s+role)\b",
    re.IGNORECASE,
)
_REMOTE_RE = re.compile(
    r"\b(remote|work\s+from\s+home|wfh|work\s+from\s+anywhere|wfa|distributed\s+team|"
    r"fully\s+remote|100%\s+remote|telecommute|anywhere\s+in\s+the\s+world)\b",
    re.IGNORECASE,
)

# Explicit India / Worldwide / APAC acceptance
_INDIA_RE = re.compile(r"\b(india|indian|ist\s+timezone|asia/kolkata|bengaluru|bangalore|mumbai|delhi|hyderabad|pune|chennai)\b", re.I)
_WORLDWIDE_RE = re.compile(
    r"\b(worldwide|anywhere(?:\s+in\s+the\s+world)?|global(?:ly)?|all\s+countries|"
    r"any\s+location|any\s+country|location[- ]independent|international\s+applicants|"
    r"remote[- ]first\s+global|work\s+from\s+anywhere)\b",
    re.I,
)
_APAC_RE = re.compile(r"\b(apac|asia[- ]pacific|south\s+asia|asia\s+timezone|emea\s*/?\s*apac|india\s*/?\s*apac)\b", re.I)

# Explicit non-India geographic restrictions
_RESTRICTED_PATTERNS = [
    (re.compile(r"\b(?:us|u\.s\.?|usa|united\s+states)\s+(?:only|based\s+only|residents?\s+only|citizens?\s+only)\b", re.I), "US-only restriction"),
    (re.compile(r"\b(?:must\s+reside|must\s+be\s+located|must\s+live|authorized\s+to\s+work)\s+(?:in|within)\s+(?:the\s+)?(?:us|u\.s\.?|usa|united\s+states|canada|uk|united\s+kingdom|eu|europe|european\s+union|australia|germany|france|netherlands|ireland|singapore|japan)\b", re.I), "Foreign residency/work-auth restriction"),
    (re.compile(r"\b(?:eu|europe|european\s+union|emea|uk|united\s+kingdom|canada|latam|north\s+america|australia|anz)\s+only\b", re.I), "Non-India regional restriction"),
    (re.compile(r"\b(?:us|uk|eu)\s+work\s+authorization\s+required\b", re.I), "Foreign work authorization required"),
    (re.compile(r"\b(?:us\s+citizen|green\s+card|security\s+clearance|ts/sci|w-?2\s+only)\b", re.I), "US citizenship/clearance/W2 restriction"),
    (re.compile(r"\bno\s+(?:international|offshore|india)\b", re.I), "Excludes international/India applicants"),
    (re.compile(r"\b(?:excluding|except|not\s+accepting)\s+india\b", re.I), "Explicitly excludes India"),
]

# Simple location-field restrictions like "USA", "United Kingdom", "Germany" with no worldwide/India cue
_FOREIGN_ONLY_LOC_RE = re.compile(
    r"^\s*(?:remote\s*[-–:,/(]?\s*)?(?:us|u\.s\.|usa|united\s+states|uk|united\s+kingdom|"
    r"canada|germany|france|spain|italy|poland|brazil|mexico|australia|ireland|netherlands|"
    r"sweden|switzerland|eu|europe|emea|latam|north\s+america|americas|california|new\s+york|"
    r"texas|london|berlin|toronto|sydney)\s*\)?\s*$",
    re.IGNORECASE,
)


@dataclass
class EligibilityResult:
    remote_status: str  # remote, hybrid, onsite, unknown
    india_eligible: bool
    eligibility_tier: str  # worldwide, india, apac, restricted_other, unknown
    location_score: float  # 0..100
    hard_rejected: bool
    reasons: list[str] = field(default_factory=list)
    countries_eligible: list[str] = field(default_factory=list)
    geographic_restrictions: list[str] = field(default_factory=list)
    timezone_requirements: str = ""
    work_auth_requirements: str = ""
    flagged_for_review: bool = False


_TIMEZONE_RE = re.compile(
    r"\b((?:UTC|GMT)\s*[+-]?\d{1,2}(?::\d{2})?(?:\s*(?:to|[-–])\s*(?:UTC|GMT)?\s*[+-]?\d{1,2}(?::\d{2})?)?|"
    r"(?:EST|EDT|PST|PDT|CST|CDT|IST|CET|CEST|BST|AEST|SGT|JST)\s*(?:timezone|time\s*zone|overlap|hours)?|"
    r"async(?:hronous)?\s*/?\s*any\s+time\s*zone|flexible\s+time\s*zone|"
    r"\d+\s*hours?\s+overlap\s+with\s+(?:US|EU|UK|EST|PST|CET|IST))\b",
    re.IGNORECASE,
)
_WORK_AUTH_RE = re.compile(
    r"\b((?:US|UK|EU|Canadian|Australian|Indian)\s+work\s+authorization\s+(?:required|preferred)|"
    r"authorized\s+to\s+work\s+in\s+(?:the\s+)?[A-Za-z ]{2,25}|"
    r"no\s+visa\s+sponsorship|visa\s+sponsorship\s+(?:available|not\s+available)|"
    r"W-?2\s+only|C2C\s+allowed|independent\s+contractor|B2B\s+contract)\b",
    re.IGNORECASE,
)
_COUNTRY_NAMES = [
    "India", "United States", "Canada", "United Kingdom", "Germany", "France",
    "Netherlands", "Ireland", "Spain", "Italy", "Poland", "Australia", "New Zealand",
    "Singapore", "Japan", "Brazil", "Mexico", "UAE", "Europe", "APAC", "EMEA", "LATAM",
]


def _extract_global_metadata(text: str, loc: str) -> tuple[list[str], list[str], str, str]:
    """Extract preserved geographic, timezone & work-auth details without discarding listings."""
    countries: list[str] = []
    combined = f"{loc}\n{text[:4000]}"
    if _WORLDWIDE_RE.search(combined):
        countries.append("Worldwide")
    for c in _COUNTRY_NAMES:
        if re.search(r"\b" + re.escape(c) + r"\b", combined, re.I):
            countries.append(c)
    if re.search(r"\b(us|u\.s\.|usa)\b", loc, re.I) and "United States" not in countries:
        countries.append("United States")
    if re.search(r"\b(uk)\b", loc, re.I) and "United Kingdom" not in countries:
        countries.append("United Kingdom")
    if re.search(r"\b(eu)\b", loc, re.I) and "Europe" not in countries:
        countries.append("Europe")

    restrictions: list[str] = []
    for pattern, label in _RESTRICTED_PATTERNS:
        if pattern.search(combined):
            restrictions.append(label)

    tz_m = _TIMEZONE_RE.search(combined)
    tz_text = tz_m.group(0).strip() if tz_m else ""
    wa_m = _WORK_AUTH_RE.search(combined)
    wa_text = wa_m.group(0).strip() if wa_m else ""
    return list(dict.fromkeys(countries)), list(dict.fromkeys(restrictions)), tz_text[:200], wa_text[:200]


def evaluate_remote_and_india_eligibility(
    title: str,
    description: str,
    location_raw: str = "",
    platform_is_remote_only: bool = False,
) -> EligibilityResult:
    """
    Evaluate global remote status & India/worldwide eligibility while extracting ALL
    geographic, timezone, and work-authorization metadata for preservation & review.
    Never silently discards a discovered opportunity!
    """
    reasons: list[str] = []
    combined = f"{title}\n{location_raw}\n{description[:4000]}"
    loc = (location_raw or "").strip()
    countries, restrictions, tz_text, wa_text = _extract_global_metadata(description, loc)

    # Step 1: Remote vs Hybrid vs On-site
    has_hybrid = bool(_HYBRID_RE.search(combined))
    has_onsite = bool(_ONSITE_RE.search(combined))
    has_remote = platform_is_remote_only or bool(_REMOTE_RE.search(combined))

    if has_hybrid:
        restrictions.append("Hybrid / partial in-office requirement")
        return EligibilityResult(
            remote_status="hybrid",
            india_eligible=False,
            eligibility_tier="restricted_other",
            location_score=0.0,
            hard_rejected=True,
            reasons=["Flagged: hybrid or partial in-office requirement detected (auto-apply blocked; preserved for reference)."],
            countries_eligible=countries,
            geographic_restrictions=list(dict.fromkeys(restrictions)),
            timezone_requirements=tz_text,
            work_auth_requirements=wa_text,
            flagged_for_review=True,
        )
    if has_onsite and not re.search(r"remote\s+or\s+on[- ]?site", combined, re.I):
        restrictions.append("On-site / relocation requirement")
        return EligibilityResult(
            remote_status="onsite",
            india_eligible=False,
            eligibility_tier="restricted_other",
            location_score=0.0,
            hard_rejected=True,
            reasons=["Flagged: on-site / office-based / relocation requirement detected (auto-apply blocked; preserved for reference)."],
            countries_eligible=countries,
            geographic_restrictions=list(dict.fromkeys(restrictions)),
            timezone_requirements=tz_text,
            work_auth_requirements=wa_text,
            flagged_for_review=True,
        )
    if not has_remote:
        if loc and not re.search(r"remote|anywhere|worldwide|global", loc, re.I):
            restrictions.append(f"Remote status unconfirmed (location: '{loc}')")
            return EligibilityResult(
                remote_status="onsite",
                india_eligible=False,
                eligibility_tier="restricted_other",
                location_score=0.0,
                hard_rejected=True,
                reasons=[f"Flagged: no remote work confirmation found (location: '{loc}'). Preserved for review."],
                countries_eligible=countries,
                geographic_restrictions=list(dict.fromkeys(restrictions)),
                timezone_requirements=tz_text,
                work_auth_requirements=wa_text,
                flagged_for_review=True,
            )
        restrictions.append("Remote eligibility unclear — verify manually")
        return EligibilityResult(
            remote_status="unknown",
            india_eligible=False,
            eligibility_tier="unknown",
            location_score=30.0,
            hard_rejected=True,
            reasons=["Flagged: remote status is unclear — preserved for manual review."],
            countries_eligible=countries,
            geographic_restrictions=list(dict.fromkeys(restrictions)),
            timezone_requirements=tz_text,
            work_auth_requirements=wa_text,
            flagged_for_review=True,
        )

    # Step 2: Check explicit geographic restrictions excluding India
    allows_india_explicit = bool(_INDIA_RE.search(loc)) or bool(
        re.search(r"\b(?:accepting|open\s+to|hiring\s+in|eligible\s+in)\b.{0,40}\bindia\b", combined, re.I)
    )
    allows_worldwide = bool(_WORLDWIDE_RE.search(loc)) or bool(
        re.search(r"\b(?:worldwide|anywhere\s+in\s+the\s+world|open\s+worldwide|global\s+remote|work\s+from\s+anywhere)\b", combined, re.I)
    )
    allows_apac = bool(_APAC_RE.search(loc)) or bool(_APAC_RE.search(description[:2500]))

    for pattern, label in _RESTRICTED_PATTERNS:
        if pattern.search(combined):
            if allows_india_explicit and "excludes india" not in label.lower():
                continue
            return EligibilityResult(
                remote_status="remote",
                india_eligible=False,
                eligibility_tier="restricted_other",
                location_score=0.0,
                hard_rejected=True,
                reasons=[f"Flagged: remote role has {label} (preserved for review; verify eligibility before applying)."],
                countries_eligible=countries,
                geographic_restrictions=list(dict.fromkeys(restrictions)),
                timezone_requirements=tz_text,
                work_auth_requirements=wa_text,
                flagged_for_review=True,
            )

    if loc and _FOREIGN_ONLY_LOC_RE.match(loc) and not allows_india_explicit and not allows_worldwide:
        restrictions.append(f"Location restricted to '{loc}'")
        return EligibilityResult(
            remote_status="remote",
            india_eligible=False,
            eligibility_tier="restricted_other",
            location_score=0.0,
            hard_rejected=True,
            reasons=[f"Flagged: remote location appears restricted to '{loc}' (preserved for review)."],
            countries_eligible=countries,
            geographic_restrictions=list(dict.fromkeys(restrictions)),
            timezone_requirements=tz_text,
            work_auth_requirements=wa_text,
            flagged_for_review=True,
        )

    # Step 3: Classify eligible tier
    if allows_india_explicit:
        reasons.append("100% remote and explicitly mentions India eligibility.")
        return EligibilityResult("remote", True, "india", 100.0, False, reasons, countries or ["India"], restrictions, tz_text, wa_text, False)
    if allows_worldwide:
        reasons.append("100% remote and open worldwide / anywhere.")
        return EligibilityResult("remote", True, "worldwide", 100.0, False, reasons, countries or ["Worldwide"], restrictions, tz_text, wa_text, False)
    if allows_apac:
        reasons.append("100% remote and includes APAC / Asia region.")
        return EligibilityResult("remote", True, "apac", 90.0, False, reasons, countries or ["APAC"], restrictions, tz_text, wa_text, False)
    if not loc or re.fullmatch(r"\s*remote\s*", loc, re.I):
        reasons.append("Remote listing without explicit country restriction; flagged to verify geographic eligibility.")
        return EligibilityResult("remote", True, "unknown", 68.0, False, reasons, countries, restrictions, tz_text, wa_text, True)

    if "india" in loc.lower():
        reasons.append(f"100% remote; location includes India ({loc}).")
        return EligibilityResult("remote", True, "india", 100.0, False, reasons, countries or ["India"], restrictions, tz_text, wa_text, False)

    restrictions.append(f"Remote eligibility unclear for '{loc}'")
    reasons.append(f"Flagged: remote location '{loc}' does not confirm worldwide/India acceptance — preserved for review.")
    return EligibilityResult("remote", False, "restricted_other", 20.0, True, reasons, countries, list(dict.fromkeys(restrictions)), tz_text, wa_text, True)
