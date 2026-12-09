# MedRelay AI — Live Judge Demonstration Script (M001 ORS Scenario)

## Demo Credentials (Fictional Local Accounts)
- **Regional Admin**: `admin` / `MedRelayAdmin!2026`
- **Lead Pharmacist**: `pharmacist` / `MedRelayPharm!2026`
- **Supply Auditor**: `auditor` / `MedRelayAudit!2026`

## Step-by-Step Walkthrough (~3 Minutes)
1. **Login (`/login`)**: Sign in with the Regional Admin demo account. Point out the fixed simulation clock (`2026-12-08`) and offline zero-cost policy.
2. **Regional Command Centre (`/command-centre`)**: Highlight the critical shortage KPIs, predicted expiry wastage, and open the M001 demo. Each shortage action also carries its own medicine and facility into redistribution.
3. **Predictive Intelligence (`/predictive`)**: Inspect `F001` + `M001`. Show 30 units remaining vs ~10/day forecast demand, ~3.0 days countdown, high 14-day stockout probability, RootLens contributing factors (PO arrives in 12 days, after projected depletion), and chronological model evaluation table.
4. **ExpiryShield (`/expiry-shield`)**: Show batch `B-F003-M001-1` at `F003` (160 units expiring `2026-12-22`, local burn ~2/day) and the destination-verified rescue match to `F001`/`F004`.
5. **RippleGuard & Redistribution (`/redistribution`)**: Select `M001`, run OR-Tools CP-SAT optimization, and observe:
   - Multi-recipient allocation to `F001` and `F004`
   - Expiry rescue from `F003`
   - `F002` protected by emergency reserve (20 units) and 14-day RippleGuard buffer
   - Rejected/capped donor explanations (F056)
   - Before changing the ledger, open CrisisTwin and compare SC02 on the opening snapshot. Simulated demand fulfilment rises from 77.08% to 97.70%, with 618 fewer unmet units.
   - Return to Redistribution and click **Create Proposals for Approval**.
6. **Approvals & Safety (`/approvals`)**: Open the **Safety Report** (independent validator + non-regulatory disclaimer), then advance a proposal through `Approve Transfer` -> `Reserve Stock` -> `Dispatch (In Transit)` -> `Confirm Receipt`.
7. **Procurement Planning (`/procurement`)**: Show remaining unmet requirements for `M001`, supplier delay predictions, and why procurement alone cannot arrive before Day 3 stockout.
8. **CrisisTwin (`/crisistwin`) & Impact Analytics (`/impact`)**: Run `SC02` (Supplier Delay) on `M001` and compare `No Action` vs `Combined` availability index, unmet units reduced, expiry rescued, and zero donor safety violations.
9. **Audit History (`/audit`)**: Show the immutable audit trail capturing every step.
