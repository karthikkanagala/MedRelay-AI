# MedRelay AI — Simulated Impact Report (`SC02` M001 Oral Rehydration Salts)

> **Synthetic Data Disclaimer**: All figures below are computed by `scripts/evaluate_project.py` and `backend/app/services/digital_twin.py` on the fixed `2026-12-08` synthetic snapshot (`seed=20261208`, 30-day horizon). MedRelay AI never claims lives saved from simulated inventory data.

## 1. Executive Impact Summary (`SC02` Godavari Supplier Delay — M001 ORS)
- **Medicine Availability Index**: `77.08%` (`no_action`) &rarr; **`97.70%`** (`combined`), preventing **`618`** unmet medicine units
- **Stockout Facility-Medicine Days Prevented**: **`87`** days (`97` &rarr; `10`)
- **Medicine Units Rescued Before Expiry**: **`155`** units (`expired_units_reduced`: `142`)
- **Cost of Inaction (Expiry Loss Only)**: `₹2,464.00`
- **Combined Intervention Total Cost**: `₹6,601.84` (Procurement `₹4,556.24` + Transport `₹717.60` + Expiry Loss `₹1,328.00`)
- **Network Resilience Score (F049)**: **`96.17 / 100`** (50% fulfilment + 30% shortage-free days + 20% unmet recovery; internal simulated metric only)
- **Donor Safety Violations**: **`0`**

## 2. Six-Strategy Baseline Comparison (`M001`, 30 Days, Identical Seed)
| Strategy | Fulfilment % | Unmet Units | Stockout Days | Expired Units | Rescued Units | Transport Cost (₹) | Total Cost (₹) | Donor Violations |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `no_action` | 77.08% | 687 | 97 | 308 | 0 | ₹0.00 | ₹2,464.00 | 0 |
| `nearest_donor` (Baseline) | 80.28% | 591 | 96 | 241 | 90 | ₹1,044.80 | ₹2,972.80 | 0 |
| `redistribution_only` (OR-Tools) | 82.25% | 532 | 74 | 166 | 155 | ₹717.60 | ₹2,045.60 | 0 |
| `procurement_only` | 94.33% | 170 | 24 | 308 | 0 | ₹0.00 | ₹8,281.37 | 0 |
| `combined` | **97.70%** | **69** | **10** | **166** | **155** | ₹717.60 | ₹6,601.84 | **0** |
| `equity_combined` | 93.89% | 183 | 24 | 296 | 12 | ₹528.80 | ₹7,453.04 | 0 |

## 3. Network-Wide ExpiryShield Potential (`30 Days`)
- **Baseline Predicted Wastage**: `2,277` units (`₹45,192.00`)
- **Projected net expiry reduction**: `801` units (`₹17,613.00`, **`35.18%`** reduction)
- **Post-Rescue Residual Wastage**: `1,476` units

The projection reserves donor stock, shares route capacity and receiving demand across lots, then replays first-expiry-first-out consumption with scheduled arrivals. All quantities and costs use the synthetic opening snapshot.
