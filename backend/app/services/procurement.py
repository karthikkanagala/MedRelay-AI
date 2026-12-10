from __future__ import annotations

import datetime as dt
import json
import math
from typing import Any, Dict, List, Tuple

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import (
    DemandForecast,
    EmergencyReserve,
    Facility,
    InventoryBatch,
    Medicine,
    ProcurementRecommendation,
    PurchaseOrder,
    StockoutAlert,
    Supplier,
    SupplierDeliveryHistory,
    SupplierMedicine,
)
from backend.app.services.redistribution import optimize_redistribution_for_medicine


def predict_supplier_lead_times(db: Session) -> Dict[str, Any]:
    """F035: Chronological evaluation and prediction of supplier lead times from delivery history."""
    suppliers = {s.supplier_id: s for s in db.scalars(select(Supplier)).all()}
    rows = db.scalars(
        select(SupplierDeliveryHistory).order_by(SupplierDeliveryHistory.order_date)
    ).all()

    by_sup: Dict[str, List[SupplierDeliveryHistory]] = {}
    for r in rows:
        by_sup.setdefault(r.supplier_id, []).append(r)

    predictions: Dict[str, Dict[str, Any]] = {}
    all_errors: List[float] = []
    naive_errors: List[float] = []

    for sid, sup in sorted(suppliers.items()):
        hist = by_sup.get(sid, [])
        if len(hist) < 4:
            predictions[sid] = {
                "supplier_id": sid,
                "name": sup.name,
                "nominal_lead_days": sup.nominal_lead_days,
                "predicted_delay_days": 0.0,
                "predicted_lead_days": float(sup.nominal_lead_days),
                "historical_on_time_rate": 1.0,
                "val_mae_days": 0.0,
            }
            continue

        split_idx = int(len(hist) * 0.7)
        train_h = hist[:split_idx]
        test_h = hist[split_idx:]

        train_delays = [h.delay_days for h in train_h]
        # Exponentially weighted moving average + recent bias
        weights = np.linspace(0.5, 1.5, len(train_delays))
        pred_delay_train = float(np.average(train_delays, weights=weights))

        for h in test_h:
            all_errors.append(abs(h.delay_days - pred_delay_train))
            naive_errors.append(abs(h.delay_days - 0.0))

        full_delays = [h.delay_days for h in hist]
        full_weights = np.linspace(0.5, 1.5, len(full_delays))
        pred_delay = round(float(np.average(full_delays, weights=full_weights)), 2)
        on_time = round(sum(1 for d in full_delays if d == 0) / len(full_delays), 3)

        predictions[sid] = {
            "supplier_id": sid,
            "name": sup.name,
            "nominal_lead_days": sup.nominal_lead_days,
            "predicted_delay_days": pred_delay,
            "predicted_lead_days": round(sup.nominal_lead_days + pred_delay, 2),
            "p90_delay_days": int(np.percentile(full_delays, 90)),
            "historical_on_time_rate": on_time,
            "observations": len(hist),
        }

    return {
        "suppliers": predictions,
        "chronological_test_mae_days": round(float(np.mean(all_errors)), 3) if all_errors else 0.0,
        "nominal_baseline_mae_days": round(float(np.mean(naive_errors)), 3) if naive_errors else 0.0,
    }


def generate_procurement_recommendations(
    db: Session,
    *,
    as_of: dt.date | None = None,
    planning_horizon_days: int = 30,
    medicine_filter: str | None = None,
    persist: bool = True,
) -> Dict[str, Any]:
    """F031, F032, F037: Compute dynamic ROP, compare transfer vs procurement vs combined, and generate recommendations."""
    sim_date = as_of or settings.sim_date
    lead_info = predict_supplier_lead_times(db)
    sup_preds = lead_info["suppliers"]

    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all() if f.active}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    suppliers = {s.supplier_id: s for s in db.scalars(select(Supplier)).all() if s.authorized}
    sup_meds = db.scalars(select(SupplierMedicine)).all()
    sm_by_med: Dict[str, List[SupplierMedicine]] = {}
    for sm in sup_meds:
        if sm.supplier_id in suppliers:
            sm_by_med.setdefault(sm.medicine_id, []).append(sm)

    reserves = {
        (r.facility_id, r.medicine_id): r.reserve_qty
        for r in db.scalars(select(EmergencyReserve)).all()
    }
    forecasts = {
        (f.facility_id, f.medicine_id): f
        for f in db.scalars(
            select(DemandForecast).where(
                DemandForecast.as_of_date == sim_date,
                DemandForecast.horizon_days == planning_horizon_days,
            )
        ).all()
    }
    alerts = {
        (a.facility_id, a.medicine_id): a
        for a in db.scalars(select(StockoutAlert).where(StockoutAlert.as_of_date == sim_date)).all()
    }
    batches_by_fm: Dict[Tuple[str, str], int] = {}
    for b in db.scalars(select(InventoryBatch)).all():
        if b.quality_status == "usable" and b.expiry_date > sim_date:
            batches_by_fm[(b.facility_id, b.medicine_id)] = batches_by_fm.get((b.facility_id, b.medicine_id), 0) + max(
                0, b.quantity - b.reserved_quantity
            )

    incoming_po_by_fm: Dict[Tuple[str, str], int] = {}
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.status == "confirmed")).all():
        if sim_date <= po.expected_arrival_date <= sim_date + dt.timedelta(days=planning_horizon_days):
            incoming_po_by_fm[(po.facility_id, po.medicine_id)] = (
                incoming_po_by_fm.get((po.facility_id, po.medicine_id), 0) + po.quantity
            )

    # Pre-compute redistribution transfer offsets per medicine where alerts are CRITICAL/HIGH or filtered
    meds_to_run = [medicine_filter] if medicine_filter else sorted(medicines.keys())
    transfer_in_by_fm: Dict[Tuple[str, str], Tuple[int, float]] = {}
    for mid in meds_to_run:
        has_risk = any(
            alerts.get((fid, mid)) and alerts[(fid, mid)].severity in ("CRITICAL", "HIGH", "MEDIUM")
            for fid in facilities
        )
        if has_risk or medicine_filter == mid:
            opt = optimize_redistribution_for_medicine(db, mid, as_of=sim_date, persist_proposals=False)
            for tr in opt.get("transfers", []):
                key = (tr["to_facility_id"], mid)
                prev_q, prev_c = transfer_in_by_fm.get(key, (0, 0.0))
                transfer_in_by_fm[key] = (prev_q + tr["quantity"], prev_c + tr["transfer_cost_inr"])

    if persist:
        if medicine_filter:
            db.execute(
                delete(ProcurementRecommendation).where(
                    ProcurementRecommendation.as_of_date == sim_date,
                    ProcurementRecommendation.medicine_id == medicine_filter,
                )
            )
        else:
            db.execute(delete(ProcurementRecommendation).where(ProcurementRecommendation.as_of_date == sim_date))

    recommendations: List[Dict[str, Any]] = []
    for fid, fac in sorted(facilities.items()):
        for mid in meds_to_run:
            med = medicines.get(mid)
            if not med:
                continue
            fc = forecasts.get((fid, mid))
            alert = alerts.get((fid, mid))
            daily_d = fc.mean_daily_demand if fc else 1.0
            usable = batches_by_fm.get((fid, mid), 0)
            reserve = reserves.get((fid, mid), 0)
            incoming_po = incoming_po_by_fm.get((fid, mid), 0)
            safety_stock = alert.adaptive_safety_stock if alert else int(math.ceil(daily_d * 3))
            days_rem = alert.days_remaining if alert else round(usable / max(0.1, daily_d), 2)

            # Pick best eligible supplier balancing lead time & cost
            candidates = []
            for sm in sm_by_med.get(mid, []):
                sup = suppliers[sm.supplier_id]
                if med.cold_chain_required and not sup.cold_chain_capable:
                    continue
                pred_lead = sup_preds[sm.supplier_id]["predicted_lead_days"]
                candidates.append((sm, sup, pred_lead))
            if not candidates:
                continue
            # Prefer fastest supplier if stockout imminent, else lowest total cost
            urgent = days_rem <= 7.0
            candidates.sort(key=lambda c: (c[2], c[0].unit_price_inr) if urgent else (c[0].unit_price_inr, c[2]))
            best_sm, best_sup, pred_lead = candidates[0]

            rop = int(math.ceil(pred_lead * daily_d + safety_stock))
            inventory_position = usable + incoming_po
            transfer_qty, transfer_cost = transfer_in_by_fm.get((fid, mid), (0, 0.0))

            # Net 30-day deficit without transfers vs with transfers
            target_30d = int(math.ceil(daily_d * planning_horizon_days)) + safety_stock + reserve
            deficit_no_transfer = max(0, target_30d - inventory_position)
            deficit_after_transfer = max(0, target_30d - (inventory_position + transfer_qty))

            if inventory_position > rop and deficit_no_transfer == 0:
                continue

            def _round_moq(qty: int, min_qty: int = best_sm.minimum_order_qty, cap_units: int = best_sm.daily_capacity_units * 7) -> int:
                if qty <= 0:
                    return 0
                return min(cap_units, max(min_qty, qty))

            proc_only_qty = _round_moq(deficit_no_transfer)
            combined_proc_qty = _round_moq(deficit_after_transfer)
            proc_only_cost = round(proc_only_qty * best_sm.unit_price_inr, 2)
            combined_cost = round(combined_proc_qty * best_sm.unit_price_inr + transfer_cost, 2)
            can_arrive_in_time = pred_lead <= days_rem

            # Strategy comparison (F037)
            if transfer_qty > 0 and combined_proc_qty > 0:
                recommended_strategy = "combined"
            elif transfer_qty > 0 and combined_proc_qty == 0:
                recommended_strategy = "transfer_only"
            else:
                recommended_strategy = "procurement_only"

            strategy_cmp = {
                "recommended_strategy": recommended_strategy,
                "procurement_only": {
                    "order_qty": proc_only_qty,
                    "estimated_cost_inr": proc_only_cost,
                    "arrives_before_stockout": can_arrive_in_time,
                    "predicted_lead_days": pred_lead,
                },
                "transfer_only": {
                    "transfer_qty": transfer_qty,
                    "estimated_cost_inr": round(transfer_cost, 2),
                    "remaining_30d_deficit": deficit_after_transfer,
                },
                "combined": {
                    "transfer_qty": transfer_qty,
                    "order_qty": combined_proc_qty,
                    "estimated_cost_inr": combined_cost,
                    "net_savings_vs_proc_only_inr": round(proc_only_cost - combined_cost, 2),
                },
            }

            if not can_arrive_in_time:
                timing_msg = (
                    f"Procurement from {best_sup.name} takes ~{pred_lead:.1f} days (nominal {best_sup.nominal_lead_days}d + historical delay), "
                    f"which CANNOT arrive before projected stockout in {days_rem:.1f} days. Immediate lateral transfer ({transfer_qty} units) is needed to bridge the gap."
                )
            else:
                timing_msg = (
                    f"Procurement from {best_sup.name} takes ~{pred_lead:.1f} days and can arrive before depletion ({days_rem:.1f}d)."
                )

            explanation = (
                f"{fac.name} inventory position ({usable} usable + {incoming_po} confirmed PO = {inventory_position}) is at/below "
                f"dynamic ROP ({rop} units). {timing_msg} Strategy={recommended_strategy}."
            )

            rec_qty = combined_proc_qty if recommended_strategy != "transfer_only" else 0
            rec_cost = round(rec_qty * best_sm.unit_price_inr, 2)

            if persist:
                db.add(
                    ProcurementRecommendation(
                        as_of_date=sim_date,
                        facility_id=fid,
                        medicine_id=mid,
                        supplier_id=best_sup.supplier_id,
                        recommended_qty=rec_qty,
                        reorder_point=rop,
                        predicted_lead_days=pred_lead,
                        estimated_cost_inr=rec_cost,
                        strategy_comparison_json=json.dumps(strategy_cmp),
                        can_arrive_in_time=can_arrive_in_time,
                        explanation=explanation,
                    )
                )

            recommendations.append(
                {
                    "facility_id": fid,
                    "facility_name": fac.name,
                    "medicine_id": mid,
                    "medicine_name": f"{med.generic_name} {med.strength}",
                    "usable_stock": usable,
                    "incoming_po_qty": incoming_po,
                    "reorder_point": rop,
                    "days_remaining": days_rem,
                    "supplier_id": best_sup.supplier_id,
                    "supplier_name": best_sup.name,
                    "predicted_lead_days": pred_lead,
                    "recommended_qty": rec_qty,
                    "estimated_cost_inr": rec_cost,
                    "can_arrive_in_time": can_arrive_in_time,
                    "recommended_strategy": recommended_strategy,
                    "strategy_comparison": strategy_cmp,
                    "explanation": explanation,
                }
            )

    if persist:
        db.commit()

    recommendations.sort(key=lambda r: (r["can_arrive_in_time"], r["days_remaining"]))
    return {
        "as_of_date": sim_date.isoformat(),
        "planning_horizon_days": planning_horizon_days,
        "lead_time_evaluation": lead_info,
        "total_recommendations": len(recommendations),
        "total_recommended_spend_inr": round(sum(r["estimated_cost_inr"] for r in recommendations), 2),
        "recommendations": recommendations,
    }


def compute_advanced_procurement_intelligence(
    db: Session,
    *,
    budget_inr: float | None = None,
    medicine_filter: str | None = None,
) -> Dict[str, Any]:
    """F033, F034, F036, F038, F039, F040: Reliability scoring, budget cap, collaborative pooling, single-supplier risk, emergency backups."""
    budget = budget_inr if budget_inr is not None else settings.procurement_budget_inr
    base = generate_procurement_recommendations(db, medicine_filter=medicine_filter, persist=False)

    suppliers = {s.supplier_id: s for s in db.scalars(select(Supplier)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    sup_meds = db.scalars(select(SupplierMedicine)).all()
    hist_rows = db.scalars(select(SupplierDeliveryHistory)).all()

    delays_by_sup: Dict[str, List[int]] = {}
    for h in hist_rows:
        delays_by_sup.setdefault(h.supplier_id, []).append(h.delay_days)

    # F033: Transparent Supplier Reliability Score (0-100)
    reliability_scores: List[Dict[str, Any]] = []
    sup_pred_map = base["lead_time_evaluation"]["suppliers"]
    for sid, sup in sorted(suppliers.items()):
        ds = delays_by_sup.get(sid, [])
        on_time = sum(1 for d in ds if d == 0) / len(ds) if ds else 1.0
        mean_delay = float(np.mean(ds)) if ds else 0.0
        p90_delay = float(np.percentile(ds, 90)) if ds else 0.0
        # Score penalizes late rate and average delay days
        score = round(max(0.0, min(100.0, on_time * 70.0 + max(0.0, 30.0 - mean_delay * 7.0))), 1)
        reliability_scores.append(
            {
                "supplier_id": sid,
                "name": sup.name,
                "nominal_lead_days": sup.nominal_lead_days,
                "predicted_lead_days": sup_pred_map.get(sid, {}).get("predicted_lead_days", sup.nominal_lead_days),
                "on_time_rate_pct": round(on_time * 100.0, 1),
                "mean_delay_days": round(mean_delay, 2),
                "p90_delay_days": round(p90_delay, 1),
                "reliability_score": score,
                "cold_chain_capable": sup.cold_chain_capable,
                "authorized": sup.authorized,
            }
        )

    # F039: Single-supplier dependency risk per medicine
    sup_by_med: Dict[str, List[SupplierMedicine]] = {}
    for sm in sup_meds:
        if sm.supplier_id in suppliers and suppliers[sm.supplier_id].authorized:
            sup_by_med.setdefault(sm.medicine_id, []).append(sm)

    dependency_risks: List[Dict[str, Any]] = []
    for mid, med in sorted(medicines.items()):
        if medicine_filter and mid != medicine_filter:
            continue
        elig = sup_by_med.get(mid, [])
        if len(elig) <= 2:
            dependency_risks.append(
                {
                    "medicine_id": mid,
                    "medicine_name": f"{med.generic_name} {med.strength}",
                    "eligible_supplier_count": len(elig),
                    "suppliers": [suppliers[sm.supplier_id].name for sm in elig],
                    "risk_level": "HIGH" if len(elig) <= 1 else "MEDIUM",
                    "reason": "Cold-chain or specialized formulation restricts eligible authorized suppliers.",
                }
            )

    # F036: Budget-aware prioritization (sort by criticality, urgency, then cost-effectiveness)
    recs = list(base["recommendations"])
    recs.sort(
        key=lambda r: (
            -medicines[r["medicine_id"]].demo_criticality,
            r["days_remaining"],
            r["estimated_cost_inr"],
        )
    )
    running_spend = 0.0
    budget_approved = []
    budget_deferred = []
    for r in recs:
        if r["recommended_qty"] <= 0:
            continue
        if running_spend + r["estimated_cost_inr"] <= budget:
            running_spend += r["estimated_cost_inr"]
            budget_approved.append({**r, "budget_status": "WITHIN_BUDGET"})
        else:
            budget_deferred.append({**r, "budget_status": "DEFERRED_OVER_BUDGET"})

    # F038: Collaborative multi-facility procurement pooling by (medicine_id, supplier_id)
    pooled_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in recs:
        if r["recommended_qty"] <= 0:
            continue
        k = (r["medicine_id"], r["supplier_id"])
        entry = pooled_map.setdefault(
            k,
            {
                "medicine_id": r["medicine_id"],
                "medicine_name": r["medicine_name"],
                "supplier_id": r["supplier_id"],
                "supplier_name": r["supplier_name"],
                "facilities": [],
                "total_pooled_qty": 0,
                "total_cost_inr": 0.0,
            },
        )
        entry["facilities"].append({"facility_id": r["facility_id"], "qty": r["recommended_qty"]})
        entry["total_pooled_qty"] += r["recommended_qty"]
        entry["total_cost_inr"] = round(entry["total_cost_inr"] + r["estimated_cost_inr"], 2)

    collaborative_pools = [p for p in pooled_map.values() if len(p["facilities"]) >= 2]
    collaborative_pools.sort(key=lambda p: -len(p["facilities"]))

    # F040: Emergency backup supplier ranking per medicine
    emergency_options: List[Dict[str, Any]] = []
    for mid in sorted(medicines.keys()):
        if medicine_filter and mid != medicine_filter:
            continue
        elig = sup_by_med.get(mid, [])
        ranked = sorted(
            elig,
            key=lambda sm: (
                sup_pred_map.get(sm.supplier_id, {}).get("predicted_lead_days", 99),
                sm.unit_price_inr,
            ),
        )
        if ranked:
            primary = ranked[0]
            backups = ranked[1:]
            emergency_options.append(
                {
                    "medicine_id": mid,
                    "medicine_name": medicines[mid].generic_name,
                    "primary_supplier": suppliers[primary.supplier_id].name,
                    "primary_lead_days": sup_pred_map.get(primary.supplier_id, {}).get("predicted_lead_days"),
                    "backup_suppliers": [
                        {
                            "supplier_id": b.supplier_id,
                            "name": suppliers[b.supplier_id].name,
                            "predicted_lead_days": sup_pred_map.get(b.supplier_id, {}).get("predicted_lead_days"),
                            "unit_price_inr": b.unit_price_inr,
                            "daily_capacity_units": b.daily_capacity_units,
                        }
                        for b in backups
                    ],
                }
            )

    return {
        **base,
        "budget_inr": budget,
        "budget_allocated_inr": round(running_spend, 2),
        "budget_remaining_inr": round(max(0.0, budget - running_spend), 2),
        "within_budget_count": len(budget_approved),
        "deferred_over_budget_count": len(budget_deferred),
        "budget_prioritized": budget_approved[:40] + budget_deferred[:20],
        "reliability_scores": reliability_scores,
        "dependency_risks": dependency_risks,
        "collaborative_pools": collaborative_pools[:25],
        "emergency_options": emergency_options[:30],
    }
