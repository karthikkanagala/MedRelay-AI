# MedRelay AI — Safety Constraints & Governance Policies

## Hard Constraints Enforced by RippleGuard & Independent Safety Validator
1. **Exact Medicine Identity**: Transfers and imports require matching `medicine_id` (generic name, strength, formulation, unit). Different strengths or formulations are never automatically merged.
2. **Batch Quality & Expiry Exclusion**: Batches with `quality_status != 'usable'` (`quarantined`, `recalled`, `damaged`) or `expiry_date <= simulation_date` are strictly excluded from FEFO consumption and transfer allocation.
3. **Minimum Remaining Shelf Life**: `(batch.expiry_date - simulation_date) - ceil(route.travel_hours / 24) >= medicine.demo_min_shelf_life_days`.
4. **Destination Consumption Verification (F027)**: Rescued units are bounded by the receiving facility's projected consumption before batch expiry, net of any earlier-expiring batches already held at the destination.
5. **Emergency Reserve & RippleGuard Donor Protection**: Donors must retain `post_transfer_stock >= emergency_reserve` across every day of the donor protection window (`MEDRELAY_DONOR_PROTECTION_DAYS=7`, conservatively evaluated up to 14 days with a 15% demand buffer).
6. **Route Availability, Authorization & Cold Chain**: Routes must be `available=1`, `authorized=1`, within `capacity_units`, and `cold_chain_capable=1` whenever `medicine.cold_chain_required=1`.
7. **Stale Inventory Policy**: Batches unverified for more than `MEDRELAY_STALE_INVENTORY_DAYS` (default 3 days) are flagged; setting `MEDRELAY_STALE_POLICY=block` blocks outbound transfers from stale batches.
8. **Human-in-the-Loop State Machine**: Generating recommendations never deducts inventory. Transfers progress explicitly via `PROPOSED -> APPROVED -> RESERVED -> IN_TRANSIT -> RECEIVED` (with `REJECTED`/`CANCELLED` releasing reservations).
9. **Role-Based Access Control (RBAC)**: Only `admin` and `pharmacist` roles may approve, reserve, dispatch, receive, upload inventory, or recall batches; `auditor` is strictly read-only.
10. **Non-Certification Disclaimer**: Internal transfer safety reports verify simulated policy compliance only and do **not** constitute regulatory, pharmaceutical, or clinical certification.

Receipt preserves the source lot’s quality status. A later recall follows linked transfer items to destination lots. Dispatch rechecks the route and safety constraints while crediting only that shipment’s own reservation. Stock-changing workflows refresh the affected forecast and alert rows in the inventory transaction.
