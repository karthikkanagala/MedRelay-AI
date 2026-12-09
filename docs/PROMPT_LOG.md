# MedRelay AI — Genuine Development Prompt & Refinement Log

| Stage | Objective / Prompt Focus | Key Engineering Outcome & Refinement |
| :--- | :--- | :--- |
| **Phase 1: M1–M2** | Workspace verification, `.gitignore`, `AGENTS.md`, SQLite schema & idempotent seed loader | Isolated `data/seed/`, DBs, and models from Git; enforced NULL censored demand preservation and two-pass facility parent FK loading. |
| **Phase 1: M3–M4** | Leak-free XGBoost forecasting, Monte Carlo stockouts, ExpiryShield FEFO & OR-Tools CP-SAT | Added 15% demand buffer in RippleGuard safe-surplus binary search after testing revealed 2-unit razor-thin surplus on F002 could breach reserve under SC02 stochastic draws. |
| **Phase 1: M5–M8** | Procurement, CrisisTwin, RBAC approvals, React UI & Playwright verification | Fixed Vite `ImportMeta.env` typing via `vite-env.d.ts` and verified 8/8 pytest + E2E browser flow. |
| **Phase 2: Localization** | Andhra Pradesh / Godavari fictional localization | Updated `scripts/generate_dataset.py` and `auth.py` with 15 AP/Godavari facilities, 5 Indian suppliers, 8 fictional Indian users, INR grouping, DD/MM/YYYY IST, and `en`/`te`/`hi` support without altering seed RNG math. |
| **Phase 2: Advanced AI** | EquityAI, Plan B, War Room, Copilot, TrustStock, SmartImport, Offline Sync & Orchestration | Built 3-policy OR-Tools EquityAI, Plan B recovery, 6-strategy CrisisTwin War Room, 12-tool Copilot with prompt-injection guard & offline fallback, TrustStock 0–100, `pypdf` PDF/XLSX/QR intake, IndexedDB offline sync, and `evaluate_project.py`. |
| **Phase 2: Browser Debug** | Playwright E2E hit 404 on `/api/network/facility-health` | Detected stale listener on port 8000 from earlier run; updated verification harness to clear stale listeners and verify `/api/copilot/status` before running Playwright (passed 53.2s, 0 console errors). |
