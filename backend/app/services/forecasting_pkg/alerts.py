from __future__ import annotations

import datetime as dt
import json
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from sqlalchemy import delete, select, tuple_
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import (
    DemandForecast,
    EmergencyReserve,
    Facility,
    HistoricalDemand,
    InventoryBatch,
    Medicine,
    PurchaseOrder,
    StockoutAlert,
    Supplier,
    SupplierDeliveryHistory,
)
from backend.app.services.cache_utils import bump_cache_epoch
from backend.app.services.forecasting_pkg.features import (
    HORIZONS,
    horizon_uncertainty_note,
    predict_daily_series,
)
from backend.app.services.forecasting_pkg.training import load_or_train_model_bundle

_CRIT_Z = {1: 1.28, 2: 1.65, 3: 2.05}


def _load_forecast_context(db: Session, as_of: dt.date) -> Dict[str, Any]:
    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    reserves = {(r.facility_id, r.medicine_id): r.reserve_qty for r in db.scalars(select(EmergencyReserve)).all()}

    usable_batches_by_fm: Dict[Tuple[str, str], List[InventoryBatch]] = {}
    for b in db.scalars(select(InventoryBatch)).all():
        if b.quality_status == "usable" and b.expiry_date > as_of and (b.quantity - b.reserved_quantity) > 0:
            usable_batches_by_fm.setdefault((b.facility_id, b.medicine_id), []).append(b)
    for b_list in usable_batches_by_fm.values():
        b_list.sort(key=lambda b: b.expiry_date)

    pos_by_fm: Dict[Tuple[str, str], List[PurchaseOrder]] = {}
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.status == "confirmed")).all():
        if po.expected_arrival_date >= as_of:
            pos_by_fm.setdefault((po.facility_id, po.medicine_id), []).append(po)

    hist_delays = db.scalars(select(SupplierDeliveryHistory.delay_days)).all()
    mean_delay = float(np.mean(hist_delays)) if hist_delays else 1.0
    nominal_leads = db.scalars(select(Supplier.nominal_lead_days)).all()
    avg_lead = (float(np.mean(nominal_leads)) if nominal_leads else 5.0) + max(0.0, mean_delay)

    cutoff = as_of - dt.timedelta(days=45)
    hist_rows = db.execute(
        select(
            HistoricalDemand.facility_id,
            HistoricalDemand.medicine_id,
            HistoricalDemand.date,
            HistoricalDemand.requested_qty,
            HistoricalDemand.censored_demand_flag,
        )
        .where(HistoricalDemand.date >= cutoff, HistoricalDemand.date < as_of)
        .order_by(HistoricalDemand.facility_id, HistoricalDemand.medicine_id, HistoricalDemand.date)
    ).all()

    series_map: Dict[Tuple[str, str], List[Tuple[dt.date, float | None, bool]]] = {}
    for fid, mid, d, req, cens in hist_rows:
        series_map.setdefault((fid, mid), []).append((d, float(req) if req is not None else None, bool(cens)))

    return {
        "facilities": facilities,
        "medicines": medicines,
        "reserves": reserves,
        "usable_batches_by_fm": usable_batches_by_fm,
        "pos_by_fm": pos_by_fm,
        "avg_lead": avg_lead,
        "series_map": series_map,
    }


def _detect_demand_anomaly(vals: List[float]) -> Tuple[bool, float]:
    recent_7 = [v for v in vals[-7:] if not math.isnan(v)]
    prior_28 = [v for v in vals[-35:-7] if not math.isnan(v)]
    if len(recent_7) < 3 or len(prior_28) < 7:
        return False, 0.0
    p_mean = float(np.mean(prior_28))
    p_std = max(0.5, float(np.std(prior_28, ddof=1)))
    r_mean = float(np.mean(recent_7))
    anomaly_z = (r_mean - p_mean) / p_std
    flagged = anomaly_z >= 2.0 or (p_mean > 0 and r_mean / p_mean >= 1.5 and (r_mean - p_mean) >= 2.0)
    return flagged, anomaly_z


def _simulate_stockout_mc(
    *,
    daily_30: List[float],
    std_daily: float,
    init_buckets: List[List[int]],
    po_by_day: Dict[int, int],
    rng: np.random.Generator,
    n_sims: int,
) -> Tuple[float, float, List[int]]:
    mean_arr = np.array(daily_30, dtype=float)
    demands = np.maximum(0, np.rint(rng.normal(mean_arr, std_daily, size=(n_sims, 30)))).astype(int)

    stockout_14d_count = 0
    shortage_qty_14d_list: List[int] = []
    first_shortage_days: List[int] = []

    for s in range(n_sims):
        buckets = [[exp, q] for exp, q in init_buckets]
        first_so_day: int | None = None
        unmet_14 = 0
        for d in range(30):
            if d in po_by_day:
                buckets.append([180, po_by_day[d]])
                buckets.sort(key=lambda x: x[0])
            buckets = [bk for bk in buckets if bk[0] > d and bk[1] > 0]
            need = int(demands[s, d])
            for bk in buckets:
                if need <= 0:
                    break
                take = min(bk[1], need)
                bk[1] -= take
                need -= take
            if need > 0:
                if first_so_day is None:
                    first_so_day = d
                if d < 14:
                    unmet_14 += need
        if first_so_day is not None and first_so_day < 14:
            stockout_14d_count += 1
        shortage_qty_14d_list.append(unmet_14)
        first_shortage_days.append(first_so_day if first_so_day is not None else 30)

    prob_14d = round(stockout_14d_count / n_sims, 4)
    est_shortage_14d = round(float(np.mean(shortage_qty_14d_list)), 2)
    return prob_14d, est_shortage_14d, first_shortage_days


def _classify_alert_severity(prob_14d: float, days_rem: float, usable_stock: int, reserve_qty: int, adaptive_ss: int) -> str:
    if prob_14d >= 0.7 or days_rem <= 3.0:
        return "CRITICAL"
    if prob_14d >= 0.35 or days_rem <= 7.0 or usable_stock < reserve_qty:
        return "HIGH"
    if prob_14d >= 0.1 or usable_stock < adaptive_ss:
        return "MEDIUM"
    return "LOW"


def _build_root_lens(
    *,
    fid: str,
    mid: str,
    usable_stock: int,
    reserve_qty: int,
    mean_14d_daily: float,
    days_rem: float,
    next_po_days: Optional[int],
    prob_14d: float,
    anomaly_flag: bool,
    anomaly_z: float,
) -> Dict[str, Any]:
    factors = [
        f"Usable stock ({usable_stock} units) covers ~{days_rem:.1f} days at forecast demand {mean_14d_daily:.1f}/day."
    ]
    if next_po_days is not None and days_rem < next_po_days:
        factors.append(f"Next confirmed PO arrives in {next_po_days} days, after projected depletion (~{days_rem:.1f} days).")
    elif next_po_days is None and prob_14d >= 0.1:
        factors.append("No confirmed replenishment PO on record within horizon.")
    if anomaly_flag:
        factors.append(f"Recent demand spike detected (z={anomaly_z:.2f}).")
    return {
        "facility_id": fid,
        "medicine_id": mid,
        "usable_stock": usable_stock,
        "reserve_qty": reserve_qty,
        "forecast_daily_demand_14d": round(mean_14d_daily, 2),
        "days_of_stock_remaining": days_rem,
        "next_po_arrival_days": next_po_days,
        "contributing_factors": factors,
        "note": "Contributing factors derived from historical demand patterns and confirmed schedules; not a causal diagnosis.",
    }


def _build_pair_forecasts_and_alert(
    *,
    fid: str,
    fac: Facility,
    mid: str,
    med: Medicine,
    as_of: dt.date,
    best_model: str,
    xgb_model: Any,
    enc: Dict[str, Any],
    ctx: Dict[str, Any],
    rng: np.random.Generator,
    n_sims: int,
) -> Tuple[List[DemandForecast], StockoutAlert]:
    pts = ctx["series_map"].get((fid, mid), [])
    vals = [float("nan") if req is None else req for _, req, _ in pts]
    censored_count = sum(1 for _, _, c in pts if c)

    static_feats = {
        "fac_idx": enc["fac_map"][fid],
        "med_idx": enc["med_map"][mid],
        "fac_type_idx": enc["ftype_map"][fac.facility_type],
        "area_urban": 1 if fac.area_type == "urban" else 0,
        "med_crit": med.demo_criticality,
        "med_form_idx": enc["mform_map"][med.formulation],
    }

    daily_90 = predict_daily_series(vals, as_of, 90, best_model, xgb_model, static_feats)
    recent_14 = [v for v in vals[-14:] if not math.isnan(v)]
    std_daily = float(np.std(recent_14, ddof=1)) if len(recent_14) >= 2 else max(0.5, float(np.mean(daily_90[:14])) * 0.2)
    std_daily = max(0.3, std_daily)

    pair_forecasts: List[DemandForecast] = []
    for h in HORIZONS:
        sub = daily_90[:h]
        total_pred = float(sum(sub))
        mean_d = total_pred / h
        horizon_sigma = std_daily * math.sqrt(h) * (1.0 + 0.005 * h)
        z_90 = 1.645
        pair_forecasts.append(
            DemandForecast(
                as_of_date=as_of,
                facility_id=fid,
                medicine_id=mid,
                horizon_days=h,
                model_name=best_model,
                mean_daily_demand=round(mean_d, 3),
                total_predicted_demand=round(total_pred, 2),
                lower_bound_demand=round(max(0.0, total_pred - z_90 * horizon_sigma), 2),
                upper_bound_demand=round(total_pred + z_90 * horizon_sigma, 2),
                std_daily_demand=round(std_daily, 3),
                uncertainty_note=horizon_uncertainty_note(h, censored_count),
            )
        )

    anomaly_flag, anomaly_z = _detect_demand_anomaly(vals)
    z = _CRIT_Z.get(med.demo_criticality, 1.65)
    adaptive_ss = math.ceil(z * std_daily * math.sqrt(max(1.0, ctx["avg_lead"])))

    batches = ctx["usable_batches_by_fm"].get((fid, mid), [])
    usable_stock = sum(b.quantity - b.reserved_quantity for b in batches)
    reserve_qty = ctx["reserves"].get((fid, mid), 0)
    pos = ctx["pos_by_fm"].get((fid, mid), [])
    po_by_day: Dict[int, int] = {}
    for po in pos:
        offset = (po.expected_arrival_date - as_of).days
        if 0 <= offset < 30:
            po_by_day[offset] = po_by_day.get(offset, 0) + po.quantity

    init_buckets = [[(b.expiry_date - as_of).days, b.quantity - b.reserved_quantity] for b in batches]
    prob_14d, est_shortage_14d, first_shortage_days = _simulate_stockout_mc(
        daily_30=daily_90[:30],
        std_daily=std_daily,
        init_buckets=init_buckets,
        po_by_day=po_by_day,
        rng=rng,
        n_sims=n_sims,
    )

    mean_14d_daily = max(0.1, float(np.mean(daily_90[:14])))
    days_rem = round(usable_stock / mean_14d_daily, 2)
    expected_so_date = (
        as_of + dt.timedelta(days=max(0, round(float(np.mean([d for d in first_shortage_days if d < 14] or [days_rem])))))
        if prob_14d > 0.0
        else None
    )
    severity = _classify_alert_severity(prob_14d, days_rem, usable_stock, reserve_qty, adaptive_ss)
    next_po_days = min([(po.expected_arrival_date - as_of).days for po in pos], default=None)
    root_lens = _build_root_lens(
        fid=fid,
        mid=mid,
        usable_stock=usable_stock,
        reserve_qty=reserve_qty,
        mean_14d_daily=mean_14d_daily,
        days_rem=days_rem,
        next_po_days=next_po_days,
        prob_14d=prob_14d,
        anomaly_flag=anomaly_flag,
        anomaly_z=anomaly_z,
    )
    alert = StockoutAlert(
        as_of_date=as_of,
        facility_id=fid,
        medicine_id=mid,
        usable_stock=usable_stock,
        reserve_qty=reserve_qty,
        daily_demand_forecast=round(mean_14d_daily, 3),
        days_remaining=days_rem,
        stockout_probability_14d=prob_14d,
        expected_shortage_date=expected_so_date,
        estimated_shortage_qty_14d=est_shortage_14d,
        adaptive_safety_stock=adaptive_ss,
        anomaly_flag=anomaly_flag,
        anomaly_zscore=round(anomaly_z, 3),
        severity=severity,
        root_lens_json=json.dumps(root_lens),
    )
    return pair_forecasts, alert


def generate_forecasts_and_stockout_alerts(
    db: Session,
    sim_date: dt.date | None = None,
    *,
    affected: set[tuple[str, str]] | None = None,
    bundle_loader: Callable[[Session, dt.date | None], Dict[str, Any]] = load_or_train_model_bundle,
) -> Dict[str, Any]:
    """Generate 7/14/30/90-day forecasts, anomaly flags, adaptive safety stock, and Monte Carlo stockout alerts."""
    as_of = sim_date or settings.sim_date
    bundle = bundle_loader(db, as_of)
    best_model = bundle["best_model_name"]
    xgb_model = bundle["xgb_model"]
    enc = bundle["encodings"]

    ctx = _load_forecast_context(db, as_of)
    for model in (DemandForecast, StockoutAlert):
        statement = delete(model).where(model.as_of_date == as_of)
        if affected is not None:
            statement = statement.where(tuple_(model.facility_id, model.medicine_id).in_(affected))
        db.execute(statement)

    rng = np.random.default_rng(settings.monte_carlo_seed)
    n_sims = settings.monte_carlo_runs
    forecast_rows: List[DemandForecast] = []
    alert_rows: List[StockoutAlert] = []

    for fid, fac in sorted(ctx["facilities"].items()):
        for mid, med in sorted(ctx["medicines"].items()):
            if affected is not None and (fid, mid) not in affected:
                # Advance to the same demand draws used by a full-network refresh.
                rng.standard_normal((n_sims, 30))
                continue
            pair_fcs, alert = _build_pair_forecasts_and_alert(
                fid=fid,
                fac=fac,
                mid=mid,
                med=med,
                as_of=as_of,
                best_model=best_model,
                xgb_model=xgb_model,
                enc=enc,
                ctx=ctx,
                rng=rng,
                n_sims=n_sims,
            )
            forecast_rows.extend(pair_fcs)
            alert_rows.append(alert)

    db.add_all(forecast_rows)
    db.add_all(alert_rows)
    if affected is None:
        db.commit()
    else:
        db.flush()

    return {
        "as_of_date": as_of.isoformat(),
        "model_used": best_model,
        "forecasts_generated": len(forecast_rows),
        "alerts_generated": len(alert_rows),
        "critical_alerts": sum(1 for a in alert_rows if a.severity == "CRITICAL"),
        "high_alerts": sum(1 for a in alert_rows if a.severity == "HIGH"),
    }


def refresh_inventory_alerts(db: Session, affected: set[tuple[str, str]]) -> None:
    """Recompute alerts for modified facility-medicine pairs and invalidate read caches."""
    if affected:
        db.flush()
        generate_forecasts_and_stockout_alerts(db, affected=affected)
        bump_cache_epoch()
