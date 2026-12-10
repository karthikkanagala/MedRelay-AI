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


def _select_best_supplier(
    sm_list: List[SupplierMedicine],
    suppliers: Dict[str, Supplier],
    sup_preds: Dict[str, Dict[str, Any]],
    *,
    med: Medicine,
    days_rem: float,
) -> tuple[SupplierMedicine, Supplier, float] | None:
    candidates = []
    for sm in sm_list:
        sup = suppliers[sm.supplier_id]
        if med.cold_chain_required and not sup.cold_chain_capable:
            continue
        candidates.append((sm, sup, sup_preds[sm.supplier_id]["predicted_lead_days"]))
    if not candidates:
        return None
    urgent = days_rem <= 7.0
    candidates.sort(key=lambda c: (c[2], c[0].unit_price_inr) if urgent else (c[0].unit_price_inr, c[2]))
    return candidates[0]


def _round_moq(qty: int, min_qty: int, cap_units: int) -> int:
    if qty <= 0:
        return 0
    return min(cap_units, max(min_qty, qty))


def _build_facility_procurement_item(
    *,
    fac: Facility,
    med: Medicine,
    sim_date: dt.date,
    planning_horizon_days: int,
    usable: int,
    reserve: int,
    incoming_po: int,
    fc: DemandForecast | None,
    alert: StockoutAlert | None,
    best_sm: SupplierMedicine,
    best_sup: Supplier,
    pred_lead: float,
    transfer_qty: int,
    transfer_cost: float,
) -> Dict[str, Any] | None:
    fid, mid = fac.facility_id, med.medicine_id
    daily_d = fc.mean_daily_demand if fc else 1.0
    safety_stock = alert.adaptive_safety_stock if alert else math.ceil(daily_d * 3)
    days_rem = alert.days_remaining if alert else round(usable / max(0.1, daily_d), 2)

    rop = math.ceil(pred_lead * daily_d + safety_stock)
    inventory_position = usable + incoming_po
    target_30d = math.ceil(daily_d * planning_horizon_days) + safety_stock + reserve
    deficit_no_transfer = max(0, target_30d - inventory_position)
    deficit_after_transfer = max(0, target_30d - (inventory_position + transfer_qty))

    if inventory_position > rop and deficit_no_transfer == 0:
        return None

    cap_units = best_sm.daily_capacity_units * 7
    proc_only_qty = _round_moq(deficit_no_transfer, best_sm.minimum_order_qty, cap_units)
    combined_proc_qty = _round_moq(deficit_after_transfer, best_sm.minimum_order_qty, cap_units)
    proc_only_cost = round(proc_only_qty * best_sm.unit_price_inr, 2)
    combined_cost = round(combined_proc_qty * best_sm.unit_price_inr + transfer_cost, 2)
    can_arrive_in_time = pred_lead <= days_rem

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
    timing_msg = (
        f"Procurement from {best_sup.name} takes ~{pred_lead:.1f} days and can arrive before depletion ({days_rem:.1f}d)."
        if can_arrive_in_time
        else (
            f"Procurement from {best_sup.name} takes ~{pred_lead:.1f} days (nominal {best_sup.nominal_lead_days}d + historical delay), "
            f"which CANNOT arrive before projected stockout in {days_rem:.1f} days. Immediate lateral transfer ({transfer_qty} units) is needed to bridge the gap."
        )
    )
    explanation = (
        f"{fac.name} inventory position ({usable} usable + {incoming_po} confirmed PO = {inventory_position}) is at/below "
        f"dynamic ROP ({rop} units). {timing_msg} Strategy={recommended_strategy}."
    )
    rec_qty = combined_proc_qty if recommended_strategy != "transfer_only" else 0
    rec_cost = round(rec_qty * best_sm.unit_price_inr, 2)

    return {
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
        "as_of_date": sim_date,
    }


def _load_usable_batches_and_pos(
    db: Session,
    sim_date: dt.date,
    planning_horizon_days: int,
) -> Tuple[Dict[Tuple[str, str], int], Dict[Tuple[str, str], int]]:
    batches_by_fm: Dict[Tuple[str, str], int] = {}
    for b in db.scalars(select(InventoryBatch)).all():
        if b.quality_status == "usable" and b.expiry_date > sim_date:
            batches_by_fm[(b.facility_id, b.medicine_id)] = batches_by_fm.get((b.facility_id, b.medicine_id), 0) + max(
                0, b.quantity - b.reserved_quantity
            )

    incoming_po_by_fm: Dict[Tuple[str, str], int] = {}
    horizon_cutoff = sim_date + dt.timedelta(days=planning_horizon_days)
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.status == "confirmed")).all():
        if sim_date <= po.expected_arrival_date <= horizon_cutoff:
            incoming_po_by_fm[(po.facility_id, po.medicine_id)] = (
                incoming_po_by_fm.get((po.facility_id, po.medicine_id), 0) + po.quantity
            )
    return batches_by_fm, incoming_po_by_fm


def _compute_transfer_offsets(
    db: Session,
    *,
    meds_to_run: List[str],
    facilities: Dict[str, Facility],
    alerts: Dict[Tuple[str, str], StockoutAlert],
    sim_date: dt.date,
    medicine_filter: str | None,
) -> Dict[Tuple[str, str], Tuple[int, float]]:
    transfer_in_by_fm: Dict[Tuple[str, str], Tuple[int, float]] = {}
    for mid in meds_to_run:
        has_risk = any(
            (a := alerts.get((fid, mid))) is not None and a.severity in ("CRITICAL", "HIGH", "MEDIUM")
            for fid in facilities
        )
        if has_risk or medicine_filter == mid:
            opt = optimize_redistribution_for_medicine(db, mid, as_of=sim_date, persist_proposals=False)
            for tr in opt.get("transfers", []):
                key = (tr["to_facility_id"], mid)
                prev_q, prev_c = transfer_in_by_fm.get(key, (0, 0.0))
                transfer_in_by_fm[key] = (prev_q + tr["quantity"], prev_c + tr["transfer_cost_inr"])
    return transfer_in_by_fm


def _load_procurement_inputs(
    db: Session,
    sim_date: dt.date,
    planning_horizon_days: int,
    medicine_filter: str | None,
) -> Dict[str, Any]:
    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all() if f.active}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    suppliers = {s.supplier_id: s for s in db.scalars(select(Supplier)).all() if s.authorized}
    sm_by_med: Dict[str, List[SupplierMedicine]] = {}
    for sm in db.scalars(select(SupplierMedicine)).all():
        if sm.supplier_id in suppliers:
            sm_by_med.setdefault(sm.medicine_id, []).append(sm)

    reserves = {(r.facility_id, r.medicine_id): r.reserve_qty for r in db.scalars(select(EmergencyReserve)).all()}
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
    batches_by_fm, incoming_po_by_fm = _load_usable_batches_and_pos(db, sim_date, planning_horizon_days)
    meds_to_run = [medicine_filter] if medicine_filter else sorted(medicines.keys())
    transfer_in_by_fm = _compute_transfer_offsets(
        db,
        meds_to_run=meds_to_run,
        facilities=facilities,
        alerts=alerts,
        sim_date=sim_date,
        medicine_filter=medicine_filter,
    )

    return {
        "facilities": facilities,
        "medicines": medicines,
        "suppliers": suppliers,
        "sm_by_med": sm_by_med,
        "reserves": reserves,
        "forecasts": forecasts,
        "alerts": alerts,
        "batches_by_fm": batches_by_fm,
        "incoming_po_by_fm": incoming_po_by_fm,
        "meds_to_run": meds_to_run,
        "transfer_in_by_fm": transfer_in_by_fm,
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
    ctx = _load_procurement_inputs(db, sim_date, planning_horizon_days, medicine_filter)

    if persist:
        stmt = delete(ProcurementRecommendation).where(ProcurementRecommendation.as_of_date == sim_date)
        if medicine_filter:
            stmt = stmt.where(ProcurementRecommendation.medicine_id == medicine_filter)
        db.execute(stmt)

    recommendations: List[Dict[str, Any]] = []
    for fid, fac in sorted(ctx["facilities"].items()):
        for mid in ctx["meds_to_run"]:
            med = ctx["medicines"].get(mid)
            if not med:
                continue
            fc = ctx["forecasts"].get((fid, mid))
            alert = ctx["alerts"].get((fid, mid))
            daily_d = fc.mean_daily_demand if fc else 1.0
            usable = ctx["batches_by_fm"].get((fid, mid), 0)
            days_rem = alert.days_remaining if alert else round(usable / max(0.1, daily_d), 2)
            picked = _select_best_supplier(ctx["sm_by_med"].get(mid, []), ctx["suppliers"], sup_preds, med=med, days_rem=days_rem)
            if picked is None:
                continue
            best_sm, best_sup, pred_lead = picked
            transfer_qty, transfer_cost = ctx["transfer_in_by_fm"].get((fid, mid), (0, 0.0))
            item = _build_facility_procurement_item(
                fac=fac,
                med=med,
                sim_date=sim_date,
                planning_horizon_days=planning_horizon_days,
                usable=usable,
                reserve=ctx["reserves"].get((fid, mid), 0),
                incoming_po=ctx["incoming_po_by_fm"].get((fid, mid), 0),
                fc=fc,
                alert=alert,
                best_sm=best_sm,
                best_sup=best_sup,
                pred_lead=pred_lead,
                transfer_qty=transfer_qty,
                transfer_cost=transfer_cost,
            )
            if item is None:
                continue
            item.pop("as_of_date", None)
            if persist:
                db.add(
                    ProcurementRecommendation(
                        as_of_date=sim_date,
                        facility_id=fid,
                        medicine_id=mid,
                        supplier_id=best_sup.supplier_id,
                        recommended_qty=item["recommended_qty"],
                        reorder_point=item["reorder_point"],
                        predicted_lead_days=pred_lead,
                        estimated_cost_inr=item["estimated_cost_inr"],
                        strategy_comparison_json=json.dumps(item["strategy_comparison"]),
                        can_arrive_in_time=item["can_arrive_in_time"],
                        explanation=item["explanation"],
                    )
                )
            recommendations.append(item)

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


def _compute_supplier_reliability(
    suppliers: Dict[str, Supplier],
    sup_pred_map: Dict[str, Dict[str, Any]],
    delays_by_sup: Dict[str, List[int]],
) -> List[Dict[str, Any]]:
    reliability_scores: List[Dict[str, Any]] = []
    for sid, sup in sorted(suppliers.items()):
        ds = delays_by_sup.get(sid, [])
        on_time = sum(1 for d in ds if d == 0) / len(ds) if ds else 1.0
        mean_delay = float(np.mean(ds)) if ds else 0.0
        p90_delay = float(np.percentile(ds, 90)) if ds else 0.0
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
    return reliability_scores


def _compute_budget_and_pooling(
    recs: List[Dict[str, Any]],
    medicines: Dict[str, Medicine],
    budget: float,
) -> Tuple[float, List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    sorted_recs = sorted(
        recs,
        key=lambda r: (-medicines[r["medicine_id"]].demo_criticality, r["days_remaining"], r["estimated_cost_inr"]),
    )
    running_spend = 0.0
    budget_approved: List[Dict[str, Any]] = []
    budget_deferred: List[Dict[str, Any]] = []
    pooled_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in sorted_recs:
        if r["recommended_qty"] <= 0:
            continue
        if running_spend + r["estimated_cost_inr"] <= budget:
            running_spend += r["estimated_cost_inr"]
            budget_approved.append({**r, "budget_status": "WITHIN_BUDGET"})
        else:
            budget_deferred.append({**r, "budget_status": "DEFERRED_OVER_BUDGET"})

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
    return running_spend, budget_approved, budget_deferred, collaborative_pools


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
    delays_by_sup: Dict[str, List[int]] = {}
    for h in db.scalars(select(SupplierDeliveryHistory)).all():
        delays_by_sup.setdefault(h.supplier_id, []).append(h.delay_days)

    sup_pred_map = base["lead_time_evaluation"]["suppliers"]
    reliability_scores = _compute_supplier_reliability(suppliers, sup_pred_map, delays_by_sup)

    sup_by_med: Dict[str, List[SupplierMedicine]] = {}
    for sm in sup_meds:
        if sm.supplier_id in suppliers and suppliers[sm.supplier_id].authorized:
            sup_by_med.setdefault(sm.medicine_id, []).append(sm)

    target_meds = [m for m in sorted(medicines.keys()) if not medicine_filter or m == medicine_filter]
    dependency_risks = [
        {
            "medicine_id": mid,
            "medicine_name": f"{medicines[mid].generic_name} {medicines[mid].strength}",
            "eligible_supplier_count": len(elig),
            "suppliers": [suppliers[sm.supplier_id].name for sm in elig],
            "risk_level": "HIGH" if len(elig) <= 1 else "MEDIUM",
            "reason": "Cold-chain or specialized formulation restricts eligible authorized suppliers.",
        }
        for mid in target_meds
        if len(elig := sup_by_med.get(mid, [])) <= 2
    ]

    running_spend, budget_approved, budget_deferred, collaborative_pools = _compute_budget_and_pooling(
        base["recommendations"], medicines, budget
    )

    emergency_options: List[Dict[str, Any]] = []
    for mid in target_meds:
        ranked = sorted(
            sup_by_med.get(mid, []),
            key=lambda sm: (sup_pred_map.get(sm.supplier_id, {}).get("predicted_lead_days", 99), sm.unit_price_inr),
        )
        if ranked:
            primary, backups = ranked[0], ranked[1:]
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
