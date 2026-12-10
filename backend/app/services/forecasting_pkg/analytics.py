from __future__ import annotations

import copy
import datetime as dt
import json
import math
from collections import deque
from threading import Lock
from typing import Any, Callable, Dict, List, Sequence, Tuple

import numpy as np
from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.orm import Session
from xgboost import XGBRegressor

from backend.app.config import settings
from backend.app.models import Facility, HistoricalDemand, Medicine, StockoutAlert
from backend.app.services.forecasting_pkg.features import FEATURE_COLS
from backend.app.services.forecasting_pkg.training import load_or_train_model_bundle

_MONTH_ABBR = ("", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_analytics_cache_lock = Lock()
_analytics_cache: Dict[Tuple[Any, ...], Dict[str, Any]] = {}


def clear_analytics_cache() -> None:
    """Clear historical analytics query caches."""
    with _analytics_cache_lock:
        _analytics_cache.clear()


def db_cache_key(db: Session) -> str:
    """Return a stable database bind key for cache isolation across test fixtures."""
    bind = db.get_bind()
    return str(bind.engine.url) if bind is not None else "default"


def _aggregate_seasonal_rows(agg_rows: Sequence[Any]) -> Dict[str, Any]:
    month_totals: Dict[int, List[int]] = {}
    wkday_sum = wkday_cnt = wkend_sum = wkend_cnt = 0
    monsoon_sum = monsoon_cnt = non_monsoon_sum = non_monsoon_cnt = 0
    monsoon_months = {6, 7, 8, 9}

    for m, wknd, sum_qty, cnt in agg_rows:
        m_int, s_int, c_int = int(m), int(sum_qty or 0), int(cnt or 0)
        bucket = month_totals.setdefault(m_int, [0, 0])
        bucket[0] += s_int
        bucket[1] += c_int
        if wknd:
            wkend_sum += s_int
            wkend_cnt += c_int
        else:
            wkday_sum += s_int
            wkday_cnt += c_int
        if m_int in monsoon_months:
            monsoon_sum += s_int
            monsoon_cnt += c_int
        else:
            non_monsoon_sum += s_int
            non_monsoon_cnt += c_int

    return {
        "month_totals": month_totals,
        "wkday_mean": (wkday_sum / wkday_cnt) if wkday_cnt else 0.0,
        "wkend_mean": (wkend_sum / wkend_cnt) if wkend_cnt else 0.0,
        "monsoon_mean": (monsoon_sum / monsoon_cnt) if monsoon_cnt else 0.0,
        "non_monsoon_mean": (non_monsoon_sum / non_monsoon_cnt) if non_monsoon_cnt else 0.0,
    }


def analyze_seasonal_demand(db: Session, *, medicine_id: str | None = None, facility_id: str | None = None) -> Dict[str, Any]:
    """F006: Calendar & seasonal pattern analysis using SQL aggregation (zero bulk DataFrame load)."""
    cache_key = ("seasonal", db_cache_key(db), settings.simulation_date, medicine_id or "", facility_id or "")
    with _analytics_cache_lock:
        cached = _analytics_cache.get(cache_key)
        if cached is not None:
            return copy.deepcopy(cached)

    filters: List[Any] = [HistoricalDemand.requested_qty.is_not(None)]
    if medicine_id:
        filters.append(HistoricalDemand.medicine_id == medicine_id)
    if facility_id:
        filters.append(HistoricalDemand.facility_id == facility_id)

    month_expr = cast(func.strftime("%m", HistoricalDemand.date), Integer)
    dow_expr = cast(func.strftime("%w", HistoricalDemand.date), Integer)
    is_weekend_expr = case((dow_expr.in_([0, 6]), 1), else_=0)

    agg_rows = db.execute(
        select(
            month_expr.label("m"),
            is_weekend_expr.label("wknd"),
            func.sum(HistoricalDemand.requested_qty).label("sum_qty"),
            func.count(HistoricalDemand.requested_qty).label("cnt"),
        )
        .where(*filters)
        .group_by(month_expr, is_weekend_expr)
    ).all()

    if not agg_rows:
        return {"monthly_profile": [], "weekday_vs_weekend": {}, "limitation_warning": "No observed demand rows."}

    observed_days = db.scalar(select(func.count(func.distinct(HistoricalDemand.date))).where(*filters)) or 0
    agg = _aggregate_seasonal_rows(agg_rows)
    wkday_mean = agg["wkday_mean"]
    wkend_mean = agg["wkend_mean"]
    monsoon_mean = agg["monsoon_mean"]
    non_monsoon_mean = agg["non_monsoon_mean"]

    result = {
        "medicine_id": medicine_id or "ALL",
        "facility_id": facility_id or "ALL",
        "observed_days": int(observed_days),
        "monthly_profile": [
            {
                "month": m_int,
                "month_name": _MONTH_ABBR[m_int] if 1 <= m_int <= 12 else str(m_int),
                "mean_daily_demand": round(s_int / max(1, c_int), 3),
                "total_demand": s_int,
                "observations": c_int,
            }
            for m_int, (s_int, c_int) in sorted(agg["month_totals"].items())
        ],
        "weekday_vs_weekend": {
            "weekday_mean": round(wkday_mean, 3),
            "weekend_mean": round(wkend_mean, 3),
            "weekday_premium_pct": round(((wkday_mean / max(0.01, wkend_mean)) - 1.0) * 100.0, 2),
        },
        "monsoon_vs_non_monsoon": {
            "monsoon_jun_sep_mean": round(monsoon_mean, 3),
            "non_monsoon_mean": round(non_monsoon_mean, 3),
            "monsoon_shift_pct": round(((monsoon_mean / max(0.01, non_monsoon_mean)) - 1.0) * 100.0, 2),
        },
        "limitation_warning": (
            "Limitation: Only 1 year (365 days) of historical data is available. Single-year observations are "
            "insufficient to establish statistically reliable multi-year annual seasonality."
        ),
    }
    with _analytics_cache_lock:
        if len(_analytics_cache) >= 8:
            _analytics_cache.clear()
        _analytics_cache[cache_key] = copy.deepcopy(result)
    return result


def estimate_censored_demand(db: Session, *, limit: int = 50) -> Dict[str, Any]:
    """F008: Streaming conservative imputation for blank/censored requested_qty rows (low-memory)."""
    cache_key = ("censored", db_cache_key(db), settings.simulation_date, limit)
    with _analytics_cache_lock:
        cached = _analytics_cache.get(cache_key)
        if cached is not None:
            return copy.deepcopy(cached)

    as_of = settings.sim_date
    facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
    q = (
        select(
            HistoricalDemand.facility_id,
            HistoricalDemand.medicine_id,
            HistoricalDemand.date,
            HistoricalDemand.requested_qty,
            HistoricalDemand.dispensed_qty,
            HistoricalDemand.unmet_qty,
        )
        .where(HistoricalDemand.date < as_of)
        .order_by(HistoricalDemand.facility_id, HistoricalDemand.medicine_id, HistoricalDemand.date)
        .execution_options(yield_per=5000)
    )

    prev_key: Tuple[str, str] | None = None
    win: deque[int | None] = deque(maxlen=7)
    censored_rows: List[Tuple[dt.date, str, str, int, int, int]] = []
    observed_count = 0
    masked_abs_err_sum = 0.0
    masked_count = 0

    for fid, mid, row_date, req_qty, disp_qty, unmet_qty in db.execute(q):
        key = (fid, mid)
        if key != prev_key:
            win.clear()
            prev_key = key

        disp_val = int(disp_qty or 0)
        valid_hist = [v for v in win if v is not None]
        roll_mean_7 = (sum(valid_hist) / len(valid_hist)) if valid_hist else float(disp_val)
        est = max(disp_val, math.ceil(roll_mean_7))

        if req_qty is None:
            censored_rows.append((row_date, fid, mid, disp_val, est, max(0, est - disp_val)))
        else:
            observed_count += 1
            if unmet_qty is not None and unmet_qty > 0:
                masked_abs_err_sum += abs(float(req_qty) - float(est))
                masked_count += 1
        win.append(req_qty)

    imputation_mae = round(masked_abs_err_sum / masked_count, 3) if masked_count > 0 else None
    censored_rows.sort(key=lambda r: (r[0], r[1], r[2]), reverse=True)
    records = [
        {
            "date": row_date.isoformat(),
            "facility_id": fid,
            "facility_name": facilities.get(fid, fid),
            "medicine_id": mid,
            "observed_dispensed_qty": disp_val,
            "observed_requested_qty": None,
            "imputed_requested_estimate": est,
            "estimated_hidden_unmet_qty": est_unmet,
            "data_origin": "IMPUTED_ESTIMATE",
            "method": "max(dispensed_qty, ceil(shifted_7d_rolling_mean)) — never treated as zero",
        }
        for row_date, fid, mid, disp_val, est, est_unmet in censored_rows[:limit]
    ]

    result = {
        "total_censored_rows": len(censored_rows),
        "total_observed_rows": observed_count,
        "masked_stockout_validation_mae": imputation_mae,
        "policy": "Missing requested_qty is never treated as 0; model fitting excludes censored targets while imputation estimates hidden unmet demand separately.",
        "records": records,
    }
    with _analytics_cache_lock:
        if len(_analytics_cache) >= 8:
            _analytics_cache.clear()
        _analytics_cache[cache_key] = copy.deepcopy(result)
    return result


def get_shortage_risk_heatmap(db: Session, sim_date: dt.date | None = None) -> Dict[str, Any]:
    """F009: Facility x Medicine predictive shortage risk heatmap matrix."""
    as_of = sim_date or settings.sim_date
    facilities = db.scalars(select(Facility).order_by(Facility.facility_id)).all()
    medicines = db.scalars(select(Medicine).order_by(Medicine.medicine_id)).all()
    alerts = db.scalars(select(StockoutAlert).where(StockoutAlert.as_of_date == as_of)).all()
    alert_map = {(a.facility_id, a.medicine_id): a for a in alerts}

    cells = []
    for f in facilities:
        for m in medicines:
            a = alert_map.get((f.facility_id, m.medicine_id))
            if a:
                cells.append(
                    {
                        "facility_id": f.facility_id,
                        "facility_name": f.name,
                        "medicine_id": m.medicine_id,
                        "medicine_name": m.generic_name,
                        "usable_stock": a.usable_stock,
                        "days_remaining": a.days_remaining,
                        "stockout_probability_14d": a.stockout_probability_14d,
                        "severity": a.severity,
                        "anomaly_flag": a.anomaly_flag,
                    }
                )
    return {
        "as_of_date": as_of.isoformat(),
        "facilities": [{"facility_id": f.facility_id, "name": f.name, "facility_type": f.facility_type} for f in facilities],
        "medicines": [{"medicine_id": m.medicine_id, "generic_name": m.generic_name, "strength": m.strength} for m in medicines],
        "cells": cells,
    }


def _build_point_feature_vector(
    vals: List[float],
    *,
    as_of: dt.date,
    enc: Dict[str, Any],
    fac: Facility,
    med: Medicine,
) -> Dict[str, float]:
    valid = [v for v in vals if not math.isnan(v)]
    fallback = float(np.mean(valid[-7:])) if valid else 1.0

    def _lag(k: int) -> float:
        return float(vals[-k]) if len(vals) >= k and not math.isnan(vals[-k]) else fallback

    r7 = [v for v in vals[-7:] if not math.isnan(v)]
    r14 = [v for v in vals[-14:] if not math.isnan(v)]
    r28 = [v for v in vals[-28:] if not math.isnan(v)]
    doy = as_of.timetuple().tm_yday
    dow = as_of.weekday()
    return {
        "lag_1": _lag(1),
        "lag_2": _lag(2),
        "lag_3": _lag(3),
        "lag_7": _lag(7),
        "lag_14": _lag(14),
        "lag_28": _lag(28),
        "roll_mean_7": float(np.mean(r7)) if r7 else fallback,
        "roll_mean_14": float(np.mean(r14)) if r14 else fallback,
        "roll_mean_28": float(np.mean(r28)) if r28 else fallback,
        "roll_std_7": float(np.std(r7, ddof=1)) if len(r7) >= 2 else 0.0,
        "roll_std_14": float(np.std(r14, ddof=1)) if len(r14) >= 2 else 0.0,
        "dow": float(dow),
        "is_weekend": float(1 if dow >= 5 else 0),
        "doy_sin": math.sin(2 * math.pi * (doy - 170) / 365.0),
        "doy_cos": math.cos(2 * math.pi * (doy - 170) / 365.0),
        "month": float(as_of.month),
        "fac_idx": float(enc["fac_map"][fac.facility_id]),
        "med_idx": float(enc["med_map"][med.medicine_id]),
        "fac_type_idx": float(enc["ftype_map"][fac.facility_type]),
        "area_urban": float(1 if fac.area_type == "urban" else 0),
        "med_crit": float(med.demo_criticality),
        "med_form_idx": float(enc["mform_map"][med.formulation]),
    }


def explain_forecast_features(
    db: Session,
    facility_id: str,
    medicine_id: str,
    *,
    bundle_loader: Callable[[Session], Dict[str, Any]] = load_or_train_model_bundle,
) -> Dict[str, Any]:
    """F055: XGBoost feature gain + local sensitivity attribution (explicitly not causal proof)."""
    bundle = bundle_loader(db)
    xgb: XGBRegressor = bundle["xgb_model"]
    fac = db.get(Facility, facility_id)
    med = db.get(Medicine, medicine_id)
    if not fac or not med:
        raise ValueError("Invalid facility_id or medicine_id")

    as_of = settings.sim_date
    cutoff = as_of - dt.timedelta(days=35)
    rows = db.execute(
        select(HistoricalDemand.date, HistoricalDemand.requested_qty)
        .where(
            HistoricalDemand.facility_id == facility_id,
            HistoricalDemand.medicine_id == medicine_id,
            HistoricalDemand.date >= cutoff,
            HistoricalDemand.date < as_of,
        )
        .order_by(HistoricalDemand.date)
    ).all()
    vals = [float("nan") if r is None else float(r) for _, r in rows]
    feature_vec = _build_point_feature_vector(vals, as_of=as_of, enc=bundle["encodings"], fac=fac, med=med)

    base_x = np.array([[feature_vec[c] for c in FEATURE_COLS]], dtype=float)
    base_pred = float(max(0.0, xgb.predict(base_x)[0]))
    global_gains = [
        {"feature": col, "global_importance": round(float(imp), 4), "current_value": round(feature_vec[col], 3)}
        for col, imp in sorted(zip(FEATURE_COLS, xgb.feature_importances_, strict=True), key=lambda x: -x[1])[:8]
    ]

    local_drivers = []
    for col in ["roll_mean_7", "roll_mean_14", "lag_1", "lag_7", "is_weekend"]:
        pert = base_x.copy()
        idx = FEATURE_COLS.index(col)
        pert[0, idx] = pert[0, idx] * 1.2 if col != "is_weekend" else (1.0 - pert[0, idx])
        p_val = float(max(0.0, xgb.predict(pert)[0]))
        local_drivers.append(
            {
                "feature": col,
                "current_value": round(feature_vec[col], 3),
                "sensitivity_delta": round(p_val - base_pred, 3),
            }
        )

    return {
        "facility_id": facility_id,
        "facility_name": fac.name,
        "medicine_id": medicine_id,
        "medicine_name": f"{med.generic_name} {med.strength}",
        "active_model": bundle["best_model_name"],
        "next_day_xgb_prediction": round(base_pred, 3),
        "top_global_features": global_gains,
        "local_sensitivity": local_drivers,
        "causality_disclaimer": "Feature importance and local sensitivity reflect statistical model associations, NOT proven clinical or operational causality.",
    }


def get_model_monitoring_status(db: Session) -> Dict[str, Any]:
    """F080: Monitor forecast accuracy, demand drift, and retrain safety gating."""
    eval_path = settings.artifacts_path / "model_evaluation.json"
    try:
        loaded = json.loads(eval_path.read_text(encoding="utf-8"))
        eval_info: Dict[str, Any] = loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        eval_info = {}
    as_of = settings.sim_date
    alerts = db.scalars(select(StockoutAlert).where(StockoutAlert.as_of_date == as_of)).all()
    anomalies = [a for a in alerts if a.anomaly_flag]
    return {
        "active_model_name": eval_info.get("best_model_name", "uninitialized"),
        "trained_at_sim_date": eval_info.get("trained_at_sim_date", settings.simulation_date),
        "metrics": eval_info.get("metrics", {}),
        "split": eval_info.get("split", {}),
        "recent_demand_anomalies": len(anomalies),
        "drift_status": "ELEVATED_SURGES" if len(anomalies) > 15 else "STABLE",
        "retrain_gate_policy": "Candidate model only replaces active model if validation MAE improves or matches current active model.",
    }
