from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session
from xgboost import XGBRegressor

from backend.app.config import settings
from backend.app.models import Facility, HistoricalDemand, Medicine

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


def wape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Compute weighted absolute percentage error."""
    denom = float(np.sum(np.abs(y_true)))
    if denom <= 1e-9:
        return 0.0
    return float(np.sum(np.abs(y_true - y_pred)) / denom)


def rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Compute root mean squared error."""
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def build_feature_dataframe(db: Session, as_of: dt.date | None = None) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Build strictly leak-free lagged features from historical_demand."""
    rows = db.execute(
        select(
            HistoricalDemand.date,
            HistoricalDemand.facility_id,
            HistoricalDemand.medicine_id,
            HistoricalDemand.requested_qty,
            HistoricalDemand.censored_demand_flag,
        )
        .where(HistoricalDemand.date < (as_of or settings.sim_date))
        .order_by(HistoricalDemand.facility_id, HistoricalDemand.medicine_id, HistoricalDemand.date)
    ).all()

    df = pd.DataFrame.from_records(
        rows,
        columns=["date", "facility_id", "medicine_id", "requested_qty", "censored_demand_flag"],
    )
    df["date"] = pd.to_datetime(df["date"])
    df["requested_qty"] = pd.to_numeric(df["requested_qty"], errors="coerce")

    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}

    fac_map = {k: i for i, k in enumerate(sorted(facilities.keys()))}
    med_map = {k: i for i, k in enumerate(sorted(medicines.keys()))}
    ftype_map = {k: i for i, k in enumerate(sorted({f.facility_type for f in facilities.values()}))}
    mform_map = {k: i for i, k in enumerate(sorted({m.formulation for m in medicines.values()}))}

    df = df.sort_values(["facility_id", "medicine_id", "date"]).reset_index(drop=True)
    grp = df.groupby(["facility_id", "medicine_id"], sort=False)["requested_qty"]

    for lag in (1, 2, 3, 7, 14, 28):
        df[f"lag_{lag}"] = grp.shift(lag)

    shifted = grp.shift(1)
    shifted_grp = shifted.groupby([df["facility_id"], df["medicine_id"]])
    for window in (7, 14, 28):
        df[f"roll_mean_{window}"] = shifted_grp.transform(lambda s, w=window: s.rolling(w, min_periods=1).mean())
    for window in (7, 14):
        df[f"roll_std_{window}"] = shifted_grp.transform(lambda s, w=window: s.rolling(w, min_periods=2).std()).fillna(0.0)

    df["dow"] = df["date"].dt.dayofweek
    df["is_weekend"] = (df["dow"] >= 5).astype(int)
    doy = df["date"].dt.dayofyear
    df["doy_sin"] = np.sin(2 * np.pi * (doy - 170) / 365.0)
    df["doy_cos"] = np.cos(2 * np.pi * (doy - 170) / 365.0)
    df["month"] = df["date"].dt.month

    df["fac_idx"] = df["facility_id"].map(lambda x: fac_map[x])
    df["med_idx"] = df["medicine_id"].map(lambda x: med_map[x])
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


def horizon_uncertainty_note(horizon: int, censored_count: int) -> str:
    """Build transparent uncertainty explanation note for a demand forecast horizon."""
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


def _step_features(buf: List[float], cur_date: dt.date, static_feats: Dict[str, int]) -> Tuple[float, float, float, np.ndarray]:
    valid = [v for v in buf if not math.isnan(v)]
    fallback = float(np.mean(valid[-7:])) if valid else 1.0

    def _lag(k: int) -> float:
        if len(buf) >= k and not math.isnan(buf[-k]):
            return float(buf[-k])
        return fallback

    r7 = [v for v in buf[-7:] if not math.isnan(v)]
    r14 = [v for v in buf[-14:] if not math.isnan(v)]
    r28 = [v for v in buf[-28:] if not math.isnan(v)]
    rm7 = float(np.mean(r7)) if r7 else fallback
    rm14 = float(np.mean(r14)) if r14 else rm7
    rm28 = float(np.mean(r28)) if r28 else rm14
    rs7 = float(np.std(r7, ddof=1)) if len(r7) >= 2 else 0.0
    rs14 = float(np.std(r14, ddof=1)) if len(r14) >= 2 else 0.0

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
    return _lag(7), rm7, rm14, row


def predict_daily_series(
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
        lag7, rm7, rm14, row = _step_features(buf, cur_date, static_feats)
        if model_name == "moving_average_7d":
            yhat = rm7
        elif model_name == "moving_average_14d":
            yhat = rm14
        elif model_name == "seasonal_naive_7d":
            yhat = lag7
        else:
            yhat = float(xgb_model.predict(row)[0])

        yhat = max(0.0, yhat)
        preds.append(yhat)
        buf.append(yhat)
    return preds
