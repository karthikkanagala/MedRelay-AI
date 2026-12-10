# MedRelay AI — System Architecture

## Architectural Style
MedRelay AI is a **modular monolith** built for offline-first local execution and resource-efficient container deployment, avoiding unnecessary microservices complexity.

```
+-------------------------------------------------------------------+
|                 React + TypeScript + Vite Frontend                |
|  Tailwind CSS • Lucide • Recharts • React Flow (@xyflow/react)   |
|  18 Pages: Landing, Login (Interactive Demo), Command Centre,      |
|  Network, Inventory, Predictive, ExpiryShield, RippleGuard,      |
|  EquityAI, Procurement, CrisisTwin, Copilot, TrustStock,         |
|  ImpactProof, Approvals, Shortage Atlas, Audit History, Settings |
+---------------------------------+---------------------------------+
                                  | HTTP/JSON + JWT Bearer (/api/*)
+---------------------------------v---------------------------------+
|                    FastAPI Backend (backend/app)                  |
|  - Auth, Isolated Demo Sandbox & Rate Limiter (JWT + bcrypt)    |
|  - Governance State Machine (PROPOSED->APPROVED->RESERVED->       |
|                              IN_TRANSIT->RECEIVED)                |
|  - Independent Safety Validator (verify_transfer_safety)          |
|  - Intelligence Engines & Free-Tier Gemini Guard:                 |
|      * Forecasting & Monte Carlo (Pandas, NumPy, Sklearn, XGBoost)|
|      * ExpiryShield FEFO & Rescue Matching                        |
|      * RippleGuard OR-Tools CP-SAT, Proactive & EquityAI/Plan B   |
|      * Procurement & Supplier Lead-Time Predictor                 |
|      * CrisisTwin Isolated Digital Twin & ImpactProof             |
|      * Copilot Tool Router & SmartImport OCR (Pillow/Tess/Gemini) |
+---------------------------------+---------------------------------+
                                  | SQLAlchemy 2.0 (WAL + FK pragmas)
+---------------------------------v---------------------------------+
|                  SQLite Database (artifacts/medrelay.db)          |
|  21 Normalized Tables + Check Constraints + Atomic Transactions   |
+-------------------------------------------------------------------+
```

## Key Design Decisions
1. **Configurable Simulation Clock (`2026-12-08`)**: All date arithmetic uses `settings.sim_date` rather than the host OS clock so the fixed 365-day historical snapshot (ending `2026-12-07`) evaluates deterministically.
2. **Zero-Leakage Chronological Forecasting**: Training splits use days 1–255 (train), 256–310 (validation), 311–365 (test). Blank `requested_qty` values remain `NaN`/`NULL` and are never imputed to `0`. `snapshot_adjustment_qty`, `dispensed_qty`, `unmet_qty`, and `stockout_flag` are never used as same-day predictors.
3. **Atomic Concurrency-Safe Reservations**: SQLite `CHECK (reserved_quantity <= quantity)`, unique `(proposal_id, batch_id)` reservations, and conditional `UPDATE ... WHERE status = :expected` prevent over-allocation and duplicate reservations.
4. **Independent Safety Verification**: `safety_validator.py` re-queries raw database tables independently of the OR-Tools solver to verify identity, quality, expiry, shelf life, cold chain, route capacity, staleness, and donor emergency reserves.
5. **Frontend Lazy Code Splitting & Thread-Safe Epoch Caching**: Protected workspace pages, React Flow, and Recharts load lazily via React `Suspense` (`54.29 kB` entry / `15.67 kB` gzip + `vendor-react` `164.50 kB` / `53.68 kB` gzip), while read-only analytics (`cache_utils.py`, `copilot.py`) verify mutation-epoch stability (`start_epoch == current_epoch`) before storing cached responses and SQLite composite indexes cover batch transactions, forecasts, proposals, and procurement queries.
