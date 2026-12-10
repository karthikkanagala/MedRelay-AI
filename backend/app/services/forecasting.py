from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Dict

from sqlalchemy.orm import Session

from backend.app.services.cache_utils import bump_cache_epoch
from backend.app.services.forecasting_pkg.alerts import (
    generate_forecasts_and_stockout_alerts,
    refresh_inventory_alerts,
)
from backend.app.services.forecasting_pkg.analytics import (
    analyze_seasonal_demand,
    clear_analytics_cache,
    estimate_censored_demand,
    explain_forecast_features,
    get_model_monitoring_status,
    get_shortage_risk_heatmap,
)
from backend.app.services.forecasting_pkg.analytics import db_cache_key as _db_cache_key
from backend.app.services.forecasting_pkg.features import (
    FEATURE_COLS,
    HORIZONS,
    TEST_DAYS,
    TRAIN_DAYS,
    VAL_DAYS,
)
from backend.app.services.forecasting_pkg.features import (
    build_feature_dataframe as _build_feature_dataframe,
)
from backend.app.services.forecasting_pkg.features import (
    horizon_uncertainty_note as _horizon_uncertainty_note,
)
from backend.app.services.forecasting_pkg.features import (
    predict_daily_series as _predict_daily_series,
)
from backend.app.services.forecasting_pkg.features import (
    rmse as _rmse,
)
from backend.app.services.forecasting_pkg.features import (
    wape as _wape,
)
from backend.app.services.forecasting_pkg.training import (
    clear_model_cache,
)
from backend.app.services.forecasting_pkg.training import (
    load_or_train_model_bundle as _load_or_train_model_bundle_impl,
)
from backend.app.services.forecasting_pkg.training import (
    safe_retrain_forecaster as _safe_retrain_forecaster_impl,
)
from backend.app.services.forecasting_pkg.training import (
    train_and_evaluate_forecaster as _train_and_evaluate_forecaster_impl,
)

__all__ = [
    "FEATURE_COLS",
    "HORIZONS",
    "TEST_DAYS",
    "TRAIN_DAYS",
    "VAL_DAYS",
    "_build_feature_dataframe",
    "_db_cache_key",
    "_horizon_uncertainty_note",
    "_predict_daily_series",
    "_rmse",
    "_wape",
    "analyze_seasonal_demand",
    "clear_forecast_caches",
    "estimate_censored_demand",
    "explain_forecast_features",
    "generate_forecasts_and_stockout_alerts",
    "get_model_monitoring_status",
    "get_shortage_risk_heatmap",
    "load_or_train_model_bundle",
    "refresh_inventory_alerts",
    "safe_retrain_forecaster",
    "train_and_evaluate_forecaster",
]


def clear_forecast_caches() -> None:
    """Clear in-memory model and historical analytics caches after retraining or DB reset."""
    clear_model_cache()
    clear_analytics_cache()
    bump_cache_epoch()


def train_and_evaluate_forecaster(
    db: Session, *, artifacts_dir: Path | None = None, as_of: dt.date | None = None
) -> Dict[str, Any]:
    """Chronologically split (255/55/55), compare baselines vs XGBoost, select best model."""
    return _train_and_evaluate_forecaster_impl(
        db,
        artifacts_dir=artifacts_dir,
        as_of=as_of,
        on_cache_clear=clear_forecast_caches,
    )


def load_or_train_model_bundle(db: Session, as_of: dt.date | None = None) -> Dict[str, Any]:
    """Load cached model bundle or train chronologically up to cutoff date."""
    return _load_or_train_model_bundle_impl(db, as_of, on_cache_clear=clear_forecast_caches)


def safe_retrain_forecaster(db: Session, *, force_replace: bool = False) -> Dict[str, Any]:
    """F080: Retrain candidate model and prevent replacing active model with a worse-performing candidate."""
    return _safe_retrain_forecaster_impl(
        db,
        force_replace=force_replace,
        on_cache_clear=clear_forecast_caches,
    )
