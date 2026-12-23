"""Modular job discovery adapters for public APIs and RSS feeds."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Optional

import feedparser
import httpx
from bs4 import BeautifulSoup

from app.core.logging import logger
from app.services.discovery.base import BasePlatformAdapter, DiscoveredJob
from app.services.skills_taxonomy import extract_skills_from_text


def _strip_html(html: str) -> str:
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    return re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))


def _parse_salary_nums(text: str) -> tuple[Optional[float], Optional[float], str]:
    if not text:
        return None, None, "USD"
    currency = "INR" if ("₹" in text or "inr" in text.lower()) else ("EUR" if "€" in text else ("GBP" if "£" in text else "USD"))
    nums = re.findall(r"(\d[\d,]*)(k)?", text, flags=re.IGNORECASE)
    vals: list[float] = []
    for raw_num, has_k in nums[:2]:
        try:
            v = float(raw_num.replace(",", ""))
            if has_k:
                v *= 1000
            if v >= 500:  # ignore stray small numbers
                vals.append(v)
        except ValueError:
            pass
    if len(vals) >= 2:
        return min(vals), max(vals), currency
    if len(vals) == 1:
        return vals[0], vals[0], currency
    return None, None, currency


class RemotiveAdapter(BasePlatformAdapter):
    slug = "remotive"
    name = "Remotive"
    category = "remote"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = True

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        params: dict[str, Any] = {"limit": limit}
        if query:
            params["search"] = query
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://remotive.com/api/remote-jobs",
                params=params,
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        results: list[DiscoveredJob] = []
        for item in (data.get("jobs") or [])[:limit]:
            desc = _strip_html(item.get("description", ""))
            sal_raw = item.get("salary") or ""
            smin, smax, cur = _parse_salary_nums(sal_raw)
            loc = item.get("candidate_required_location") or "Worldwide"
            posted = None
            if item.get("publication_date"):
                try:
                    posted = datetime.fromisoformat(str(item["publication_date"]).replace("Z", "+00:00"))
                except ValueError:
                    pass
            emp = (item.get("job_type") or "full_time").lower()
            is_free = emp in {"freelance", "contract"}
            job = DiscoveredJob(
                platform=self.slug,
                external_id=str(item.get("id", item.get("url", ""))),
                source_url=item.get("url", ""),
                company=item.get("company_name", "Unknown"),
                title=item.get("title", "Untitled Role"),
                description=desc,
                location_raw=f"Remote - {loc}",
                employment_type="freelance" if "freelance" in emp else ("contract" if "contract" in emp else ("part_time" if "part" in emp else ("internship" if "intern" in emp else "full_time"))),
                is_freelance=is_free,
                category=item.get("category") or "General",
                salary_min=smin,
                salary_max=smax,
                salary_currency=cur,
                salary_raw=sal_raw,
                skills_required=sorted(set((item.get("tags") or []) + extract_skills_from_text(desc)))[:20],
                posted_at=posted,
                raw_payload={"remotive_id": item.get("id"), "category": item.get("category")},
            )
            results.append(job)
        return results


class RemoteOKAdapter(BasePlatformAdapter):
    slug = "remoteok"
    name = "Remote OK"
    category = "remote"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = True

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://remoteok.com/api",
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        q_low = (query or "").lower()
        results: list[DiscoveredJob] = []
        for item in data:
            if not isinstance(item, dict) or not item.get("position"):
                continue
            title = item.get("position", "")
            tags = [str(t) for t in (item.get("tags") or [])]
            if q_low and q_low not in title.lower() and not any(q_low in t.lower() for t in tags):
                continue
            desc = _strip_html(item.get("description", ""))
            loc = item.get("location") or "Worldwide"
            smin = item.get("salary_min") or None
            smax = item.get("salary_max") or None
            sal_raw = f"${smin:,.0f} - ${smax:,.0f}" if (smin and smax) else ""
            posted = None
            if item.get("date"):
                try:
                    posted = datetime.fromisoformat(str(item["date"]).replace("Z", "+00:00"))
                except ValueError:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("id", item.get("slug", ""))),
                    source_url=item.get("url") or item.get("apply_url") or "",
                    company=item.get("company", "Unknown"),
                    title=title,
                    description=desc,
                    location_raw=f"Remote - {loc}",
                    employment_type="full_time",
                    category=tags[0].title() if tags else "Remote",
                    salary_min=float(smin) if smin else None,
                    salary_max=float(smax) if smax else None,
                    salary_currency="USD",
                    salary_raw=sal_raw,
                    skills_required=sorted(set(tags + extract_skills_from_text(desc)))[:20],
                    posted_at=posted,
                    raw_payload={"slug": item.get("slug")},
                )
            )
            if len(results) >= limit:
                break
        return results


class JobicyAdapter(BasePlatformAdapter):
    slug = "jobicy"
    name = "Jobicy"
    category = "remote"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = True

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        params: dict[str, Any] = {"count": min(limit, 50)}
        if query:
            params["tag"] = query
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://jobicy.com/api/v2/remote-jobs",
                params=params,
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        results: list[DiscoveredJob] = []
        for item in (data.get("jobs") or [])[:limit]:
            desc = _strip_html(item.get("jobDescription") or item.get("jobExcerpt") or "")
            smin = item.get("annualSalaryMin") or None
            smax = item.get("annualSalaryMax") or None
            cur = item.get("salaryCurrency") or "USD"
            sal_raw = f"{cur} {smin} - {smax}" if (smin and smax) else ""
            posted = None
            if item.get("pubDate"):
                try:
                    posted = datetime.fromisoformat(str(item["pubDate"]).replace("Z", "+00:00"))
                except ValueError:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("id", item.get("url", ""))),
                    source_url=item.get("url", ""),
                    company=item.get("companyName", "Unknown"),
                    title=item.get("jobTitle", "Untitled Role"),
                    description=desc,
                    location_raw=f"Remote - {item.get('jobGeo') or 'Anywhere'}",
                    employment_type="contract" if "contract" in str(item.get("jobType", "")).lower() else "full_time",
                    category=", ".join(item.get("jobIndustry") or []) if isinstance(item.get("jobIndustry"), list) else str(item.get("jobIndustry") or "General"),
                    salary_min=float(smin) if smin else None,
                    salary_max=float(smax) if smax else None,
                    salary_currency=cur,
                    salary_raw=sal_raw,
                    seniority=str(item.get("jobLevel") or "unknown").lower(),
                    skills_required=extract_skills_from_text(desc)[:20],
                    posted_at=posted,
                )
            )
        return results


class HimalayasAdapter(BasePlatformAdapter):
    slug = "himalayas"
    name = "Himalayas"
    category = "remote"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = True

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        params = {"limit": min(limit, 50)}
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://himalayas.app/jobs/api",
                params=params,
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        q_low = (query or "").lower()
        results: list[DiscoveredJob] = []
        for item in (data.get("jobs") or []):
            title = item.get("title", "")
            desc = _strip_html(item.get("description") or item.get("excerpt") or "")
            if q_low and q_low not in title.lower() and q_low not in desc.lower():
                continue
            restrictions = item.get("locationRestrictions") or []
            loc = ", ".join(restrictions) if restrictions else "Worldwide"
            smin = item.get("minSalary") or None
            smax = item.get("maxSalary") or None
            cur = item.get("currency") or "USD"
            sal_raw = f"{cur} {smin} - {smax}" if (smin and smax) else ""
            posted = None
            if item.get("pubDate"):
                try:
                    posted = datetime.fromtimestamp(int(item["pubDate"]), tz=timezone.utc)
                except Exception:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("guid", item.get("applicationLink", title))),
                    source_url=item.get("applicationLink") or "",
                    company=item.get("companyName", "Unknown"),
                    title=title,
                    description=desc,
                    location_raw=f"Remote - {loc}",
                    employment_type="full_time" if "full" in str(item.get("employmentType", "")).lower() else "contract",
                    category=", ".join((item.get("categories") or [])[:2]) or "Remote",
                    salary_min=float(smin) if smin else None,
                    salary_max=float(smax) if smax else None,
                    salary_currency=cur,
                    salary_raw=sal_raw,
                    seniority=", ".join(item.get("seniority") or []).lower() or "unknown",
                    skills_required=extract_skills_from_text(desc)[:20],
                    posted_at=posted,
                )
            )
            if len(results) >= limit:
                break
        return results


class WorkingNomadsAdapter(BasePlatformAdapter):
    slug = "workingnomads"
    name = "Working Nomads"
    category = "remote"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = True

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://www.workingnomads.com/api/exposed_jobs/",
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        q_low = (query or "").lower()
        results: list[DiscoveredJob] = []
        for item in data:
            title = item.get("title", "")
            desc = _strip_html(item.get("description") or "")
            if q_low and q_low not in title.lower() and q_low not in desc.lower():
                continue
            posted = None
            if item.get("pub_date"):
                try:
                    posted = datetime.fromisoformat(str(item["pub_date"]).replace("Z", "+00:00"))
                except ValueError:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("url", f"{item.get('company_name')}:{title}")),
                    source_url=item.get("url", ""),
                    company=item.get("company_name", "Unknown"),
                    title=title,
                    description=desc,
                    location_raw=f"Remote - {item.get('location') or 'Worldwide'}",
                    employment_type="full_time",
                    category=item.get("category_name") or "Remote",
                    skills_required=extract_skills_from_text(desc)[:20],
                    posted_at=posted,
                )
            )
            if len(results) >= limit:
                break
        return results


class RSSAdapter(BasePlatformAdapter):
    is_remote_only = True
    integration_status = "working_rss"
    discovery_method = "rss_feed"

    def __init__(self, slug: str, name: str, feed_urls: list[str], category: str = "remote"):
        self.slug = slug
        self.name = name
        self.feed_urls = feed_urls
        self.category = category

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        q_low = (query or "").lower()
        results: list[DiscoveredJob] = []
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            for feed_url in self.feed_urls:
                try:
                    resp = await client.get(feed_url, headers={"User-Agent": self.user_agent})
                    resp.raise_for_status()
                    parsed = feedparser.parse(resp.text)
                    for entry in parsed.entries:
                        raw_title = entry.get("title", "Untitled Role")
                        company = "Unknown"
                        title = raw_title
                        if ":" in raw_title:
                            company, title = [x.strip() for x in raw_title.split(":", 1)]
                        desc = _strip_html(entry.get("summary") or entry.get("description") or "")
                        if q_low and q_low not in raw_title.lower() and q_low not in desc.lower():
                            continue
                        posted = None
                        if entry.get("published"):
                            try:
                                posted = parsedate_to_datetime(entry["published"])
                            except Exception:
                                pass
                        loc = entry.get("region") or "Worldwide"
                        results.append(
                            DiscoveredJob(
                                platform=self.slug,
                                external_id=str(entry.get("id") or entry.get("link") or raw_title),
                                source_url=entry.get("link", ""),
                                company=company,
                                title=title,
                                description=desc,
                                location_raw=f"Remote - {loc}",
                                employment_type="full_time",
                                category=entry.get("category") or "Remote",
                                skills_required=extract_skills_from_text(desc)[:20],
                                posted_at=posted,
                            )
                        )
                        if len(results) >= limit:
                            return results
                except Exception as exc:
                    logger.warning("RSS fetch failed for %s (%s): %s", self.slug, feed_url, exc)
        return results


ADAPTER_MAP: dict[str, BasePlatformAdapter] = {
    "remotive": RemotiveAdapter(),
    "remoteok": RemoteOKAdapter(),
    "jobicy": JobicyAdapter(),
    "himalayas": HimalayasAdapter(),
    "workingnomads": WorkingNomadsAdapter(),
    "weworkremotely": RSSAdapter(
        slug="weworkremotely",
        name="We Work Remotely",
        feed_urls=[
            "https://weworkremotely.com/remote-jobs.rss",
        ],
    ),
    "jobspresso": RSSAdapter(
        slug="jobspresso",
        name="Jobspresso",
        feed_urls=[
            "https://jobspresso.co/feed/?post_type=job_listing",
        ],
    ),
}


def get_adapter(slug: str) -> Optional[BasePlatformAdapter]:
    return ADAPTER_MAP.get(slug)
