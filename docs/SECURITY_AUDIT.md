# MedRelay AI — Security Audit Report

**Audit Scope**: Full repository (`8618238`, `a5e5c59`), staged Cloud Run deployment changes, working tree source, frontend production bundle, Docker build configuration, and runtime authorization controls.
**Scanner Output**: All findings below are redacted; no secret values are printed.

---

## 1. Executive Summary of Incident Findings

An automated/independent security scan flagged hardcoded application demo passwords and development JWT signing secret configurations in the public repository (`karthikkanagala/MedRelay-AI`).

| Classification | Count (Before Remediation) | Count (Current Working Tree) | Summary |
| :--- | :---: | :---: | :--- |
| **External API Keys / Tokens / Cloud Credentials** (Google, Gemini, GitHub, GCP SA JSON, Private Keys, DB Passwords) | `0` | `0` | None found in any commit or file |
| **Genuine Internal Credential Exposures** (Hardcoded demo passwords & usable default JWT secret in runtime code/UI/docs) | `8` demo passwords + `1` default JWT secret (`config.py`, `auth.py`, `LoginPage.tsx`, `README.md`, `DEMO_SCRIPT.md`, `CLOUD_RUN_DEPLOYMENT.md`) | `0` | All hardcoded passwords and usable default JWT secret removed from code, client bundle, and docs |
| **Development Placeholders** (`.env.example`, `docs/DEPLOYMENT.md` command examples) | `3` | `0` | Replaced with empty template / runtime shell variables |
| **Test-Only Fixtures** (`test_medrelay_core.py`, `test_medrelay_phase2.py`, `test_deployment_readiness.py`, `qa_full_audit.spec.ts`, `evaluate_project.py`) | `20` occurrences | `0` hardcoded passwords (`3` negative-test assertions in `test_deployment_readiness.py` verifying rejection of weak/legacy JWT placeholders) | Refactored to generate random per-run test credentials at fixture setup |

---

## 2. Redacted Findings Inventory (Pre-Remediation)

| File / Path | Affected Commits | Category | Classification | Remediation Applied |
| :--- | :--- | :--- | :--- | :--- |
| `backend/app/services/auth.py` (L20–27) | `8618238`, `a5e5c59` | Hardcoded Demo Passwords (`8` accounts) | Internal Credential Exposure | Replaced with `DEMO_USER_PROFILES` (no passwords); runtime hashing via `MEDRELAY_LOCAL_<USER>_PASSWORD` or random `secrets.token_urlsafe(24)` + `rotate_unconfigured=True` in production |
| `backend/app/config.py` (L27/L42) | `8618238`, `a5e5c59` | Hardcoded Dev JWT Secret | Internal Credential Exposure | Changed `jwt_secret` default to `""`; added `_EPHEMERAL_DEV_JWT_SECRET` for local dev only; production requires `MEDRELAY_JWT_SECRET` >= 32 chars and rejects legacy strings |
| `frontend/src/pages/LoginPage.tsx` (L7–11, 18) | `8618238`, `a5e5c59` | Client-Side Exposed Passwords | Internal Credential Exposure | Removed all embedded passwords and account autofill buttons; replaced with `POST /api/auth/demo-session` (`Launch Interactive Demo`) |
| `.env.example` (L7) | `8618238`, `a5e5c59` | Dev JWT Placeholder | Development Placeholder | Emptied `MEDRELAY_JWT_SECRET=`; updated `scripts/setup.ps1` to generate local `.env` secrets automatically |
| `README.md`, `docs/DEMO_SCRIPT.md`, `docs/CLOUD_RUN_DEPLOYMENT.md` | `8618238`, `a5e5c59`, staged | Exposed Demo Passwords / Example Secret | Public Documentation Exposure | Removed reusable credential tables; documented 1-click Judge Demo Sandbox and runtime secret generation |
| `backend/tests/*.py`, `frontend/tests/qa_full_audit.spec.ts`, `scripts/evaluate_project.py` | `8618238`, `a5e5c59`, staged | Hardcoded Test Credentials | Test-Only Fixtures | Replaced with `secrets.token_urlsafe(18)` fixture generation, ephemeral test tokens, and sandbox entry |

---

## 3. Implemented Security Controls

1. **Zero Hardcoded Secrets & Production Startup Guard**:
   - `Settings.effective_jwt_secret` and `Settings.validate_runtime_security()` reject missing, `< 32`-char, or previously exposed dev JWT secrets when `MEDRELAY_ENV=production`.
   - Tokens signed with the legacy exposed dev secret fail verification (`401 Unauthorized`).
   - Legacy exposed demo passwords cannot authenticate when `seed_demo_users(..., rotate_unconfigured=True)` runs in production.
2. **Session-Isolated 1-Click Interactive Demo Sandbox (`POST /api/auth/demo-session`)**:
   - Available only when `MEDRELAY_DEMO_MODE_ENABLED=true`, rate-limited (`15 req/min` per IP).
   - Issues a short-lived (`60m`) `demo_reviewer` JWT with isolated `demo_session_id` managed by `DemoSandboxStore` (`backend/app/services/demo_sandbox.py`, bounded to max `50` sessions / `3600s` TTL).
   - Preserves all 5 mandatory hackathon capabilities (including Redistribution proposals, Approvals & Safety lifecycle with real `verify_transfer_safety()`, CrisisTwin, ExpiryShield, Procurement, and Supply Copilot) without mutating shared SQLite inventory or exposing admin/maintenance privileges (`403` on `/api/admin/reset`, `/api/models/safe-retrain`, `/api/inventory/upload/confirm`, `/api/inventory/batches/*/recall`).
3. **HTTP Response & CSV Export Hardening**:
   - FastAPI security headers middleware sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, `Content-Security-Policy` (`frame-ancestors 'none'`, `object-src 'none'`), and `Cache-Control: no-store` on `/api/auth/*`.
   - `inventory_quality.py` caps Pillow image decoding (`Image.MAX_IMAGE_PIXELS = 12_000_000`) and tabular imports (`10,000` rows per upload); `reports.py` neutralizes spreadsheet formula-injection prefixes on untrusted CSV string cells while preserving negative numeric metrics.
4. **Docker & Cloud Run Build Security**:
   - `Dockerfile` runs `scripts/generate_dataset.py` and `scripts/bootstrap.py` under `MEDRELAY_ENV=development` (no production JWT secret baked into build layers), then switches to `MEDRELAY_ENV=production`, `USER appuser` (non-root), `PORT=8080`, `--workers 1`, `--no-access-log`.
5. **Ignore Rules, Private `.env` Protection & Future Prevention**:
   - Updated `.gitignore`, `.dockerignore`, and added `.gcloudignore` to block `.env*` (preserving `.env.example`), GCP service account JSONs, private keys, scanner outputs, SQLite DBs, and trained models without blanket-ignoring `*.json`.
   - Local Gemini free-tier testing uses gitignored `.env` (never tracked, never printed, and skipped from secret-scanner content dumps only after confirming `git ls-files` is empty and `git check-ignore` matches); `gemini_guard.py` scrubs key-like substrings from errors and enforces a `25`-request app budget.
   - Added `.github/workflows/security-scan.yml`, `.github/workflows/ci.yml`, `.gitleaks.toml`, and `scripts/check_secrets.py` for automated redacted scanning and CI regression verification on every push/PR (`0` working-tree findings).

---

## 4. Residual Risks & Disclosures

1. **Historical Commits & Original Incident Status**: Legacy demo passwords and the old dev placeholder JWT secret still exist inside public Git history (`8618238`, `a5e5c59`) until a separate history-rewrite (`git-filter-repo`) is explicitly approved and executed (see [SECRET_REMEDIATION.md](SECRET_REMEDIATION.md)). Because the original 6 external scanner incident records were summarized by email without raw incident IDs, and owner confirmation of external revocation for any previously exposed Gemini key outside git history remains pending, resolution is strictly verified for all tracked/staged/working files (supporting both legacy `AIza...` and modern `AQ....` patterns; `0` findings) while historical commits remain flagged until scrubbed.
2. **Frontend `npm audit` Advisories**: `npm audit --omit=dev` flags `2` `react-router` advisories (`1 moderate`, `1 high` in `6.x`, requiring a breaking `@7` upgrade; SSR-hydration and redirect vectors are not invoked in this client-only SPA) and `esbuild` (dev-only server advisory in `vite@5`).
3. **Ephemeral Shared Demo State & Process-Local Budgets**: Non-sandboxed operator sessions (`admin`/`pharmacist`) share the container's temporary SQLite file (`tmpfs` on Cloud Run); Gemini runtime request counters in `gemini_guard.py` are process-local and reset on container/process restart.
4. **Docker Build Pending Local Verification**: Docker is not installed on the Windows workstation, so the Linux AMD64 `Dockerfile` build (with `tesseract-ocr`, `google-genai`, and `pillow`) remains pending verification on Cloud Build / Docker host.
