"""Platform-Aware AI Assistant Chatbot API routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.models import ChatMessage, User
from app.services.chatbot_service import build_live_platform_snapshot, handle_chat_message

router = APIRouter(prefix="/api/chat", tags=["AI Assistant Chatbot"])


class ChatRequest(BaseModel):
    message: str


@router.get("/history")
def get_chat_history(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    rows = list(reversed(db.query(ChatMessage).order_by(desc(ChatMessage.id)).limit(limit).all()))
    return {
        "items": [
            {
                "id": r.id,
                "role": r.role,
                "content": r.content,
                "provider_used": r.provider_used,
                "action_taken": r.action_taken or {},
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.get("/snapshot")
def get_assistant_snapshot(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Secret-free live platform snapshot used by the AI Assistant."""
    return build_live_platform_snapshot(db)


@router.post("")
async def send_chat_message(
    body: ChatRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    res = await handle_chat_message(db, body.message)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Chat failed."))
    return res


@router.delete("/history")
def clear_chat_history(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    deleted = db.query(ChatMessage).delete()
    db.commit()
    return {"ok": True, "deleted": deleted}
