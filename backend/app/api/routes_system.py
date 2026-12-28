"""Auth, Dashboard Overview, Master Profile, Platforms, Ollama, Automation, Logs, Notifications & Cloud Status routes."""
from __future__ import annotations

import json
import platform
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.logging import log_activity
from app.core.security import (
    create_access_token,
    encrypt_secret,
    verify_password,
)
from app.models.models import (
    ActivityLog,
    Application,
    AutomationSettings,
    AutomationTask,
    Job,
    JobMatch,
    MasterProfile,
    Notification,
    PlatformIntegration,
    ProfileConflict,
    Resume,
    User,
)
from app.schemas.schemas import (
    AutomationSettingsUpdate,
    LoginRequest,
    MasterProfileUpdate,
    OllamaConfigUpdate,
    PlatformUpdate,
    TokenResponse,
)
from app.services.authenticity import OPPORTUNITY_STATUSES
from app.services.autonomous_engine import run_hybrid_autonomous_cycle
from app.services.discovery.registry import STARTER_SHORTLIST_SLUGS
from app.services.email_alert_ingestion import PLATFORM_ALERT_RULES, ingest_job_alerts_from_imap
from app.services.llm_providers import (
    PROVIDER_MAP,
    MultiProviderLLMRouter,
    load_provider_keys,
    save_provider_keys,
)
from app.services.matching_engine import rematch_all_jobs
from app.services.notification_service import (
    build_daily_digest,
    notify_issue,
    send_daily_digest,
    send_email_detailed,
)
from app.services.ollama_service import OllamaService
from app.services.scheduler import enqueue_task, get_scheduler_status, reschedule_discovery

router = APIRouter(prefix="/api", tags=["System & Settings"])


# --- Authentication ---
@router.post("/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email.lower().strip(), User.is_active.is_(True)).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    token = create_access_token(user.email)
    return TokenResponse(
        access_token=token,
        user={"id": user.id, "email": user.email, "full_name": user.full_name, "is_admin": user.is_admin},
    )


@router.get("/auth/me")
def me(user: User = Depends(get_current_user)):
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "is_admin": user.is_admin}


# --- Dashboard Overview ---
@router.get("/overview")
async def get_overview(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    ollama = OllamaService.from_db(db)
    ollama_health = await ollama.check_health()

    total_jobs = db.query(Job).count()
    remote_jobs = db.query(Job).filter(Job.remote_status == "remote").count()
    eligible_jobs = db.query(JobMatch).filter(JobMatch.hard_rejected.is_(False), JobMatch.category.in_(["excellent", "strong"])).count()
    sample_jobs = db.query(Job).filter(Job.is_sample.is_(True)).count()

    app_counts = {
        s: db.query(Application).filter(Application.status == s).count()
        for s in ("prepared", "awaiting_approval", "submitted", "interview", "assessment", "offer", "application_failed")
    }
    failed_tasks = db.query(AutomationTask).filter(AutomationTask.status == "failed").count()
    queued_tasks = db.query(AutomationTask).filter(AutomationTask.status == "queued").count()

    plat_counts = {
        "total": db.query(PlatformIntegration).count(),
        "working_api": db.query(PlatformIntegration).filter(PlatformIntegration.integration_status == "working_api").count(),
        "working_rss": db.query(PlatformIntegration).filter(PlatformIntegration.integration_status == "working_rss").count(),
        "manual_only": db.query(PlatformIntegration).filter(PlatformIntegration.integration_status == "manual_only").count(),
        "enabled": db.query(PlatformIntegration).filter(PlatformIntegration.enabled.is_(True)).count(),
    }

    return {
        "metrics": {
            "total_opportunities": total_jobs,
            "remote_opportunities": remote_jobs,
            "eligible_opportunities": eligible_jobs,
            "sample_opportunities": sample_jobs,
            "applications_prepared": app_counts["prepared"] + app_counts["awaiting_approval"],
            "applications_submitted": app_counts["submitted"],
            "autonomous_submitted": db.query(Application).filter(Application.mode_used == "autonomous", Application.status == "submitted").count(),
            "autonomous_attempted": db.query(Application).filter(Application.mode_used == "autonomous").count(),
            "interviews": app_counts["interview"],
            "offers": app_counts["offer"],
            "failed_automation_tasks": failed_tasks + app_counts["application_failed"],
            "queued_tasks": queued_tasks,
            "total_resumes": db.query(Resume).count(),
            "unresolved_conflicts": db.query(ProfileConflict).filter(ProfileConflict.resolved.is_(False)).count(),
            "unread_notifications": db.query(Notification).filter(Notification.is_read.is_(False)).count(),
        },
        "platforms": plat_counts,
        "lifecycle_counts": {st: db.query(Job).filter(Job.opportunity_status == st).count() for st in OPPORTUNITY_STATUSES},
        "ai_router": MultiProviderLLMRouter.from_db(db).serialize_providers(),
        "ollama": ollama_health,
        "automation": {
            "global_mode": cfg.global_mode if cfg else "preparation",
            "emergency_stop": cfg.emergency_stop if cfg else False,
            "scheduler_enabled": cfg.scheduler_enabled if cfg else True,
            "schedule_interval_hours": cfg.schedule_interval_hours if cfg else 4,
            "last_successful_run_at": cfg.last_successful_run_at.isoformat() if (cfg and cfg.last_successful_run_at) else None,
        },
        "scheduler": get_scheduler_status(),
    }


# --- Master Candidate Profile ---
@router.get("/profile/master")
def get_master_profile(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    m = db.query(MasterProfile).first()
    if not m:
        m = MasterProfile()
        db.add(m)
        db.commit()
        db.refresh(m)
    return {
        "id": m.id,
        "full_name": m.full_name,
        "email": m.email,
        "phone": m.phone,
        "current_country": m.current_country,
        "current_city": m.current_city,
        "timezone": m.timezone,
        "work_authorization": m.work_authorization,
        "willing_to_relocate": m.willing_to_relocate,
        "remote_only": m.remote_only,
        "expected_salary_min_usd": m.expected_salary_min_usd,
        "expected_salary_max_usd": m.expected_salary_max_usd,
        "expected_hourly_rate_usd": m.expected_hourly_rate_usd,
        "notice_period_days": m.notice_period_days,
        "linkedin_url": m.linkedin_url,
        "github_url": m.github_url,
        "portfolio_url": m.portfolio_url,
        "languages": m.languages or [],
        "verified_skills": m.verified_skills or [],
        "verified_education": m.verified_education or [],
        "verified_experience": m.verified_experience or [],
        "verified_certifications": m.verified_certifications or [],
        "approved_qa_bank": m.approved_qa_bank or {},
        "bio": m.bio,
        "updated_at": m.updated_at.isoformat() if m.updated_at else None,
    }


@router.put("/profile/master")
def update_master_profile(body: MasterProfileUpdate, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    m = db.query(MasterProfile).first()
    if not m:
        m = MasterProfile()
        db.add(m)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    db.commit()
    rematch_all_jobs(db)
    log_activity(db, "profile", "master_updated", "Updated editable Master Candidate Profile.")
    return get_master_profile(db)


# --- Website Integrations ---
_GMAIL_ALERT_SLUGS = {rule[0] for rule in PLATFORM_ALERT_RULES}


@router.get("/platforms")
def list_platforms(category: str = "", db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    q = db.query(PlatformIntegration)
    if category:
        q = q.filter(PlatformIntegration.category == category)
    rows = q.order_by(PlatformIntegration.category.asc(), PlatformIntegration.integration_status.asc(), PlatformIntegration.name.asc()).all()
    return {
        "items": [
            {
                "id": p.id,
                "slug": p.slug,
                "name": p.name,
                "category": p.category,
                "base_url": p.base_url,
                "integration_status": p.integration_status,
                "discovery_method": p.discovery_method,
                "supports_auto_apply": p.supports_auto_apply,
                "supports_gmail_alerts": p.slug in _GMAIL_ALERT_SLUGS,
                "requires_auth": p.requires_auth,
                "has_paid_credits": p.has_paid_credits,
                "enabled": p.enabled,
                "mode_override": p.mode_override,
                "rate_limit_per_hour": p.rate_limit_per_hour,
                "last_sync_at": p.last_sync_at.isoformat() if p.last_sync_at else None,
                "last_sync_status": p.last_sync_status,
                "last_sync_count": p.last_sync_count,
                "last_error": p.last_error,
                "has_credentials": bool(p.encrypted_credentials),
                "is_starter_shortlist": p.slug in STARTER_SHORTLIST_SLUGS,
                "notes": p.notes,
            }
            for p in rows
        ],
        "total": len(rows),
    }


@router.patch("/platforms/{slug}")
def update_platform(slug: str, body: PlatformUpdate, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    p = db.query(PlatformIntegration).filter(PlatformIntegration.slug == slug).first()
    if not p:
        raise HTTPException(status_code=404, detail="Platform not found.")
    if body.enabled is not None:
        if body.enabled and p.integration_status == "manual_only":
            # Keep honest: manual-only platforms cannot run automated sync
            p.notes = (p.notes or "")
        p.enabled = body.enabled
    if body.mode_override is not None:
        p.mode_override = body.mode_override or None
    if body.rate_limit_per_hour is not None:
        p.rate_limit_per_hour = max(1, min(200, body.rate_limit_per_hour))
    if body.notes is not None:
        p.notes = body.notes
    if body.credentials is not None:
        p.encrypted_credentials = encrypt_secret(json.dumps(body.credentials))
    db.commit()
    return {"ok": True, "slug": p.slug, "enabled": p.enabled, "integration_status": p.integration_status}


# --- Ollama Configuration & Health ---
@router.get("/ollama/status")
async def ollama_status(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    svc = OllamaService.from_db(db)
    health = await svc.check_health()
    return {
        "config": {
            "ollama_base_url": cfg.ollama_base_url if cfg else svc.base_url,
            "ollama_model": cfg.ollama_model if cfg else svc.model,
            "has_api_key": bool((cfg and cfg.ollama_api_key_encrypted) or svc.api_key),
            "ollama_temperature": cfg.ollama_temperature if cfg else svc.temperature,
            "ollama_num_ctx": cfg.ollama_num_ctx if cfg else svc.num_ctx,
            "ollama_timeout_seconds": cfg.ollama_timeout_seconds if cfg else svc.timeout_seconds,
        },
        "health": health,
    }


@router.put("/ollama/config")
async def update_ollama_config(body: OllamaConfigUpdate, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    if not cfg:
        raise HTTPException(status_code=500, detail="Settings not initialized.")
    cfg.ollama_base_url = body.ollama_base_url.rstrip("/")
    cfg.ollama_model = body.ollama_model.strip()
    if body.clear_api_key:
        cfg.ollama_api_key_encrypted = ""
    elif body.ollama_api_key is not None and body.ollama_api_key.strip():
        cfg.ollama_api_key_encrypted = encrypt_secret(body.ollama_api_key.strip())
    cfg.ollama_temperature = body.ollama_temperature
    cfg.ollama_num_ctx = body.ollama_num_ctx
    cfg.ollama_timeout_seconds = body.ollama_timeout_seconds
    db.commit()
    svc = OllamaService.from_db(db)
    health = await svc.check_health()
    log_activity(db, "ollama", "config_updated", f"Ollama set to {cfg.ollama_base_url} model='{cfg.ollama_model}' (connected={health['connected']}, cloud={health.get('is_cloud_model', False)}).")
    return {"ok": True, "health": health}


@router.post("/ollama/test")
async def test_ollama(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    svc = OllamaService.from_db(db)
    # Bypass router so this button specifically tests the Ollama server endpoint
    svc._router = None
    res = await svc.test_generation()
    if not res.get("ok"):
        notify_issue(
            db,
            title="Ollama Connection / Generation Failed",
            details=f"Endpoint: {svc.base_url}\nModel: {svc.model or '(none)'}\nError: {res.get('error', 'Unknown error')}",
            category="ollama_error",
            link="/ollama",
        )
    return res


# --- Multi-Provider Free-Tier AI Router (Gemini, Groq, OpenRouter, Mistral, Cerebras, GitHub Models, SambaNova, NVIDIA, Custom, Ollama) ---
@router.get("/ai/providers")
def get_ai_providers(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return MultiProviderLLMRouter.from_db(db).serialize_providers()


@router.put("/ai/providers")
def update_ai_providers(payload: dict[str, Any], db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    if not cfg:
        raise HTTPException(status_code=500, detail="Settings not initialized.")

    if "primary_provider" in payload:
        pid = str(payload["primary_provider"]).strip()
        if pid not in PROVIDER_MAP:
            raise HTTPException(status_code=400, detail=f"Unknown provider '{pid}'.")
        cfg.ai_primary_provider = pid

    if "auto_fallback" in payload:
        cfg.ai_auto_fallback = bool(payload["auto_fallback"])

    configs = dict(cfg.ai_provider_configs or {})
    keys = load_provider_keys(cfg.ai_provider_keys_encrypted or "")

    # Update single provider or batch dict
    updates = payload.get("providers") or {}
    if isinstance(updates, dict):
        for pid, pdata in updates.items():
            if pid not in PROVIDER_MAP or not isinstance(pdata, dict):
                continue
            cur = dict(configs.get(pid) or {})
            if "model" in pdata:
                cur["model"] = str(pdata["model"] or "").strip()
            if "base_url" in pdata:
                cur["base_url"] = str(pdata["base_url"] or "").strip()
            if "enabled" in pdata:
                cur["enabled"] = bool(pdata["enabled"])
            configs[pid] = cur

            if pdata.get("clear_key"):
                keys.pop(pid, None)
                if pid == "ollama":
                    cfg.ollama_api_key_encrypted = ""
            elif pdata.get("api_key") and str(pdata["api_key"]).strip():
                keys[pid] = str(pdata["api_key"]).strip()
                if pid == "ollama":
                    cfg.ollama_api_key_encrypted = encrypt_secret(keys[pid])

            if pid == "ollama":
                if "model" in pdata and str(pdata["model"]).strip():
                    cfg.ollama_model = str(pdata["model"]).strip()
                if "base_url" in pdata and str(pdata["base_url"]).strip():
                    cfg.ollama_base_url = str(pdata["base_url"]).strip().rstrip("/")

    cfg.ai_provider_configs = configs
    cfg.ai_provider_keys_encrypted = save_provider_keys(keys)
    db.commit()
    log_activity(db, "ai_router", "providers_updated", f"Primary AI provider='{cfg.ai_primary_provider}', auto_fallback={cfg.ai_auto_fallback}.")
    return MultiProviderLLMRouter.from_db(db).serialize_providers()


@router.post("/ai/providers/{provider_id}/test")
async def test_ai_provider(provider_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    router_svc = MultiProviderLLMRouter.from_db(db)
    return await router_svc.test_provider(provider_id)


# --- Automation Settings & Emergency STOP ---
@router.get("/automation/settings")
def get_automation_settings(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    if not cfg:
        raise HTTPException(status_code=500, detail="Settings not initialized.")
    return {
        "global_mode": cfg.global_mode,
        "emergency_stop": cfg.emergency_stop,
        "scheduler_enabled": cfg.scheduler_enabled,
        "schedule_interval_hours": cfg.schedule_interval_hours,
        "threshold_excellent": cfg.threshold_excellent,
        "threshold_strong": cfg.threshold_strong,
        "threshold_review": cfg.threshold_review,
        "manual_alert_min_score": cfg.manual_alert_min_score if cfg.manual_alert_min_score is not None else 50.0,
        "min_auto_apply_score": cfg.min_auto_apply_score,
        "max_daily_applications": cfg.max_daily_applications,
        "weight_skills": cfg.weight_skills,
        "weight_experience": cfg.weight_experience,
        "weight_location": cfg.weight_location,
        "weight_education": cfg.weight_education,
        "weight_salary": cfg.weight_salary,
        "weight_employment_type": cfg.weight_employment_type,
        "allow_paid_credits": cfg.allow_paid_credits,
        "require_approval_for_legal": cfg.require_approval_for_legal,
        "require_approval_for_freelance": cfg.require_approval_for_freelance,
        "auto_generate_cover_letter": cfg.auto_generate_cover_letter,
        "smtp_enabled": cfg.smtp_enabled,
        "smtp_host": cfg.smtp_host,
        "smtp_port": cfg.smtp_port,
        "smtp_username": cfg.smtp_username,
        "has_smtp_password": bool(cfg.smtp_password_encrypted),
        "smtp_from_email": cfg.smtp_from_email,
        "smtp_to_email": cfg.smtp_to_email,
        "last_successful_run_at": cfg.last_successful_run_at.isoformat() if cfg.last_successful_run_at else None,
    }


@router.put("/automation/settings")
def update_automation_settings(body: AutomationSettingsUpdate, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    if not cfg:
        raise HTTPException(status_code=500, detail="Settings not initialized.")
    updates = body.model_dump(exclude_unset=True)
    if "global_mode" in updates and updates["global_mode"] not in {"discovery", "preparation", "autonomous"}:
        raise HTTPException(status_code=400, detail="global_mode must be discovery, preparation, or autonomous.")
    if "smtp_password" in updates:
        pwd = updates.pop("smtp_password")
        if pwd:
            cfg.smtp_password_encrypted = encrypt_secret(pwd)
    for k, v in updates.items():
        setattr(cfg, k, v)
    db.commit()
    if "schedule_interval_hours" in updates and updates["schedule_interval_hours"]:
        reschedule_discovery(updates["schedule_interval_hours"])
    if any(k.startswith("weight_") or k.startswith("threshold_") for k in updates):
        rematch_all_jobs(db)
    log_activity(db, "automation", "settings_updated", f"Updated settings: {list(updates.keys())}")
    return get_automation_settings(db)


@router.post("/automation/emergency-stop")
def toggle_emergency_stop(payload: dict[str, Any], db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
    stop_flag = bool(payload.get("stop", True))
    cfg.emergency_stop = stop_flag
    db.commit()
    log_activity(
        db, "automation", "emergency_stop",
        "EMERGENCY STOP ACTIVATED — all automated runs halted." if stop_flag else "Emergency STOP cleared — system ready.",
        level="CRITICAL" if stop_flag else "INFO",
    )
    return {"ok": True, "emergency_stop": cfg.emergency_stop}


@router.post("/automation/queue-discovery")
def queue_discovery_now(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    task = enqueue_task(db, "discover_jobs", {"limit": 15})
    return {"ok": True, "task_id": task.id, "status": task.status}


@router.post("/automation/run-autonomous-now")
async def run_autonomous_now(payload: dict[str, Any] = None, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    data = payload or {}
    return await run_hybrid_autonomous_cycle(
        db,
        limit=min(100, max(1, int(data.get("limit", 30)))),
        include_samples=bool(data.get("include_samples", False)),
    )


# --- Activity Logs & Notifications ---
@router.get("/logs")
def list_logs(
    level: str = "",
    module: str = "",
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = db.query(ActivityLog)
    if level:
        q = q.filter(ActivityLog.level == level.upper())
    if module:
        q = q.filter(ActivityLog.module == module)
    rows = q.order_by(desc(ActivityLog.id)).limit(limit).all()
    return {
        "items": [
            {
                "id": l.id,
                "level": l.level,
                "module": l.module,
                "action": l.action,
                "message": l.message,
                "extra_data": l.extra_data or {},
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in rows
        ]
    }


@router.get("/notifications")
def list_notifications(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.query(Notification).order_by(desc(Notification.id)).limit(100).all()
    return {
        "items": [
            {
                "id": n.id,
                "category": n.category,
                "severity": n.severity,
                "title": n.title,
                "message": n.message,
                "link": n.link,
                "is_read": n.is_read,
                "email_sent": n.email_sent,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in rows
        ]
    }


@router.post("/notifications/{notif_id}/read")
def mark_notification_read(notif_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    n = db.query(Notification).filter(Notification.id == notif_id).first()
    if n:
        n.is_read = True
        db.commit()
    return {"ok": True}


@router.post("/notifications/read-all")
def mark_all_read(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    db.query(Notification).update({Notification.is_read: True})
    db.commit()
    return {"ok": True}


@router.post("/notifications/test-email")
def test_email_delivery(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Send a test email immediately using saved SMTP settings and report the exact result."""
    ok, err = send_email_detailed(
        db,
        subject="Test Notification — Email Alerts Working",
        body=(
            "Success! AutoWork AI is configured to email you whenever:\n"
            "- An application is submitted (manual or automated)\n"
            "- An application reaches interview, assessment, or offer\n"
            "- Browser automation fails or pauses for approval (CAPTCHA/legal/credits)\n"
            "- Job discovery hits a platform error\n"
            "- Ollama disconnects or fails generation\n"
            "- A background task or unexpected server error occurs\n"
        ),
        force=True,
    )
    log_activity(
        db, "notifications", "test_email",
        "Test email sent successfully." if ok else f"Test email failed: {err}",
        level="INFO" if ok else "WARNING",
    )
    return {"ok": ok, "error": err}


@router.get("/notifications/digest-preview")
def preview_daily_digest(hours: int = Query(24, ge=1, le=720), db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return build_daily_digest(db, hours=hours)


@router.post("/notifications/send-digest")
def send_digest_now(hours: int = Query(24, ge=1, le=720), db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return send_daily_digest(db, hours=hours, force=True)


@router.post("/notifications/ingest-job-alerts")
async def ingest_gmail_job_alerts_now(
    days_back: int = Query(7, ge=1, le=30),
    max_emails: int = Query(40, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Read official LinkedIn/Indeed/Wellfound/Naukri/Upwork/etc. job-alert emails from Gmail via IMAP."""
    res = ingest_job_alerts_from_imap(db, days_back=days_back, max_emails=max_emails)
    if res.get("ok") and res.get("new_jobs", 0) > 0:
        res["autonomous_cycle"] = await run_hybrid_autonomous_cycle(db, limit=30)
    return res


# --- Cloud Server Status & Tasks ---
@router.get("/system/status")
async def cloud_server_status(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    settings = get_settings()
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    ollama = await OllamaService.from_db(db).check_health()
    tasks = db.query(AutomationTask).order_by(desc(AutomationTask.id)).limit(20).all()
    return {
        "app_name": settings.APP_NAME,
        "environment": settings.APP_ENV,
        "database": {
            "connected": db_ok,
            "dialect": "sqlite" if settings.is_sqlite else "postgresql",
            "production_ready": not settings.is_sqlite,
        },
        "runtime": {
            "python_version": platform.python_version(),
            "os": platform.platform(),
            "celery_enabled": settings.USE_CELERY,
            "headless_browser": settings.PLAYWRIGHT_HEADLESS,
        },
        "ollama": ollama,
        "scheduler": get_scheduler_status(),
        "tasks": [
            {
                "id": t.id,
                "task_type": t.task_type,
                "status": t.status,
                "attempts": t.attempts,
                "max_attempts": t.max_attempts,
                "last_error": t.last_error,
                "result": t.result,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "completed_at": t.completed_at.isoformat() if t.completed_at else None,
            }
            for t in tasks
        ],
    }


@router.get("/system/export")
def export_personal_data(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """User-controlled backup/export of resumes metadata, master profile, and applications."""
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "resumes": [{"id": r.id, "label": r.label, "career_track": r.career_track, "filename": r.original_filename} for r in db.query(Resume).all()],
        "master_profile": get_master_profile(db),
        "applications_count": db.query(Application).count(),
        "jobs_count": db.query(Job).count(),
    }


@router.delete("/system/personal-data")
def delete_all_personal_data(confirm: str = "", db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    if confirm != "DELETE_MY_DATA":
        raise HTTPException(status_code=400, detail="Pass ?confirm=DELETE_MY_DATA to wipe personal data.")
    from pathlib import Path
    for r in db.query(Resume).all():
        p = Path(r.file_path)
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    db.query(Application).delete()
    db.query(JobMatch).delete()
    db.query(ProfileConflict).delete()
    db.query(Resume).delete()
    db.commit()
    log_activity(db, "security", "data_wipe", "User wiped all personal resumes and applications.", level="WARNING")
    return {"ok": True, "wiped": True}
