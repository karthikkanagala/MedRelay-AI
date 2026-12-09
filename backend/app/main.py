from __future__ import annotations

import datetime as dt
import json
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import Base, SessionLocal, engine, get_db
from backend.app.models import (
    AuditLog,
    DemandForecast,
    EmergencyReserve,
    Facility,
    HistoricalDemand,
    InventoryBatch,
    InventoryReservation,
    InventoryTransaction,
    Medicine,
    ProcurementRecommendation,
    PurchaseOrder,
    ScenarioPreset,
    SimulationRun,
    StockoutAlert,
    Supplier,
    TransferItem,
    TransferProposal,
    TransportRoute,
    User,
)
from backend.app.schemas import (
    BatchRecallRequest,
    ConfirmImportRequest,
    CopilotRequest,
    CreateTransferProposalRequest,
    LoginRequest,
    OfflineSyncRequest,
    OptimizeRedistributionRequest,
    OrchestrateRequest,
    PlanBRequest,
    QrDecodeRequest,
    ResetDatabaseRequest,
    SimulationRequest,
    TokenResponse,
    TransitionRequest,
)
from backend.app.services.auth import (
    create_access_token,
    get_current_user,
    record_audit,
    require_roles,
    verify_password,
)
from backend.app.services.copilot import ask_copilot
from backend.app.services.digital_twin import run_digital_twin_simulation
from backend.app.services.equity_planb import (
    compare_equity_policies,
    generate_plan_b,
    generate_proactive_repositioning,
)
from backend.app.services.expiry import compute_advanced_expiry_intelligence, compute_expiry_shield_report
from backend.app.services.forecasting import (
    analyze_seasonal_demand,
    estimate_censored_demand,
    explain_forecast_features,
    generate_forecasts_and_stockout_alerts,
    get_model_monitoring_status,
    get_shortage_risk_heatmap,
    load_or_train_model_bundle,
    safe_retrain_forecaster,
    train_and_evaluate_forecaster,
)
from backend.app.services.governance import (
    create_transfer_proposal,
    recall_batch,
    transition_transfer_state,
)
from backend.app.services.inventory_quality import (
    compute_trust_stock_scores,
    confirm_inventory_upload,
    decode_batch_qr_payload,
    extract_document_preview,
    get_inventory_reconciliation_and_staleness,
    preview_inventory_upload,
    sync_offline_records,
)
from backend.app.services.network import build_network_graph, compute_facility_health_and_propagation
from backend.app.services.orchestrator import (
    compute_outcome_learning,
    get_historical_shortage_atlas,
    run_automatic_intelligence_pipeline,
)
from backend.app.services.procurement import (
    compute_advanced_procurement_intelligence,
    generate_procurement_recommendations,
    predict_supplier_lead_times,
)
from backend.app.services.redistribution import optimize_redistribution_for_medicine
from backend.app.services.reports import build_impact_csv_bytes, build_impact_pdf_bytes
from backend.app.services.safety_validator import verify_transfer_safety
from backend.app.services.seed_loader import load_seed_dataset


def ensure_system_initialized(db: Session) -> None:
    """Ensure schema, seed data, trained model, forecasts, alerts, and procurement recommendations exist."""
    Base.metadata.create_all(bind=engine)
    load_seed_dataset(db)
    load_or_train_model_bundle(db)
    as_of = settings.sim_date
    fc_count = db.scalar(select(func.count()).select_from(DemandForecast).where(DemandForecast.as_of_date == as_of)) or 0
    al_count = db.scalar(select(func.count()).select_from(StockoutAlert).where(StockoutAlert.as_of_date == as_of)) or 0
    if fc_count == 0 or al_count == 0:
        generate_forecasts_and_stockout_alerts(db, sim_date=as_of)
    pr_count = (
        db.scalar(
            select(func.count()).select_from(ProcurementRecommendation).where(ProcurementRecommendation.as_of_date == as_of)
        )
        or 0
    )
    if pr_count == 0:
        generate_procurement_recommendations(db, as_of=as_of, persist=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = SessionLocal()
    try:
        ensure_system_initialized(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="MedRelay AI",
    description="Predict. Redistribute. Prevent. — Healthcare Supply Chain Intelligence Platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health(db: Session = Depends(get_db)) -> Dict[str, Any]:
    eval_path = settings.artifacts_path / "model_evaluation.json"
    eval_info = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else {}
    return {
        "status": "ok",
        "simulation_date": settings.simulation_date,
        "facilities": db.scalar(select(func.count()).select_from(Facility)) or 0,
        "medicines": db.scalar(select(func.count()).select_from(Medicine)) or 0,
        "batches": db.scalar(select(func.count()).select_from(InventoryBatch)) or 0,
        "active_model": eval_info.get("best_model_name", "uninitialized"),
    }


@app.post("/api/auth/login", response_model=TokenResponse)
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


@app.get("/api/auth/me")
def get_me(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    return {
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "facility_id": user.facility_id,
    }


@app.get("/api/facilities")
def list_facilities(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = db.scalars(select(Facility).order_by(Facility.facility_id)).all()
    return [
        {
            "facility_id": f.facility_id,
            "name": f.name,
            "facility_type": f.facility_type,
            "area_type": f.area_type,
            "latitude": f.latitude,
            "longitude": f.longitude,
            "access_difficulty_score": f.access_difficulty_score,
            "last_verified_date": f.last_verified_date.isoformat(),
            "parent_facility_id": f.parent_facility_id,
            "active": f.active,
        }
        for f in rows
    ]


@app.get("/api/medicines")
def list_medicines(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = db.scalars(select(Medicine).order_by(Medicine.medicine_id)).all()
    return [
        {
            "medicine_id": m.medicine_id,
            "generic_name": m.generic_name,
            "strength": m.strength,
            "formulation": m.formulation,
            "unit": m.unit,
            "unit_cost_inr": m.unit_cost_inr,
            "cold_chain_required": m.cold_chain_required,
            "demo_criticality": m.demo_criticality,
            "demo_min_shelf_life_days": m.demo_min_shelf_life_days,
        }
        for m in rows
    ]


@app.get("/api/scenarios")
def list_scenarios(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = db.scalars(select(ScenarioPreset).order_by(ScenarioPreset.scenario_id)).all()
    return [
        {
            "scenario_id": s.scenario_id,
            "name": s.name,
            "scenario_type": s.scenario_type,
            "facility_id": s.facility_id,
            "medicine_id": s.medicine_id,
            "demand_increase_pct": s.demand_increase_pct,
            "supplier_delay_days": s.supplier_delay_days,
            "affected_entity_id": s.affected_entity_id,
        }
        for s in rows
    ]


@app.get("/api/command-centre")
def command_centre(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    as_of = settings.sim_date
    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    alerts = db.scalars(select(StockoutAlert).where(StockoutAlert.as_of_date == as_of)).all()
    batches = db.scalars(select(InventoryBatch)).all()
    proposals = db.scalars(select(TransferProposal).order_by(desc(TransferProposal.created_at))).all()

    total_usable = sum(
        max(0, b.quantity - b.reserved_quantity)
        for b in batches
        if b.quality_status == "usable" and b.expiry_date > as_of
    )
    total_reserved = sum(b.reserved_quantity for b in batches)
    expiring_14d = sum(
        max(0, b.quantity - b.reserved_quantity)
        for b in batches
        if b.quality_status == "usable" and as_of < b.expiry_date <= (as_of + dt.timedelta(days=14))
    )
    quarantined_or_recalled = sum(b.quantity for b in batches if b.quality_status in ("quarantined", "recalled", "damaged"))

    critical_alerts = [a for a in alerts if a.severity == "CRITICAL"]
    high_alerts = [a for a in alerts if a.severity == "HIGH"]
    anomaly_alerts = [a for a in alerts if a.anomaly_flag]

    expiry_report = compute_expiry_shield_report(db, sim_date=as_of)
    recon = get_inventory_reconciliation_and_staleness(db)

    # Prioritized action queue (F087)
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
                "metric_label": f"{round(a.stockout_probability_14d * 100)}% prob • {a.days_remaining:.1f}d left",
                "recommended_action": "Run RippleGuard redistribution or expedite procurement",
                "target_route": "/redistribution",
            }
        )
    for eb in expiry_report["at_risk_batches"][:5]:
        actions.append(
            {
                "priority": "HIGH" if eb["days_to_expiry"] <= 14 else "MEDIUM",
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


@app.get("/api/network")
def get_network(
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return build_network_graph(db, medicine_id=medicine_id)


@app.get("/api/inventory/batches")
def list_batches(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    quality_status: Optional[str] = Query(default=None),
    expiring_within_days: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    as_of = settings.sim_date
    facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    q = select(InventoryBatch).order_by(InventoryBatch.expiry_date)
    if facility_id:
        q = q.where(InventoryBatch.facility_id == facility_id)
    if medicine_id:
        q = q.where(InventoryBatch.medicine_id == medicine_id)
    if quality_status:
        q = q.where(InventoryBatch.quality_status == quality_status)
    rows = db.scalars(q).all()
    revisions = dict(db.execute(select(InventoryTransaction.batch_id, func.max(InventoryTransaction.id))
                                .group_by(InventoryTransaction.batch_id)).all())
    out = []
    for b in rows:
        days_exp = (b.expiry_date - as_of).days
        if expiring_within_days is not None and days_exp > expiring_within_days:
            continue
        med = medicines[b.medicine_id]
        stale_days = (as_of - b.last_verified_date).days
        out.append(
            {
                "batch_id": b.batch_id,
                "facility_id": b.facility_id,
                "facility_name": facilities.get(b.facility_id, b.facility_id),
                "medicine_id": b.medicine_id,
                "medicine_name": f"{med.generic_name} {med.strength}",
                "formulation": med.formulation,
                "unit": med.unit,
                "quantity": b.quantity,
                "reserved_quantity": b.reserved_quantity,
                "revision": revisions.get(b.batch_id, 0),
                "available_quantity": max(0, b.quantity - b.reserved_quantity),
                "received_date": b.received_date.isoformat(),
                "expiry_date": b.expiry_date.isoformat(),
                "days_to_expiry": days_exp,
                "quality_status": b.quality_status,
                "last_verified_date": b.last_verified_date.isoformat(),
                "is_stale": stale_days > settings.stale_inventory_days,
                "cold_chain_required": b.cold_chain_required,
                "unit_cost_inr": b.unit_cost_inr,
            }
        )
    return out


@app.get("/api/inventory/reconciliation")
def inventory_reconciliation(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_inventory_reconciliation_and_staleness(db)


@app.post("/api/inventory/upload/preview")
async def upload_preview(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    content = await file.read()
    return preview_inventory_upload(db, filename=file.filename or "upload.csv", content=content)


@app.post("/api/inventory/upload/confirm")
def upload_confirm(
    payload: ConfirmImportRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    return confirm_inventory_upload(db, preview_id=payload.preview_id, confirm=payload.confirm, user=user)


@app.post("/api/inventory/batches/{batch_id}/recall")
def recall_inventory_batch(
    batch_id: str,
    payload: BatchRecallRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    return recall_batch(db, batch_id=batch_id, reason=payload.reason, user=user)


@app.get("/api/forecasts/model-evaluation")
def get_model_evaluation(
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    path = settings.artifacts_path / "model_evaluation.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Model evaluation not yet generated")
    return json.loads(path.read_text(encoding="utf-8"))


@app.post("/api/forecasts/retrain")
def retrain_forecasts(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
) -> Dict[str, Any]:
    eval_res = train_and_evaluate_forecaster(db)
    gen_res = generate_forecasts_and_stockout_alerts(db)
    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action="RETRAIN_FORECASTER",
        entity_type="model",
        entity_id=eval_res["best_model_name"],
        details=eval_res["metrics"],
    )
    db.commit()
    return {"evaluation": eval_res, "generation": gen_res}


@app.get("/api/forecasts")
def list_forecasts(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    horizon_days: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    as_of = settings.sim_date
    q = select(DemandForecast).where(DemandForecast.as_of_date == as_of)
    if facility_id:
        q = q.where(DemandForecast.facility_id == facility_id)
    if medicine_id:
        q = q.where(DemandForecast.medicine_id == medicine_id)
    if horizon_days:
        q = q.where(DemandForecast.horizon_days == horizon_days)
    rows = db.scalars(q.order_by(DemandForecast.facility_id, DemandForecast.medicine_id, DemandForecast.horizon_days)).all()
    return [
        {
            "as_of_date": r.as_of_date.isoformat(),
            "facility_id": r.facility_id,
            "medicine_id": r.medicine_id,
            "horizon_days": r.horizon_days,
            "model_name": r.model_name,
            "mean_daily_demand": r.mean_daily_demand,
            "total_predicted_demand": r.total_predicted_demand,
            "lower_bound_demand": r.lower_bound_demand,
            "upper_bound_demand": r.upper_bound_demand,
            "std_daily_demand": r.std_daily_demand,
            "uncertainty_note": r.uncertainty_note,
        }
        for r in rows
    ]


@app.get("/api/forecasts/series")
def forecast_series(
    facility_id: str = Query(default="F001"),
    medicine_id: str = Query(default="M001"),
    days_back: int = Query(default=45, ge=7, le=365),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    as_of = settings.sim_date
    start = as_of - dt.timedelta(days=days_back)
    hist = db.scalars(
        select(HistoricalDemand)
        .where(
            HistoricalDemand.facility_id == facility_id,
            HistoricalDemand.medicine_id == medicine_id,
            HistoricalDemand.date >= start,
        )
        .order_by(HistoricalDemand.date)
    ).all()
    fcs = db.scalars(
        select(DemandForecast).where(
            DemandForecast.as_of_date == as_of,
            DemandForecast.facility_id == facility_id,
            DemandForecast.medicine_id == medicine_id,
        )
    ).all()
    fc_14 = next((f for f in fcs if f.horizon_days == 14), fcs[0] if fcs else None)
    alert = db.scalar(
        select(StockoutAlert).where(
            StockoutAlert.as_of_date == as_of,
            StockoutAlert.facility_id == facility_id,
            StockoutAlert.medicine_id == medicine_id,
        )
    )
    points = [
        {
            "date": h.date.isoformat(),
            "requested_qty": h.requested_qty,
            "dispensed_qty": h.dispensed_qty,
            "closing_stock": h.closing_stock,
            "censored": h.censored_demand_flag,
            "forecast_mean": None,
            "forecast_low": None,
            "forecast_high": None,
        }
        for h in hist
    ]
    if fc_14:
        for d in range(14):
            cur = as_of + dt.timedelta(days=d)
            points.append(
                {
                    "date": cur.isoformat(),
                    "requested_qty": None,
                    "dispensed_qty": None,
                    "closing_stock": None,
                    "censored": False,
                    "forecast_mean": round(fc_14.mean_daily_demand, 2),
                    "forecast_low": round(max(0.0, fc_14.mean_daily_demand - 1.645 * fc_14.std_daily_demand), 2),
                    "forecast_high": round(fc_14.mean_daily_demand + 1.645 * fc_14.std_daily_demand, 2),
                }
            )
    return {
        "facility_id": facility_id,
        "medicine_id": medicine_id,
        "horizons": [
            {
                "horizon_days": f.horizon_days,
                "model_name": f.model_name,
                "mean_daily_demand": f.mean_daily_demand,
                "total_predicted_demand": f.total_predicted_demand,
                "lower_bound_demand": f.lower_bound_demand,
                "upper_bound_demand": f.upper_bound_demand,
                "uncertainty_note": f.uncertainty_note,
            }
            for f in sorted(fcs, key=lambda x: x.horizon_days)
        ],
        "alert": {
            "usable_stock": alert.usable_stock,
            "reserve_qty": alert.reserve_qty,
            "days_remaining": alert.days_remaining,
            "stockout_probability_14d": alert.stockout_probability_14d,
            "expected_shortage_date": alert.expected_shortage_date.isoformat() if alert.expected_shortage_date else None,
            "estimated_shortage_qty_14d": alert.estimated_shortage_qty_14d,
            "adaptive_safety_stock": alert.adaptive_safety_stock,
            "anomaly_flag": alert.anomaly_flag,
            "anomaly_zscore": alert.anomaly_zscore,
            "severity": alert.severity,
            "root_lens": json.loads(alert.root_lens_json),
        }
        if alert
        else None,
        "series": points,
    }


@app.get("/api/alerts")
def list_alerts(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    anomaly_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    as_of = settings.sim_date
    facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    q = select(StockoutAlert).where(StockoutAlert.as_of_date == as_of)
    if facility_id:
        q = q.where(StockoutAlert.facility_id == facility_id)
    if medicine_id:
        q = q.where(StockoutAlert.medicine_id == medicine_id)
    if severity:
        q = q.where(StockoutAlert.severity == severity)
    if anomaly_only:
        q = q.where(StockoutAlert.anomaly_flag.is_(True))
    rows = db.scalars(q).all()
    rows.sort(key=lambda a: (-a.stockout_probability_14d, a.days_remaining))
    return [
        {
            "facility_id": a.facility_id,
            "facility_name": facilities.get(a.facility_id, a.facility_id),
            "medicine_id": a.medicine_id,
            "medicine_name": f"{medicines[a.medicine_id].generic_name} {medicines[a.medicine_id].strength}",
            "usable_stock": a.usable_stock,
            "reserve_qty": a.reserve_qty,
            "daily_demand_forecast": a.daily_demand_forecast,
            "days_remaining": a.days_remaining,
            "stockout_probability_14d": a.stockout_probability_14d,
            "expected_shortage_date": a.expected_shortage_date.isoformat() if a.expected_shortage_date else None,
            "estimated_shortage_qty_14d": a.estimated_shortage_qty_14d,
            "adaptive_safety_stock": a.adaptive_safety_stock,
            "anomaly_flag": a.anomaly_flag,
            "anomaly_zscore": a.anomaly_zscore,
            "severity": a.severity,
            "root_lens": json.loads(a.root_lens_json),
        }
        for a in rows
    ]


@app.get("/api/expiry-shield")
def expiry_shield(
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_expiry_shield_report(db, horizon_days=horizon_days)


@app.post("/api/redistribution/optimize")
def run_redistribution_optimizer(
    payload: OptimizeRedistributionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    if payload.persist_proposals and user.role not in ("admin", "pharmacist"):
        raise HTTPException(status_code=403, detail="Auditor role cannot persist new transfer proposals")
    return optimize_redistribution_for_medicine(
        db,
        payload.medicine_id,
        horizon_days=payload.horizon_days,
        actor=user.username,
        persist_proposals=payload.persist_proposals,
    )


@app.get("/api/redistribution/proposals")
def list_transfer_proposals(
    status_filter: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    q = select(TransferProposal).order_by(desc(TransferProposal.created_at))
    if status_filter:
        q = q.where(TransferProposal.status == status_filter)
    if medicine_id:
        q = q.where(TransferProposal.medicine_id == medicine_id)
    props = db.scalars(q).all()
    out = []
    for p in props:
        med = medicines[p.medicine_id]
        items = db.scalars(select(TransferItem).where(TransferItem.proposal_id == p.proposal_id)).all()
        out.append(
            {
                "proposal_id": p.proposal_id,
                "from_facility_id": p.from_facility_id,
                "from_facility_name": facilities.get(p.from_facility_id, p.from_facility_id),
                "to_facility_id": p.to_facility_id,
                "to_facility_name": facilities.get(p.to_facility_id, p.to_facility_id),
                "medicine_id": p.medicine_id,
                "medicine_name": f"{med.generic_name} {med.strength}",
                "route_id": p.route_id,
                "quantity": p.quantity,
                "status": p.status,
                "transfer_cost_inr": p.transfer_cost_inr,
                "expiry_rescue_units": p.expiry_rescue_units,
                "solver_status": p.solver_status,
                "safety_verified": p.safety_verified,
                "safety_report": json.loads(p.safety_report_json),
                "explanation": json.loads(p.explanation_json),
                "created_by": p.created_by,
                "approved_by": p.approved_by,
                "created_at": p.created_at.isoformat(),
                "updated_at": p.updated_at.isoformat(),
                "items": [
                    {
                        "batch_id": it.batch_id,
                        "quantity": it.quantity,
                        "expiry_date": it.expiry_date.isoformat(),
                    }
                    for it in items
                ],
            }
        )
    return out


@app.post("/api/redistribution/proposals")
def create_manual_proposal(
    payload: CreateTransferProposalRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    prop = create_transfer_proposal(
        db,
        idempotency_key=payload.idempotency_key,
        from_facility_id=payload.from_facility_id,
        to_facility_id=payload.to_facility_id,
        medicine_id=payload.medicine_id,
        route_id=payload.route_id,
        items=[it.model_dump() for it in payload.items],
        user=user,
    )
    return {"proposal_id": prop.proposal_id, "status": prop.status, "safety_verified": prop.safety_verified}


@app.post("/api/transfers/{proposal_id}/transition")
def transition_proposal(
    proposal_id: str,
    payload: TransitionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    prop = transition_transfer_state(
        db,
        proposal_id=proposal_id,
        target_status=payload.target_status,
        user=user,
        reason=payload.reason,
    )
    return {
        "proposal_id": prop.proposal_id,
        "status": prop.status,
        "approved_by": prop.approved_by,
        "safety_verified": prop.safety_verified,
        "updated_at": prop.updated_at.isoformat(),
    }


@app.get("/api/transfers/{proposal_id}/safety-report")
def get_transfer_safety_report(
    proposal_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    prop = db.get(TransferProposal, proposal_id)
    if prop is None:
        raise HTTPException(status_code=404, detail="Transfer proposal not found")
    items = db.scalars(select(TransferItem).where(TransferItem.proposal_id == proposal_id)).all()
    if prop.status in ("IN_TRANSIT", "RECEIVED"):
        return json.loads(prop.safety_report_json)
    owned = {}
    if prop.status == "RESERVED":
        owned = {r.batch_id: r.reserved_qty for r in db.scalars(select(InventoryReservation).where(
            InventoryReservation.proposal_id == proposal_id, InventoryReservation.status == "ACTIVE"))}
    return verify_transfer_safety(
        db,
        from_facility_id=prop.from_facility_id,
        to_facility_id=prop.to_facility_id,
        medicine_id=prop.medicine_id,
        route_id=prop.route_id,
        items=[{"batch_id": it.batch_id, "quantity": it.quantity} for it in items],
        owned_reservations=owned,
    )


@app.get("/api/procurement/recommendations")
def get_procurement(
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    as_of = settings.sim_date
    lead_info = predict_supplier_lead_times(db)
    facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    suppliers = {s.supplier_id: s.name for s in db.scalars(select(Supplier)).all()}
    q = select(ProcurementRecommendation).where(ProcurementRecommendation.as_of_date == as_of)
    if medicine_id:
        q = q.where(ProcurementRecommendation.medicine_id == medicine_id)
    rows = db.scalars(q).all()
    recs = []
    for r in rows:
        med = medicines[r.medicine_id]
        cmp = json.loads(r.strategy_comparison_json)
        recs.append(
            {
                "id": r.id,
                "facility_id": r.facility_id,
                "facility_name": facilities.get(r.facility_id, r.facility_id),
                "medicine_id": r.medicine_id,
                "medicine_name": f"{med.generic_name} {med.strength}",
                "supplier_id": r.supplier_id,
                "supplier_name": suppliers.get(r.supplier_id, r.supplier_id),
                "recommended_qty": r.recommended_qty,
                "reorder_point": r.reorder_point,
                "predicted_lead_days": r.predicted_lead_days,
                "estimated_cost_inr": r.estimated_cost_inr,
                "can_arrive_in_time": r.can_arrive_in_time,
                "recommended_strategy": cmp.get("recommended_strategy", "procurement_only"),
                "strategy_comparison": cmp,
                "explanation": r.explanation,
            }
        )
    recs.sort(key=lambda x: (x["can_arrive_in_time"], -x["estimated_cost_inr"]))
    return {
        "as_of_date": as_of.isoformat(),
        "lead_time_evaluation": lead_info,
        "total_recommendations": len(recs),
        "total_recommended_spend_inr": round(sum(x["estimated_cost_inr"] for x in recs), 2),
        "recommendations": recs,
    }


@app.post("/api/procurement/refresh")
def refresh_procurement(
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    return generate_procurement_recommendations(db, medicine_filter=medicine_id, persist=True)


@app.get("/api/purchase-orders")
def list_purchase_orders(
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    q = select(PurchaseOrder).order_by(PurchaseOrder.expected_arrival_date)
    if medicine_id:
        q = q.where(PurchaseOrder.medicine_id == medicine_id)
    rows = db.scalars(q).all()
    return [
        {
            "purchase_order_id": po.purchase_order_id,
            "facility_id": po.facility_id,
            "medicine_id": po.medicine_id,
            "supplier_id": po.supplier_id,
            "quantity": po.quantity,
            "order_date": po.order_date.isoformat(),
            "expected_arrival_date": po.expected_arrival_date.isoformat(),
            "status": po.status,
        }
        for po in rows
    ]


@app.post("/api/simulations/run")
def run_simulation(
    payload: SimulationRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return run_digital_twin_simulation(
        db,
        scenario_id=payload.scenario_id,
        medicine_id=payload.medicine_id,
        facility_id=payload.facility_id,
        horizon_days=payload.horizon_days,
        supplier_delay_days=payload.supplier_delay_days,
        demand_increase_pct=payload.demand_increase_pct,
        closed_route_id=payload.closed_route_id,
        recalled_batch_id=payload.recalled_batch_id,
        seed=payload.seed,
        actor=user.username,
        persist_run=True,
    )


@app.get("/api/simulations/runs")
def list_simulation_runs(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = db.scalars(select(SimulationRun).order_by(desc(SimulationRun.created_at)).limit(20)).all()
    return [
        {
            "run_id": r.run_id,
            "scenario_id": r.scenario_id,
            "seed": r.seed,
            "horizon_days": r.horizon_days,
            "supplier_delay_override": r.supplier_delay_override,
            "demand_increase_pct": r.demand_increase_pct,
            "created_by": r.created_by,
            "created_at": r.created_at.isoformat(),
            "summary": json.loads(r.results_json).get("impact_summary", {}),
        }
        for r in rows
    ]


@app.get("/api/impact/analytics")
def impact_analytics(
    medicine_id: Optional[str] = Query(default=None),
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """F091-F097: Simulated network-wide or medicine-scoped impact & cost-of-inaction metrics."""
    sim = run_digital_twin_simulation(
        db,
        medicine_id=medicine_id,
        horizon_days=horizon_days,
        seed=settings.monte_carlo_seed,
        actor=user.username,
        persist_run=False,
    )
    executed_transfers = db.scalars(
        select(TransferProposal).where(TransferProposal.status == "RECEIVED")
    ).all()
    return {
        "as_of_date": settings.simulation_date,
        "scope_medicine_id": medicine_id or "ALL_NETWORK",
        "horizon_days": horizon_days,
        "impact_summary": sim["impact_summary"],
        "strategies": {
            k: {key: val for key, val in v.items() if key != "daily_timeline"}
            for k, v in sim["strategies"].items()
        },
        "timelines": {
            k: v["daily_timeline"] for k, v in sim["strategies"].items()
        },
        "executed_transfers_count": len(executed_transfers),
        "executed_units_transferred": sum(t.quantity for t in executed_transfers),
    }


@app.get("/api/audit-logs")
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    action: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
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


@app.post("/api/admin/reset")
def admin_reset(
    payload: ResetDatabaseRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
) -> Dict[str, Any]:
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Explicit confirm=true is required to reset the database.")
    res = load_seed_dataset(db, force_reload=True, confirm_reset=True)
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


# ---------------- Phase 2 Advanced Intelligence Endpoints ----------------


@app.get("/api/search")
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


@app.get("/api/notifications")
def get_notifications(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    as_of = settings.sim_date
    crit = db.scalars(
        select(StockoutAlert).where(StockoutAlert.as_of_date == as_of, StockoutAlert.severity == "CRITICAL")
    ).all()
    exp = compute_expiry_shield_report(db, sim_date=as_of, horizon_days=14)
    props = db.scalars(select(TransferProposal).where(TransferProposal.status == "PROPOSED")).all()
    items = []
    for a in sorted(crit, key=lambda x: x.days_remaining)[:5]:
        items.append({"level": "CRITICAL", "title": f"{a.facility_id} / {a.medicine_id} Stockout Risk", "detail": f"{a.days_remaining:.1f}d left ({round(a.stockout_probability_14d*100)}% prob)", "route": "/predictive"})
    for b in exp["at_risk_batches"][:3]:
        items.append({"level": "WARNING", "title": f"Expiry Risk: {b['batch_id']}", "detail": f"{b['predicted_wastage_units']} u expiring {b['expiry_date']}", "route": "/expiry-shield"})
    for p in props[:3]:
        items.append({"level": "INFO", "title": f"Approval Pending: {p.proposal_id}", "detail": f"{p.from_facility_id} -> {p.to_facility_id} ({p.quantity} u)", "route": "/approvals"})
    return {"count": len(items), "items": items}


@app.get("/api/forecasts/seasonal")
def seasonal_demand(
    medicine_id: Optional[str] = Query(default=None),
    facility_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return analyze_seasonal_demand(db, medicine_id=medicine_id, facility_id=facility_id)


@app.get("/api/forecasts/censored-estimation")
def censored_estimation(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return estimate_censored_demand(db, limit=limit)


@app.get("/api/forecasts/heatmap")
def shortage_heatmap(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_shortage_risk_heatmap(db)


@app.get("/api/forecasts/explain")
def explain_forecast(
    facility_id: str = Query(default="F001"),
    medicine_id: str = Query(default="M001"),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return explain_forecast_features(db, facility_id, medicine_id)


@app.get("/api/models/monitoring")
def model_monitoring(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_model_monitoring_status(db)


@app.post("/api/models/safe-retrain")
def model_safe_retrain(
    force_replace: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
) -> Dict[str, Any]:
    res = safe_retrain_forecaster(db, force_replace=force_replace)
    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action="SAFE_MODEL_RETRAIN",
        entity_type="model",
        entity_id=res["evaluation"]["best_model_name"],
        details={"accepted": res["accepted"], "candidate_mae": res["candidate_val_mae"]},
    )
    db.commit()
    return res


@app.get("/api/equity/compare")
def equity_compare(
    medicine_id: str = Query(default="M001"),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compare_equity_policies(db, medicine_id=medicine_id)


@app.get("/api/redistribution/proactive")
def proactive_repositioning(
    horizon_days: int = Query(default=10, ge=4, le=21),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return generate_proactive_repositioning(db, horizon_days=horizon_days)


@app.post("/api/redistribution/plan-b")
def run_plan_b(
    payload: PlanBRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return generate_plan_b(
        db,
        medicine_id=payload.medicine_id,
        policy=payload.policy,
        declined_donors=payload.declined_donors,
        closed_routes=payload.closed_routes,
        recalled_batches=payload.recalled_batches,
        supplier_delay_days=payload.supplier_delay_days,
        unreliable_facilities=payload.unreliable_facilities,
    )


@app.get("/api/expiry-shield/advanced")
def expiry_shield_advanced(
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_advanced_expiry_intelligence(db, horizon_days=horizon_days)


@app.get("/api/procurement/advanced")
def procurement_advanced(
    budget_inr: Optional[float] = Query(default=None, ge=0),
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_advanced_procurement_intelligence(db, budget_inr=budget_inr, medicine_filter=medicine_id)


@app.get("/api/copilot/status")
def copilot_status(_user: User = Depends(get_current_user)) -> Dict[str, Any]:
    has_key = bool(settings.gemini_api_key.strip())
    return {
        "gemini_configured": has_key,
        "gemini_model": settings.gemini_model,
        "active_mode": "gemini_free_tier" if has_key else "local_deterministic",
        "supported_languages": ["en", "te", "hi"],
        "authorized_tools_count": 12,
    }


@app.post("/api/copilot/ask")
def copilot_ask(
    payload: CopilotRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        res = ask_copilot(db, query=payload.query, user=user, language=payload.language)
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


@app.get("/api/truststock")
def truststock_scores(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_trust_stock_scores(db)


@app.post("/api/inventory/smart-import/preview")
async def smart_import_preview(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    content = await file.read()
    return extract_document_preview(db, filename=file.filename or "document.csv", content=content)


@app.post("/api/inventory/qr-decode")
def qr_decode(
    payload: QrDecodeRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return decode_batch_qr_payload(db, payload_text=payload.payload_text)


@app.post("/api/inventory/offline-sync")
def offline_sync(
    payload: OfflineSyncRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    return sync_offline_records(db, records=[r.model_dump() for r in payload.records], user=user)


@app.get("/api/network/facility-health")
def network_facility_health(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_facility_health_and_propagation(db)


@app.get("/api/atlas/shortages")
def shortage_atlas(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_historical_shortage_atlas(db)


@app.get("/api/impact/outcome-learning")
def impact_outcome_learning(
    medicine_id: str = Query(default="M001"),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_outcome_learning(db, medicine_id=medicine_id)


@app.get("/api/impact/export/pdf")
def export_impact_pdf(
    medicine_id: Optional[str] = Query(default="M001"),
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    sim = run_digital_twin_simulation(db, medicine_id=medicine_id, horizon_days=horizon_days, actor=user.username, persist_run=False)
    sim["scope_medicine_id"] = medicine_id or "ALL_NETWORK"
    pdf_bytes = build_impact_pdf_bytes(sim)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="medrelay-impact-{medicine_id or "network"}.pdf"'},
    )


@app.get("/api/impact/export/csv")
def export_impact_csv(
    medicine_id: Optional[str] = Query(default="M001"),
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    sim = run_digital_twin_simulation(db, medicine_id=medicine_id, horizon_days=horizon_days, actor=user.username, persist_run=False)
    csv_bytes = build_impact_csv_bytes(sim)
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="medrelay-impact-{medicine_id or "network"}.csv"'},
    )


@app.post("/api/orchestrate")
def run_orchestration(
    payload: OrchestrateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    if payload.persist_proposals and user.role not in ("admin", "pharmacist"):
        raise HTTPException(status_code=403, detail="Auditor role cannot persist proposals")
    return run_automatic_intelligence_pipeline(
        db,
        medicine_id=payload.medicine_id,
        user=user,
        persist_proposals=payload.persist_proposals,
    )
