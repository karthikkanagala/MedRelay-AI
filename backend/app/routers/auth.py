from __future__ import annotations

import uuid
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.models import User
from backend.app.schemas import AuthUserResponse, DemoSessionRequest, LoginRequest, TokenResponse
from backend.app.services.auth import (
    create_access_token,
    create_demo_access_token,
    get_current_user,
    record_audit,
    verify_password,
)
from backend.app.services.rate_limit import limit_requests

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(limit_requests("login", 20))])
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.get(User, payload.username.strip())
    if user is None or not user.active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    token = create_access_token(user)
    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action="USER_LOGIN",
        entity_type="user",
        entity_id=user.username,
        details={},
    )
    db.commit()
    return TokenResponse(
        access_token=token,
        username=user.username,
        full_name=user.full_name,
        role=user.role,
        facility_id=user.facility_id,
    )


@router.post("/demo-session", response_model=TokenResponse, dependencies=[Depends(limit_requests("demo_session", 15))])
def create_demo_session(payload: DemoSessionRequest | None = None) -> TokenResponse:
    if not settings.demo_mode_enabled:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Public demonstration mode is disabled.")
    persona = payload.persona if payload else "judge_reviewer"
    session_id = uuid.uuid4().hex[:12]
    token, demo_user = create_demo_access_token(session_id, persona=persona)
    return TokenResponse(
        access_token=token,
        username=demo_user.username,
        full_name=demo_user.full_name,
        role=demo_user.role,
        facility_id=demo_user.facility_id,
        sandbox_isolated=True,
        expires_in_minutes=settings.demo_token_expire_minutes,
    )


@router.get("/me", response_model=AuthUserResponse)
def get_me(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    return {
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "facility_id": user.facility_id,
    }
