from __future__ import annotations

import datetime as dt
import gc
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Any, Callable, Dict, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error
from sqlalchemy.orm import Session
from xgboost import XGBRegressor

from backend.app.config import settings
from backend.app.services.forecasting_pkg.features import (
    FEATURE_COLS,
    TRAIN_DAYS,
    VAL_DAYS,
    build_feature_dataframe,
    rmse,
    wape,
)

_model_cache_lock = Lock()
_model_cache: Dict[Tuple[str, int, str], Dict[str, Any]] = {}
_promotion_lock = Lock()


def clear_model_cache() -> None:
    """Clear the cached demand-forecasting model bundle."""
    with _model_cache_lock:
        _model_cache.clear()


def _series_to_float_array(series: Any, fallback: Any = None) -> np.ndarray:
    if isinstance(series, pd.Series) and fallback is not None:
        filled = series.fillna(fallback).fillna(0.0)
    elif isinstance(series, pd.Series):
        filled = series.fillna(0.0)
    else:
        filled = series
    return np.clip(np.asarray(filled, dtype=float), 0.0, None)


def train_and_evaluate_forecaster(
    db: Session,
    *,
    artifacts_dir: Path | None = None,
    as_of: dt.date | None = None,
    on_cache_clear: Callable[[], None] | None = None,
) -> Dict[str, Any]:
    """Chronologically split (255/55/55), compare baselines vs XGBoost, select best model."""
    df, encodings = build_feature_dataframe(db, as_of)
    unique_dates = np.sort(np.asarray(df["date"].unique()))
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

    y_train = np.asarray(train_df["requested_qty"], dtype=float)
    y_val = np.asarray(val_df["requested_qty"], dtype=float)
    y_test = np.asarray(test_df["requested_qty"], dtype=float)

    ma7_val = _series_to_float_array(val_df["roll_mean_7"], val_df["roll_mean_14"])
    ma7_test = _series_to_float_array(test_df["roll_mean_7"], test_df["roll_mean_14"])
    ma14_val = _series_to_float_array(val_df["roll_mean_14"], val_df["roll_mean_7"])
    ma14_test = _series_to_float_array(test_df["roll_mean_14"], test_df["roll_mean_7"])
    sn_val = _series_to_float_array(val_df["lag_7"], val_df["roll_mean_7"])
    sn_test = _series_to_float_array(test_df["lag_7"], test_df["roll_mean_7"])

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

    metrics: Dict[str, Any] = {
        name: {
            "val_mae": round(float(mean_absolute_error(y_val, pv)), 4),
            "val_wape": round(wape(y_val, pv), 4),
            "val_rmse": round(rmse(y_val, pv), 4),
            "test_mae": round(float(mean_absolute_error(y_test, pt)), 4),
            "test_wape": round(wape(y_test, pt), 4),
            "test_rmse": round(rmse(y_test, pt), 4),
        }
        for name, (pv, pt) in candidates.items()
    }

    best_model_name = min(metrics.keys(), key=lambda k: (metrics[k]["val_mae"], metrics[k]["val_wape"]))

    target_dir = artifacts_dir or settings.artifacts_path
    target_dir.mkdir(parents=True, exist_ok=True)
    split_meta = {
        "train_days": train_days,
        "val_days": val_days,
        "test_days": len(unique_dates) - train_days - val_days,
        "train_rows": len(train_df),
        "val_rows": len(val_df),
        "test_rows": len(test_df),
        "censored_excluded": int(df["requested_qty"].isna().sum()),
        "train_end_date": str(pd.Timestamp(train_end_date))[:10],
        "val_end_date": str(pd.Timestamp(val_end_date))[:10],
    }
    model_bundle = {
        "best_model_name": best_model_name,
        "xgb_model": xgb,
        "feature_cols": FEATURE_COLS,
        "encodings": encodings,
        "metrics": metrics,
        "split": split_meta,
        "trained_at_sim_date": (as_of or settings.sim_date).isoformat(),
    }
    joblib.dump(model_bundle, target_dir / "demand_forecaster.joblib")
    (target_dir / "model_evaluation.json").write_text(
        json.dumps(
            {
                "best_model_name": best_model_name,
                "metrics": metrics,
                "split": split_meta,
                "trained_at_sim_date": (as_of or settings.sim_date).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    if on_cache_clear is not None:
        on_cache_clear()
    else:
        clear_model_cache()
    del df, known, train_df, val_df, test_df
    gc.collect()
    return {
        "best_model_name": best_model_name,
        "metrics": metrics,
        "split": split_meta,
    }


def load_or_train_model_bundle(
    db: Session,
    as_of: dt.date | None = None,
    *,
    on_cache_clear: Callable[[], None] | None = None,
) -> Dict[str, Any]:
    """Load cached forecasting bundle or train chronologically up to cutoff date."""
    path = settings.artifacts_path / "demand_forecaster.joblib"
    if not path.exists():
        train_and_evaluate_forecaster(db, on_cache_clear=on_cache_clear)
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
            train_and_evaluate_forecaster(db, artifacts_dir=Path(tmp), as_of=cutoff, on_cache_clear=on_cache_clear)
            bundle = joblib.load(Path(tmp) / path.name)

    with _model_cache_lock:
        if len(_model_cache) >= 4:
            _model_cache.clear()
        _model_cache[cache_key] = bundle
    return bundle


def safe_retrain_forecaster(
    db: Session,
    *,
    force_replace: bool = False,
    on_cache_clear: Callable[[], None] | None = None,
) -> Dict[str, Any]:
    """F080: Retrain candidate model and prevent replacing active model with a worse-performing candidate."""
    directory = settings.artifacts_path
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as tmp:
        candidate_dir = Path(tmp)
        candidate = train_and_evaluate_forecaster(db, artifacts_dir=candidate_dir, on_cache_clear=on_cache_clear)
        mae = candidate["metrics"][candidate["best_model_name"]]["val_mae"]
        with _promotion_lock:
            eval_path = directory / "model_evaluation.json"
            try:
                loaded_prev = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else None
                previous = loaded_prev if isinstance(loaded_prev, dict) else None
            except (OSError, ValueError):
                previous = None
            previous_mae = (
                previous.get("metrics", {}).get(previous.get("best_model_name", ""), {}).get("val_mae")
                if previous
                else None
            )
            accepted = force_replace or previous_mae is None or mae <= previous_mae + 1e-6
            if accepted:
                for name in ("demand_forecaster.joblib", "model_evaluation.json"):
                    (candidate_dir / name).replace(directory / name)
                if on_cache_clear is not None:
                    on_cache_clear()
                else:
                    clear_model_cache()
    return {
        "accepted": accepted,
        "reason": "Candidate promoted." if accepted else "Active model retained after validation.",
        "previous_val_mae": previous_mae,
        "candidate_val_mae": mae,
        "evaluation": candidate,
    }
