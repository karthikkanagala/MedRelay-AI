# MedRelay AI — Problem Statement

## Tagline
**Predict. Redistribute. Prevent.**

## Healthcare Supply Chain Challenge
Regional healthcare networks (Primary Health Centres, Community Health Centres, District/Urban Hospitals, and Central Warehouses) regularly suffer from simultaneous inefficiencies:
1. **Unexpected Medicine Stockouts**: Facilities deplete critical stock before scheduled supplier deliveries arrive, creating unmet patient demand.
2. **Poor Visibility of Surplus & Expiry**: One facility may hold excess or soon-to-expire batches while a neighboring facility faces imminent shortage of the exact same product.
3. **Avoidable Expiry Wastage**: Without batch-level First-Expired-First-Out (FEFO) tracking and destination consumption verification, medicines expire unused.
4. **Delayed & Uncoordinated Procurement**: Static reorder rules ignore supplier delay distributions and lateral redistribution opportunities.
5. **Lack of Explainable & Safe Governance**: Automated optimization without emergency reserve protection, cold-chain validation, batch identity verification, or human-in-the-loop approval creates secondary shortages and compliance risks.

## Phase 1 Objective
Build an offline-first, zero-cost (₹0), locally runnable modular monolith integrating:
1. **Predictive Stockout Intelligence** (chronological demand forecasting + Monte Carlo stockout risk)
2. **Medicine Expiry Intelligence** (FEFO tracking + ExpiryShield rescue matching)
3. **Smart Resource Redistribution** (OR-Tools CP-SAT optimization with RippleGuard donor safety)
4. **Intelligent Procurement Planning** (lead-time prediction + transfer-vs-purchase strategy evaluation)
5. **AI Decision Intelligence & Governance** (RootLens drivers, rejected option explanations, independent safety validator, RBAC approvals, CrisisTwin simulator, and ImpactProof analytics)

> **Simulation Notice**: All facilities, medicines, batches, consumption logs, routes, suppliers, and operations are fictional and simulated for demonstration. MedRelay AI does not provide clinical or regulatory certification and never claims lives saved from simulated inventory data.
