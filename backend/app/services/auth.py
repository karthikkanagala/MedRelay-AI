from __future__ import annotations

import datetime as dt
import json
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

DEMO_USERS = [
    ("admin", "Dr. Ananya Reddy (Regional Administrator - Simulated)", "admin", "F011", "MedRelayAdmin!2026"),
    ("pharmacist", "Ravi Kumar (Pharmacist - Simulated)", "pharmacist", "F001", "MedRelayPharm!2026"),
    ("auditor", "Meera Iyer (Auditor - Simulated)", "auditor", None, "MedRelayAudit!2026"),
    ("dmo", "Dr. Priya Sharma (District Medical Officer - Simulated)", "admin", "F002", "MedRelayDmo!2026"),
    ("coordinator", "Lakshmi Devi (Rural Healthcare Coordinator - Simulated)", "pharmacist", "F004", "MedRelayCoord!2026"),
    ("warehouse", "Suresh Babu (Warehouse Manager - Simulated)", "pharmacist", "F011", "MedRelayWare!2026"),
    ("officer", "Arjun Rao (Supply-Chain Officer - Simulated)", "pharmacist", "F005", "MedRelayOfficer!2026"),
    ("procurement", "Kiran Varma (Procurement Manager - Simulated)", "pharmacist", "F011", "MedRelayProc!2026"),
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
        "iat": int(now.timestamp()),
        "exp": int((now + dt.timedelta(minutes=settings.access_token_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def seed_demo_users(db: Session) -> int:
    created = 0
    for username, full_name, role, facility_id, password in DEMO_USERS:
        existing = db.get(User, username)
        if existing is None:
            db.add(
                User(
                    username=username,
                    full_name=full_name,
                    role=role,
                    facility_id=facility_id,
                    password_hash=hash_password(password),
                    active=True,
                )
            )
            created += 1
        elif existing.full_name != full_name:
            existing.full_name = full_name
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
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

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
