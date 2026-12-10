# MedRelay AI

**Predictive, Preventive and Prescriptive Healthcare Supply Chain Intelligence**

MedRelay AI is an offline-first healthcare supply chain intelligence platform that combines predictive machine learning, intelligent resource optimization, multimodal inventory extraction, and human-in-the-loop AI decision support to help regional healthcare networks anticipate medicine shortages, reduce expiry-related waste, and improve resource allocation. Built around a simulated regional network inspired by Andhra Pradesh / Godavari facilities (15 PHCs, CHCs, district/urban hospitals, and warehouses), all five core challenge capabilities operate deterministically offline with optional cloud AI assistance.

> **Synthetic Data & Non-Certification Disclaimer**: All facilities, suppliers, users, medicines, inventory batches, consumption logs, and transfers are fictional simulations anchored to `08/12/2026`. MedRelay AI does not report real hospital shortages, does not claim lives saved or clinical patient outcomes, and does not provide clinical or regulatory certification.

---

## Core Healthcare Supply Chain Capabilities

1. **Predictive Stockout Intelligence**: Chronological CPU XGBoost vs Moving Average / Seasonal Naive baselines (`255/55/55` splits), seasonal and censored demand diagnostics (`NULL` demand preserved without zero-imputation), `7/14/30/90`-day forecasts, `15×30` risk heatmap, demand anomaly detection, adaptive safety stock, and `500`-run seeded Monte Carlo stockout probabilities.
2. **Medicine Expiry Intelligence (ExpiryShield)**: Batch-level First-Expired-First-Out (FEFO) simulation excluding expired/quarantined/recalled stock, expiry heatmap, Rescue Deadline Calendar, root-cause classification, and destination burn verification (`35.32%` simulated network-wide expiry reduction / `INR 18,246` projected expiry savings in the seeded 30-day FEFO replay).
3. **Smart Resource Redistribution (RippleGuard, Proactive Repositioning & EquityAI)**: Google OR-Tools CP-SAT optimization with 14-day buffered donor reserve protection, cold-chain and route capacity checks, proactive pre-stockout repositioning (`F019`), Shortage-First vs Cost-First vs Equity-First policy comparison, and Plan B alternative recovery.
4. **Intelligent Procurement Planning**: Chronological supplier delay prediction, reliability scorecards (`0–100`), dynamic reorder points, configurable INR budget prioritization, collaborative multi-facility pooling, dependency risk alerts, and emergency backup ranking (advisory only; never executes external purchase orders).
5. **AI Decision Intelligence, Multimodal OCR & Governance**: RootLens drivers, XGBoost feature attribution, rejected donor explanations, independent safety validator, RBAC (`admin`, `pharmacist`, `auditor`, `demo_reviewer`), `PROPOSED -> APPROVED -> RESERVED -> IN_TRANSIT -> RECEIVED` atomic workflow, PDF/CSV exports, multimodal register OCR (local Tesseract + optional Gemini structured-JSON fallback), IndexedDB offline cycle-count sync, and 12-tool Supply Copilot (`EN`/`తెలుగు`/`हिन्दी`) with Gemini function calling and deterministic offline fallback.

## Signature Innovations
- **RippleGuard**: Prevents lateral donations from breaching emergency reserves or causing secondary donor stockouts.
- **EquityAI & Plan B Engine**: Balances rural accessibility (`access_difficulty_score`) and regenerates recovery plans when routes close, batches recall, or donors decline.
- **CrisisTwin War Room**: Simulates 6 intervention strategies (`no_action`, `nearest_donor`, `redistribution_only`, `procurement_only`, `combined`, `equity_combined`) on identical random seeds inside an isolated virtual twin.
- **TrustStock & Multimodal SmartImport**: Transparent `0–100` inventory reliability scoring, CSV/XLSX/PDF/QR intake, Pillow-preprocessed OCR with manual-review safeguards, and offline-first sync with conflict detection.

---

## Architecture & Technology Stack

```text
React 18 + TypeScript + Vite + Tailwind (Dark/Light, EN/TE/HI, Recharts, React Flow, IndexedDB)
                                   │ HTTP/JSON + JWT Bearer (/api/*)
FastAPI Modular Monolith (backend/app/main.py + routers/ + schemas/ + modular domain services)
                                   │ SQLAlchemy 2.0 (WAL + FK + Check Constraints)
SQLite Database (artifacts/medrelay.db — 21 normalized tables)
```

- **Frontend**: React, TypeScript, Vite, Tailwind CSS, Lucide React, Recharts, `@xyflow/react`, Playwright
- **Backend & Intelligence**: Python 3.13 (Docker `python:3.12-slim`), FastAPI, SQLAlchemy, Pydantic, Pandas, NumPy, Scikit-learn, XGBoost, Google OR-Tools, NetworkX, `openpyxl`, `pypdf`, `fpdf2`, `pillow`, Tesseract OCR, `google-genai`, PyJWT, `bcrypt`, Pytest
- **Offline-First Design**: Open-source local stack; `MEDRELAY_GEMINI_API_KEY` is optional and remains disabled unless explicitly supplied at runtime.

---

## Local Setup & Interactive Product Demo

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

### 3. Launch Interactive Demo (1-Click Isolated Sandbox)
- Open `/login` and click **Launch Interactive Demo** (`POST /api/auth/demo-session`). This issues a short-lived (`60m`), rate-limited, session-isolated `demo_reviewer` token covering all five core capabilities without exposing operator credentials, mutating shared inventory, or permitting administrative maintenance.
- Follow the [Interactive Product Demo Script](docs/DEMO_SCRIPT.md) for an end-to-end M001 Oral Rehydration Salts walkthrough (or sign in as configured local operator accounts whose passwords reside exclusively in your gitignored `.env`).

### 4. Reset Local Snapshot (Explicit Confirmation Required)
```powershell
.\.venv\Scripts\python.exe scripts/bootstrap.py --reset --confirm
```

### 5. Optional Gemini API Configuration
Set `MEDRELAY_GEMINI_API_KEY` (and optional `MEDRELAY_GEMINI_MODEL=gemini-3.5-flash-lite`) in your gitignored `.env` (or runtime environment variables). Leave unset for deterministic offline mode. Application safeguards in `backend/app/services/gemini_guard.py` enforce configurable request budgets (`25` total / `10` per-session / `10` RPM in-process counters resetting on restart), `15s` request timeouts, `1024` output token caps, bounded retries, and automatic deterministic fallback on HTTP `429`.

---

## Reproducible Synthetic Evaluation Results

Command suite:
```powershell
.\.venv\Scripts\python.exe scripts/evaluate_project.py
.\.venv\Scripts\python.exe -m pytest -v --cov=backend/app --cov-branch backend/tests/
.\.venv\Scripts\ruff.exe check backend scripts
.\.venv\Scripts\pyright.exe
.\.venv\Scripts\python.exe scripts/evaluate_ocr.py --modes tesseract
.\.venv\Scripts\python.exe scripts/check_secrets.py
```
Frontend verification (`frontend/`):
```powershell
npx tsc --noEmit
npm run lint
npm run build
npx playwright test --reporter=list
```

### Chronological Demand Forecasting (`255d` Train / `55d` Val / `55d` Test, `42` Censored Excluded)
| Model | Val MAE | Val WAPE | Test MAE | Test WAPE | Selected |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `moving_average_7d` | 1.5337 | 21.86% | 1.5008 | 22.64% | No |
| `moving_average_14d` | 1.4899 | 21.23% | 1.4642 | 22.09% | No |
| `seasonal_naive_7d` | 1.5764 | 22.47% | 1.5947 | 24.06% | No |
| **`xgboost_cpu`** | **1.1584** | **16.51%** | **1.1715** | **17.68%** | **Yes** |

### Simulated CrisisTwin Impact (`SC02` M001 ORS, 30 Days, `seed=20261208`)
- **Demand Fulfilment Rate**: `76.94%` (`no_action`) &rarr; **`97.80%`** (`combined`), **`625`** fewer unmet medicine units
- **Stockout Facility-Medicine Days Prevented**: **`88`** days (`98` &rarr; `10`) | **Units Rescued**: **`153`** | **Donor Violations**: **`0`**
- **Network-Wide Projected Expiry Reduction (`30d`)**: **`35.32%`** (**`INR 18,246`** projected expiry-loss savings across `822` rescuable units)
- **Simulated Network Resilience Score**: **`96.32 / 100`** (internal synthetic index only)

### Live Gemini Function Calling & Multimodal Inventory Extraction
- **Supply Copilot Function Calling (`F051`)**: Verified live on `gemini-3.5-flash-lite` via `google-genai` Interactions API across 3 supply-chain queries (`6` API calls, `0` failed, `0` HTTP `429`s within the experimental budget of `24` generation attempts + `1` model metadata lookup = `25` cumulative HTTP calls; offline deterministic fallback tested separately) — see [Gemini Evaluation](docs/GEMINI_EVALUATION.md).
- **Multimodal Inventory Extraction**: Local Tesseract evaluated across all `10` synthetic fixtures (`69.23%` field accuracy, `0` missed, `0` invented, `0` invalid accepted); `auto` fallback achieved `90.48%` on the `5`-case bounded subset (`100.0%` / `36/36` across the `5` completed `v1beta` Gemini synthetic fixtures containing `6` expected rows). *Limitation*: Multimodal inventory extraction has been evaluated using synthetic register fixtures; additional validation on genuine handwritten field photographs remains necessary before generalizing performance to real-world registers ([OCR Evaluation](docs/OCR_EVALUATION.md)). Note: Reproducing `evaluate_ocr.py` requires staging the ignored `artifacts/ocr-fixtures/` test pack locally.

---

## Live Render Deployment & Container Readiness

- **Live Public Application (Render)**: [https://medrelay-ai.onrender.com](https://medrelay-ai.onrender.com) — single-container Render Free Docker web service ([`render.yaml`](render.yaml), `USER appuser`, runtime `PORT=10000`, relative `/api` routing, runtime `MEDRELAY_JWT_SECRET` enforcement, isolated public demo mode, and ephemeral SQLite storage resetting to the `08/12/2026` snapshot on restarts). See also [Deployment Overview](docs/DEPLOYMENT.md).
- **Google Cloud Run Readiness**: Container configuration ([`Dockerfile`](Dockerfile), [`.dockerignore`](.dockerignore), [`.gcloudignore`](.gcloudignore)) also supports optional deployment to Cloud Run (`0.0.0.0:${PORT:-8080}`, single-worker Uvicorn) as documented in [Cloud Run Deployment Guide](docs/CLOUD_RUN_DEPLOYMENT.md) *(note: live URL above is hosted on Render, not Cloud Run; Cloud Run deployment remains optional/pending)*.

## Security, Accessibility & Governance

- Strong runtime JWT secret enforcement (`MEDRELAY_JWT_SECRET >= 32` chars) in `production`, per-IP rate limiting, HTTP security headers (`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Content-Security-Policy`, `Cache-Control: no-store` on `/api/auth/*`), CSV formula-injection neutralization, bounded uploads (`5 MB`, `12M` pixel cap, `10,000`-row cap), and non-mutating public Demo Sandbox isolation.
- Accessibility checks verified `0` critical or serious `@axe-core/playwright` violations (`wcag2a`/`wcag2aa`/`wcag21aa`/`wcag22aa`) across all `18` pages, keyboard-accessible modal dialogs (`CommandPaletteModal`, `InventoryPage` recall modal, mobile navigation drawer with `Escape` focus restoration), `RiskHeatmapTable` keyboard cells, Light/Dark themes, and `320px`/`375px`/`640px`/`768px` responsive viewports (`prefers-reduced-motion` supported; manual keyboard Tab/Enter/Escape checks performed, screen-reader testing unavailable).
- Automated redacted secret scanning via [`scripts/check_secrets.py`](scripts/check_secrets.py) (`AIza` & `AQ.` key detection, `0` current working-tree findings), Ruff/Bandit static checks, and GitHub Actions ([`.github/workflows/security-scan.yml`](.github/workflows/security-scan.yml) and [`.github/workflows/ci.yml`](.github/workflows/ci.yml)). See [Security Audit](docs/SECURITY_AUDIT.md) and [Secret Remediation](docs/SECRET_REMEDIATION.md) for historical commit and dependency disclosures.

---

## Documentation Index
- [Contributor Guidelines](AGENTS.md) | [Problem Statement](docs/PROBLEM_STATEMENT.md) | [Architecture](docs/ARCHITECTURE.md) | [AI Architecture](docs/AI_ARCHITECTURE.md)
- [Requirements Matrix](docs/REQUIREMENTS_MATRIX.md) | [Feature Tracker (Engineering Records)](docs/FEATURE_TRACKER.md) | [Innovations](docs/INNOVATIONS.md)
- [Model Evaluation](docs/MODEL_EVALUATION.md) | [Gemini Evaluation](docs/GEMINI_EVALUATION.md) | [OCR Evaluation](docs/OCR_EVALUATION.md) | [Impact Report](docs/IMPACT_REPORT.md) | [Safety Constraints](docs/SAFETY_CONSTRAINTS.md)
- [Test Results](docs/TEST_RESULTS.md) | [Interactive Demo Script](docs/DEMO_SCRIPT.md) | [Cloud Run Guide](docs/CLOUD_RUN_DEPLOYMENT.md) | [Deployment Overview](docs/DEPLOYMENT.md) | [Limitations](docs/LIMITATIONS.md) | [Prompt Log](docs/PROMPT_LOG.md)
