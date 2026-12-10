# MedRelay AI — Complete Test & Evaluation Results

## 1. Automated Backend Pytest Suite (`backend/tests/`)
Command (executed with `MEDRELAY_GEMINI_API_KEY` overridden to offline blank inside fixtures so tests run deterministically with zero API consumption):
```powershell
.\.venv\Scripts\python.exe -m pytest -v backend/tests/
```
Result: **32 passed, 0 warnings in 273.55s (0:04:33)** (`test_deployment_readiness.py` 7/7, `test_final_features.py` 3/3, `test_medrelay_core.py` 8/8, `test_medrelay_phase2.py` 9/9, `test_quality_security_perf.py` 5/5) — **`86%` overall statement coverage** (`4498` statements via `pytest --cov=backend/app`).

### Phase 1 Core Regression Tests (`test_medrelay_core.py` — 8/8 PASSED)
- `test_seed_import_and_idempotency`: PASSED
- `test_chronological_forecasting_and_reproducibility`: PASSED
- `test_fefo_consumption_and_expiry_shield`: PASSED
- `test_redistribution_m001_multi_donor_multi_recipient_and_safety`: PASSED
- `test_procurement_and_digital_twin_isolation`: PASSED
- `test_governance_rbac_atomic_reservation_conservation_and_recall`: PASSED
- `test_csv_upload_preview_and_batch_recall`: PASSED
- `test_duplicate_reservation_and_concurrent_allocation`: PASSED

### Phase 2 Tests (`test_medrelay_phase2.py` — 9/9 PASSED)
- `test_indian_localization_and_predictive_phase2`: PASSED
- `test_equity_planb_expiry_and_procurement_phase2`: PASSED
- `test_copilot_fallback_injection_and_multilingual`: PASSED
- `test_smart_import_pdf_xlsx_qr_truststock_and_offline_sync`: PASSED
- `test_orchestration_atlas_exports_and_model_monitoring`: PASSED
- `test_recall_lineage_dispatch_and_alert_refresh`: PASSED
- `test_rejected_model_leaves_active_files_intact`: PASSED
- `test_offline_revision_conflicts_and_route_selection`: PASSED
- `test_local_register_image_preview`: PASSED

### Cloud Run, Security & Production Readiness Tests (`test_deployment_readiness.py` — 7/7 PASSED)
- `test_production_jwt_secret_validation`: PASSED (`MEDRELAY_ENV=production` rejects missing, short, and legacy dev JWT secrets; accepts strong `>= 32`-char secrets)
- `test_health_readiness_and_api_404`: PASSED (`/api/health` readiness `200`, unknown `/api/*` returns JSON `404`)
- `test_spa_routes_and_static_assets_when_dist_present`: PASSED (React Router SPA routes and `/favicon.svg` served; zero legacy credentials or secrets in production JS bundles)
- `test_auth_token_validation_expiry_and_legacy_password_rejection`: PASSED
- `test_safe_judge_demo_sandbox_isolation_and_restrictions`: PASSED (`POST /api/auth/demo-session`, multi-session isolation, zero writes to shared SQLite `TransferProposal`, `403` on admin maintenance/reset/retrain/recall/stock commit)
- `test_public_demo_maintenance_lock_rate_limit_and_upload_cap`: PASSED (`403` auditor/maintenance lock, `413` `5 MB` upload cap, `429` rate limit, `local_deterministic` Copilot fallback)
- `test_dockerfile_cloud_run_defaults`: PASSED (`PORT=8080`, `EXPOSE 8080`, `0.0.0.0`, `--workers 1`, `USER appuser`, build-time `MEDRELAY_ENV=development` separation, no baked `MEDRELAY_JWT_SECRET`)

### Final Feature, Gemini Guard & OCR Tests (`test_final_features.py` — 3/3 PASSED)
- `test_f019_proactive_repositioning_constraints_and_safety`: PASSED (verifies `usable_stock > 0`, `days_remaining` pre-shortage window, multi-facility same-medicine transfers, donor reserve preservation, expired batch exclusion, cold-chain & closed-route blocking, `INFEASIBLE_OR_NO_DONOR` handling, and zero shared inventory/reservation mutation)
- `test_f051_copilot_guardrails_mocked_tool_calling_and_fallbacks`: PASSED (mocked Interactions tool execution, invalid tool rejection, invalid Pydantic arg rejection, HTTP `429` cooldown fallback, budget cap enforcement, key redaction, `security_refusal`)
- `test_f063_ocr_security_validation_and_gemini_fallback`: PASSED (recalled/expired marked `transferable_safe=False`, `-5` rejected without sign-flip, `null` quantity flagged for manual review without fabrication, unknown facility `F999` & duplicates rejected, auto-fallback verified, `demo_reviewer` blocked `403` from committing imports)

### Code Quality, Security, Efficiency & Canonical Challenge Tests (`test_quality_security_perf.py` — 5/5 PASSED)
- `test_security_headers_and_csv_formula_protection`: PASSED (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Content-Security-Policy`, `Cache-Control: no-store` on auth routes, CSV formula neutralization preserving negative numbers)
- `test_network_atlas_predictive_procurement_truststock_and_impact_endpoints`: PASSED (verified NetworkX graph, facility health, Shortage Atlas, Outcome Learning, heatmap/seasonal/censored/explain/monitoring, budget-constrained procurement, PDF/CSV impact export)
- `test_invalid_state_transitions_cold_chain_and_upload_bounds`: PASSED (invalid file type `400`, negative quantity rejected, cold-chain constraint enforced, skipped transition `409`, cache epoch invalidation on mutation)
- `test_demo_isolation_expiry_rate_limit_and_gemini_guard_limits`: PASSED (multi-session sandbox isolation, expired token `401`, sliding-window `429`, Gemini key redaction, HTTP `429` cooldown, per-session request cap)
- `test_canonical_challenge_reference_workflow`: PASSED (isolated 3-facility reference scenario verifying ~4-day depletion forecast on Facility A `5` units, Facility B surplus + near-expiry FEFO selection, safety validation, proposal creation, full `APPROVED -> RESERVED -> IN_TRANSIT -> RECEIVED` transition, and audit logs)

---

## 2. Live Gemini & OCR Evaluations
- **Live Gemini API Verification** ([`docs/GEMINI_EVALUATION.md`](GEMINI_EVALUATION.md)):
  - Model: `gemini-3.5-flash-lite` (free-tier Google AI Studio project, experimental budget: **`24` generation attempts + `1` model metadata lookup = `25` cumulative HTTP calls**, `0` HTTP `429`s).
  - Live F051 multi-turn Interactions function calling (`6` calls across `3` questions): verified `forecast_shortages({})`, `explain_rejected_options({"medicine_id": "M001"})`, and `simulate_emergency({"closed_route_id": "R-F003-F001", "medicine_id": "M001"})` with grounded explanations (`11.1s–14.7s`).
- **OCR Evaluation** ([`docs/OCR_EVALUATION.md`](OCR_EVALUATION.md)):
  - `.\.venv\Scripts\python.exe scripts/evaluate_ocr.py --modes tesseract,auto --max-auto-cases 5 --auto-indices 0,1,2,3,6`
  - **Local Tesseract (10/10 synthetic fixtures)**: `69.23%` field accuracy, `7.69%` complete-row accuracy, `0` missed, `0` invented, `0` invalid accepted, `20.0%` manual-review rate (`3857.21 ms` avg latency).
  - **Auto Fallback (`auto`, 5-case subset `01, 02, 03, 04, 07`)**: `90.48%` field accuracy, `71.43%` complete-row accuracy, `0` missed, `0` invented, `0` invalid accepted (`7481.57 ms` avg latency); plus `09_obscured_quantity.jpg` verified at `100%` (`6/6`) with `quantity: null` manual-review flag (`11166.49 ms`).
  - *Scope boundary*: Genuine human-written photographed registers remain unverified (`artifacts/ocr-fixtures/handwritten/` absent).

---

## 3. Reproducible Evaluation Script (`scripts/evaluate_project.py`)
```powershell
.\.venv\Scripts\python.exe scripts/evaluate_project.py
```
Result: **11 / 11 checks PASSED (`1301.9 ms`, `exit code 0`)**, `xgboost_cpu` (`val_mae: 1.1584`, `test_mae: 1.1715`), M001 SC02 availability `76.94% -> 97.80%` (`625` unmet reduced, `88` stockout days prevented, `153` units rescued, `0` donor safety violations, `96.32` resilience score), Copilot `local_deterministic` verified when Gemini disabled.

---

## 4. Frontend Lint, Production Build & Playwright E2E / Accessibility Suite (`frontend/`)
- **Lint (`npm run lint`)**: **0 ESLint errors** (`61` non-blocking type/hook warnings).
- **Build (`npm run build`)**: **0 TypeScript/Vite errors** (`2225` modules transformed into `27` route/vendor chunks via React `lazy`/`Suspense`; initial entry `54.19 kB` + `vendor-react` `164.50 kB` = **`218.69 kB` (`69.33 kB` gzip)**, down from `938.12 kB` monolithic initial JS).
- **Playwright (`npx playwright test --reporter=list`)** against single-service production Uvicorn (`0.0.0.0:5173`, `MEDRELAY_ENV=production`, `MEDRELAY_GEMINI_API_KEY=" "`, `MEDRELAY_RATE_LIMIT_ENABLED=true`, `MEDRELAY_ADMIN_MAINTENANCE_ENABLED=false`):
  - `tests\a11y.spec.ts` (`30.4s`): PASSED (`0` critical/serious `@axe-core/playwright` violations under `wcag2a`/`wcag2aa`/`wcag21aa`/`wcag22aa` across Landing, Login, all `16` workspace routes, Command Palette dialog + Escape focus restoration, Light & Dark modes, and `768px`/`375px`/`320px` responsive viewports with zero horizontal overflow)
  - `tests\e2e_demo.spec.ts` (`6.5s`): PASSED (including `Launch Interactive Demo`, F019 Proactive Repositioning panel & TrustStock OCR mode selector)
  - `tests\qa_full_audit.spec.ts` (`17.6s`): PASSED (19 route/button/theme/language checkpoints + Interactive Demo Sandbox & Pharmacist/Auditor RBAC + `390×844` mobile check)
  - `tests\recovery.spec.ts` (`2.7s` + `2.5s`): PASSED
  - **Total: 5 passed (1.2m)**, `0` console errors.

---

## 5. Static Analysis, Dependency Audits & Redacted Secret Scanner
- **Ruff (`ruff check backend scripts`)**: **`All checks passed!` (`exit code 0`)**.
- **Bandit (`bandit -r backend/app -q`)**: **`0 High`, `0 Medium`, `6 Low`** informational notes (in-memory dummy `User` `password_hash=""` and `subprocess` without `shell=True`).
- **Python Dependency Audit (`pip-audit --local`)**: **`No known vulnerabilities found`** (`pytest` updated to `>=9.0.3,<10.0.0` in `backend/requirements.txt`).
- **Frontend Dependency Audit (`npm audit --omit=dev`)**: `2` `react-router` advisories (`1 moderate`, `1 high`; SSR-hydration/redirect vectors unreached in client-only SPA without SSR hydration; `@7` breaking upgrade deferred). Dev-only `esbuild` advisory (`moderate`, Vite dev server only).
- **Redacted Secret Scanner (`scripts/check_secrets.py`)**:
```powershell
.\.venv\Scripts\python.exe scripts/check_secrets.py
```
Result: **0 finding(s)** across working tree, staged changes, and docs (`git ls-files -- .env` empty; `git check-ignore .env` verified).
