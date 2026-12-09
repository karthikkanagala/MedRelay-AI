# MedRelay AI — Complete Test & Evaluation Results (Phase 1 + Phase 2)

## 1. Automated Backend Pytest Suite (`backend/tests/`)
Command:
```powershell
.\.venv\Scripts\python.exe -m pytest -v backend/tests/
```
Result: **17 passed in 92.95s on the repair verification run**

### Phase 1 Regression Tests (`test_medrelay_core.py` — 8/8 PASSED)
- `test_seed_import_and_idempotency`: PASSED
- `test_chronological_forecasting_and_reproducibility`: PASSED
- `test_fefo_consumption_and_expiry_shield`: PASSED
- `test_redistribution_m001_multi_donor_multi_recipient_and_safety`: PASSED
- `test_procurement_and_digital_twin_isolation`: PASSED
- `test_governance_rbac_atomic_reservation_conservation_and_recall`: PASSED
- `test_csv_upload_preview_and_batch_recall`: PASSED
- `test_duplicate_reservation_and_concurrent_allocation`: PASSED

### Phase 2 Tests (`test_medrelay_phase2.py` — 9/9 PASSED)
- `test_indian_localization_and_predictive_phase2`: PASSED (Godavari Rural PHC localization, seasonal 1-year warning, 42 censored rows, 450-cell heatmap, non-causal feature attribution)
- `test_equity_planb_expiry_and_procurement_phase2`: PASSED (Shortage/Cost/Equity policy compare, Plan B route-closure recovery, rescue calendar, ₹4,000 budget cap, 5 supplier scores)
- `test_copilot_fallback_injection_and_multilingual`: PASSED (Telugu deterministic fallback + tool grounding, SQL/approval injection refusal)
- `test_smart_import_pdf_xlsx_qr_truststock_and_offline_sync`: PASSED (TrustStock 15-facility scoring, XLSX & `pypdf` PDF previews, QR decoding, offline sync conflict/idempotency/no-offline-approval checks, Auditor 403)
- `test_orchestration_atlas_exports_and_model_monitoring`: PASSED (9-stage orchestrator requiring human approval, 365d shortage atlas, PDF & CSV exports, safe retrain gate)

- A route closure blocked dispatch after reservation. A recall marked both an earlier receipt and a shipment received after the recall as recalled at their destination. The shortage alert matched usable inventory after the receipt and recall.
- A rejected retraining candidate preserved both incumbent file checksums. A separate historical run as of 1 October used observations through 30 September.
- Two counts against one revision produced one accepted count and one conflict. Copilot simulated the requested route R-F004-F002.
- Local Tesseract extracted one batch, 35 units of M001, from a generated typed-register JPEG. Handwriting and field photographs remain unverified.

## 2. Reproducible Evaluation Script (`scripts/evaluate_project.py`)
Command:
```powershell
.\.venv\Scripts\python.exe scripts/evaluate_project.py
```
Result: **11 / 11 checks PASSED (`exit code 0`, `synthetic opening snapshot`)**, report written to `artifacts/evaluation_report.json`.

## 3. Frontend Production Build (`TypeScript + Vite`)
Command:
```powershell
Push-Location frontend; npm run build; Pop-Location
```
Result: **0 TypeScript/Vite errors** (`2224 modules transformed`).

## 4. Playwright Browser E2E Verification (`frontend/tests/`)
Command:
```powershell
Push-Location frontend; npx playwright test --reporter=list; Pop-Location
```
Result: **4 passed (33.1s)** in headless Chrome across Desktop (`1440×900`) and Mobile (`390×844`) with **0 console errors**:
- Landing (`/`) -> Login (`/login`) -> Command Centre -> Healthcare Network (React Flow + Propagation Timeline) -> Predictive Intelligence + Risk Heatmap -> ExpiryShield + Rescue Calendar -> EquityAI -> RippleGuard + Plan B -> Approvals & Safety (`Safety Report` + `Approve -> Reserve -> Dispatch -> Confirm Receipt`) -> Procurement -> CrisisTwin War Room -> Supply Copilot -> TrustStock & SmartImport -> ImpactProof -> Shortage Atlas -> Audit History -> Guided Demo & 12-stage Pipeline -> Mobile navigation drawer (`390×844`).

The browser run included all 19 route and role checkpoints, a secondary Atlas outage with retry, offline recording after reload, and dashboard action context. A separate layout sweep measured 16 signed-in pages at 390, 768 and 1,440 pixels. All 48 views fit their viewport. All 39 application GET endpoints returned HTTP 200 with valid inputs on the local demo.
