from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.dependencies import limit_heavy_concurrency, require_maintenance_access
from backend.app.models import AuditLog, User
from backend.app.schemas import (
    AuditLogResponse,
    GenericPayloadResponse,
    OrchestrateRequest,
    ResetDatabaseRequest,
)
from backend.app.services.auth import get_current_user, record_audit, require_roles
from backend.app.services.demo_sandbox import demo_sandbox
from backend.app.services.forecasting import (
    clear_forecast_caches,
    generate_forecasts_and_stockout_alerts,
    train_and_evaluate_forecaster,
)
from backend.app.services.orchestrator import run_automatic_intelligence_pipeline
from backend.app.services.procurement import generate_procurement_recommendations
from backend.app.services.rate_limit import limit_requests
from backend.app.services.seed_loader import load_seed_dataset

router = APIRouter(tags=["Administration & Orchestration"])


@router.get("/api/audit-logs", response_model=List[AuditLogResponse])
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    action: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    if user.role == "demo_reviewer":
        sid = getattr(user, "demo_session_id", user.username)
        return demo_sandbox.list_audit_logs(db, sid, limit=limit, action=action)
    q = select(AuditLog).order_by(desc(AuditLog.id))
    if action:
        q = q.where(AuditLog.action == action)
    rows = db.scalars(q.limit(limit)).all()
    return [
        {
            "id": r.id,
            "timestamp": r.timestamp.isoformat(),
            "actor": r.actor,
            "role": r.role,
            "action": r.action,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "details": json.loads(r.details_json),
        }
        for r in rows
    ]


@router.post(
    "/api/admin/reset",
    response_model=GenericPayloadResponse,
    dependencies=[Depends(limit_requests("admin_maintenance", 5))],
)
def admin_reset(
    payload: ResetDatabaseRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
) -> Dict[str, Any]:
    require_maintenance_access(request)
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Explicit confirm=true is required to reset the database.")
    res = load_seed_dataset(db, force_reload=True, confirm_reset=True)
    clear_forecast_caches()
    eval_res = train_and_evaluate_forecaster(db)
    gen_res = generate_forecasts_and_stockout_alerts(db)
    proc_res = generate_procurement_recommendations(db, persist=True)
    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action="ADMIN_FULL_RESET",
        entity_type="system",
        entity_id=settings.simulation_date,
        details={"model": eval_res["best_model_name"]},
    )
    db.commit()
    return {
        "status": "reset_complete",
        "seed": res,
        "model": eval_res,
        "forecasts": gen_res,
        "procurement_count": proc_res["total_recommendations"],
    }


@router.post(
    "/api/orchestrate",
    response_model=GenericPayloadResponse,
    dependencies=[Depends(limit_requests("orchestrate", 20)), Depends(limit_heavy_concurrency)],
)
def run_orchestration(
    payload: OrchestrateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    if payload.persist_proposals and user.role not in ("admin", "pharmacist"):
        raise HTTPException(status_code=403, detail="Current role cannot persist proposals to shared inventory")
    return run_automatic_intelligence_pipeline(
        db,
        medicine_id=payload.medicine_id,
        user=user,
        persist_proposals=(payload.persist_proposals and user.role in ("admin", "pharmacist")),
    )
