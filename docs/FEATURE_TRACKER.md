# MedRelay AI — Complete Feature Tracker (F001–F100)

Statuses: `VERIFIED`, `IMPLEMENTED`, `PARTIAL`, `IN_PROGRESS`, `NOT_STARTED`, `BLOCKED`.
Every feature ID `F001`–`F100` appears exactly once.

| ID | Feature Name | Status | Source File | API / UI Location | Test Evidence | Known Limitations |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- |
| F001 | AI demand forecasting | VERIFIED | `backend/app/services/forecasting.py` | `/api/forecasts`, `PredictivePage` | `test_medrelay_core.py`, `evaluate_project.py` | Synthetic 365d data |
| F002 | Early stockout detection | VERIFIED | `backend/app/services/forecasting.py` | `/api/alerts`, `CommandCentrePage` | `test_medrelay_core.py`, `evaluate_project.py` | Fixed sim clock `2026-12-08` |
| F003 | Stockout countdown | VERIFIED | `backend/app/services/forecasting.py` | `/api/alerts`, `PredictivePage` | `test_medrelay_core.py`, Playwright | Uses mean 14d forecast |
| F004 | Stockout probability | VERIFIED | `backend/app/services/forecasting.py` | `/api/alerts`, `PredictivePage` | `test_medrelay_core.py`, `evaluate_project.py` | 500 seeded MC runs |
| F005 | Multi-horizon forecasting (7/14/30/90d) | VERIFIED | `backend/app/services/forecasting.py` | `/api/forecasts/series`, `PredictivePage` | `test_medrelay_core.py` | Wider bounds at 90d |
| F006 | Seasonal medicine demand analysis | VERIFIED | `backend/app/services/forecasting.py` | `/api/forecasts/seasonal`, `PredictivePage` | `test_medrelay_phase2.py`, `evaluate_project.py` | 1 year insufficient for multi-year seasonality |
| F007 | Demand anomaly detection | VERIFIED | `backend/app/services/forecasting.py` | `/api/alerts`, `CommandCentrePage` | `test_medrelay_core.py`, Playwright | 7d vs prior 28d z-score |
| F008 | Hidden or censored demand estimation | VERIFIED | `backend/app/services/forecasting.py` | `/api/forecasts/censored-estimation`, `PredictivePage` | `test_medrelay_phase2.py`, `evaluate_project.py` | Conservative imputation flagged separately |
| F009 | Interactive predictive shortage risk heatmap | VERIFIED | `backend/app/services/forecasting.py` | `/api/forecasts/heatmap`, `PredictivePage` | `test_medrelay_phase2.py`, Playwright | 15×30 snapshot grid |
| F010 | Adaptive safety stock | VERIFIED | `backend/app/services/forecasting.py` | `/api/alerts`, `PredictivePage` | `test_medrelay_core.py` | Criticality-scaled z-score |
| F011 | Safe surplus detection | VERIFIED | `backend/app/services/redistribution.py` | `/api/redistribution/optimize` | `test_medrelay_core.py`, `evaluate_project.py` | 14d buffered horizon |
| F012 | Hospital donor matching | VERIFIED | `backend/app/services/redistribution.py` | `/api/redistribution/optimize`, `RedistributionPage` | `test_medrelay_core.py`, Playwright | Single-commodity per solve |
| F013 | RippleGuard cascading shortage prevention | VERIFIED | `backend/app/services/redistribution.py` | `/api/redistribution/optimize`, `RedistributionPage` | `test_medrelay_core.py`, `evaluate_project.py` | Assumes confirmed PO dates |
| F014 | Multi-donor redistribution | VERIFIED | `backend/app/services/redistribution.py` | `/api/redistribution/optimize` | `test_medrelay_core.py` | OR-Tools CP-SAT |
| F015 | Multi-recipient allocation | VERIFIED | `backend/app/services/redistribution.py` | `/api/redistribution/optimize`, `RedistributionPage` | `test_medrelay_core.py`, Playwright | Verified on M001 F001 & F004 |
| F016 | Transportation-aware optimization | VERIFIED | `backend/app/services/redistribution.py` | `/api/redistribution/optimize` | `test_medrelay_core.py` | Fixed trip cost model |
| F017 | Equitable medicine allocation | VERIFIED | `backend/app/services/equity_planb.py` | `/api/equity/compare`, `EquityPage` | `test_medrelay_phase2.py`, `evaluate_project.py`, Playwright | 3 CP-SAT policies compared |
| F018 | Emergency reserve protection | VERIFIED | `backend/app/services/redistribution.py` | `/api/redistribution/optimize` | `test_medrelay_core.py`, `evaluate_project.py` | Hard reserve floor |
| F019 | Proactive medicine repositioning | VERIFIED | `backend/app/services/equity_planb.py` | `/api/redistribution/proactive`, `RedistributionPage` | `test_final_features.py`, `e2e_demo.spec.ts` | Pre-stockout window only; requires human approval |
| F020 | Alternative recovery plans (Plan B) | VERIFIED | `backend/app/services/equity_planb.py` | `/api/redistribution/plan-b`, `RedistributionPage` | `test_medrelay_phase2.py`, `evaluate_project.py`, Playwright | Requires new authorization |
| F021 | Batch-level expiry tracking | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield`, `InventoryPage` | `test_medrelay_core.py`, Playwright | Fixed snapshot `2026-12-08` |
| F022 | FEFO inventory consumption | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield` | `test_medrelay_core.py` | Deterministic daily carry |
| F023 | ExpiryShield predicted wastage | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield`, `ExpiryShieldPage` | `test_medrelay_core.py`, Playwright | 30d default horizon |
| F024 | Medicine rescue matching | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield`, `ExpiryShieldPage` | `test_medrelay_core.py`, Playwright | Route capacity & cold chain enforced |
| F025 | Expiry risk heatmap | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield/advanced`, `ExpiryShieldPage` | `test_medrelay_phase2.py` | Aggregated by facility×medicine |
| F026 | Financial wastage prediction | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield/advanced`, `ExpiryShieldPage` | `test_medrelay_phase2.py`, `evaluate_project.py` | Synthetic INR unit costs |
| F027 | Destination consumption verification | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield` | `test_medrelay_core.py` | Accounts for earlier-expiring dest stock |
| F028 | Medicine rescue calendar | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield/advanced`, `ExpiryShieldPage` | `test_medrelay_phase2.py`, Playwright | Conservative 1d+min_shelf buffer |
| F029 | Expiry root cause intelligence | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield/advanced`, `ExpiryShieldPage` | `test_medrelay_phase2.py`, Playwright | Rule-based classification |
| F030 | Waste prevention analytics | VERIFIED | `backend/app/services/expiry.py` | `/api/expiry-shield/advanced`, `ExpiryShieldPage` | `test_medrelay_phase2.py`, `evaluate_project.py` | Verified rescuable cap |
| F031 | Smart purchase recommendations | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/recommendations`, `ProcurementPage` | `test_medrelay_core.py`, Playwright | Advisory only; never places real POs |
| F032 | Dynamic reorder points | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/recommendations` | `test_medrelay_core.py` | Lead-time + safety stock |
| F033 | Supplier reliability scoring | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/advanced`, `ProcurementPage` | `test_medrelay_phase2.py`, `evaluate_project.py`, Playwright | Derived from 300 historical deliveries |
| F034 | Supplier delay prediction | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/advanced`, `ProcurementPage` | `test_medrelay_phase2.py`, Playwright | Chronological EWMA baseline |
| F035 | Supplier lead-time prediction | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/recommendations` | `test_medrelay_core.py` | Nominal + predicted delay |
| F036 | Budget-aware procurement | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/advanced`, `ProcurementPage` | `test_medrelay_phase2.py`, `evaluate_project.py` | Configurable INR budget cap |
| F037 | Redistribution vs purchasing decisions | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/recommendations`, `ProcurementPage` | `test_medrelay_core.py`, Playwright | 3-strategy comparison |
| F038 | Collaborative procurement | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/advanced`, `ProcurementPage` | `test_medrelay_phase2.py` | Multi-facility medicine×supplier pools |
| F039 | Supplier dependency risk | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/advanced`, `ProcurementPage` | `test_medrelay_phase2.py` | Flags ≤2 eligible suppliers |
| F040 | Emergency procurement planning | VERIFIED | `backend/app/services/procurement.py` | `/api/procurement/advanced` | `test_medrelay_phase2.py` | Ranked backup suppliers |
| F041 | CrisisTwin foundation | VERIFIED | `backend/app/services/digital_twin.py` | `/api/simulations/run`, `CrisisTwinPage` | `test_medrelay_core.py`, Playwright | Isolated in-memory twin |
| F042 | Disease outbreak simulation | VERIFIED | `backend/app/services/digital_twin.py` | `/api/simulations/run`, `CrisisTwinPage` | `CrisisTwinPage`, `SC03` | Demand surge percentage |
| F043 | Natural disaster simulation | VERIFIED | `backend/app/services/digital_twin.py` | `/api/simulations/run`, `CrisisTwinPage` | `CrisisTwinPage`, `SC04`/`SC06` | Cyclone/flood route closures |
| F044 | Supplier failure simulation | VERIFIED | `backend/app/services/digital_twin.py` | `/api/simulations/run`, `CrisisTwinPage` | `test_medrelay_core.py`, `evaluate_project.py` | `SC02` delay days |
| F045 | Transportation disruption simulation | VERIFIED | `backend/app/services/digital_twin.py` | `/api/simulations/run`, `CrisisTwinPage` | `test_medrelay_phase2.py`, `CrisisTwinPage` | Closed route IDs |
| F046 | Medicine batch recall simulation | VERIFIED | `backend/app/services/digital_twin.py` | `/api/simulations/run`, `CrisisTwinPage` | `CrisisTwinPage`, `SC05` | Excluded batch IDs |
| F047 | Combined emergency simulation | VERIFIED | `backend/app/services/digital_twin.py` | `/api/simulations/run`, `CrisisTwinPage` | `CrisisTwinPage`, `SC06` | Surge + delay + route closure |
| F048 | Action vs no-action comparison | VERIFIED | `backend/app/services/digital_twin.py` | `/api/simulations/run`, `CrisisTwinPage` | `test_medrelay_core.py`, `evaluate_project.py`, Playwright | 6 strategies on same seed |
| F049 | Network resilience score | VERIFIED | `backend/app/services/digital_twin.py` | `/api/simulations/run`, `CrisisTwinPage` | `evaluate_project.py`, Playwright | Transparent simulated index only |
| F050 | Emergency stress testing & export | VERIFIED | `backend/app/services/reports.py` | `/api/impact/export/pdf`, `ImpactPage` | `test_medrelay_phase2.py` | PDF & CSV downloads |
| F051 | Gemini supply intelligence assistant | VERIFIED | `backend/app/services/copilot.py`, `gemini_guard.py` | `/api/copilot/ask`, `CopilotPage` | `artifacts/gemini_copilot_live.json`, `test_final_features.py`, `test_medrelay_phase2.py`, `evaluate_project.py` | Free-tier budget-capped (`25`); deterministic fallback always active |
| F052 | Natural-language simulations | VERIFIED | `backend/app/services/copilot.py` | `/api/copilot/ask`, `CopilotPage` | `test_medrelay_phase2.py` | Routes NL surge/cyclone queries to tools |
| F053 | Controlled AI function calling | VERIFIED | `backend/app/services/copilot.py` | `/api/copilot/ask`, `CopilotPage` | `test_medrelay_phase2.py`, `evaluate_project.py` | 12 validated tools; injection refused |
| F054 | RootLens shortage-driver analysis | VERIFIED | `backend/app/services/forecasting.py` | `/api/forecasts/series`, `PredictivePage` | `test_medrelay_core.py`, Playwright | Contributing factors vs proven cause |
| F055 | Explainable forecasting | VERIFIED | `backend/app/services/forecasting.py` | `/api/forecasts/explain`, `PredictivePage` | `test_medrelay_phase2.py`, Playwright | XGBoost gain + local sensitivity |
| F056 | Rejected option explanations | VERIFIED | `backend/app/services/redistribution.py` | `/api/redistribution/optimize`, `RedistributionPage` | `test_medrelay_core.py`, Playwright | Explains capped/ineligible donors |
| F057 | Automatic intervention reports | VERIFIED | `backend/app/services/reports.py` | `/api/impact/export/pdf`, `/api/impact/export/csv` | `test_medrelay_phase2.py` | ASCII-safe `fpdf2` PDF & CSV |
| F058 | Multilingual support (`en`, `te`, `hi`) | VERIFIED | `frontend/src/context/ThemeLanguageContext.tsx`, `copilot.py` | Header selector, `CopilotPage` | `test_medrelay_phase2.py`, `Layout` | Key labels & summaries translated; technical data English |
| F059 | Prediction uncertainty explanations | VERIFIED | `backend/app/services/forecasting.py` | `/api/forecasts/series`, `PredictivePage` | `test_medrelay_core.py` | 90% intervals & horizon warnings |
| F060 | Independent recommendation verification | VERIFIED | `backend/app/services/safety_validator.py` | `/api/transfers/{id}/safety-report`, `ApprovalsPage` | `test_medrelay_core.py`, Playwright | Internal check; not regulatory cert |
| F061 | CSV and Excel inventory upload | VERIFIED | `backend/app/services/inventory_quality.py` | `/api/inventory/upload/preview`, `InventoryPage` | `test_medrelay_core.py`, `test_medrelay_phase2.py` | Preview + explicit confirm required |
| F062 | PDF inventory extraction | VERIFIED | `backend/app/services/inventory_quality.py` | `/api/inventory/smart-import/preview`, `TrustStockPage` | `test_medrelay_phase2.py` | Local `pypdf` extraction |
| F063 | Register photograph extraction | PARTIAL | `backend/app/services/inventory_quality.py` | `/api/inventory/smart-import/preview`, `TrustStockPage` | `evaluate_ocr.py`, `test_final_features.py`, `test_medrelay_phase2.py` | Synthetic fixtures & `v1beta` Gemini fallback verified; genuine human-written photographed registers pending (`handwritten/` not supplied) |
| F064 | Barcode and QR scanning | VERIFIED | `backend/app/services/inventory_quality.py` | `/api/inventory/qr-decode`, `TrustStockPage` | `test_medrelay_phase2.py` | Structured QR tag + manual lookup |
| F065 | Inventory trust score (TrustStock) | VERIFIED | `backend/app/services/inventory_quality.py` | `/api/truststock`, `TrustStockPage` | `test_medrelay_phase2.py`, `evaluate_project.py`, Playwright | Transparent 6-factor 0–100 score |
| F066 | Stale inventory detection | VERIFIED | `backend/app/services/inventory_quality.py` | `/api/inventory/reconciliation`, `InventoryPage` | `test_medrelay_core.py` | Configurable `MEDRELAY_STALE_POLICY` |
| F067 | Inventory reconciliation | VERIFIED | `backend/app/services/inventory_quality.py` | `/api/inventory/reconciliation`, `InventoryPage` | `test_medrelay_core.py`, Playwright | Batch stock vs transaction sum |
| F068 | Offline-first inventory recording | VERIFIED | `frontend/src/utils/offlineStore.ts` | `TrustStockPage` | recovery.spec.ts | Saves after API outage and reload, using a cached batch snapshot |
| F069 | Automatic synchronization | VERIFIED | `backend/app/services/inventory_quality.py` | `/api/inventory/offline-sync`, `TrustStockPage` | `test_medrelay_phase2.py` | Sync on reconnect while the count page is open, plus manual retry and revision conflict checks |
| F070 | Medicine name standardization | VERIFIED | `backend/app/services/inventory_quality.py` | Upload validation, `models.py` | `test_medrelay_core.py` | Never merges strengths/formulations |
| F071 | Role-based access control | VERIFIED | `backend/app/services/auth.py` | JWT + `require_roles`, `LoginPage` | `test_medrelay_core.py`, `evaluate_project.py` | Admin, Pharmacist, Auditor roles |
| F072 | Human-in-the-loop approval | VERIFIED | `backend/app/services/governance.py` | `/api/transfers/{id}/transition`, `ApprovalsPage` | `test_medrelay_core.py`, Playwright | 5-stage state machine |
| F073 | Audit trail | VERIFIED | `backend/app/services/auth.py` | `/api/audit-logs`, `AuditPage` | `test_medrelay_core.py`, Playwright | Immutable append-only SQLite log |
| F074 | Batch recall management | VERIFIED | `backend/app/services/governance.py` | `/api/inventory/batches/{id}/recall`, `InventoryPage` | `test_medrelay_core.py` | Cancels open proposals & releases locks |
| F075 | Cold-chain compatibility | VERIFIED | `backend/app/services/safety_validator.py` | `verify_transfer_safety` | `test_medrelay_core.py` | Enforced on routes & suppliers |
| F076 | Inventory reservation | VERIFIED | `backend/app/services/governance.py` | `/api/transfers/{id}/transition` | `test_medrelay_core.py`, Playwright | Atomic check prevents double-booking |
| F077 | Medicine identity validation | VERIFIED | `backend/app/services/safety_validator.py` | `verify_transfer_safety` | `test_medrelay_core.py`, `evaluate_project.py` | Batch vs transfer medicine_id match |
| F078 | Internal transfer safety report | VERIFIED | `backend/app/services/safety_validator.py` | `/api/transfers/{id}/safety-report`, `ApprovalsPage` | `test_medrelay_core.py`, Playwright | Explicit non-regulatory disclaimer |
| F079 | Unusual stock movement detection | VERIFIED | `backend/app/services/inventory_quality.py` | `/api/truststock`, `TrustStockPage` | `test_medrelay_phase2.py` | Flags deltas ≤ -50 without accusations |
| F080 | AI model performance monitoring | VERIFIED | `backend/app/services/forecasting.py` | `/api/models/monitoring`, `/api/models/safe-retrain` | `test_medrelay_phase2.py` | Refuses worse validation MAE |
| F081 | Regional command centre | VERIFIED | `frontend/src/pages/CommandCentrePage.tsx` | `/api/command-centre`, `/command-centre` | Playwright | Real backend KPIs |
| F082 | Interactive hospital network | VERIFIED | `frontend/src/pages/NetworkPage.tsx` | `/api/network`, `/network` | Playwright | Local React Flow + NetworkX |
| F083 | Animated medicine transfers | VERIFIED | `frontend/src/pages/NetworkPage.tsx` | `/api/network`, `/network` | Playwright | Animated edges on active proposals |
| F084 | Facility supply health score | VERIFIED | `backend/app/services/network.py` | `/api/network/facility-health`, `NetworkPage` | Playwright | 0–100 composite risk/staleness score |
| F085 | Regional shortage propagation timeline | VERIFIED | `backend/app/services/network.py` | `/api/network/facility-health`, `NetworkPage` | Playwright | 14d projected stockout curve |
| F086 | Predictive warning notifications | VERIFIED | `backend/app/routers/health.py` | `/api/notifications`, Header & Command Centre | Playwright | Critical alerts & expiry warnings |
| F087 | Prioritized action centre | VERIFIED | `backend/app/routers/health.py` | `/api/command-centre`, `CommandCentrePage` | Playwright | Ranked shortage & rescue actions |
| F088 | Multi-level healthcare supply network | VERIFIED | `backend/app/services/network.py` | `/api/network`, `NetworkPage` | Playwright | Warehouse->Hospital->CHC->PHC |
| F089 | Facility comparison intelligence | VERIFIED | `frontend/src/pages/NetworkPage.tsx` | `NetworkPage` | Playwright | Side-by-side 2-facility comparison |
| F090 | Mobile-friendly pharmacist portal | VERIFIED | `frontend/src/components/Layout.tsx` | Responsive layout & mobile drawer | Playwright (`390×844`) | Tested at mobile & desktop |
| F091 | ImpactProof | VERIFIED | `backend/app/services/digital_twin.py` | `/api/impact/analytics`, `ImpactPage` | `test_medrelay_core.py`, `evaluate_project.py`, Playwright | Never claims lives saved |
| F092 | Medicine availability index | VERIFIED | `backend/app/services/digital_twin.py` | `/api/impact/analytics`, `ImpactPage` | `evaluate_project.py`, Playwright | Demand fulfilment % |
| F093 | Rural accessibility intelligence | VERIFIED | `backend/app/services/equity_planb.py` | `/api/equity/compare`, `EquityPage` | `test_medrelay_phase2.py`, Playwright | Uses synthetic `access_difficulty_score` |
| F094 | Medicine allocation fairness score | VERIFIED | `backend/app/services/equity_planb.py` | `/api/equity/compare`, `EquityPage` | `test_medrelay_phase2.py`, `evaluate_project.py`, Playwright | Worst-facility % & disparity |
| F095 | Financial savings calculator | VERIFIED | `backend/app/services/digital_twin.py` | `/api/impact/analytics`, `ImpactPage` | `evaluate_project.py`, Playwright | Avoids double-counting |
| F096 | Sustainable transportation optimization | VERIFIED | `backend/app/services/equity_planb.py` | `/api/equity/compare`, `EquityPage` | `test_medrelay_phase2.py`, Playwright | Estimated `0.21 kg CO2/km` |
| F097 | Cost of inaction | VERIFIED | `backend/app/services/digital_twin.py` | `/api/impact/analytics`, `ImpactPage` | `evaluate_project.py`, Playwright | Baseline `no_action` losses |
| F098 | Learning from intervention outcomes | VERIFIED | `backend/app/services/orchestrator.py` | `/api/impact/outcome-learning`, `AtlasPage` | Playwright | Forecast vs simulated outcomes |
| F099 | Historical regional shortage atlas | VERIFIED | `backend/app/services/orchestrator.py` | `/api/atlas/shortages`, `AtlasPage` | `test_medrelay_phase2.py`, Playwright | 365d facility×medicine atlas |
| F100 | Automatic intelligence orchestration | VERIFIED | `backend/app/services/orchestrator.py` | `/api/orchestrate`, `SettingsPage` | `test_medrelay_phase2.py`, Playwright | Automates recs; never auto-approves |
