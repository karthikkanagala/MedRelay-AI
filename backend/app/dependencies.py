from __future__ import annotations

import hmac
from threading import BoundedSemaphore
from typing import Generator

from fastapi import HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from backend.app.config import settings

_heavy_compute_semaphore = BoundedSemaphore(2)
_HEAVY_ACQUIRE_TIMEOUT_SEC = 15.0
_BYTES_PER_MB = 1024 * 1024


def require_maintenance_access(request: Request) -> None:
    """Block public demo maintenance operations unless explicitly enabled or signed with admin key."""
    if settings.effective_admin_maintenance_enabled:
        return
    provided = request.headers.get("x-admin-key", "")
    if settings.admin_key and hmac.compare_digest(provided, settings.admin_key):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Database reset and model retraining are disabled in the public hosted demo environment.",
    )


def limit_heavy_concurrency() -> Generator[None, None, None]:
    """Bound concurrent CPU-intensive OR-Tools/simulation requests to protect single-worker memory."""
    acquired = _heavy_compute_semaphore.acquire(timeout=_HEAVY_ACQUIRE_TIMEOUT_SEC)
    if not acquired:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Simulation and optimization queue is busy. Please retry shortly.",
            headers={"Retry-After": "5"},
        )
    try:
        yield
    finally:
        _heavy_compute_semaphore.release()


async def read_bounded_upload(file: UploadFile) -> bytes:
    """Read uploaded file up to `settings.max_upload_bytes` + 1 byte to enforce the size cap."""
    content = await file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Uploaded file exceeds {settings.max_upload_bytes // _BYTES_PER_MB} MB demo limit.",
        )
    return content


def db_scope_key(db: Session) -> str:
    """Return a stable cache-scoping key for the SQLAlchemy session bind URL."""
    bind = db.get_bind()
    return str(getattr(bind, "url", "default")) if bind is not None else "default"
