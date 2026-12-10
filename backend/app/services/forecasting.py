from __future__ import annotations

import copy
import datetime as dt
import gc
import json
import math
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Any, Dict, List, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error
from sqlalchemy import Integer, case, cast, delete, func, select, tuple_
from sqlalchemy.orm import Session
from xgboost import XGBRegressor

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

HORIZONS = [7, 14, 30, 90]
TRAIN_DAYS = 255
VAL_DAYS = 55
TEST_DAYS = 55

FEATURE_COLS = [
    "lag_1",
    "lag_2",
    "lag_3",
    "lag_7",
    "lag_14",
    "lag_28",
    "roll_mean_7",
    "roll_mean_14",
    "roll_mean_28",
    "roll_std_7",
    "roll_std_14",
    "dow",
    "is_weekend",
    "doy_sin",
    "doy_cos",
    "month",
    "fac_idx",
    "med_idx",
    "fac_type_idx",
    "area_urban",
    "med_crit",
    "med_form_idx",
]


def _wape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    denom = float(np.sum(np.abs(y_true)))
    if denom <= 1e-9:
        return 0.0
    return float(np.sum(np.abs(y_true - y_pred)) / denom)


def _rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def _build_feature_dataframe(db: Session, as_of: dt.date | None = None) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Build strictly leak-free lagged features from historical_demand.

    Never uses snapshot_adjustment_qty, same-day dispensed_qty, unmet_qty,
    stockout_flag, opening_stock, or closing_stock as predictors.
    Blank (NULL) requested_qty remains NaN and is never treated as 0.
    """
    rows = db.execute(
        select(
            HistoricalDemand.date,
            HistoricalDemand.facility_id,
            HistoricalDemand.medicine_id,
            HistoricalDemand.requested_qty,
            HistoricalDemand.censored_demand_flag,
        ).where(HistoricalDemand.date < (as_of or settings.sim_date)).order_by(HistoricalDemand.facility_id, HistoricalDemand.medicine_id, HistoricalDemand.date)
    ).all()

    df = pd.DataFrame(rows, columns=["date", "facility_id", "medicine_id", "requested_qty", "censored_demand_flag"])
    df["date"] = pd.to_datetime(df["date"])
    df["requested_qty"] = pd.to_numeric(df["requested_qty"], errors="coerce")

    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}

    fac_ids = sorted(facilities.keys())
    med_ids = sorted(medicines.keys())
    fac_types = sorted({f.facility_type for f in facilities.values()})
    med_forms = sorted({m.formulation for m in medicines.values()})

    fac_map = {k: i for i, k in enumerate(fac_ids)}
    med_map = {k: i for i, k in enumerate(med_ids)}
    ftype_map = {k: i for i, k in enumerate(fac_types)}
    mform_map = {k: i for i, k in enumerate(med_forms)}

    df = df.sort_values(["facility_id", "medicine_id", "date"]).reset_index(drop=True)
    grp = df.groupby(["facility_id", "medicine_id"], sort=False)["requested_qty"]

    for lag in (1, 2, 3, 7, 14, 28):
        df[f"lag_{lag}"] = grp.shift(lag)

    shifted = grp.shift(1)
    df["roll_mean_7"] = shifted.groupby([df["facility_id"], df["medicine_id"]]).transform(
        lambda s: s.rolling(7, min_periods=1).mean()
    )
    df["roll_mean_14"] = shifted.groupby([df["facility_id"], df["medicine_id"]]).transform(
        lambda s: s.rolling(14, min_periods=1).mean()
    )
    df["roll_mean_28"] = shifted.groupby([df["facility_id"], df["medicine_id"]]).transform(
        lambda s: s.rolling(28, min_periods=1).mean()
    )
    df["roll_std_7"] = shifted.groupby([df["facility_id"], df["medicine_id"]]).transform(
        lambda s: s.rolling(7, min_periods=2).std()
    ).fillna(0.0)
    df["roll_std_14"] = shifted.groupby([df["facility_id"], df["medicine_id"]]).transform(
        lambda s: s.rolling(14, min_periods=2).std()
    ).fillna(0.0)

    df["dow"] = df["date"].dt.dayofweek
    df["is_weekend"] = (df["dow"] >= 5).astype(int)
    doy = df["date"].dt.dayofyear
    df["doy_sin"] = np.sin(2 * np.pi * (doy - 170) / 365.0)
    df["doy_cos"] = np.cos(2 * np.pi * (doy - 170) / 365.0)
    df["month"] = df["date"].dt.month

    df["fac_idx"] = df["facility_id"].map(fac_map)
    df["med_idx"] = df["medicine_id"].map(med_map)
    df["fac_type_idx"] = df["facility_id"].map(lambda x: ftype_map[facilities[x].facility_type])
    df["area_urban"] = df["facility_id"].map(lambda x: 1 if facilities[x].area_type == "urban" else 0)
    df["med_crit"] = df["medicine_id"].map(lambda x: medicines[x].demo_criticality)
    df["med_form_idx"] = df["medicine_id"].map(lambda x: mform_map[medicines[x].formulation])

    encodings = {
        "fac_map": fac_map,
        "med_map": med_map,
        "ftype_map": ftype_map,
        "mform_map": mform_map,
    }
    return df, encodings


def train_and_evaluate_forecaster(db: Session, *, artifacts_dir: Path | None = None, as_of: dt.date | None = None) -> Dict[str, Any]:
    """Chronologically split (255/55/55), compare baselines vs XGBoost, select best model."""
    df, encodings = _build_feature_dataframe(db, as_of)
    unique_dates = np.sort(df["date"].unique())
    if len(unique_dates) < 30:
        raise ValueError("At least 30 completed days are required for model evaluation")
    train_days = min(TRAIN_DAYS, int(len(unique_dates) * 0.7))
    val_days = min(VAL_DAYS, (len(unique_dates) - train_days) // 2)
    train_end_date = unique_dates[train_days - 1]
    val_end_date = unique_dates[train_days + val_days - 1]

    # Exclude unknown (censored) targets from training and evaluation; never impute 0
    known = df[df["requested_qty"].notna() & df["lag_7"].notna()].copy()
    train_df = known[known["date"] <= train_end_date]
    val_df = known[(known["date"] > train_end_date) & (known["date"] <= val_end_date)]
    test_df = known[known["date"] > val_end_date]

    y_train = train_df["requested_qty"].to_numpy(dtype=float)
    y_val = val_df["requested_qty"].to_numpy(dtype=float)
    y_test = test_df["requested_qty"].to_numpy(dtype=float)

    # Baseline 1: 7-day moving average (shifted)
    ma7_val = np.clip(val_df["roll_mean_7"].fillna(val_df["roll_mean_14"]).fillna(0.0).to_numpy(dtype=float), 0.0, None)
    ma7_test = np.clip(test_df["roll_mean_7"].fillna(test_df["roll_mean_14"]).fillna(0.0).to_numpy(dtype=float), 0.0, None)

    # Baseline 2: 14-day moving average (shifted)
    ma14_val = np.clip(val_df["roll_mean_14"].fillna(val_df["roll_mean_7"]).fillna(0.0).to_numpy(dtype=float), 0.0, None)
    ma14_test = np.clip(test_df["roll_mean_14"].fillna(test_df["roll_mean_7"]).fillna(0.0).to_numpy(dtype=float), 0.0, None)

    # Baseline 3: Seasonal naive (lag_7)
    sn_val = np.clip(val_df["lag_7"].fillna(val_df["roll_mean_7"]).fillna(0.0).to_numpy(dtype=float), 0.0, None)
    sn_test = np.clip(test_df["lag_7"].fillna(test_df["roll_mean_7"]).fillna(0.0).to_numpy(dtype=float), 0.0, None)

    # Candidate ML model: CPU XGBoost
    xgb = XGBRegressor(
        n_estimators=220,
        max_depth=5,
        learning_rate=0.06,
        subsample=0.85,
        colsample_bytree=0.85,
        min_child_weight=5,
        reg_lambda=1.5,
        random_state=20261208,
        tree_method="hist",
        n_jobs=settings.ml_n_jobs,
    )
    xgb.fit(
        train_df[FEATURE_COLS],
        y_train,
        eval_set=[(val_df[FEATURE_COLS], y_val)],
        verbose=False,
    )
    xgb_val = np.clip(xgb.predict(val_df[FEATURE_COLS]), 0.0, None)
    xgb_test = np.clip(xgb.predict(test_df[FEATURE_COLS]), 0.0, None)

    candidates = {
        "moving_average_7d": (ma7_val, ma7_test),
        "moving_average_14d": (ma14_val, ma14_test),
        "seasonal_naive_7d": (sn_val, sn_test),
        "xgboost_cpu": (xgb_val, xgb_test),
    }

    metrics: Dict[str, Any] = {}
    for name, (pv, pt) in candidates.items():
        metrics[name] = {
            "val_mae": round(float(mean_absolute_error(y_val, pv)), 4),
            "val_wape": round(_wape(y_val, pv), 4),
            "val_rmse": round(_rmse(y_val, pv), 4),
            "test_mae": round(float(mean_absolute_error(y_test, pt)), 4),
            "test_wape": round(_wape(y_test, pt), 4),
            "test_rmse": round(_rmse(y_test, pt), 4),
        }

    # Select best validated model strictly by lowest validation MAE (tie-break WAPE)
    best_model_name = min(metrics.keys(), key=lambda k: (metrics[k]["val_mae"], metrics[k]["val_wape"]))

    artifacts_dir = artifacts_dir or settings.artifacts_path
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    model_bundle = {
        "best_model_name": best_model_name,
        "xgb_model": xgb,
        "feature_cols": FEATURE_COLS,
        "encodings": encodings,
        "metrics": metrics,
        "split": {
            "train_days": train_days,
            "val_days": val_days,
            "test_days": len(unique_dates) - train_days - val_days,
            "train_rows": int(len(train_df)),
            "val_rows": int(len(val_df)),
            "test_rows": int(len(test_df)),
            "censored_excluded": int(df["requested_qty"].isna().sum()),
            "train_end_date": pd.Timestamp(train_end_date).date().isoformat(),
            "val_end_date": pd.Timestamp(val_end_date).date().isoformat(),
        },
        "trained_at_sim_date": (as_of or settings.sim_date).isoformat(),
    }
    joblib.dump(model_bundle, artifacts_dir / "demand_forecaster.joblib")
    (artifacts_dir / "model_evaluation.json").write_text(
        json.dumps(
            {
                "best_model_name": best_model_name,
                "metrics": metrics,
                "split": model_bundle["split"],
                "trained_at_sim_date": (as_of or settings.sim_date).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    clear_forecast_caches()
    del df, known, train_df, val_df, test_df
    gc.collect()
    return {
        "best_model_name": best_model_name,
        "metrics": metrics,
        "split": model_bundle["split"],
    }


_model_cache_lock = Lock()
_model_cache: Dict[Tuple[str, int, str], Dict[str, Any]] = {}
_analytics_cache_lock = Lock()
_analytics_cache: Dict[Tuple[Any, ...], Dict[str, Any]] = {}


def clear_forecast_caches() -> None:
    """Clear in-memory model and historical analytics caches after retraining or DB reset."""
    with _model_cache_lock:
        _model_cache.clear()
    with _analytics_cache_lock:
        _analytics_cache.clear()
    bump_cache_epoch()


def _db_cache_key(db: Session) -> str:
    bind = db.get_bind()
    return str(bind.url) if bind is not None else "default"


def load_or_train_model_bundle(db: Session, as_of: dt.date | None = None) -> Dict[str, Any]:
    path = settings.artifacts_path / "demand_forecaster.joblib"
    if not path.exists():
        train_and_evaluate_forecaster(db)
    cutoff = as_of or settings.sim_date
    mtime_ns = path.stat().st_mtime_ns
    cache_key = (str(path.resolve()), mtime_ns, cutoff.isoformat())
    with _model_cache_lock:
        cached = _model_cache.get(cache_key)
        if cached is not None:
            return cached

    bundle = joblib.load(path)
    if bundle.get("trained_at_sim_date", "9999") > cutoff.isoformat():
        with TemporaryDirectory() as tmp:
            train_and_evaluate_forecaster(db, artifacts_dir=Path(tmp), as_of=cutoff)
            bundle = joblib.load(Path(tmp) / path.name)

    with _model_cache_lock:
        if len(_model_cache) >= 4:
            _model_cache.clear()
        _model_cache[cache_key] = bundle
    return bundle


def _horizon_uncertainty_note(horizon: int, censored_count: int) -> str:
    base = (
        "Short-horizon forecast driven by recent 7-28 day demand lags and weekday seasonality."
        if horizon <= 14
        else "Medium-horizon forecast assumes stable epidemiology and stationary seasonality."
        if horizon == 30
        else "Long-horizon 90-day projection carries wider confidence bounds; structural shifts or outbreaks are not predictable from historical lags alone."
    )
    if censored_count > 0:
        base += f" Note: {censored_count} censored historical stockout days with unknown true demand were excluded from fitting."
    return base


def _predict_daily_series(
    history_vals: List[float],
    start_date: dt.date,
    horizon_days: int,
    model_name: str,
    xgb_model: XGBRegressor,
    static_feats: Dict[str, int],
) -> List[float]:
    """Recursive multi-step daily forecast for a single facility-medicine series."""
    buf = list(history_vals[-28:])
    preds: List[float] = []
    for step in range(horizon_days):
        cur_date = start_date + dt.timedelta(days=step)
        valid = [v for v in buf if not math.isnan(v)]
        fallback = float(np.mean(valid[-7:])) if valid else 1.0

        def _lag(k: int, *, _buf: List[float] = buf, _fallback: float = fallback) -> float:
            if len(_buf) >= k and not math.isnan(_buf[-k]):
                return float(_buf[-k])
            return _fallback

        r7 = [v for v in buf[-7:] if not math.isnan(v)]
        r14 = [v for v in buf[-14:] if not math.isnan(v)]
        r28 = [v for v in buf[-28:] if not math.isnan(v)]
        rm7 = float(np.mean(r7)) if r7 else fallback
        rm14 = float(np.mean(r14)) if r14 else rm7
        rm28 = float(np.mean(r28)) if r28 else rm14
        rs7 = float(np.std(r7, ddof=1)) if len(r7) >= 2 else 0.0
        rs14 = float(np.std(r14, ddof=1)) if len(r14) >= 2 else 0.0

        if model_name == "moving_average_7d":
            yhat = rm7
        elif model_name == "moving_average_14d":
            yhat = rm14
        elif model_name == "seasonal_naive_7d":
            yhat = _lag(7)
        else:
            doy = cur_date.timetuple().tm_yday
            dow = cur_date.weekday()
            row = np.array(
                [[
                    _lag(1),
                    _lag(2),
                    _lag(3),
                    _lag(7),
                    _lag(14),
                    _lag(28),
                    rm7,
                    rm14,
                    rm28,
                    rs7,
                    rs14,
                    dow,
                    1 if dow >= 5 else 0,
                    math.sin(2 * math.pi * (doy - 170) / 365.0),
                    math.cos(2 * math.pi * (doy - 170) / 365.0),
                    cur_date.month,
                    static_feats["fac_idx"],
                    static_feats["med_idx"],
                    static_feats["fac_type_idx"],
                    static_feats["area_urban"],
                    static_feats["med_crit"],
                    static_feats["med_form_idx"],
                ]],
                dtype=float,
            )
            yhat = float(xgb_model.predict(row)[0])

        yhat = max(0.0, yhat)
        preds.append(yhat)
        buf.append(yhat)
    return preds


def generate_forecasts_and_stockout_alerts(db: Session, sim_date: dt.date | None = None, *, affected: set[tuple[str, str]] | None = None) -> Dict[str, Any]:
    """Generate 7/14/30/90-day forecasts, anomaly flags, adaptive safety stock, and Monte Carlo stockout alerts."""
    as_of = sim_date or settings.sim_date
    bundle = load_or_train_model_bundle(db, as_of)
    best_model = bundle["best_model_name"]
    xgb_model = bundle["xgb_model"]
    enc = bundle["encodings"]

    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    reserves = {
        (r.facility_id, r.medicine_id): r.reserve_qty
        for r in db.scalars(select(EmergencyReserve)).all()
    }

    # Usable unexpired unreserved physical stock per (facility, medicine) and batch schedule
    all_batches = db.scalars(select(InventoryBatch)).all()
    usable_batches_by_fm: Dict[Tuple[str, str], List[InventoryBatch]] = {}
    for b in all_batches:
        if b.quality_status == "usable" and b.expiry_date > as_of and (b.quantity - b.reserved_quantity) > 0:
            usable_batches_by_fm.setdefault((b.facility_id, b.medicine_id), []).append(b)
    for b_list in usable_batches_by_fm.values():
        b_list.sort(key=lambda b: b.expiry_date)

    # Pending confirmed POs arriving after as_of
    pos_by_fm: Dict[Tuple[str, str], List[PurchaseOrder]] = {}
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.status == "confirmed")).all():
        if po.expected_arrival_date >= as_of:
            pos_by_fm.setdefault((po.facility_id, po.medicine_id), []).append(po)

    # Average historical supplier delay to adjust safety stock
    hist_delays = db.scalars(select(SupplierDeliveryHistory.delay_days)).all()
    mean_delay = float(np.mean(hist_delays)) if hist_delays else 1.0
    nominal_leads = db.scalars(select(Supplier.nominal_lead_days)).all()
    avg_lead = (float(np.mean(nominal_leads)) if nominal_leads else 5.0) + max(0.0, mean_delay)

    # Fetch last 45 days of history for all facility-medicine pairs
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

    for model in (DemandForecast, StockoutAlert):
        statement = delete(model).where(model.as_of_date == as_of)
        if affected is not None:
            statement = statement.where(tuple_(model.facility_id, model.medicine_id).in_(affected))
        db.execute(statement)

    rng = np.random.default_rng(settings.monte_carlo_seed)
    n_sims = settings.monte_carlo_runs

    forecast_rows: List[DemandForecast] = []
    alert_rows: List[StockoutAlert] = []
    crit_z = {1: 1.28, 2: 1.65, 3: 2.05}

    for fid, fac in sorted(facilities.items()):
        for mid, med in sorted(medicines.items()):
            if affected is not None and (fid, mid) not in affected:
                # Advance to the same demand draws used by a full-network refresh.
                rng.standard_normal((n_sims, 30))
                continue
            pts = series_map.get((fid, mid), [])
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

            # Predict 90 days once, slice for 7, 14, 30, 90
            daily_90 = _predict_daily_series(vals, as_of, 90, best_model, xgb_model, static_feats)
            recent_14 = [v for v in vals[-14:] if not math.isnan(v)]
            std_daily = float(np.std(recent_14, ddof=1)) if len(recent_14) >= 2 else max(0.5, float(np.mean(daily_90[:14])) * 0.2)
            std_daily = max(0.3, std_daily)

            for h in HORIZONS:
                sub = daily_90[:h]
                total_pred = float(sum(sub))
                mean_d = total_pred / h
                # Uncertainty widens with sqrt(h) + horizon drift factor
                horizon_sigma = std_daily * math.sqrt(h) * (1.0 + 0.005 * h)
                z_90 = 1.645
                lower = max(0.0, total_pred - z_90 * horizon_sigma)
                upper = total_pred + z_90 * horizon_sigma
                forecast_rows.append(
                    DemandForecast(
                        as_of_date=as_of,
                        facility_id=fid,
                        medicine_id=mid,
                        horizon_days=h,
                        model_name=best_model,
                        mean_daily_demand=round(mean_d, 3),
                        total_predicted_demand=round(total_pred, 2),
                        lower_bound_demand=round(lower, 2),
                        upper_bound_demand=round(upper, 2),
                        std_daily_demand=round(std_daily, 3),
                        uncertainty_note=_horizon_uncertainty_note(h, censored_count),
                    )
                )

            # Anomaly detection (F007): compare last 7 days vs prior 28 days
            recent_7 = [v for v in vals[-7:] if not math.isnan(v)]
            prior_28 = [v for v in vals[-35:-7] if not math.isnan(v)]
            anomaly_flag = False
            anomaly_z = 0.0
            if len(recent_7) >= 3 and len(prior_28) >= 7:
                p_mean = float(np.mean(prior_28))
                p_std = max(0.5, float(np.std(prior_28, ddof=1)))
                r_mean = float(np.mean(recent_7))
                anomaly_z = (r_mean - p_mean) / p_std
                if anomaly_z >= 2.0 or (p_mean > 0 and r_mean / p_mean >= 1.5 and (r_mean - p_mean) >= 2.0):
                    anomaly_flag = True

            # Adaptive safety stock (F010)
            z = crit_z.get(med.demo_criticality, 1.65)
            adaptive_ss = int(math.ceil(z * std_daily * math.sqrt(max(1.0, avg_lead))))

            # Monte Carlo 14-day (and 30-day countdown) stockout simulation (F002, F003, F004)
            batches = usable_batches_by_fm.get((fid, mid), [])
            usable_stock = sum(b.quantity - b.reserved_quantity for b in batches)
            reserve_qty = reserves.get((fid, mid), 0)
            pos = pos_by_fm.get((fid, mid), [])
            po_by_day: Dict[int, int] = {}
            for po in pos:
                offset = (po.expected_arrival_date - as_of).days
                if 0 <= offset < 30:
                    po_by_day[offset] = po_by_day.get(offset, 0) + po.quantity

            # Initial FEFO buckets: list of [expiry_offset_days, qty]
            init_buckets = [[(b.expiry_date - as_of).days, b.quantity - b.reserved_quantity] for b in batches]
            mean_arr = np.array(daily_90[:30], dtype=float)
            # Sample demand matrix (n_sims, 30)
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
                        # New PO assumed fresh shelf life (180d)
                        buckets.append([180, po_by_day[d]])
                        buckets.sort(key=lambda x: x[0])
                    # Remove expired stock (expiry_offset <= d)
                    buckets = [bk for bk in buckets if bk[0] > d and bk[1] > 0]
                    need = int(demands[s, d])
                    consumed = 0
                    for bk in buckets:
                        if need <= 0:
                            break
                        take = min(bk[1], need)
                        bk[1] -= take
                        need -= take
                        consumed += take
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
            mean_14d_daily = max(0.1, float(np.mean(daily_90[:14])))
            days_rem = round(usable_stock / mean_14d_daily, 2)

            if prob_14d > 0.0:
                exp_day = int(round(float(np.mean([d for d in first_shortage_days if d < 14] or [days_rem]))))
                expected_so_date = as_of + dt.timedelta(days=max(0, exp_day))
            else:
                expected_so_date = None

            if prob_14d >= 0.7 or days_rem <= 3.0:
                severity = "CRITICAL"
            elif prob_14d >= 0.35 or days_rem <= 7.0 or usable_stock < reserve_qty:
                severity = "HIGH"
            elif prob_14d >= 0.1 or usable_stock < adaptive_ss:
                severity = "MEDIUM"
            else:
                severity = "LOW"

            next_po_days = min([(po.expected_arrival_date - as_of).days for po in pos], default=None)
            root_lens = {
                "facility_id": fid,
                "medicine_id": mid,
                "usable_stock": usable_stock,
                "reserve_qty": reserve_qty,
                "forecast_daily_demand_14d": round(mean_14d_daily, 2),
                "days_of_stock_remaining": days_rem,
                "next_po_arrival_days": next_po_days,
                "contributing_factors": [
                    f"Usable stock ({usable_stock} units) covers ~{days_rem:.1f} days at forecast demand {mean_14d_daily:.1f}/day."
                ]
                + (
                    [f"Next confirmed PO arrives in {next_po_days} days, after projected depletion (~{days_rem:.1f} days)."]
                    if next_po_days is not None and days_rem < next_po_days
                    else []
                )
                + (
                    ["No confirmed replenishment PO on record within horizon."]
                    if next_po_days is None and prob_14d >= 0.1
                    else []
                )
                + (
                    [f"Recent demand spike detected (z={anomaly_z:.2f})."]
                    if anomaly_flag
                    else []
                ),
                "note": "Contributing factors derived from historical demand patterns and confirmed schedules; not a causal diagnosis.",
            }

            alert_rows.append(
                StockoutAlert(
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
            )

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


_MONTH_ABBR = ("", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def analyze_seasonal_demand(db: Session, *, medicine_id: str | None = None, facility_id: str | None = None) -> Dict[str, Any]:
    """F006: Calendar & seasonal pattern analysis using SQL aggregation (zero bulk DataFrame load)."""
    cache_key = ("seasonal", _db_cache_key(db), settings.simulation_date, medicine_id or "", facility_id or "")
    with _analytics_cache_lock:
        cached = _analytics_cache.get(cache_key)
        if cached is not None:
            return copy.deepcopy(cached)

    filters = [HistoricalDemand.requested_qty.is_not(None)]
    if medicine_id:
        filters.append(HistoricalDemand.medicine_id == medicine_id)
    if facility_id:
        filters.append(HistoricalDemand.facility_id == facility_id)

    month_expr = cast(func.strftime("%m", HistoricalDemand.date), Integer)
    dow_expr = cast(func.strftime("%w", HistoricalDemand.date), Integer)  # 0=Sun, 6=Sat in SQLite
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

    observed_days = db.scalar(
        select(func.count(func.distinct(HistoricalDemand.date))).where(*filters)
    ) or 0

    month_totals: Dict[int, List[int]] = {}
    wkday_sum = wkday_cnt = 0
    wkend_sum = wkend_cnt = 0
    monsoon_sum = monsoon_cnt = 0
    non_monsoon_sum = non_monsoon_cnt = 0
    monsoon_months = {6, 7, 8, 9}

    for m, wknd, sum_qty, cnt in agg_rows:
        m_int = int(m)
        s_int = int(sum_qty or 0)
        c_int = int(cnt or 0)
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

    wkday_mean = (wkday_sum / wkday_cnt) if wkday_cnt else 0.0
    wkend_mean = (wkend_sum / wkend_cnt) if wkend_cnt else 0.0
    monsoon_mean = (monsoon_sum / monsoon_cnt) if monsoon_cnt else 0.0
    non_monsoon_mean = (non_monsoon_sum / non_monsoon_cnt) if non_monsoon_cnt else 0.0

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
            for m_int, (s_int, c_int) in sorted(month_totals.items())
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
    cache_key = ("censored", _db_cache_key(db), settings.simulation_date, limit)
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
        est = max(disp_val, int(math.ceil(roll_mean_7)))

        if req_qty is None:
            est_unmet = max(0, est - disp_val)
            censored_rows.append((row_date, fid, mid, disp_val, est, est_unmet))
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


def explain_forecast_features(db: Session, facility_id: str, medicine_id: str) -> Dict[str, Any]:
    """F055: XGBoost feature gain + local sensitivity attribution (explicitly not causal proof)."""
    bundle = load_or_train_model_bundle(db)
    xgb: XGBRegressor = bundle["xgb_model"]
    enc = bundle["encodings"]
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
    valid = [v for v in vals if not math.isnan(v)]
    fallback = float(np.mean(valid[-7:])) if valid else 1.0

    def _lag(k: int) -> float:
        return float(vals[-k]) if len(vals) >= k and not math.isnan(vals[-k]) else fallback

    r7 = [v for v in vals[-7:] if not math.isnan(v)]
    r14 = [v for v in vals[-14:] if not math.isnan(v)]
    r28 = [v for v in vals[-28:] if not math.isnan(v)]
    doy = as_of.timetuple().tm_yday
    dow = as_of.weekday()
    feature_vec = {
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
        "fac_idx": float(enc["fac_map"][facility_id]),
        "med_idx": float(enc["med_map"][medicine_id]),
        "fac_type_idx": float(enc["ftype_map"][fac.facility_type]),
        "area_urban": float(1 if fac.area_type == "urban" else 0),
        "med_crit": float(med.demo_criticality),
        "med_form_idx": float(enc["mform_map"][med.formulation]),
    }

    base_x = np.array([[feature_vec[c] for c in FEATURE_COLS]], dtype=float)
    base_pred = float(max(0.0, xgb.predict(base_x)[0]))
    importances = xgb.feature_importances_
    global_gains = [
        {"feature": col, "global_importance": round(float(imp), 4), "current_value": round(feature_vec[col], 3)}
        for col, imp in sorted(zip(FEATURE_COLS, importances, strict=True), key=lambda x: -x[1])[:8]
    ]

    # Local sensitivity: shift lag/rolling features by +20% and observe prediction delta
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
    eval_info = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else {}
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


_promotion_lock = Lock()


def safe_retrain_forecaster(db: Session, *, force_replace: bool = False) -> Dict[str, Any]:
    """F080: Retrain candidate model and prevent replacing active model with a worse-performing candidate."""
    directory = settings.artifacts_path
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as tmp:
        candidate_dir = Path(tmp)
        candidate = train_and_evaluate_forecaster(db, artifacts_dir=candidate_dir)
        mae = candidate["metrics"][candidate["best_model_name"]]["val_mae"]
        with _promotion_lock:
            eval_path = directory / "model_evaluation.json"
            previous = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else None
            previous_mae = previous["metrics"][previous["best_model_name"]]["val_mae"] if previous else None
            accepted = force_replace or previous_mae is None or mae <= previous_mae + 1e-6
            if accepted:
                for name in ("demand_forecaster.joblib", "model_evaluation.json"):
                    (candidate_dir / name).replace(directory / name)
                clear_forecast_caches()
    return {
        "accepted": accepted,
        "reason": "Candidate promoted." if accepted else "Active model retained after validation.",
        "previous_val_mae": previous_mae,
        "candidate_val_mae": mae,
        "evaluation": candidate,
    }


def refresh_inventory_alerts(db: Session, affected: set[tuple[str, str]]) -> None:
    if affected:
        db.flush()
        generate_forecasts_and_stockout_alerts(db, affected=affected)
        bump_cache_epoch()
