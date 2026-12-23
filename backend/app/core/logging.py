"""Structured application logging with database activity log persistence."""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy.orm import Session


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("autowork")


def log_activity(
    db: Session,
    module: str,
    action: str,
    message: str,
    level: str = "INFO",
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    """Record an operational event both in stdlib logs and the ActivityLog table."""
    from app.models.models import ActivityLog

    log_fn = getattr(logger, level.lower(), logger.info)
    log_fn("[%s:%s] %s", module, action, message)
    try:
        entry = ActivityLog(
            level=level.upper(),
            module=module,
            action=action,
            message=message,
            extra_data=metadata or {},
        )
        db.add(entry)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Failed to persist ActivityLog: %s", exc)
