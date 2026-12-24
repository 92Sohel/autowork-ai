"""Persistent background task queue, exponential backoff retries, crash recovery, and scheduler."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.logging import log_activity, logger
from app.models.models import AutomationSettings, AutomationTask
from app.services.autonomous_engine import run_hybrid_autonomous_cycle
from app.services.discovery.service import run_discovery_cycle
from app.services.email_alert_ingestion import ingest_job_alerts_from_imap
from app.services.matching_engine import rematch_all_jobs
from app.services.notification_service import create_notification, send_daily_digest

_scheduler: Optional[AsyncIOScheduler] = None


def recover_unfinished_tasks(db: Session) -> int:
    """Safely reset tasks left in 'running' state after a server restart back to 'queued'."""
    stuck = db.query(AutomationTask).filter(AutomationTask.status == "running").all()
    count = 0
    for task in stuck:
        task.status = "queued"
        task.last_error = "Recovered automatically after server restart."
        task.next_retry_at = datetime.now(timezone.utc)
        count += 1
    if count:
        db.commit()
        log_activity(db, "scheduler", "restart_recovery", f"Recovered {count} unfinished background task(s).")
    return count


def enqueue_task(db: Session, task_type: str, payload: Optional[dict[str, Any]] = None, max_attempts: int = 3) -> AutomationTask:
    task = AutomationTask(
        task_type=task_type,
        payload=payload or {},
        status="queued",
        attempts=0,
        max_attempts=max_attempts,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


async def process_due_tasks() -> int:
    """Execute due queued tasks with exponential backoff retries on failure."""
    db = SessionLocal()
    processed = 0
    try:
        cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
        if cfg and cfg.emergency_stop:
            return 0
        now = datetime.now(timezone.utc)
        due = (
            db.query(AutomationTask)
            .filter(
                AutomationTask.status == "queued",
                (AutomationTask.next_retry_at.is_(None)) | (AutomationTask.next_retry_at <= now),
            )
            .order_by(AutomationTask.id.asc())
            .limit(5)
            .all()
        )
        for task in due:
            task.status = "running"
            task.attempts += 1
            task.started_at = now
            db.commit()
            try:
                if task.task_type == "discover_jobs":
                    res = await run_discovery_cycle(
                        db,
                        platform_slugs=task.payload.get("platforms"),
                        query=task.payload.get("query", ""),
                        limit_per_platform=task.payload.get("limit", 15),
                    )
                    # Also pull official LinkedIn/Indeed/Naukri/Upwork/etc. job-alert emails if Gmail App Password is saved
                    if cfg and cfg.smtp_password_encrypted and not cfg.emergency_stop:
                        imap_res = ingest_job_alerts_from_imap(db, days_back=3, max_emails=30)
                        res["gmail_job_alerts"] = imap_res
                    # Automatically chain the Hybrid Autonomous Engine after every discovery cycle!
                    if res.get("ok") and not (cfg and cfg.emergency_stop):
                        auto_res = await run_hybrid_autonomous_cycle(db, limit=30)
                        res["autonomous_cycle"] = auto_res
                    task.result = res
                elif task.task_type == "ingest_email_alerts":
                    imap_res = ingest_job_alerts_from_imap(
                        db,
                        days_back=int(task.payload.get("days_back", 7)),
                        max_emails=int(task.payload.get("max_emails", 40)),
                    )
                    if imap_res.get("ok") and imap_res.get("new_jobs", 0) > 0:
                        imap_res["autonomous_cycle"] = await run_hybrid_autonomous_cycle(db, limit=30)
                    task.result = imap_res
                elif task.task_type == "autonomous_cycle":
                    task.result = await run_hybrid_autonomous_cycle(
                        db,
                        limit=int(task.payload.get("limit", 30)),
                        include_samples=bool(task.payload.get("include_samples", False)),
                    )
                elif task.task_type == "match_jobs":
                    task.result = rematch_all_jobs(db)
                else:
                    task.result = {"info": f"No handler for task_type '{task.task_type}'"}
                task.status = "completed"
                task.completed_at = datetime.now(timezone.utc)
                task.last_error = ""
                db.commit()
                processed += 1
            except Exception as exc:
                logger.warning("Task #%s (%s) failed (attempt %d/%d): %s", task.id, task.task_type, task.attempts, task.max_attempts, exc)
                task.last_error = str(exc)[:500]
                if task.attempts >= task.max_attempts:
                    task.status = "failed"
                    create_notification(
                        db,
                        title=f"Automation Task Failed: {task.task_type}",
                        message=f"Task #{task.id} failed after {task.attempts} attempts: {task.last_error}",
                        category="automation_failure",
                        severity="error",
                        link="/logs",
                        also_email=True,
                    )
                else:
                    backoff_seconds = 60 * (2 ** (task.attempts - 1))
                    task.status = "queued"
                    task.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds)
                db.commit()
    finally:
        db.close()
    return processed


async def scheduled_discovery_tick() -> None:
    db = SessionLocal()
    try:
        cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
        if not cfg or not cfg.scheduler_enabled or cfg.emergency_stop:
            return
        enqueue_task(db, "discover_jobs", {"limit": 15})
        log_activity(db, "scheduler", "scheduled_enqueue", "Scheduled job discovery task queued.")
    finally:
        db.close()


async def scheduled_digest_tick() -> None:
    db = SessionLocal()
    try:
        cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
        if not cfg or cfg.emergency_stop:
            return
        send_daily_digest(db, hours=24, force=False)
        log_activity(db, "scheduler", "daily_digest", "Scheduled daily opportunities digest processed.")
    finally:
        db.close()


def start_scheduler() -> AsyncIOScheduler:
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler
    db = SessionLocal()
    try:
        recover_unfinished_tasks(db)
        cfg = db.query(AutomationSettings).filter(AutomationSettings.id == 1).first()
        interval_hours = max(1, cfg.schedule_interval_hours if cfg else 4)
    finally:
        db.close()

    _scheduler = AsyncIOScheduler(timezone="UTC")
    _scheduler.add_job(
        process_due_tasks,
        trigger=IntervalTrigger(seconds=20),
        id="task_queue_worker",
        replace_existing=True,
        max_instances=1,
    )
    _scheduler.add_job(
        scheduled_discovery_tick,
        trigger=IntervalTrigger(hours=interval_hours),
        id="scheduled_discovery",
        replace_existing=True,
        max_instances=1,
    )
    _scheduler.add_job(
        scheduled_digest_tick,
        trigger=IntervalTrigger(hours=24),
        id="scheduled_daily_digest",
        replace_existing=True,
        max_instances=1,
    )
    _scheduler.start()
    logger.info("Scheduler started (discovery every %dh, queue tick 20s).", interval_hours)
    return _scheduler


def reschedule_discovery(interval_hours: int) -> None:
    global _scheduler
    if not _scheduler or not _scheduler.running:
        return
    hours = max(1, min(168, int(interval_hours)))
    _scheduler.reschedule_job("scheduled_discovery", trigger=IntervalTrigger(hours=hours))
    logger.info("Rescheduled discovery job to every %d hour(s).", hours)


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def get_scheduler_status() -> dict[str, Any]:
    if not _scheduler or not _scheduler.running:
        return {"running": False, "jobs": []}
    jobs = [
        {"id": j.id, "next_run_time": j.next_run_time.isoformat() if j.next_run_time else None}
        for j in _scheduler.get_jobs()
    ]
    return {"running": True, "jobs": jobs}
