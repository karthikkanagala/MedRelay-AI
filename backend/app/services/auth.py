from __future__ import annotations

import datetime as dt
import json
import os
import secrets
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.models import AuditLog, User

bearer_scheme = HTTPBearer(auto_error=False)

# Metadata-only simulated personnel profiles (zero passwords stored in source code).
DEMO_USER_PROFILES = [
    ("admin", "Dr. Ananya Reddy (Regional Administrator - Simulated)", "admin", "F011"),
    ("pharmacist", "Ravi Kumar (Pharmacist - Simulated)", "pharmacist", "F001"),
    ("auditor", "Meera Iyer (Auditor - Simulated)", "auditor", None),
    ("dmo", "Dr. Priya Sharma (District Medical Officer - Simulated)", "admin", "F002"),
    ("coordinator", "Lakshmi Devi (Rural Healthcare Coordinator - Simulated)", "pharmacist", "F004"),
    ("warehouse", "Suresh Babu (Warehouse Manager - Simulated)", "pharmacist", "F011"),
    ("officer", "Arjun Rao (Supply-Chain Officer - Simulated)", "pharmacist", "F005"),
    ("procurement", "Kiran Varma (Procurement Manager - Simulated)", "pharmacist", "F011"),
]


def hash_password(plain_password: str) -> str:
    salt = bcrypt.gensalt(rounds=10)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def create_access_token(user: User) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": user.username,
        "role": user.role,
        "full_name": user.full_name,
        "facility_id": user.facility_id,
        "is_demo": False,
        "iat": int(now.timestamp()),
        "exp": int((now + dt.timedelta(minutes=settings.access_token_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.effective_jwt_secret, algorithm=settings.jwt_algorithm)


def create_demo_access_token(session_id: str, persona: str = "judge_reviewer") -> tuple[str, User]:
    """Issue a short-lived, isolated demonstration token without revealing or granting admin credentials."""
    now = dt.datetime.now(dt.timezone.utc)
    label = "Judge Demo Reviewer (Isolated Sandbox)" if persona == "judge_reviewer" else "Public Demo Reviewer (Sandbox)"
    username = f"demo-{session_id}"
    payload = {
        "sub": username,
        "role": "demo_reviewer",
        "full_name": label,
        "facility_id": "F011",
        "is_demo": True,
        "demo_session_id": session_id,
        "iat": int(now.timestamp()),
        "exp": int((now + dt.timedelta(minutes=settings.demo_token_expire_minutes)).timestamp()),
    }
    token = jwt.encode(payload, settings.effective_jwt_secret, algorithm=settings.jwt_algorithm)
    demo_user = User(
        username=username,
        full_name=label,
        role="demo_reviewer",
        facility_id="F011",
        password_hash="",
        active=True,
    )
    setattr(demo_user, "demo_session_id", session_id)
    return token, demo_user


def _resolve_seed_password(username: str) -> tuple[str, bool]:
    """Return (password, explicitly_configured) from environment, else generate a strong random password."""
    env_key = f"MEDRELAY_LOCAL_{username.upper()}_PASSWORD"
    configured = os.environ.get(env_key, "").strip()
    if configured:
        return configured, True
    return secrets.token_urlsafe(24), False


def seed_demo_users(db: Session, *, rotate_unconfigured: bool = False) -> int:
    created = 0
    for username, full_name, role, facility_id in DEMO_USER_PROFILES:
        existing = db.get(User, username)
        pwd, explicit = _resolve_seed_password(username)
        if existing is None:
            db.add(
                User(
                    username=username,
                    full_name=full_name,
                    role=role,
                    facility_id=facility_id,
                    password_hash=hash_password(pwd),
                    active=True,
                )
            )
            created += 1
        else:
            if existing.full_name != full_name:
                existing.full_name = full_name
            # Ensure explicitly configured local/test passwords update hash, or rotate unconfigured hashes in prod.
            if explicit or (rotate_unconfigured and not explicit):
                existing.password_hash = hash_password(pwd)
    db.flush()
    return created


def record_audit(
    db: Session,
    *,
    actor: str,
    role: str,
    action: str,
    entity_type: str,
    entity_id: str,
    details: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor=actor,
        role=role,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details_json=json.dumps(details or {}, default=str),
    )
    db.add(entry)
    db.flush()
    return entry


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.effective_jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    if payload.get("is_demo") is True and payload.get("role") == "demo_reviewer":
        if not settings.demo_mode_enabled:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Public demo mode is disabled")
        sid = str(payload.get("demo_session_id", "")).strip()
        if not sid:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid demo session token")
        demo_user = User(
            username=str(payload.get("sub") or f"demo-{sid}"),
            full_name=str(payload.get("full_name") or "Judge Demo Reviewer (Isolated Sandbox)"),
            role="demo_reviewer",
            facility_id=payload.get("facility_id"),
            password_hash="",
            active=True,
        )
        setattr(demo_user, "demo_session_id", sid)
        return demo_user

    username = payload.get("sub")
    if not username:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")

    user = db.get(User, username)
    if user is None or not user.active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive or not found")
    return user


def require_roles(*allowed_roles: str):
    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not authorized. Required: {', '.join(allowed_roles)}",
            )
        return user

    return _checker
