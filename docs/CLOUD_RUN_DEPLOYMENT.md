# MedRelay AI — Official Google Cloud Run Deployment Guide

> **Official Hackathon Target**: PromptWars x Technical Community University (Google for Developers & Hack2Skill) requires a genuine public **Google Cloud Run `.run.app` URL**.
> **Zero-Cost Policy**: Target ₹0 personal expenditure by deploying inside an **organizer-sponsored Google Cloud project or verified free credits**, with scale-to-zero (`--min-instances=0`), `--max-instances=1`, request-based billing, no Cloud SQL, no GPU, and no paid Gemini integration.

---

## 1. Architecture on Google Cloud Run

MedRelay AI deploys as a **single-container, single-service** web application built from the root [Dockerfile](../Dockerfile):

```text
Public Internet (https://medrelay-ai-<hash>.<region>.run.app)
  └── Cloud Run HTTPS Ingress (--allow-unauthenticated for judges)
        └── Single Uvicorn Worker (0.0.0.0:${PORT:-8080})
              ├── /assets/*                          -> Vite JS/CSS bundles (frontend/dist/assets)
              ├── /, /login, /command-centre, ...    -> React SPA index.html (BrowserRouter)
              ├── /api/health                        -> Readiness probe (200 ok / 503 not_ready)
              └── /api/*                             -> FastAPI + SQLite + XGBoost + OR-Tools
```

- **Build-Time Pre-Initialization**: The multi-stage Dockerfile compiles the React UI (`npm ci && npm run build` with relative `/api` requests), installs Python dependencies + `libgomp1`, generates synthetic CSVs (`scripts/generate_dataset.py`), creates `artifacts/medrelay.db`, trains the CPU XGBoost model, generates 1,800 forecasts & 450 alerts, and checkpoints SQLite WAL (`scripts/bootstrap.py`). Cold starts skip retraining.
- **Internal Auth Preserved**: Cloud Run uses `--allow-unauthenticated` so hackathon judges can open the website without a Google account; MedRelay AI enforces its own JWT login + RBAC (`admin`, `pharmacist`, `auditor`) and locks `/api/admin/reset` & `/api/models/safe-retrain` in public production mode.

---

## 2. Recommended Cloud Run Settings

| Setting | Recommended Value | Rationale |
| :--- | :--- | :--- |
| **Service name** | `medrelay-ai` | Matches project & submission naming |
| **Region** | `asia-south1` (Mumbai) | Lowest latency in India; use another permitted free-tier region (e.g. `us-central1`) if restricted by your sponsored project |
| **CPU** | `1` vCPU | Adequate for single-worker FastAPI + OR-Tools + CrisisTwin |
| **Memory** | `1 GiB` (`1Gi`) initially | Observed Windows single-worker peak was ~382 MB across full QA; `1 GiB` gives safe headroom for Linux glibc, XGBoost, and Cloud Run's in-memory writable tmpfs (where SQLite WAL lives) |
| **Container port** | `8080` | Matches Cloud Run default `PORT=8080` (`Dockerfile` listens on `0.0.0.0:${PORT:-8080}`) |
| **Minimum instances** | `0` | Scale-to-zero when idle (avoids idle compute charges) |
| **Maximum instances** | `1` | Caps scale-out and preserves single-instance SQLite consistency (*Note: `max-instances=1` is NOT a hard financial spending cap*) |
| **Concurrency** | `2` | Matches backend `BoundedSemaphore(2)` on heavy compute routes so memory stays predictable |
| **Billing** | Request-based (`--cpu-throttling`) | CPU allocated only while handling requests |
| **Request timeout** | `300` seconds | Safely covers cold-start wakeups and heavy CrisisTwin runs |
| **Ingress** | `all` (Public Internet) | Accessible by hackathon judges via `.run.app` |
| **Authentication** | Allow unauthenticated (`--allow-unauthenticated`) | Judges can open the site without a Google Cloud login |

---

## 3. Environment Variables

Configure these environment variables at deployment time (never bake secrets into `Dockerfile` or commit them to Git):

| Variable | Value / Source | Notes |
| :--- | :--- | :--- |
| `MEDRELAY_ENV` | `production` | Enables strict JWT secret validation, production rate limiting, and ephemeral-storage notices |
| `MEDRELAY_JWT_SECRET` | **Generated 64-char random hex** | **Required.** Startup fails fast if missing, < 32 chars, or equal to a dev placeholder. Never commit or paste your real secret into docs |
| `MEDRELAY_SIMULATION_DATE` | `2026-12-08` | Fixed reference simulation date |
| `MEDRELAY_DATABASE_URL` | `sqlite:///./artifacts/medrelay.db` | Prebuilt synthetic SQLite DB inside container |
| `MEDRELAY_SEED_DIR` | `./data/seed` | Synthetic CSV directory baked into image |
| `MEDRELAY_ARTIFACTS_DIR` | `./artifacts` | Holds `medrelay.db`, `demand_forecaster.joblib`, `model_evaluation.json` |
| `MEDRELAY_ADMIN_MAINTENANCE_ENABLED` | `false` | Blocks `/api/admin/reset` and `/api/models/safe-retrain` (`403`) in public demo |
| `MEDRELAY_DEMO_MODE_ENABLED` | `true` | Enables 1-click session-isolated Judge Demo Sandbox (`POST /api/auth/demo-session`) |
| `MEDRELAY_RATE_LIMIT_ENABLED` | `true` | Sliding-window per-IP protection on login, demo-session, simulations, optimization, Copilot, uploads, and exports |
| `MEDRELAY_ML_N_JOBS` | `1` | Single-thread XGBoost execution |
| `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`, `NUMEXPR_NUM_THREADS` | `1` | Bounds native numerical thread pools |
| `MALLOC_ARENA_MAX` | `2` | Reduces Linux glibc memory arena overhead |
| `MEDRELAY_GEMINI_API_KEY` | *(omit / leave unset)* | Core Supply Copilot runs 100% deterministically without Gemini |

---

## 4. Billing, Sponsored Credits & Zero-Cost Protection

> **Important Financial Disclaimer**: Cloud Run's "Always Free" monthly quota does **not** guarantee ₹0 charges on a personally billed Google Cloud account—exceeding free quotas, storing multiple Artifact Registry images, or crossing egress/logging thresholds can incur charges, and **budget alerts alone do not automatically stop charges**. Prefer an **organizer-provided sponsored Google Cloud project or verified hackathon credits** and never enter personal payment cards if you want strict ₹0 protection.

### Separate Cost Components to Watch
1. **Cloud Run Compute**: Request-based billing with `min-instances=0`, `max-instances=1`, `1 vCPU`, `1 GiB`, `concurrency=2`. Only charged during active requests beyond any free-tier vCPU-seconds / GiB-seconds / requests quota. No GPU.
2. **Cloud Build**: Free tier includes limited build-minutes per day (e.g., 120 build-minutes/day for default pools); repeated image rebuilds can consume minutes.
3. **Artifact Registry Image Storage**: Source deployments push a Docker image to Artifact Registry (`cloud-run-source-deploy`). Older unused images consume GB-month storage! Configure an **Artifact Registry cleanup policy** to delete untagged/old image versions automatically.
4. **Network Data Transfer (Egress)**: Outbound internet traffic beyond free-tier allowances (e.g., North America vs Asia regions) can incur egress charges; keep `max-instances=1` and rate limits enabled.
5. **Cloud Logging**: Free monthly log ingestion quota exists; `--no-access-log` in `Dockerfile` suppresses per-request Uvicorn access log spam to save logging quota.
6. **Secret Storage**: Passing `MEDRELAY_JWT_SECRET` as a Cloud Run environment variable avoids Secret Manager secret-version charges; if you choose Google Secret Manager, keep at most 1 active secret version within free-tier allowances.

### Zero-Cost Checklist *(Complete During Actual Deployment)*
- [ ] Verify you are inside an existing hackathon-sponsored project or verified credits account (do not attach personal billing casually).
- [x] `min-instances=0` (scale-to-zero), `max-instances=1`, request-based billing, `concurrency=2` configured in documented deployment flags.
- [x] No GPU, no Cloud SQL, no persistent disks, no always-on instances, and `MEDRELAY_GEMINI_API_KEY` omitted by default in container config.
- [ ] Set up an Artifact Registry cleanup policy keeping only the latest 1–2 image versions.
- [ ] Configure a Google Cloud Billing Budget & Alerts (and review credits balance before/after deploying).

---

## 5. Step-by-Step Deployment (Google Cloud Shell — Recommended)

### Step 1: Open Google Cloud Console & Select Sponsored Project
1. Sign in to [Google Cloud Console](https://console.cloud.google.com/).
2. In the top project picker, select your **existing hackathon-sponsored Google Cloud project** (do not create an uncredited personal billed project).
3. Open **Billing** in the left menu and confirm the project is linked to your sponsored billing/credits account.
4. Confirm your Google Cloud account has the required IAM roles on `<YOUR_GCP_PROJECT_ID>` (or project Owner/Editor in a hackathon sandbox):
   - `roles/run.admin` (Cloud Run Admin)
   - `roles/cloudbuild.builds.editor` (Cloud Build Editor)
   - `roles/artifactregistry.writer` (Artifact Registry Writer)
   - `roles/iam.serviceAccountUser` (Service Account User to attach the runtime service account)
   - *(Least privilege tip: keep the Cloud Run runtime service account minimal—never grant `roles/owner` or Cloud Billing admin to the app runtime service account; demo app users cannot access GCP.)*

### Step 2: Clone Repo & Verify Project in Google Cloud Shell
Click the **Activate Cloud Shell** (`>_`) icon in the top-right of Google Cloud Console and run:

```bash
export PROJECT_ID="<YOUR_GCP_PROJECT_ID>"
export REGION="asia-south1"   # Use your permitted region if asia-south1 is restricted

gcloud config set project "$PROJECT_ID"

# Verify billing/credits linkage on your selected project (read-only check)
gcloud billing projects describe "$PROJECT_ID"
```

### Step 3: Enable Required APIs (Only When Ready to Deploy)
```bash
gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com
```

### Step 4: Clone Your Repository & Generate a Strong Runtime Secret
```bash
git clone https://github.com/karthikkanagala/MedRelay-AI.git
cd MedRelay-AI

# Generate a strong 64-character runtime signing secret in shell memory only (never commit it!)
export MEDRELAY_JWT_SECRET="$(openssl rand -hex 32)"
```

### Step 5: Deploy from Source Using `Dockerfile`
```bash
gcloud run deploy medrelay-ai \
  --source . \
  --region "$REGION" \
  --platform managed \
  --port 8080 \
  --cpu 1 \
  --memory 1Gi \
  --min-instances 0 \
  --max-instances 1 \
  --concurrency 2 \
  --timeout 300 \
  --cpu-throttling \
  --ingress all \
  --allow-unauthenticated \
  --set-env-vars "MEDRELAY_ENV=production,MEDRELAY_SIMULATION_DATE=2026-12-08,MEDRELAY_DATABASE_URL=sqlite:///./artifacts/medrelay.db,MEDRELAY_SEED_DIR=./data/seed,MEDRELAY_ARTIFACTS_DIR=./artifacts,MEDRELAY_DEMO_MODE_ENABLED=true,MEDRELAY_ADMIN_MAINTENANCE_ENABLED=false,MEDRELAY_RATE_LIMIT_ENABLED=true,MEDRELAY_ML_N_JOBS=1,OMP_NUM_THREADS=1,OPENBLAS_NUM_THREADS=1,MKL_NUM_THREADS=1,NUMEXPR_NUM_THREADS=1,MALLOC_ARENA_MAX=2,MEDRELAY_JWT_SECRET=${MEDRELAY_JWT_SECRET}"
```

> **Note**: `--source .` uses Google Cloud Build with your root `Dockerfile` and `.dockerignore`, pushes the container image to Artifact Registry, and deploys `medrelay-ai` to Cloud Run.

### Alternative: Google Cloud Console UI Deployment
1. Go to **Cloud Run** &rarr; **Deploy container** &rarr; **Service**.
2. Choose **Continuously deploy from a repository (Cloud Build)** or deploy the container built via Cloud Shell.
3. Connect `karthikkanagala/MedRelay-AI` (`main` branch), build type **Dockerfile** (`/Dockerfile`).
4. Set **Service name**: `medrelay-ai`, **Region**: `asia-south1`.
5. Under **Authentication**: select **Allow unauthenticated invocations**.
6. Under **CPU allocation and pricing**: select **CPU is only allocated during request processing** (request-based billing), **Minimum instances**: `0`, **Maximum instances**: `1`.
7. Under **Container(s), Volumes, Networking, Security**:
   - **Container port**: `8080`
   - **Memory**: `1 GiB`, **CPU**: `1`
   - **Request timeout**: `300`, **Maximum concurrent requests per instance**: `2`
   - **Environment variables**: add all variables from Section 3 (generating a fresh 32+ char random string for `MEDRELAY_JWT_SECRET`).
8. Click **Create**.

---

## 6. Obtain the `.run.app` URL & Verify Deployment

1. Get your genuine public Cloud Run URL:
   ```bash
   SERVICE_URL="$(gcloud run services describe medrelay-ai --region "$REGION" --format='value(status.url)')"
   echo "Deployed URL: $SERVICE_URL"
   ```
2. Verify readiness endpoint (`/api/health`):
   ```bash
   curl -i "$SERVICE_URL/api/health"
   ```
   Expected: HTTP `200 OK` with `"status": "ok"`, `"ready": true`, `"facilities": 15`, `"medicines": 30`, `"forecasts": 1800`, `"alerts": 450`.
3. Verify SPA navigation & direct refreshes in a browser:
   - Open `$SERVICE_URL/` (Landing Page)
   - Click **Enter Judge Demo Sandbox** on `$SERVICE_URL/login` (no credentials exposed)
   - Press `F5` directly on `/command-centre`, `/crisistwin`, `/predictive`, `/approvals`
   - Confirm `$SERVICE_URL/api/nonexistent` returns JSON `404` (not HTML)
   - Confirm Supply Copilot runs in `Offline Deterministic Mode` (no Gemini key required)

### Inspect Build & Runtime Logs
```bash
# View recent Cloud Run runtime logs
gcloud run services logs read medrelay-ai --region "$REGION" --limit 100

# View recent Cloud Build logs
gcloud builds list --limit 5
```

### Add Artifact Registry Cleanup Policy (Recommended)
In **Cloud Console &rarr; Artifact Registry &rarr; `cloud-run-source-deploy` &rarr; Edit Repository &rarr; Cleanup policies**, add a delete policy keeping only the most recent 1–2 tagged image versions so old builds do not accumulate storage costs.

---

## 7. SQLite & Ephemeral Filesystem Behavior

- Cloud Run's writable filesystem (`tmpfs`) resides in instance memory and is **ephemeral**.
- Prebuilt `artifacts/medrelay.db` (~19 MB) and `demand_forecaster.joblib` (~0.5 MB) are baked into the Docker image and owned by `appuser` so SQLite WAL (`-wal`, `-shm`) opens safely without startup retraining.
- Concurrent visitors share the instance's SQLite database; atomic transactions, conditional updates, and check constraints prevent inventory corruption or double-reservations, and `SimulationRun` history is pruned to the newest 50 rows while `_STAGED_IMPORTS` is capped at 25 previews to bound memory/tmpfs growth.
- When the Cloud Run instance scales to zero or restarts, runtime mutations (approvals, recalls, audits) reset cleanly back to the original `08/12/2026` synthetic snapshot.

---

## 8. Troubleshooting

| Issue | Likely Cause | Fix |
| :--- | :--- | :--- |
| Container fails startup with `RuntimeError: MEDRELAY_JWT_SECRET...` | `MEDRELAY_JWT_SECRET` missing, `< 32` chars, or set to a dev placeholder | Generate a 64-char hex secret (`openssl rand -hex 32`) and update the Cloud Run revision env var |
| `Memory limit of ... exceeded` (`OOMKilled`) | Memory set too low (e.g. 512 MiB) under concurrent load + tmpfs | Keep `memory=1Gi`, `concurrency=2`, `MALLOC_ARENA_MAX=2`, and `*_NUM_THREADS=1` |
| `asia-south1` permission / quota error | Sponsored sandbox restricts allowed regions | Deploy to a permitted region (e.g., `us-central1`) using the same `gcloud run deploy` command |
| `403 Forbidden` on Demo Reset / Safe Retrain | `MEDRELAY_ADMIN_MAINTENANCE_ENABLED=false` protects public demo | Expected behavior in public deployment |
| `429 Too Many Requests` or `503 Queue Busy` | Public demo rate limit or `BoundedSemaphore(2)` triggered | Wait a few seconds and retry |
| Slow first page load after idle | Cloud Run scale-to-zero cold start (`min-instances=0`) | Normal for `min-instances=0`; prebuilt DB & model avoid retraining during cold start |
