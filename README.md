# MedRelay AI

**Tagline:** *Predict. Redistribute. Prevent.*

MedRelay AI is a zero-cost (₹0), offline-first healthcare supply chain intelligence platform built for regional medicine networks (inspired by a fictional Andhra Pradesh / Godavari healthcare network of 15 PHCs, CHCs, district/urban hospitals, and warehouses).

> **Synthetic Data & Non-Certification Disclaimer**: All facilities, suppliers, users, medicines, inventory batches, consumption logs, and transfers are fictional simulations anchored to `08/12/2026`. MedRelay AI does not report real hospital shortages, never claims lives saved from simulated inventory data, and does not provide clinical or regulatory certification.

---

## Three-minute judge demo

Start both services using the commands below and sign in with the regional admin demo account. On the opening snapshot, F001 has 30 units of oral rehydration salts and about three days of supply. Open CrisisTwin first and compare the supplier-delay scenario with and without intervention. Then inspect the F003 rescue lot, preview redistribution, and follow one proposal from safety review through receipt. Return to inventory and alerts to see the quantity change. The detailed walkthrough includes the example batch and the approval steps. [Judge demo](docs/DEMO_SCRIPT.md)

## Five Mandatory Hackathon Capabilities
1. **Predictive Stockout Intelligence**: Chronological CPU XGBoost vs Moving Average / Seasonal Naive baselines (`255/55/55` splits), seasonal & censored demand diagnostics, `7/14/30/90`-day forecasts, `15×30` risk heatmap, demand anomaly detection, adaptive safety stock, and `500`-run seeded Monte Carlo stockout probabilities.
2. **Medicine Expiry Intelligence (ExpiryShield)**: Batch-level FEFO simulation excluding expired/quarantined/recalled stock, expiry heatmap, Rescue Deadline Calendar, root-cause classification, and destination burn verification (`35.18%` projected reduction in the seeded 30-day FEFO replay).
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

### 1. First-Time Setup (Regenerates Seed Data, Initializes DB, Trains Model, Installs Frontend)
```powershell
.\scripts\setup.ps1
```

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
Copy `.env.example` to `.env` and set `MEDRELAY_GEMINI_API_KEY` (and optional `MEDRELAY_GEMINI_MODEL=gemini-2.0-flash`). Leave blank to run in full deterministic offline mode.

---

## Fictional Local Demo Credentials
| Role | User | Username | Password |
| :--- | :--- | :--- | :--- |
| Regional Admin | Dr. Ananya Reddy | `admin` | `MedRelayAdmin!2026` |
| Pharmacist | Ravi Kumar | `pharmacist` | `MedRelayPharm!2026` |
| Auditor | Meera Iyer | `auditor` | `MedRelayAudit!2026` |
| District Medical Officer | Dr. Priya Sharma | `dmo` | `MedRelayDmo!2026` |
| Procurement Manager | Kiran Varma | `procurement` | `MedRelayProc!2026` |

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
| **`xgboost_cpu`** | **1.1559** | **16.47%** | **1.1766** | **17.75%** | **Yes** |

### Observed CrisisTwin Impact (`SC02` M001 ORS, 30 Days, `seed=20261208`)
- **Availability Index**: `77.08%` (`no_action`) &rarr; **`97.70%`** (`combined`), **`618`** unmet units prevented
- **Stockout Days Prevented**: `87` (`97` &rarr; `10`) | **Units Rescued**: `155` | **Donor Violations**: `0`
- **Network Resilience Score**: `96.17 / 100`

---

## Documentation Index
- [Problem Statement](docs/PROBLEM_STATEMENT.md) | [Architecture](docs/ARCHITECTURE.md) | [AI Architecture](docs/AI_ARCHITECTURE.md)
- [Requirements Matrix](docs/REQUIREMENTS_MATRIX.md) | [Feature Tracker (F001–F100)](docs/FEATURE_TRACKER.md) | [Innovations](docs/INNOVATIONS.md)
- [Model Evaluation](docs/MODEL_EVALUATION.md) | [Impact Report](docs/IMPACT_REPORT.md) | [Safety Constraints](docs/SAFETY_CONSTRAINTS.md)
- [Test Results](docs/TEST_RESULTS.md) | [Demo Script](docs/DEMO_SCRIPT.md) | [Limitations](docs/LIMITATIONS.md) | [Prompt Log](docs/PROMPT_LOG.md)
