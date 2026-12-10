# MedRelay AI — Demand Forecasting & Lead-Time Model Evaluation

## Methodology & Data Integrity
- **Simulation Reference Date**: `2026-12-08` (historical log spans `2025-12-08` to `2026-12-07`, 365 days).
- **Chronological Split**:
  - **Training**: First 255 days (`2025-12-08` to `2026-08-19`, `111,543` valid target rows)
  - **Validation**: Next 55 days (`2026-08-20` to `2026-10-13`, `24,735` valid target rows)
  - **Testing**: Final 55 days (`2026-10-14` to `2026-12-07`, `24,739` valid target rows)
- **Censored Demand Handling**: `42` censored historical rows where `requested_qty` is blank (`NULL`) were excluded from target fitting and metric computation and never imputed as `0`.
- **Leakage Prevention**: Features strictly use shifted historical `requested_qty` lags (`1, 2, 3, 7, 14, 28`), shifted rolling statistics (`7, 14, 28` days), calendar encodings, and static facility/medicine metadata. `snapshot_adjustment_qty`, same-day `dispensed_qty`, `unmet_qty`, `stockout_flag`, and `closing_stock` are never used as predictors.

## Observed Model Benchmark (`scripts/bootstrap.py`)

| Model | Validation MAE | Validation WAPE | Validation RMSE | Test MAE | Test WAPE | Test RMSE | Selected |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `moving_average_7d` | 1.5337 | 21.86% | 2.5749 | 1.5008 | 22.64% | 2.5363 | No |
| `moving_average_14d` | 1.4899 | 21.23% | 2.5198 | 1.4642 | 22.09% | 2.4858 | No |
| `seasonal_naive_7d` | 1.5764 | 22.47% | 2.8047 | 1.5947 | 24.06% | 2.8802 | No |
| **`xgboost_cpu`** | **1.1584** | **16.51%** | **2.0762** | **1.1715** | **17.68%** | **2.0922** | **Yes** |

## Multi-Horizon Uncertainty Communication
- **7-day & 14-day horizons**: Driven primarily by recent 7–28 day demand lags and weekday/weekend seasonality.
- **30-day & 90-day horizons**: Confidence bounds expand proportionally to $\sqrt{h} \cdot (1 + 0.005h)$; long-horizon projections explicitly warn that structural demand shifts or sudden outbreaks are not predictable from historical lags alone.
