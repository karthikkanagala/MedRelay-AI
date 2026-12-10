# MedRelay AI — Live Judge Demonstration Script (M001 ORS Scenario)

## Secure Judge Access
- **Public Cloud / Local Demo**: Open `/login` and click **Enter Judge Demo Sandbox** (`POST /api/auth/demo-session`, short-lived 60-minute `demo_reviewer` session with isolated transfer/approval sandbox and zero admin maintenance privileges).
- **Local Operator Accounts**: For local-only administrative/pharmacist testing, `.\scripts\setup.ps1` generates random per-machine credentials inside your gitignored `.env` file. No reusable passwords are stored in code or documentation.

## Step-by-Step Walkthrough (~3 Minutes)
1. **Login (`/login`)**: Click **Enter Judge Demo Sandbox**. Point out the fixed simulation clock (`2026-12-08`) and offline zero-cost policy.
2. **Regional Command Centre (`/command-centre`)**: Highlight the critical shortage KPIs, predicted expiry wastage, and open the M001 demo. Each shortage action also carries its own medicine and facility into redistribution.
10. **Predictive Intelligence (`/predictive`)**: Inspect `F001` + `M001`. Show 30 units remaining vs ~10/day forecast demand, ~3.04 days countdown, 100% 14-day stockout probability, RootLens contributing factors (PO arrives in 12 days, after projected depletion), and chronological model evaluation table (`xgboost_cpu` Validation MAE **`1.1584`**, Test MAE **`1.1715`**, Test WAPE **`17.68%`**, `42` censored rows excluded).
4. **ExpiryShield (`/expiry-shield`)**: Show batch `B-F003-M001-1` at `F003` (160 units expiring `2026-12-22`, local burn ~2/day) and the destination-verified rescue match to `F001`/`F004`.
5. **RippleGuard & Redistribution (`/redistribution`)**: Select `M001`, run OR-Tools CP-SAT optimization, and observe:
   - Multi-recipient allocation to `F001` and `F004`
   - Expiry rescue from `F003`
   - `F002` protected by emergency reserve (20 units) and 14-day RippleGuard buffer
   - Rejected/capped donor explanations (F056)
   - Before changing the ledger, open CrisisTwin (`SC02`) and compare on the opening snapshot: simulated demand fulfilment rises from **`76.94%`** to **`97.80%`**, with **`625`** unmet medicine units prevented, **`88`** stockout facility-medicine days prevented, **`153`** medicine units rescued, **`0`** donor safety violations, and **`35.32%`** projected network-wide expiry reduction (**INR 18,246** expiry-loss savings).
   - Return to Redistribution and click **Create Proposals for Approval**.
6. **Approvals & Safety (`/approvals`)**: Open the **Safety Report** (independent validator + non-regulatory disclaimer), then advance a proposal through `Approve Transfer` -> `Reserve Stock` -> `Dispatch (In Transit)` -> `Confirm Receipt`.
7. **Procurement Planning (`/procurement`)**: Show remaining unmet requirements for `M001`, supplier delay predictions, and why procurement alone cannot arrive before Day 3 stockout.
8. **CrisisTwin (`/crisistwin`) & Impact Analytics (`/impact`)**: Run `SC02` (Supplier Delay) on `M001` and compare `No Action` vs `Combined` availability index, unmet units reduced, expiry rescued, and zero donor safety violations.
9. **Audit History (`/audit`)**: Show the immutable audit trail capturing every step.
