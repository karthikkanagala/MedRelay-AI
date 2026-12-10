from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.models import User
from backend.app.schemas import CopilotRequest, CopilotResponse, CopilotStatusResponse
from backend.app.services.auth import get_current_user, record_audit
from backend.app.services.copilot import ask_copilot
from backend.app.services.gemini_guard import gemini_budget
from backend.app.services.rate_limit import limit_requests

router = APIRouter(prefix="/api/copilot", tags=["Supply Copilot"])


@router.get("/status", response_model=CopilotStatusResponse)
def copilot_status(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    session_key = getattr(user, "demo_session_id", None) or user.username
    budget = gemini_budget.status(session_key=session_key)
    has_key = budget["gemini_configured"]
    return {
        "gemini_configured": has_key,
        "gemini_model": settings.gemini_model,
        "active_mode": "gemini_free_tier" if has_key else "local_deterministic",
        "supported_languages": ["en", "te", "hi"],
        "authorized_tools_count": 12,
        "gemini_budget": budget,
    }


@router.post("/ask", response_model=CopilotResponse, dependencies=[Depends(limit_requests("copilot_ask", 30))])
def copilot_ask(
    payload: CopilotRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        res = ask_copilot(db, query=payload.query, user=user, language=payload.language)
        if user.role != "demo_reviewer":
            record_audit(
                db,
                actor=user.username,
                role=user.role,
                action="COPILOT_QUERY",
                entity_type="copilot",
                entity_id=res.get("mode", "local"),
                details={"tools": res.get("tools_executed", []), "language": payload.language},
            )
            db.commit()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
