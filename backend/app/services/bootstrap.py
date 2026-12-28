"""Idempotent database bootstrap: seeds admin user, settings, master profile, and 50+ platforms."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.models import AutomationSettings, MasterProfile, PlatformIntegration, User
from app.services.discovery.registry import PLATFORM_CATALOG


def bootstrap_database(db: Session) -> None:
    settings = get_settings()

    # 1. Default admin user
    if not db.query(User).first():
        admin = User(
            email=settings.DEFAULT_ADMIN_EMAIL.lower(),
            full_name="AutoWork Admin",
            password_hash=hash_password(settings.DEFAULT_ADMIN_PASSWORD),
            is_admin=True,
            is_active=True,
        )
        db.add(admin)

    # 2. Automation & Ollama settings singleton (Hybrid Autonomous mode enabled by default)
    if not db.query(AutomationSettings).filter(AutomationSettings.id == 1).first():
        cfg = AutomationSettings(
            id=1,
            global_mode="autonomous",
            manual_alert_min_score=50.0,
            emergency_stop=False,
            scheduler_enabled=settings.SCHEDULER_ENABLED,
            schedule_interval_hours=settings.DEFAULT_DISCOVERY_INTERVAL_HOURS,
            ollama_base_url=settings.OLLAMA_BASE_URL,
            ollama_model=settings.OLLAMA_MODEL,
            ollama_temperature=settings.OLLAMA_TEMPERATURE,
            ollama_num_ctx=settings.OLLAMA_NUM_CTX,
            ollama_timeout_seconds=settings.OLLAMA_TIMEOUT_SECONDS,
            smtp_enabled=settings.SMTP_ENABLED,
            smtp_host=settings.SMTP_HOST,
            smtp_port=settings.SMTP_PORT,
            smtp_username=settings.SMTP_USERNAME,
            smtp_from_email=settings.SMTP_FROM_EMAIL,
            smtp_to_email=settings.SMTP_TO_EMAIL,
        )
        db.add(cfg)

    # 3. Editable Master Candidate Profile
    if not db.query(MasterProfile).first():
        db.add(
            MasterProfile(
                current_country="India",
                timezone="Asia/Kolkata",
                remote_only=True,
                willing_to_relocate=False,
                work_authorization="Authorized to work remotely from India as FTE or international independent contractor.",
                approved_qa_bank={
                    "Are you open to remote work only?": "Yes, I am strictly seeking 100% remote opportunities.",
                    "Where are you currently located?": "India (IST, UTC+5:30).",
                    "Can you collaborate asynchronously across timezones?": "Yes, I am comfortable working asynchronously and overlapping with APAC, EMEA, or partial US hours.",
                },
            )
        )

    # 4. Seed & sync all 100 PDF remote-work platforms honestly (auto-enable all working API/RSS platforms!)
    existing_by_slug = {p.slug: p for p in db.query(PlatformIntegration).all()}
    for item in PLATFORM_CATALOG:
        is_auto_syncable = item["integration_status"] in ("working_api", "working_rss")
        existing = existing_by_slug.get(item["slug"])
        if not existing:
            db.add(
                PlatformIntegration(
                    slug=item["slug"],
                    name=item["name"],
                    category=item["category"],
                    base_url=item["base_url"],
                    integration_status=item["integration_status"],
                    discovery_method=item["discovery_method"],
                    supports_auto_apply=item["supports_auto_apply"],
                    requires_auth=item["requires_auth"],
                    has_paid_credits=item["has_paid_credits"],
                    enabled=True if is_auto_syncable else item["enabled"],
                    notes=item["notes"],
                )
            )
        else:
            # Keep directory metadata fresh and auto-enable any platform that has/gains a working API/RSS adapter
            existing.name = item["name"]
            existing.category = item["category"]
            existing.base_url = item["base_url"]
            existing.integration_status = item["integration_status"]
            existing.discovery_method = item["discovery_method"]
            if is_auto_syncable:
                existing.enabled = True

    db.commit()
