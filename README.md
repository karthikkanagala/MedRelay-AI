# MedRelay AI

**Tagline:** *Predict. Redistribute. Prevent.*

MedRelay AI is a zero-cost (₹0), offline-first healthcare supply chain intelligence platform built for regional medicine networks (inspired by a fictional Andhra Pradesh / Godavari healthcare network of 15 PHCs, CHCs, district/urban hospitals, and warehouses).

> **Synthetic Data & Non-Certification Disclaimer**: All facilities, suppliers, users, medicines, inventory batches, consumption logs, and transfers are fictional simulations anchored to `08/12/2026`. MedRelay AI does not report real hospital shortages, never claims lives saved from simulated inventory data, and does not provide clinical or regulatory certification.

---

## Three-minute judge demo

Start both services using the commands below and sign in with the regional admin demo account. On the opening snapshot, F001 has 30 units of oral rehydration salts and about three days of supply. Open CrisisTwin first and compare the supplier-delay scenario with and without intervention. Then inspect the F003 rescue lot, preview redistribution, and follow one proposal from safety review through receipt. Return to inventory and alerts to see the quantity change. The detailed walkthrough includes the example batch and the approval steps. [Judge demo](docs/DEMO_SCRIPT.md)

## Five Mandatory Hackathon Capabilities
1. **Predictive Stockout Intelligence**: Chronological CPU XGBoost vs Moving Average / Seasonal Naive baselines (`255/55/55` splits), seasonal & censored demand diagnostics, `7/14/30/90`-day forecasts, `15×30` risk heatmap, demand anomaly detection, adaptive safety stock, and `500`-run seeded Monte Carlo stockout probabilities.
2. **Medicine Expiry Intelligence (ExpiryShield)**: Batch-level FEFO simulation excluding expired/quarantined/recalled stock, expiry heatmap, Rescue Deadline Calendar, root-cause classification, and destination burn verification (`35.32%` projected reduction / `INR 18,246` savings in the seeded 30-day FEFO replay).
3. **Smart Resource Redistribution (RippleGuard & EquityAI)**: Google OR-Tools CP-SAT optimization with 14-day buffered donor reserve protection, cold-chain & route capacity checks, Shortage-First vs Cost-First vs Equity-First policy comparison, and Plan B alternative recovery.
4. **Intelligent Procurement Planning**: Chronological supplier delay prediction, reliability scorecards (`0–100`), dynamic reorder points, configurable ₹ INR budget prioritization, collaborative multi-facility pooling, dependency risk alerts, and emergency backup ranking (advisory only; never places real POs).
5. **AI Decision Intelligence & Governance**: RootLens drivers, XGBoost feature attribution, rejected donor explanations, independent safety validator, RBAC (`admin`, `pharmacist`, `auditor`), `PROPOSED -> APPROVED -> RESERVED -> IN_TRANSIT -> RECEIVED` atomic workflow, PDF/CSV exports, and 12-tool Supply Copilot with offline deterministic fallback and `EN`/`తెలుగు`/`हिन्दी` support.

## Signature Innovations
- **RippleGuard**: Prevents lateral donations from triggering secondary donor stockouts.
- **EquityAI & Plan B Engine**: Balances rural fairness (`access_difficulty_score`) and regenerates feasible alternatives on route closures or recalls.
- **CrisisTwin Emergency War Room**: Compares 6 strategies (`no_action`, `nearest_donor`, `redistribution_only`, `procurement_only`, `combined`, `equity_combined`) on identical random seeds in an isolated virtual twin.
- **TrustStock & SmartImport**: Transparent `0–100` inventory reliability scoring, CSV/XLSX/PDF/QR intake, and IndexedDB offline cycle-count sync with conflict detection.

## Architecture
```
React 18 + TypeScript + Vite + Tailwind (Dark/Light, EN/TE/HI, Recharts, React Flow, IndexedDB)
                                   │ HTTP/JSON + JWT Bearer (/api/*)
FastAPI Modular Monolith (backend/app/main.py + 12 domain services + OR-Tools + XGBoost + pypdf + fpdf2)
                                   │ SQLAlchemy 2.0 (WAL + FK + Check Constraints)
SQLite Database (artifacts/medrelay.db — 21 normalized tables)
```

## Technology Stack & Zero-Cost Design
- **Frontend**: React, TypeScript, Vite, Tailwind CSS, Lucide React, Recharts, `@xyflow/react`, Playwright
- **Backend & Intelligence**: Python 3.13, FastAPI, SQLAlchemy, Pydantic, Pandas, NumPy, Scikit-learn, XGBoost, Google OR-Tools, NetworkX, `openpyxl`, `pypdf`, `fpdf2`, PyJWT, `bcrypt`, Pytest
- **Budget**: **₹0** — 100% open-source local execution; optional free-tier Gemini API key (`MEDRELAY_GEMINI_API_KEY`) is never required.

---

## Windows PowerShell 5.1 Setup & Startup

### 1. First-Time Setup (Generates Local `.env`, Seed Data, DB, Model & Frontend)
```powershell
.\scripts\setup.ps1
```
`setup.ps1` creates a gitignored local `.env` from `.env.example` with fresh random local-only `MEDRELAY_JWT_SECRET` and operator passwords (never committed to Git).

### 2. Start Backend & Frontend (Two Separate Terminals)
Terminal 1 (`http://127.0.0.1:8000`):
```powershell
.\scripts\start_backend.ps1
```
Terminal 2 (`http://127.0.0.1:5173`):
```powershell
.\scripts\start_frontend.ps1
```

### 3. Reset Demo Database (Explicit Confirmation Required)
```powershell
.\.venv\Scripts\python.exe scripts/bootstrap.py --reset --confirm
```

### 4. Optional Gemini Free-Tier Configuration
Set `MEDRELAY_GEMINI_API_KEY` (and optional `MEDRELAY_GEMINI_MODEL=gemini-3.5-flash-lite`) in your gitignored `.env` (or Cloud Run environment variables). Leave blank to run in full deterministic offline mode. Free-tier usage guards in `gemini_guard.py` enforce configurable request budgets (`25` total / `10` per-session / `10` RPM), `15s` request timeouts, bounded retries, output token caps (`1024`), and instant deterministic fallback on HTTP `429`.

---

## Cloud Deployment (Official Target: Google Cloud Run)

MedRelay AI supports single-service Docker deployment (`0.0.0.0:${PORT:-8080}`, prebuilt SQLite & XGBoost model in image, relative `/api` routing, rate limiting, bounded concurrency, and mandatory `MEDRELAY_JWT_SECRET` validation in `production`):

- **Official Hackathon Target (Google Cloud Run — `.run.app` URL)**: [Google Cloud Run Deployment Guide](docs/CLOUD_RUN_DEPLOYMENT.md)
- **Container Build**: [Dockerfile](Dockerfile) + [.dockerignore](.dockerignore) + [.gcloudignore](.gcloudignore)
- **Optional Backup Target (Render Free Plan)**: [render.yaml](render.yaml) + [Deployment Overview](docs/DEPLOYMENT.md)
- **Security Audit & Remediation**: [Security Audit](docs/SECURITY_AUDIT.md) | [Secret Remediation](docs/SECRET_REMEDIATION.md)

> **Hosted Demo & Cost Notice**: Both Cloud Run (`tmpfs`) and Render free tier use temporary container storage. Publicly hosted runtime changes to inventory or transfers reset back to the `08/12/2026` seed snapshot when the instance restarts or scales to zero. On Google Cloud, prefer an organizer-sponsored project or verified credits to avoid personal billing risk.

---

## Secure Judge Demo & Operator Access
- **Public Judge Demonstration (1-Click Sandbox)**: Open `/login` and click **Enter Judge Demo Sandbox**. This calls `POST /api/auth/demo-session` to issue a short-lived (`60m`), rate-limited, session-isolated `demo_reviewer` token across all 5 mandatory capabilities without exposing or granting administrator credentials, resetting shared inventory, or retraining models.
- **Local / Operator Accounts (`admin`, `pharmacist`, `auditor`, `dmo`, `coordinator`, `warehouse`, `officer`, `procurement`)**: No reusable passwords are stored in source code, client bundles, or documentation. Local setups populate random per-machine passwords in gitignored `.env` via `.\scripts\setup.ps1`; containerized/cloud builds generate random unrecoverable `bcrypt` hashes unless explicitly configured via runtime environment variables (`MEDRELAY_LOCAL_<ROLE>_PASSWORD`).

---

## Evaluation, Test & Observed Benchmarks

### Run Reproducible Evaluation & Tests
```powershell
# Reproducible evaluation report -> artifacts/evaluation_report.json
.\.venv\Scripts\python.exe scripts/evaluate_project.py

# Full backend pytest suite (Phase 1 + Phase 2)
.\.venv\Scripts\python.exe -m pytest -v backend/tests/

# Frontend TypeScript & Vite build
Push-Location frontend; npm run build; Pop-Location

# End-to-end Playwright suite (with backend & frontend running)
Push-Location frontend; npx playwright test --reporter=list; Pop-Location
```

### Observed Model Evaluation (`255d` Train / `55d` Val / `55d` Test, `42` Censored Excluded)
| Model | Val MAE | Val WAPE | Test MAE | Test WAPE | Selected |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `moving_average_7d` | 1.5337 | 21.86% | 1.5008 | 22.64% | No |
| `moving_average_14d` | 1.4899 | 21.23% | 1.4642 | 22.09% | No |
| `seasonal_naive_7d` | 1.5764 | 22.47% | 1.5947 | 24.06% | No |
| **`xgboost_cpu`** | **1.1584** | **16.51%** | **1.1715** | **17.68%** | **Yes** |

### Observed CrisisTwin Impact (`SC02` M001 ORS, 30 Days, `seed=20261208`)
- **Availability Index**: `76.94%` (`no_action`) &rarr; **`97.80%`** (`combined`), **`625`** unmet units prevented
- **Stockout Days Prevented**: `88` (`98` &rarr; `10`) | **Units Rescued**: `153` | **Donor Violations**: `0`
- **Network Resilience Score**: `96.32 / 100`

### Live Gemini & OCR Evaluations
- **Live Gemini Function Calling (`F051`)**: [Gemini Evaluation](docs/GEMINI_EVALUATION.md) (`gemini-3.5-flash-lite`, 3 multi-turn tool-calling questions / `6` calls, `0` failed, `0` 429s; `24` generation calls + `1` model metadata read = `25` HTTP calls total; process-local counters reset on restart).
- **Multimodal Register OCR (`F063`, `PARTIAL`)**: [OCR Evaluation](docs/OCR_EVALUATION.md) (`10/10` synthetic fixtures evaluated locally with Tesseract `69.23%` field accuracy / `0` invalid accepted + `90.48%` field accuracy on 5-case `auto` fallback subset; **`100.0%` (`36/36`) applies strictly to the 5 completed synthetic fixtures containing 6 expected rows** via `v1beta` Gemini OCR; genuine handwritten photographs remain pending).

---

## Documentation Index
- [Problem Statement](docs/PROBLEM_STATEMENT.md) | [Architecture](docs/ARCHITECTURE.md) | [AI Architecture](docs/AI_ARCHITECTURE.md)
- [Requirements Matrix](docs/REQUIREMENTS_MATRIX.md) | [Feature Tracker (F001–F100)](docs/FEATURE_TRACKER.md) | [Innovations](docs/INNOVATIONS.md)
- [Model Evaluation](docs/MODEL_EVALUATION.md) | [Gemini Evaluation](docs/GEMINI_EVALUATION.md) | [OCR Evaluation](docs/OCR_EVALUATION.md) | [Impact Report](docs/IMPACT_REPORT.md) | [Safety Constraints](docs/SAFETY_CONSTRAINTS.md)
- [Test Results](docs/TEST_RESULTS.md) | [Demo Script](docs/DEMO_SCRIPT.md) | [Cloud Run Guide](docs/CLOUD_RUN_DEPLOYMENT.md) | [Deployment Overview](docs/DEPLOYMENT.md) | [Limitations](docs/LIMITATIONS.md) | [Prompt Log](docs/PROMPT_LOG.md)
