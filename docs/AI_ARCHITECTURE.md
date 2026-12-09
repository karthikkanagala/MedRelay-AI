# MedRelay AI — AI & Optimization Architecture

## 1. Demand Forecasting & Censored Demand Pipeline
- **Input Rules**: Strictly 365 days (`2025-12-08` to `2026-12-07`). `requested_qty` blanks are preserved as `NULL`/`NaN` (`42` censored rows), never imputed to `0`. `snapshot_adjustment_qty`, same-day `dispensed_qty`, `unmet_qty`, and `stockout_flag` are excluded from same-day predictors.
- **Chronological Splits**: `255` days train / `55` days validation / `55` days test.
- **Model Selection**: CPU XGBoost (`tree_method="hist"`, `random_state=20261208`) vs `moving_average_7d`, `moving_average_14d`, and `seasonal_naive_7d`. Selection is gated strictly by validation MAE, and `safe_retrain_forecaster()` refuses to downgrade to a worse-performing model.
- **Monte Carlo Risk**: `500` seeded trajectories (`seed=20261208`) over 30 days using FEFO batch expiration and confirmed PO schedules.
- **Feature Attribution (F055)**: XGBoost feature importances + local `+20%` perturbation sensitivity deltas (`causality_disclaimer` explicitly distinguishes statistical attribution from proven causality).

## 2. OR-Tools CP-SAT & EquityAI / Plan B
- **Decision Variables**: Integer `x[batch_id, destination_facility]` and binary trip `y[src, dst]`.
- **Hard Constraints**: Exact `medicine_id`, `quality_status == 'usable'`, unexpired, `reserved_quantity` respected, `remaining_shelf_life >= demo_min_shelf_life_days + transit_days`, destination burn capacity net of earlier-expiring local stock, cold-chain compatibility, route availability/authorization/capacity, and RippleGuard donor reserve protection over 14 days with a 15% demand buffer.
- **Policies**: `shortage_first`, `cost_first`, `equity_first` (maximizing worst-facility fulfilment % + rural `access_difficulty_score` weighting).
- **Plan B Engine**: Re-solves excluding declined donors, closed routes, recalled batches, or low-TrustStock facilities, flagging `requires_new_authorization=True`.

## 3. Supply Intelligence Copilot & Guardrails
- **12 Read/Simulation Tools**: Strictly Pydantic-validated (`ToolFacilityMedArgs`, `ToolSimArgs`, etc.).
- **Prompt-Injection Defense**: Refuses any request to approve transfers, modify stock, place POs, run SQL, or bypass safety rules (`security_refusal`).
- **Offline-First Fallback**: Executes deterministic tool routing locally when `MEDRELAY_GEMINI_API_KEY` is unset or Gemini free-tier fails/times out, with `en`, `te`, and `hi` summaries.
