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


class FourDayWeekAdapter(BasePlatformAdapter):
    slug = "fourdayweek"
    name = "4 Day Week"
    category = "remote"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = True

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://4dayweek.io/api",
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        q_low = (query or "").lower()
        results: list[DiscoveredJob] = []
        for item in (data.get("jobs") or []):
            if item.get("is_remote") is False:
                continue
            title = item.get("title") or "Untitled Role"
            desc = _strip_html(item.get("description") or "")
            if q_low and q_low not in title.lower() and q_low not in desc.lower():
                continue
            loc_parts = [p for p in (item.get("location_city"), item.get("location_country"), item.get("location_continent")) if p]
            loc = item.get("location_original") or ", ".join(loc_parts) or "Worldwide"
            posted = None
            if item.get("posted"):
                try:
                    posted = datetime.fromtimestamp(int(item["posted"]), tz=timezone.utc)
                except Exception:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("id_str") or item.get("slug") or item.get("url")),
                    source_url=item.get("url") or "",
                    company=item.get("company_name") or "Unknown",
                    title=title,
                    description=desc,
                    location_raw=f"Remote - {loc}",
                    employment_type="full_time",
                    category=item.get("category") or "Remote",
                    seniority=str(item.get("level") or "unknown").lower(),
                    skills_required=extract_skills_from_text(f"{title} {desc}")[:20],
                    posted_at=posted,
                )
            )
            if len(results) >= limit:
                break
        return results


class FreelancerAdapter(BasePlatformAdapter):
    slug = "freelancer"
    name = "Freelancer.com"
    category = "freelance"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = True

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        params: dict[str, Any] = {
            "limit": min(limit, 50),
            "compact": "true",
            "full_description": "true",
            "job_details": "true",
        }
        if query:
            params["query"] = query
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://www.freelancer.com/api/projects/0.1/projects/active/",
                params=params,
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        projects = ((data.get("result") or {}).get("projects") or [])
        results: list[DiscoveredJob] = []
        for item in projects:
            if item.get("deleted") or item.get("nonpublic") or item.get("local"):
                continue
            title = item.get("title") or "Freelance Project"
            desc = _strip_html(item.get("description") or item.get("preview_description") or "")
            seo = item.get("seo_url") or ""
            url = f"https://www.freelancer.com/projects/{seo.lstrip('/')}" if seo else "https://www.freelancer.com/jobs/"
            cur = ((item.get("currency") or {}).get("code")) or "USD"
            bud = item.get("budget") or {}
            bmin = bud.get("minimum")
            bmax = bud.get("maximum")
            budget_raw = f"{cur} {bmin} - {bmax}" if (bmin is not None and bmax is not None) else ""
            jobs_tags = [j.get("name") for j in (item.get("jobs") or []) if isinstance(j, dict) and j.get("name")]
            posted = None
            if item.get("time_submitted"):
                try:
                    posted = datetime.fromtimestamp(int(item["time_submitted"]), tz=timezone.utc)
                except Exception:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("id") or seo),
                    source_url=url,
                    company="Freelancer.com Client",
                    title=title,
                    description=desc,
                    location_raw="Remote - Worldwide (Freelance)",
                    employment_type="freelance",
                    is_freelance=True,
                    category=jobs_tags[0] if jobs_tags else "Freelance",
                    salary_min=float(bmin) if bmin else None,
                    salary_max=float(bmax) if bmax else None,
                    salary_currency=cur,
                    budget_raw=budget_raw,
                    skills_required=sorted(set(jobs_tags + extract_skills_from_text(desc)))[:20],
                    posted_at=posted,
                )
            )
            if len(results) >= limit:
                break
        return results


class ArbeitnowAdapter(BasePlatformAdapter):
    slug = "arbeitnow"
    name = "Arbeitnow"
    category = "remote"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = True

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://www.arbeitnow.com/api/job-board-api",
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        q_low = (query or "").lower()
        results: list[DiscoveredJob] = []
        for item in (data.get("data") or []):
            if not item.get("remote"):
                continue
            title = item.get("title") or "Untitled Role"
            desc = _strip_html(item.get("description") or "")
            tags = [str(t) for t in (item.get("tags") or [])]
            if q_low and q_low not in title.lower() and not any(q_low in t.lower() for t in tags):
                continue
            posted = None
            if item.get("created_at"):
                try:
                    posted = datetime.fromtimestamp(int(item["created_at"]), tz=timezone.utc)
                except Exception:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("slug") or item.get("url")),
                    source_url=item.get("url") or "",
                    company=item.get("company_name") or "Unknown",
                    title=title,
                    description=desc,
                    location_raw=f"Remote - {item.get('location') or 'Worldwide'}",
                    employment_type="full_time",
                    category=tags[0] if tags else "Remote",
                    skills_required=sorted(set(tags + extract_skills_from_text(desc)))[:20],
                    posted_at=posted,
                )
            )
            if len(results) >= limit:
                break
        return results


class LandingJobsAdapter(BasePlatformAdapter):
    slug = "landing_jobs"
    name = "Landing.jobs"
    category = "remote"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = True

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://landing.jobs/api/v1/jobs",
                params={"remote": "true", "limit": min(limit, 50)},
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        q_low = (query or "").lower()
        results: list[DiscoveredJob] = []
        for item in (data if isinstance(data, list) else []):
            title = item.get("title") or "Untitled Role"
            desc = _strip_html(f"{item.get('role_description') or ''}\n\n{item.get('main_requirements') or ''}\n\n{item.get('nice_to_have') or ''}")
            tags = [str(t) for t in (item.get("tags") or [])]
            if q_low and q_low not in title.lower() and not any(q_low in t.lower() for t in tags):
                continue
            locs = [l.get("city") or l.get("country_code") for l in (item.get("locations") or []) if isinstance(l, dict)]
            loc = ", ".join([x for x in locs if x]) or "Europe / Remote"
            posted = None
            if item.get("published_at"):
                try:
                    posted = datetime.fromisoformat(str(item["published_at"]).replace("Z", "+00:00"))
                except Exception:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("id") or item.get("url")),
                    source_url=item.get("url") or "",
                    company="Landing.jobs Employer",
                    title=title,
                    description=desc,
                    location_raw=f"Remote - {loc}",
                    employment_type="full_time",
                    category="Tech",
                    skills_required=sorted(set(tags + extract_skills_from_text(desc)))[:20],
                    posted_at=posted,
                )
            )
            if len(results) >= limit:
                break
        return results


class HNJobsAdapter(BasePlatformAdapter):
    slug = "hn_jobs"
    name = "Hacker News Jobs (YC)"
    category = "remote"
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = False

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        params: dict[str, Any] = {"tags": "job", "hitsPerPage": min(limit, 40)}
        if query:
            params["query"] = query
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://hn.algolia.com/api/v1/search_by_date",
                params=params,
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        results: list[DiscoveredJob] = []
        for item in (data.get("hits") or []):
            title = item.get("title") or ""
            url = item.get("url") or f"https://news.ycombinator.com/item?id={item.get('objectID')}"
            if not title:
                continue
            company = title.split(" (YC", 1)[0].split(" is hiring", 1)[0].strip()[:60] or "YC Startup"
            posted = None
            if item.get("created_at"):
                try:
                    posted = datetime.fromisoformat(str(item["created_at"]).replace("Z", "+00:00"))
                except Exception:
                    pass
            loc_hint = "Remote (check post)" if "remote" in title.lower() else "See YC job post"
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("objectID") or url),
                    source_url=url,
                    company=company,
                    title=title,
                    description=f"Y Combinator / Hacker News job posting: {title}",
                    location_raw=loc_hint,
                    employment_type="full_time",
                    category="Startup / YC",
                    skills_required=extract_skills_from_text(title)[:20],
                    posted_at=posted,
                )
            )
            if len(results) >= limit:
                break
        return results


class GreenhouseBoardAdapter(BasePlatformAdapter):
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = False

    def __init__(self, slug: str, name: str, board_token: str, company_name: str):
        self.slug = slug
        self.name = name
        self.board_token = board_token
        self.company_name = company_name
        self.category = "remote"

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                f"https://boards-api.greenhouse.io/v1/boards/{self.board_token}/jobs",
                params={"content": "true"},
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        q_low = (query or "").lower()
        results: list[DiscoveredJob] = []
        for item in (data.get("jobs") or []):
            loc_name = ((item.get("location") or {}).get("name")) or ""
            title = item.get("title") or "Untitled Role"
            desc = _strip_html(item.get("content") or "")
            # Focus on remote-compatible listings so we stay true to remote-only goal
            if not any(k in f"{loc_name} {title}".lower() for k in ("remote", "worldwide", "anywhere", "global", "home based", "india")):
                continue
            if q_low and q_low not in title.lower() and q_low not in desc.lower():
                continue
            posted = None
            if item.get("updated_at"):
                try:
                    posted = datetime.fromisoformat(str(item["updated_at"]).replace("Z", "+00:00"))
                except Exception:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("id") or item.get("absolute_url")),
                    source_url=item.get("absolute_url") or "",
                    company=item.get("company_name") or self.company_name,
                    title=title,
                    description=desc or f"{self.company_name} — {title} ({loc_name})",
                    location_raw=loc_name or "Remote",
                    employment_type="full_time",
                    category="Direct ATS (Greenhouse)",
                    skills_required=extract_skills_from_text(f"{title} {desc}")[:20],
                    posted_at=posted,
                )
            )
            if len(results) >= limit:
                break
        return results


class AshbyBoardAdapter(BasePlatformAdapter):
    integration_status = "working_api"
    discovery_method = "public_api"
    is_remote_only = False

    def __init__(self, slug: str, name: str, board_name: str, company_name: str):
        self.slug = slug
        self.name = name
        self.board_name = board_name
        self.company_name = company_name
        self.category = "remote"

    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                f"https://api.ashbyhq.com/posting-api/job-board/{self.board_name}",
                headers={"User-Agent": self.user_agent},
            )
            resp.raise_for_status()
            data = resp.json()
        q_low = (query or "").lower()
        results: list[DiscoveredJob] = []
        for item in (data.get("jobs") or []):
            if item.get("isListed") is False:
                continue
            loc = str(item.get("location") or "")
            is_rem = bool(item.get("isRemote")) or "remote" in str(item.get("workplaceType") or "").lower() or "remote" in loc.lower()
            if not is_rem:
                continue
            title = item.get("title") or "Untitled Role"
            desc = (item.get("descriptionPlain") or _strip_html(item.get("descriptionHtml") or "")).strip()
            if q_low and q_low not in title.lower() and q_low not in desc.lower():
                continue
            posted = None
            if item.get("publishedAt"):
                try:
                    posted = datetime.fromisoformat(str(item["publishedAt"]).replace("Z", "+00:00"))
                except Exception:
                    pass
            results.append(
                DiscoveredJob(
                    platform=self.slug,
                    external_id=str(item.get("id") or item.get("jobUrl")),
                    source_url=item.get("applyUrl") or item.get("jobUrl") or "",
                    company=self.company_name,
                    title=title,
                    description=desc,
                    location_raw=f"Remote - {loc}" if loc and "remote" not in loc.lower() else (loc or "Remote"),
                    employment_type="full_time" if "full" in str(item.get("employmentType") or "").lower() else "contract",
                    category="Direct ATS (Ashby)",
                    skills_required=extract_skills_from_text(f"{title} {desc}")[:20],
                    posted_at=posted,
                )
            )
            if len(results) >= limit:
                break
        return results


ADAPTER_MAP: dict[str, BasePlatformAdapter] = {
    "remotive": RemotiveAdapter(),
    "remoteok": RemoteOKAdapter(),
    "jobicy": JobicyAdapter(),
    "himalayas": HimalayasAdapter(),
    "workingnomads": WorkingNomadsAdapter(),
    "fourdayweek": FourDayWeekAdapter(),
    "freelancer": FreelancerAdapter(),
    "arbeitnow": ArbeitnowAdapter(),
    "landing_jobs": LandingJobsAdapter(),
    "hn_jobs": HNJobsAdapter(),
    "greenhouse_gitlab": GreenhouseBoardAdapter("greenhouse_gitlab", "GitLab (Direct Greenhouse ATS)", "gitlab", "GitLab"),
    "greenhouse_canonical": GreenhouseBoardAdapter("greenhouse_canonical", "Canonical (Direct Greenhouse ATS)", "canonical", "Canonical"),
    "ashby_linear": AshbyBoardAdapter("ashby_linear", "Linear (Direct Ashby ATS)", "linear", "Linear"),
    "ashby_supabase": AshbyBoardAdapter("ashby_supabase", "Supabase (Direct Ashby ATS)", "supabase", "Supabase"),
    "ashby_openai": AshbyBoardAdapter("ashby_openai", "OpenAI (Direct Ashby ATS)", "openai", "OpenAI"),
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
    "nodesk": RSSAdapter(
        slug="nodesk",
        name="NoDesk",
        feed_urls=["https://nodesk.co/remote-jobs/index.xml"],
    ),
    "realworkfromanywhere": RSSAdapter(
        slug="realworkfromanywhere",
        name="Real Work From Anywhere",
        feed_urls=["https://www.realworkfromanywhere.com/rss.xml"],
    ),
    "cryptojobslist": RSSAdapter(
        slug="cryptojobslist",
        name="CryptoJobsList",
        feed_urls=["https://cryptojobslist.com/rss"],
        category="specialist",
    ),
    "python_org": RSSAdapter(
        slug="python_org",
        name="Python.org Jobs",
        feed_urls=["https://www.python.org/jobs/feed/rss/"],
        category="specialist",
    ),
    "authenticjobs": RSSAdapter(
        slug="authenticjobs",
        name="Authentic Jobs",
        feed_urls=["https://authenticjobs.com/?feed=job_feed"],
        category="specialist",
    ),
    "golangprojects": RSSAdapter(
        slug="golangprojects",
        name="GolangProjects",
        feed_urls=["https://www.golangprojects.com/rss.xml"],
        category="specialist",
    ),
    "wordpress_jobs": RSSAdapter(
        slug="wordpress_jobs",
        name="WordPress Jobs",
        feed_urls=["https://jobs.wordpress.net/feed/"],
        category="freelance",
    ),
}


def get_adapter(slug: str) -> Optional[BasePlatformAdapter]:
    return ADAPTER_MAP.get(slug)
