# MedRelay AI — Simulated Impact Report (`SC02` M001 Oral Rehydration Salts)

> **Synthetic Data Disclaimer**: All figures below are computed by `scripts/evaluate_project.py` and `backend/app/services/digital_twin.py` on the fixed `2026-12-08` synthetic snapshot (`seed=20261208`, 30-day horizon). MedRelay AI never claims lives saved from simulated inventory data.

## 1. Executive Impact Summary (`SC02` Godavari Supplier Delay — M001 ORS)
- **Medicine Availability Index**: `76.94%` (`no_action`) &rarr; **`97.80%`** (`combined`), preventing **`625`** unmet medicine units
- **Stockout Facility-Medicine Days Prevented**: **`88`** days (`98` &rarr; `10`)
- **Medicine Units Rescued Before Expiry**: **`153`** units (`expired_units_reduced`: `141`)
- **Cost of Inaction (Expiry Loss Only)**: `₹2,488.00`
- **Combined Intervention Total Cost**: `₹6,683.89` (Procurement `₹4,606.29` + Transport `₹717.60` + Expiry Loss `₹1,360.00`)
- **Network Resilience Score (F049)**: **`96.32 / 100`** (50% fulfilment + 30% shortage-free days + 20% unmet recovery; internal simulated metric only)
- **Donor Safety Violations**: **`0`**

## 2. Six-Strategy Baseline Comparison (`M001`, 30 Days, Identical Seed)
| Strategy | Fulfilment % | Unmet Units | Stockout Days | Expired Units | Rescued Units | Transport Cost (₹) | Total Cost (₹) | Donor Violations |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `no_action` | 76.94% | 691 | 98 | 311 | 0 | ₹0.00 | ₹2,488.00 | 0 |
| `nearest_donor` (Baseline) | 80.05% | 598 | 100 | 247 | 88 | ₹1,044.80 | ₹3,020.80 | 0 |
| `redistribution_only` (OR-Tools) | 82.05% | 538 | 78 | 170 | 153 | ₹717.60 | ₹2,077.60 | 0 |
| `procurement_only` | 94.49% | 165 | 23 | 311 | 0 | ₹0.00 | ₹8,340.08 | 0 |
| `combined` | **97.80%** | **66** | **10** | **170** | **153** | ₹717.60 | ₹6,683.89 | **0** |
| `equity_combined` | 93.89% | 183 | 25 | 304 | 7 | ₹528.80 | ₹7,567.09 | 0 |

## 3. Network-Wide ExpiryShield Potential (`30 Days`)
- **Baseline Predicted Wastage**: `2,327` units (`₹45,885.00`)
- **Projected net expiry reduction**: `822` units (`₹18,246.00`, **`35.32%`** reduction)
- **Post-Rescue Residual Wastage**: `1,505` units

The projection reserves donor stock, shares route capacity and receiving demand across lots, then replays first-expiry-first-out consumption with scheduled arrivals. All quantities and costs use the synthetic opening snapshot.
