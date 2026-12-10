from __future__ import annotations

import datetime as dt
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.dependencies import require_maintenance_access
from backend.app.models import (
    DemandForecast,
    Facility,
    HistoricalDemand,
    Medicine,
    StockoutAlert,
    User,
)
from backend.app.schemas import (
    ForecastItemResponse,
    ForecastSeriesResponse,
    GenericPayloadResponse,
    ModelEvaluationResponse,
    ModelMonitoringResponse,
    SafeRetrainResponse,
    StockoutAlertResponse,
)
from backend.app.services.auth import get_current_user, record_audit, require_roles
from backend.app.services.forecasting import (
    analyze_seasonal_demand,
    estimate_censored_demand,
    explain_forecast_features,
    generate_forecasts_and_stockout_alerts,
    get_model_monitoring_status,
    get_shortage_risk_heatmap,
    safe_retrain_forecaster,
    train_and_evaluate_forecaster,
)
from backend.app.services.rate_limit import limit_requests

router = APIRouter(tags=["Forecasting & Monitoring"])

_DEFAULT_FORECAST_HORIZON_DAYS = 14
_CI_90_ZSCORE = 1.645


@router.get("/api/forecasts/model-evaluation", response_model=ModelEvaluationResponse)
def get_model_evaluation(
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    path = settings.artifacts_path / "model_evaluation.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Model evaluation not yet generated")
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Model evaluation metadata is unreadable") from exc
    if not isinstance(loaded, dict):
        raise HTTPException(status_code=503, detail="Model evaluation metadata is invalid")
    return loaded


@router.post("/api/forecasts/retrain", response_model=GenericPayloadResponse)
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


@router.get("/api/forecasts", response_model=List[ForecastItemResponse])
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


@router.get("/api/forecasts/series", response_model=ForecastSeriesResponse)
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
    fc_14 = next((f for f in fcs if f.horizon_days == _DEFAULT_FORECAST_HORIZON_DAYS), fcs[0] if fcs else None)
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
        for d in range(_DEFAULT_FORECAST_HORIZON_DAYS):
            cur = as_of + dt.timedelta(days=d)
            points.append(
                {
                    "date": cur.isoformat(),
                    "requested_qty": None,
                    "dispensed_qty": None,
                    "closing_stock": None,
                    "censored": False,
                    "forecast_mean": round(fc_14.mean_daily_demand, 2),
                    "forecast_low": round(max(0.0, fc_14.mean_daily_demand - _CI_90_ZSCORE * fc_14.std_daily_demand), 2),
                    "forecast_high": round(fc_14.mean_daily_demand + _CI_90_ZSCORE * fc_14.std_daily_demand, 2),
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


@router.get("/api/alerts", response_model=List[StockoutAlertResponse])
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
    rows = list(db.scalars(q).all())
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


@router.get("/api/forecasts/seasonal", response_model=GenericPayloadResponse)
def seasonal_demand(
    medicine_id: Optional[str] = Query(default=None),
    facility_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return analyze_seasonal_demand(db, medicine_id=medicine_id, facility_id=facility_id)


@router.get("/api/forecasts/censored-estimation", response_model=GenericPayloadResponse)
def censored_estimation(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return estimate_censored_demand(db, limit=limit)


@router.get("/api/forecasts/heatmap", response_model=GenericPayloadResponse)
def shortage_heatmap(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_shortage_risk_heatmap(db)


@router.get("/api/forecasts/explain", response_model=GenericPayloadResponse)
def explain_forecast(
    facility_id: str = Query(default="F001"),
    medicine_id: str = Query(default="M001"),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return explain_forecast_features(db, facility_id, medicine_id)


@router.get("/api/models/monitoring", response_model=ModelMonitoringResponse)
def model_monitoring(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_model_monitoring_status(db)


@router.post(
    "/api/models/safe-retrain",
    response_model=SafeRetrainResponse,
    dependencies=[Depends(limit_requests("admin_maintenance", 5))],
)
def model_safe_retrain(
    request: Request,
    force_replace: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
) -> Dict[str, Any]:
    require_maintenance_access(request)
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
