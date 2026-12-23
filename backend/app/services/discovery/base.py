"""Base adapter interface for modular job & freelance platform discovery."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.core.logging import logger
from app.core.security import detect_prompt_injection, sanitize_untrusted_text


@dataclass
class DiscoveredJob:
    platform: str
    external_id: str
    source_url: str
    company: str
    title: str
    description: str
    location_raw: str = ""
    employment_type: str = "full_time"
    is_freelance: bool = False
    category: str = "General"
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: str = "USD"
    salary_raw: str = ""
    budget_raw: str = ""
    skills_required: list[str] = field(default_factory=list)
    education_required: str = ""
    seniority: str = "unknown"
    language_required: str = "English"
    posted_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    is_sample: bool = False
    raw_payload: dict[str, Any] = field(default_factory=dict)

    def sanitize(self) -> tuple["DiscoveredJob", bool]:
        self.description = sanitize_untrusted_text(self.description, max_chars=12000)
        self.title = sanitize_untrusted_text(self.title, max_chars=300)
        self.company = sanitize_untrusted_text(self.company, max_chars=255)
        flags = detect_prompt_injection(f"{self.title}\n{self.description}")
        return self, bool(flags)


class BasePlatformAdapter(ABC):
    slug: str = ""
    name: str = ""
    category: str = "remote"
    integration_status: str = "manual_only"  # working_api, working_rss, partial_browser, manual_only
    discovery_method: str = "manual"
    supports_auto_apply: bool = False
    is_remote_only: bool = False
    user_agent: str = "AutoWorkAI/1.0 (Remote Opportunity Assistant; respects robots.txt)"

    async def check_robots_allowed(self, url: str) -> bool:
        """Best-effort robots.txt compliance check."""
        try:
            parsed = urlparse(url)
            robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
            async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
                resp = await client.get(robots_url, headers={"User-Agent": self.user_agent})
                if resp.status_code != 200:
                    return True
                rp = RobotFileParser()
                rp.parse(resp.text.splitlines())
                return rp.can_fetch(self.user_agent, url)
        except Exception as exc:
            logger.debug("robots.txt check skipped for %s: %s", url, exc)
            return True

    @abstractmethod
    async def discover(self, query: str = "", limit: int = 25) -> list[DiscoveredJob]:
        """Fetch legitimate remote opportunities from this platform."""
