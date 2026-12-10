# MedRelay AI — Cloud Deployment Guide

> **Official Hackathon Target**: **Google Cloud Run** (`.run.app` URL) — see the complete step-by-step guide in [Google Cloud Run Deployment Guide](CLOUD_RUN_DEPLOYMENT.md).
> **Optional Backup Target**: Render Free Docker Web Service (`render.yaml`, documented below).
> **Budget & Scope**: Target ₹0 personal expenditure using hackathon-sponsored Google Cloud credits or free-tier allowances, with core forecasting, FEFO expiry, OR-Tools redistribution, CrisisTwin simulation, and Supply Copilot running 100% deterministically without Gemini.

---

## 1. Architecture Overview (Single-Service Production)

In production (`MEDRELAY_ENV=production`), a single FastAPI/Uvicorn process serves both the API and the compiled React SPA:

```text
Browser (https://<your-cloud-run-service>.run.app  [or backup *.onrender.com])
  ├── /assets/*               -> Static Vite JS/CSS bundles (frontend/dist/assets)
  ├── /, /login, /command-centre, /crisistwin, ... -> SPA index.html (React Router)
  └── /api/* (same-origin)    -> FastAPI REST endpoints (unknown /api/* returns JSON 404)
                                   └── SQLite (artifacts/medrelay.db) + XGBoost + OR-Tools
```

- **Relative API Requests**: Built without `VITE_API_BASE_URL`, the React bundle sends relative same-origin `/api/...` requests.
- **Port Handling**: `Dockerfile` binds `0.0.0.0:${PORT:-8080}` (`8080` default for Google Cloud Run; `render.yaml` sets `PORT=10000` for Render backup).
- **Build-Time Pre-Initialization**: The multi-stage [Dockerfile](../Dockerfile) generates synthetic CSVs (`scripts/generate_dataset.py`), initializes `artifacts/medrelay.db`, trains the CPU XGBoost model (`artifacts/demand_forecaster.joblib`), and pre-populates 7/14/30/90-day forecasts, Monte Carlo stockout alerts, and procurement recommendations (`scripts/bootstrap.py`) during image build so container restarts avoid heavy recomputation.

---

## 2. Official Target: Google Cloud Run

Follow [docs/CLOUD_RUN_DEPLOYMENT.md](CLOUD_RUN_DEPLOYMENT.md) for:
- Selecting your hackathon-sponsored Google Cloud project and verifying credits/billing
- Enabling Cloud Run, Cloud Build, and Artifact Registry APIs
- Exact `gcloud run deploy` and Google Cloud Console steps (`asia-south1`, `1 vCPU`, `1 GiB`, port `8080`, `min=0`, `max=1`, `concurrency=2`, request-based billing, `--allow-unauthenticated`)
- Zero-cost protections, billing/cost breakdown, and troubleshooting

---

## 3. Optional Backup: Render Free Docker Web Service

### Option A: Blueprint Deploy (`render.yaml`) — Recommended
1. Ensure the `main` branch of `https://github.com/karthikkanagala/MedRelay-AI.git` is pushed with [render.yaml](../render.yaml), [Dockerfile](../Dockerfile), and [.dockerignore](../.dockerignore).
2. Sign in to the [Render Dashboard](https://dashboard.render.com/) (free tier, no billing required for a single free Web Service).
3. Click **New +** &rarr; **Blueprint**.
4. Connect your GitHub repository `karthikkanagala/MedRelay-AI` and select branch **`main`**.
5. Render reads `render.yaml` and configures:
   - **Name**: `medrelay-ai`
   - **Runtime**: `Docker`
   - **Plan**: `Free`
   - **Health Check Path**: `/api/health`
   - **Auto-generated strong secret**: `MEDRELAY_JWT_SECRET` (`generateValue: true`)
6. Click **Apply** to build the Docker image and start the service.

### Option B: Manual Docker Web Service
1. In Render Dashboard, click **New +** &rarr; **Web Service**.
2. Connect `karthikkanagala/MedRelay-AI`, branch `main`.
3. Select **Runtime**: `Docker`, **Instance Type**: `Free ($0/month)`.
4. Set **Health Check Path** to `/api/health`.
5. Add all required environment variables from Section 3 below (especially a strong `MEDRELAY_JWT_SECRET` of at least 32 random characters).
6. Click **Create Web Service**.

---

## 4. Environment Variables (Cloud Run & Render Backup)

| Variable | Required in Prod | Default / Recommended Value | Purpose |
| :--- | :---: | :--- | :--- |
| `MEDRELAY_ENV` | Yes | `production` | Enables strict JWT secret validation, production defaults, and ephemeral storage disclosure in `/api/health` |
| `MEDRELAY_JWT_SECRET` | **Yes** | Generated 32+ char random secret | Must be >= 32 chars and not a dev placeholder; startup fails fast if weak/default in `production` |
| `PORT` | Platform-supplied | `8080` (Cloud Run) / `10000` (`render.yaml`) | Listening port bound on `0.0.0.0` by Uvicorn |
| `MEDRELAY_SIMULATION_DATE` | No | `2026-12-08` | Fixed reference clock for dataset evaluation |
| `MEDRELAY_DATABASE_URL` | No | `sqlite:///./artifacts/medrelay.db` | Local SQLite DB inside container filesystem |
| `MEDRELAY_SEED_DIR` | No | `./data/seed` | Synthetic CSV directory generated during Docker build |
| `MEDRELAY_ARTIFACTS_DIR` | No | `./artifacts` | Directory holding `medrelay.db`, `demand_forecaster.joblib`, and `model_evaluation.json` |
| `MEDRELAY_ADMIN_MAINTENANCE_ENABLED` | No | `false` in `render.yaml` | Locks `/api/admin/reset` and `/api/models/safe-retrain` (`403`) in public demos |
| `MEDRELAY_ADMIN_KEY` | No | *(unset)* | Optional operator header (`X-Admin-Key`) to unlock reset/retrain when maintenance is locked |
| `MEDRELAY_RATE_LIMIT_ENABLED` | No | `true` in `render.yaml` | Sliding-window per-IP limits on login, simulation, optimization, Copilot, uploads, and exports |
| `MEDRELAY_GEMINI_API_KEY` | No | *(unset / disabled)* | Optional free-tier Gemini key (backend-only); leave unset for deterministic offline Supply Copilot |
| `MEDRELAY_GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Supported free-tier Gemini model used only if `MEDRELAY_GEMINI_API_KEY` is configured |
| `MEDRELAY_ML_N_JOBS` | No | `1` | Bounds XGBoost worker threads for 512 MB containers |
| `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`, `NUMEXPR_NUM_THREADS` | No | `1` | Bounds BLAS/OpenMP thread pools |
| `MALLOC_ARENA_MAX` | No | `2` | Reduces Linux `glibc` heap arena overhead |

---

## 4. Expected Public URL Structure

Once deployed, Render assigns a `onrender.com` URL based on your service name (for example `https://<your-service>.onrender.com` — verify the exact URL shown in your Render service header):

- `https://<your-service>.onrender.com/` — Landing page
- `https://<your-service>.onrender.com/login` — Demo account login
- `https://<your-service>.onrender.com/command-centre` — Regional Command Centre (and all React Router paths)
- `https://<your-service>.onrender.com/api/health` — Readiness endpoint (`200 OK` JSON when initialized)
- `https://<your-service>.onrender.com/api/*` — Backend API (unknown `/api/...` routes return JSON `404`)

---

## 5. Free-Tier & Database Persistence Limitations

1. **512 MB RAM & Shared CPU**:
   - Uvicorn runs with `--workers 1` and numerical thread limits (`=1`).
   - Seasonal and censored demand analytics use SQL aggregation and streaming queries rather than bulk DataFrames.
   - Measured locally on Windows (single-worker Uvicorn with production env vars): startup working set ~231.8 MB (`~191.6 MB` private), peak working set ~379.8 MB across the full Playwright QA audit.
   - *Note*: Docker Desktop was not installed on the local Windows build environment, so the Linux AMD64 Docker build (`Dockerfile`) remains unverified locally until built on Cloud Build (Google Cloud Run) or a Docker-enabled host.
2. **Cold Starts / Spin-Down**:
   - Render's free Web Service spins down after ~15 minutes of inactivity; the next request wakes the container (typically 20–50 seconds). Because the seed DB and trained model are pre-baked into the Docker image, startup skips retraining and becomes ready quickly.
3. **Ephemeral SQLite Filesystem & Shared Demo State**:
   - Render's free tier does not include persistent disk storage. Any runtime changes (transfer approvals, batch recalls, SmartImport updates, audit logs) are stored in the container's temporary SQLite file and **will reset back to the original `08/12/2026` seed snapshot whenever the instance restarts, sleeps/recycles, or redeploys**.
   - Concurrent visitors share the active demo SQLite state; atomic SQLite transactions, conditional state transitions, and check constraints prevent inventory corruption or negative/double-reserved stock.
   - All facilities, batches, users, and consumption records are fictional synthetic simulations.

---

## 6. Local Development & Docker Commands

### Local Windows Development (Vite Proxy + FastAPI)
```powershell
.\scripts\setup.ps1
# Terminal 1 (API on http://127.0.0.1:8000)
.\scripts\start_backend.ps1
# Terminal 2 (UI on http://127.0.0.1:5173 with /api proxy)
.\scripts\start_frontend.ps1
```

### Local Production-Mode Preview (Single Server, No Vite)
```powershell
Push-Location frontend; npm run build; Pop-Location
$env:MEDRELAY_ENV = "production"
$env:MEDRELAY_JWT_SECRET = "replace-with-at-least-32-character-random-secret"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 10000 --workers 1
```

### Local Docker Build & Run (on a machine with Docker installed)
```bash
docker build -t medrelay-ai:latest .
docker run --rm -p 8080:8080 \
  -e MEDRELAY_ENV=production \
  -e "MEDRELAY_JWT_SECRET=$(openssl rand -hex 32)" \
  medrelay-ai:latest
```

---

## 7. Troubleshooting

| Symptom | Likely Cause | Resolution |
| :--- | :--- | :--- |
| Container exits immediately with `RuntimeError: MEDRELAY_JWT_SECRET...` | `MEDRELAY_ENV=production` started with missing, short (<32 chars), or default dev JWT secret | Set a strong `MEDRELAY_JWT_SECRET` (or use `render.yaml` `generateValue: true`) |
| `/api/health` returns `503 not_ready` | DB or model artifacts missing/corrupted | Check Render build logs for `generate_dataset.py` / `bootstrap.py`; restart instance to rebuild from seed |
| `403 Forbidden` on Reset / Safe Retrain in Settings | Expected in public hosted mode (`MEDRELAY_ADMIN_MAINTENANCE_ENABLED=false`) | Intended protection; supply `X-Admin-Key` matching `MEDRELAY_ADMIN_KEY` if operator reset is needed |
| `429 Too Many Requests` | Per-IP public demo rate limit triggered | Wait up to 60 seconds (`Retry-After` header) |
| `413 Content Too Large` on SmartImport | Uploaded file exceeds 5 MB limit | Upload a smaller CSV/XLSX/PDF sample (< 5 MB) |
| Direct refresh on `/command-centre` returns 404 | `frontend/dist` missing in runtime image | Ensure `Dockerfile` Stage 1 built `frontend/dist` and copied it to `/app/frontend/dist` |

---

## 8. Post-Deployment Verification Checklist

- [ ] `GET /api/health` returns HTTP `200` with `"ready": true`, `"facilities": 15`, `"medicines": 30`, `"forecasts": 1800`, `"alerts": 450`.
- [ ] `GET /` renders the Landing Page with the temporary synthetic demo disclaimer.
- [ ] `GET /login` signs in using a demo account and redirects to `/command-centre`.
- [ ] Direct browser refresh (`F5`) succeeds on `/command-centre`, `/crisistwin`, `/predictive`, and `/approvals`.
- [ ] `GET /api/unknown-path` returns JSON `404` (not HTML).
- [ ] Supply Copilot (`/copilot`) confirms `Offline Deterministic Mode` when `MEDRELAY_GEMINI_API_KEY` is unset.
- [ ] Render Memory metrics remain well below `512 MB` under navigation and CrisisTwin/OR-Tools runs.
