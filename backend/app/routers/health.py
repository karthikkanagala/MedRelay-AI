from __future__ import annotations

import datetime as dt
import json
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.models import (
    DemandForecast,
    Facility,
    InventoryBatch,
    Medicine,
    StockoutAlert,
    TransferProposal,
    User,
)
from backend.app.schemas import (
    CommandCentreResponse,
    HealthResponse,
    NotificationsResponse,
    SearchResponse,
)
from backend.app.services.auth import get_current_user
from backend.app.services.expiry import compute_expiry_shield_report
from backend.app.services.inventory_quality import get_inventory_reconciliation_and_staleness

router = APIRouter(tags=["Health & Command Centre"])

_PERCENT_SCALE = 100
_EXPIRY_HIGH_PRIORITY_DAYS = 14


@router.get("/api/health", response_model=HealthResponse, response_model_exclude_unset=True)
def health(response: Response, db: Session = Depends(get_db)) -> Dict[str, Any]:
    eval_path = settings.artifacts_path / "model_evaluation.json"
    model_path = settings.artifacts_path / "demand_forecaster.joblib"
    try:
        db.execute(text("SELECT 1"))
        facilities = db.scalar(select(func.count()).select_from(Facility)) or 0
        medicines = db.scalar(select(func.count()).select_from(Medicine)) or 0
        batches = db.scalar(select(func.count()).select_from(InventoryBatch)) or 0
        as_of = settings.sim_date
        forecasts = (
            db.scalar(select(func.count()).select_from(DemandForecast).where(DemandForecast.as_of_date == as_of)) or 0
        )
        alerts = (
            db.scalar(select(func.count()).select_from(StockoutAlert).where(StockoutAlert.as_of_date == as_of)) or 0
        )
    except SQLAlchemyError:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "not_ready",
            "ready": False,
            "error": "Database unavailable",
        }

    try:
        eval_info = json.loads(eval_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        eval_info = None
    active_model = eval_info.get("best_model_name") if isinstance(eval_info, dict) else None
    ready = (
        facilities > 0
        and medicines > 0
        and batches > 0
        and forecasts > 0
        and alerts > 0
        and model_path.is_file()
        and isinstance(active_model, str)
        and bool(active_model.strip())
    )
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if ready else "not_ready",
        "ready": ready,
        "environment": settings.env,
        "ephemeral_storage": settings.is_production,
        "demo_mode_enabled": settings.demo_mode_enabled,
        "admin_maintenance_enabled": settings.effective_admin_maintenance_enabled,
        "gemini_enabled": bool(settings.gemini_api_key.strip()),
        "simulation_date": settings.simulation_date,
        "facilities": facilities,
        "medicines": medicines,
        "batches": batches,
        "forecasts": forecasts,
        "alerts": alerts,
        "active_model": active_model if isinstance(active_model, str) else "uninitialized",
    }


@router.get("/api/command-centre", response_model=CommandCentreResponse)
def command_centre(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    as_of = settings.sim_date
    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    alerts = db.scalars(select(StockoutAlert).where(StockoutAlert.as_of_date == as_of)).all()
    batches = db.scalars(select(InventoryBatch)).all()
    proposals = db.scalars(select(TransferProposal)).all()

    total_usable = sum(
        max(0, b.quantity - b.reserved_quantity)
        for b in batches
        if b.quality_status == "usable" and b.expiry_date > as_of
    )
    total_reserved = sum(b.reserved_quantity for b in batches)
    expiring_14d = sum(
        max(0, b.quantity - b.reserved_quantity)
        for b in batches
        if b.quality_status == "usable" and as_of < b.expiry_date <= (as_of + dt.timedelta(days=_EXPIRY_HIGH_PRIORITY_DAYS))
    )
    quarantined_or_recalled = sum(b.quantity for b in batches if b.quality_status in ("quarantined", "recalled", "damaged"))

    critical_alerts = [a for a in alerts if a.severity == "CRITICAL"]
    high_alerts = [a for a in alerts if a.severity == "HIGH"]
    anomaly_alerts = [a for a in alerts if a.anomaly_flag]

    expiry_report = compute_expiry_shield_report(db, sim_date=as_of)
    recon = get_inventory_reconciliation_and_staleness(db)

    actions: List[Dict[str, Any]] = []
    for a in sorted(critical_alerts + high_alerts, key=lambda x: (-x.stockout_probability_14d, x.days_remaining))[:10]:
        fac = facilities[a.facility_id]
        med = medicines[a.medicine_id]
        actions.append(
            {
                "priority": a.severity,
                "category": "SHORTAGE_RISK",
                "facility_id": a.facility_id,
                "facility_name": fac.name,
                "medicine_id": a.medicine_id,
                "medicine_name": f"{med.generic_name} {med.strength}",
                "metric_label": f"{round(a.stockout_probability_14d * _PERCENT_SCALE)}% prob • {a.days_remaining:.1f}d left",
                "recommended_action": "Run RippleGuard redistribution or expedite procurement",
                "target_route": "/redistribution",
            }
        )
    for eb in expiry_report["at_risk_batches"][:5]:
        actions.append(
            {
                "priority": "HIGH" if eb["days_to_expiry"] <= _EXPIRY_HIGH_PRIORITY_DAYS else "MEDIUM",
                "category": "EXPIRY_RESCUE",
                "facility_id": eb["facility_id"],
                "facility_name": eb["facility_name"],
                "medicine_id": eb["medicine_id"],
                "medicine_name": eb["medicine_name"],
                "metric_label": f"{eb['predicted_wastage_units']} units at risk • exp {eb['expiry_date']}",
                "recommended_action": "Rescue via ExpiryShield transfer to high-burn facility",
                "target_route": "/expiry-shield",
            }
        )

    pending_approvals = [p for p in proposals if p.status in ("PROPOSED", "APPROVED", "RESERVED", "IN_TRANSIT")]

    return {
        "as_of_date": as_of.isoformat(),
        "kpis": {
            "total_facilities": len(facilities),
            "total_medicines": len(medicines),
            "total_usable_units": total_usable,
            "total_reserved_units": total_reserved,
            "critical_stockout_alerts": len(critical_alerts),
            "high_stockout_alerts": len(high_alerts),
            "demand_anomalies": len(anomaly_alerts),
            "expiring_within_14d_units": expiring_14d,
            "predicted_expiry_wastage_units": expiry_report["total_predicted_wastage_units"],
            "predicted_expiry_wastage_inr": expiry_report["total_predicted_wastage_inr"],
            "quarantined_or_recalled_units": quarantined_or_recalled,
            "stale_batch_count": recon["stale_batch_count"],
            "open_transfer_proposals": len(pending_approvals),
        },
        "priority_actions": actions,
        "top_alerts": [
            {
                "facility_id": a.facility_id,
                "facility_name": facilities[a.facility_id].name,
                "medicine_id": a.medicine_id,
                "medicine_name": f"{medicines[a.medicine_id].generic_name} {medicines[a.medicine_id].strength}",
                "usable_stock": a.usable_stock,
                "reserve_qty": a.reserve_qty,
                "daily_demand": a.daily_demand_forecast,
                "days_remaining": a.days_remaining,
                "stockout_probability_14d": a.stockout_probability_14d,
                "expected_shortage_date": a.expected_shortage_date.isoformat() if a.expected_shortage_date else None,
                "estimated_shortage_qty_14d": a.estimated_shortage_qty_14d,
                "severity": a.severity,
                "anomaly_flag": a.anomaly_flag,
            }
            for a in sorted(alerts, key=lambda x: (-x.stockout_probability_14d, x.days_remaining))[:15]
        ],
    }


@router.get("/api/search", response_model=SearchResponse)
def global_search(
    q: str = Query(default="", max_length=100),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    term = q.strip().lower()
    if not term:
        return {"facilities": [], "medicines": [], "batches": []}
    facs = [
        {"id": f.facility_id, "label": f.name, "sub": f.facility_type, "route": "/network"}
        for f in db.scalars(select(Facility)).all()
        if term in f.facility_id.lower() or term in f.name.lower()
    ][:6]
    meds = [
        {"id": m.medicine_id, "label": f"{m.generic_name} ({m.strength})", "sub": m.formulation, "route": "/predictive"}
        for m in db.scalars(select(Medicine)).all()
        if term in m.medicine_id.lower() or term in m.generic_name.lower()
    ][:6]
    batches = [
        {"id": b.batch_id, "label": b.batch_id, "sub": f"{b.facility_id} • {b.medicine_id} ({b.quantity} u)", "route": "/inventory"}
        for b in db.scalars(select(InventoryBatch)).all()
        if term in b.batch_id.lower()
    ][:6]
    return {"facilities": facs, "medicines": meds, "batches": batches}


@router.get("/api/notifications", response_model=NotificationsResponse)
def get_notifications(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    as_of = settings.sim_date
    crit = db.scalars(
        select(StockoutAlert).where(StockoutAlert.as_of_date == as_of, StockoutAlert.severity == "CRITICAL")
    ).all()
    exp = compute_expiry_shield_report(db, sim_date=as_of, horizon_days=_EXPIRY_HIGH_PRIORITY_DAYS)
    props = db.scalars(select(TransferProposal).where(TransferProposal.status == "PROPOSED")).all()
    items = []
    for a in sorted(crit, key=lambda x: x.days_remaining)[:5]:
        items.append(
            {
                "level": "CRITICAL",
                "title": f"{a.facility_id} / {a.medicine_id} Stockout Risk",
                "detail": f"{a.days_remaining:.1f}d left ({round(a.stockout_probability_14d * _PERCENT_SCALE)}% prob)",
                "route": "/predictive",
            }
        )
    for b in exp["at_risk_batches"][:3]:
        items.append(
            {
                "level": "WARNING",
                "title": f"Expiry Risk: {b['batch_id']}",
                "detail": f"{b['predicted_wastage_units']} u expiring {b['expiry_date']}",
                "route": "/expiry-shield",
            }
        )
    for p in props[:3]:
        items.append(
            {
                "level": "INFO",
                "title": f"Approval Pending: {p.proposal_id}",
                "detail": f"{p.from_facility_id} -> {p.to_facility_id} ({p.quantity} u)",
                "route": "/approvals",
            }
        )
    return {"count": len(items), "items": items}
