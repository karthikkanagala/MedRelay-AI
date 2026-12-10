from __future__ import annotations

import datetime as dt
import json
import math
import uuid
from typing import Any, Dict, List, Tuple

import numpy as np
from sqlalchemy import delete, desc, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import (
    DemandForecast,
    EmergencyReserve,
    Facility,
    InventoryBatch,
    Medicine,
    PurchaseOrder,
    ScenarioPreset,
    SimulationRun,
    Supplier,
    SupplierMedicine,
)
from backend.app.services.auth import record_audit
from backend.app.services.procurement import generate_procurement_recommendations, predict_supplier_lead_times
from backend.app.services.redistribution import optimize_redistribution_for_medicine


def _simulate_strategy_network(
    *,
    strategy: str,
    as_of: dt.date,
    horizon_days: int,
    seed: int,
    facilities: Dict[str, Facility],
    medicines: Dict[str, Medicine],
    init_batches: List[InventoryBatch],
    forecasts: Dict[Tuple[str, str], DemandForecast],
    reserves: Dict[Tuple[str, str], int],
    incoming_pos: List[PurchaseOrder],
    transfers: List[Dict[str, Any]],
    new_pos: List[Dict[str, Any]],
    demand_increase_pct: int = 0,
    target_facility_id: str | None = None,
    target_medicine_id: str | None = None,
    supplier_delay_days: int = 0,
    recalled_batch_ids: set[str] | None = None,
) -> Dict[str, Any]:
    """Isolated virtual network simulation using identical demand draws for fair strategy comparison."""
    rng = np.random.default_rng(seed)
    recalled = recalled_batch_ids or set()

    med_ids = [target_medicine_id] if target_medicine_id else sorted(medicines.keys())
    fac_ids = sorted(facilities.keys())

    # Pre-generate identical demand tensor (fac, med, day) across all strategies for same seed
    demand_draws: Dict[Tuple[str, str], np.ndarray] = {}
    for fid in fac_ids:
        for mid in med_ids:
            fc = forecasts.get((fid, mid))
            mean_d = fc.mean_daily_demand if fc else 1.0
            std_d = fc.std_daily_demand if fc else 0.3
            if demand_increase_pct and (target_facility_id is None or fid == target_facility_id):
                mean_d = mean_d * (1.0 + demand_increase_pct / 100.0)
            draws = np.maximum(0, np.rint(rng.normal(mean_d, std_d, size=horizon_days))).astype(int)
            demand_draws[(fid, mid)] = draws

    # Virtual pools per (fid, mid): list of [expiry_date, qty, batch_id]
    pools: Dict[Tuple[str, str], List[List[Any]]] = {(f, m): [] for f in fac_ids for m in med_ids}
    batch_lookup: Dict[str, Dict[str, Any]] = {}
    for b in init_batches:
        if b.medicine_id not in med_ids:
            continue
        if b.batch_id in recalled or b.quality_status != "usable" or b.expiry_date <= as_of:
            continue
        avail = b.quantity - b.reserved_quantity
        if avail > 0:
            pools[(b.facility_id, b.medicine_id)].append([b.expiry_date, avail, b.batch_id])
            batch_lookup[b.batch_id] = {"facility_id": b.facility_id, "medicine_id": b.medicine_id, "expiry_date": b.expiry_date}

    for k in pools:
        pools[k].sort(key=lambda x: x[0])

    # Apply strategy actions in virtual copy
    transport_cost = 0.0
    procurement_cost = 0.0
    transferred_batches: List[Dict[str, Any]] = []
    donor_violations = 0

    if strategy in ("redistribution_only", "combined"):
        for tr in transfers:
            if tr["medicine_id"] not in med_ids:
                continue
            src = tr["from_facility_id"]
            dst = tr["to_facility_id"]
            mid = tr["medicine_id"]
            transit_days = max(1, math.ceil(tr.get("travel_hours", 2.0) / 24.0))
            arrival_date = as_of + dt.timedelta(days=transit_days)
            transport_cost += float(tr.get("transfer_cost_inr", 0.0))

            for it in tr.get("items", []):
                bid = it["batch_id"]
                qty = int(it["quantity"])
                # Remove from donor pool
                src_pool = pools[(src, mid)]
                taken = 0
                for p in src_pool:
                    if p[2] == bid and p[1] > 0:
                        t = min(p[1], qty)
                        p[1] -= t
                        taken += t
                        break
                if taken > 0:
                    exp_d = dt.date.fromisoformat(it["expiry_date"])
                    # Schedule arrival on arrival_date
                    transferred_batches.append(
                        {
                            "arrival_day": transit_days,
                            "facility_id": dst,
                            "medicine_id": mid,
                            "expiry_date": exp_d,
                            "qty": taken,
                            "batch_id": f"TRF-{bid}",
                            "was_near_expiry": (exp_d - as_of).days <= 30,
                        }
                    )

    # Scheduled POs (existing confirmed POs + optional new procurement POs)
    po_arrivals: Dict[Tuple[int, str, str], int] = {}
    for po in incoming_pos:
        if po.medicine_id not in med_ids:
            continue
        # Apply supplier delay override
        delay = supplier_delay_days if (target_facility_id is None or po.facility_id == target_facility_id) else 0
        arr_day = (po.expected_arrival_date + dt.timedelta(days=delay) - as_of).days
        if 0 <= arr_day < horizon_days:
            key = (arr_day, po.facility_id, po.medicine_id)
            po_arrivals[key] = po_arrivals.get(key, 0) + po.quantity

    if strategy in ("procurement_only", "combined"):
        for npo in new_pos:
            if npo["medicine_id"] not in med_ids:
                continue
            qty = npo["proc_only_qty"] if strategy == "procurement_only" else npo["combined_qty"]
            if qty <= 0:
                continue
            procurement_cost += qty * npo["unit_price_inr"]
            arr_day = int(math.ceil(npo["predicted_lead_days"])) + supplier_delay_days
            if 0 <= arr_day < horizon_days:
                key = (arr_day, npo["facility_id"], npo["medicine_id"])
                po_arrivals[key] = po_arrivals.get(key, 0) + qty

    total_requested = 0
    total_dispensed = 0
    total_unmet = 0
    stockout_fm_days = 0
    expired_units = 0
    expiry_loss_inr = 0.0
    rescued_consumed_units = 0
    daily_timeline: List[Dict[str, Any]] = []

    donor_facilities = {tr["from_facility_id"] for tr in transfers} if strategy in ("redistribution_only", "combined") else set()
    donor_horizon_cap = settings.donor_protection_days

    for d in range(horizon_days):
        cur_date = as_of + dt.timedelta(days=d)
        # Deliver arriving transfers
        for tb in transferred_batches:
            if tb["arrival_day"] == d:
                pools[(tb["facility_id"], tb["medicine_id"])].append(
                    [tb["expiry_date"], tb["qty"], tb["batch_id"], tb["was_near_expiry"]]
                )
                pools[(tb["facility_id"], tb["medicine_id"])].sort(key=lambda x: x[0])

        # Deliver arriving POs
        for fid in fac_ids:
            for mid in med_ids:
                add_q = po_arrivals.get((d, fid, mid), 0)
                if add_q > 0:
                    pools[(fid, mid)].append([cur_date + dt.timedelta(days=180), add_q, f"PO-{d}", False])
                    pools[(fid, mid)].sort(key=lambda x: x[0])

        day_stock = 0
        day_unmet = 0
        day_expired = 0

        for fid in fac_ids:
            for mid in med_ids:
                med = medicines[mid]
                pool = pools[(fid, mid)]
                # Expire batches
                for p in pool:
                    if p[1] > 0 and p[0] <= cur_date:
                        expired_units += p[1]
                        day_expired += p[1]
                        expiry_loss_inr += p[1] * med.unit_cost_inr
                        p[1] = 0

                need = int(demand_draws[(fid, mid)][d])
                total_requested += need
                rem_need = need
                for p in pool:
                    if rem_need <= 0:
                        break
                    if p[1] > 0:
                        take = min(p[1], rem_need)
                        p[1] -= take
                        rem_need -= take
                        total_dispensed += take
                        if len(p) >= 4 and p[3] is True:
                            rescued_consumed_units += take

                if rem_need > 0:
                    total_unmet += rem_need
                    day_unmet += rem_need
                    stockout_fm_days += 1

                end_q = sum(p[1] for p in pool if p[1] > 0)
                day_stock += end_q

                # Check donor reserve compliance within protection horizon
                if d < donor_horizon_cap and fid in donor_facilities and end_q < reserves.get((fid, mid), 0):
                    donor_violations += 1

        daily_timeline.append(
            {
                "day": d + 1,
                "date": cur_date.isoformat(),
                "total_stock": day_stock,
                "unmet_units": day_unmet,
                "expired_units": day_expired,
            }
        )

    fulfilment_rate = round((total_dispensed / total_requested) * 100.0, 2) if total_requested > 0 else 100.0
    total_cost = round(procurement_cost + transport_cost + expiry_loss_inr, 2)

    return {
        "strategy": strategy,
        "total_requested_units": total_requested,
        "total_dispensed_units": total_dispensed,
        "unmet_medicine_units": total_unmet,
        "demand_fulfilment_rate_pct": fulfilment_rate,
        "stockout_facility_medicine_days": stockout_fm_days,
        "expired_medicine_units": expired_units,
        "medicine_units_rescued": rescued_consumed_units,
        "procurement_cost_inr": round(procurement_cost, 2),
        "transportation_cost_inr": round(transport_cost, 2),
        "expiry_loss_inr": round(expiry_loss_inr, 2),
        "total_cost_inr": total_cost,
        "donor_safety_violations": donor_violations,
        "daily_timeline": daily_timeline,
    }


def run_digital_twin_simulation(
    db: Session,
    *,
    scenario_id: str | None = None,
    medicine_id: str | None = "M001",
    facility_id: str | None = None,
    horizon_days: int = 30,
    supplier_delay_days: int = 0,
    demand_increase_pct: int = 0,
    closed_route_id: str | None = None,
    recalled_batch_id: str | None = None,
    seed: int = 20261208,
    actor: str = "system",
    persist_run: bool = True,
) -> Dict[str, Any]:
    """F041, F044, F048, F091-F097: Run isolated virtual CrisisTwin comparison across 4 strategies."""
    as_of = settings.sim_date

    # Apply scenario preset if requested
    if scenario_id:
        sc = db.get(ScenarioPreset, scenario_id)
        if sc:
            if sc.facility_id:
                facility_id = sc.facility_id
            if sc.medicine_id:
                medicine_id = sc.medicine_id
            demand_increase_pct = demand_increase_pct or sc.demand_increase_pct
            supplier_delay_days = supplier_delay_days or sc.supplier_delay_days
            if sc.scenario_type == "route_closure" and sc.affected_entity_id:
                closed_route_id = sc.affected_entity_id
            elif sc.scenario_type == "batch_recall" and sc.affected_entity_id:
                recalled_batch_id = sc.affected_entity_id
            elif sc.scenario_type == "combined" and sc.affected_entity_id:
                closed_route_id = sc.affected_entity_id

    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all() if f.active}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    init_batches = db.scalars(select(InventoryBatch)).all()
    forecasts = {
        (f.facility_id, f.medicine_id): f
        for f in db.scalars(
            select(DemandForecast).where(
                DemandForecast.as_of_date == as_of,
                DemandForecast.horizon_days == 14,
            )
        ).all()
    }
    reserves = {
        (r.facility_id, r.medicine_id): r.reserve_qty
        for r in db.scalars(select(EmergencyReserve)).all()
    }
    incoming_pos = db.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.status == "confirmed",
            PurchaseOrder.expected_arrival_date >= as_of,
        )
    ).all()

    meds_scope = [medicine_id] if medicine_id else sorted(medicines.keys())
    closed_set = {closed_route_id} if closed_route_id else set()
    all_transfers: List[Dict[str, Any]] = []
    for mid in meds_scope:
        opt = optimize_redistribution_for_medicine(db, mid, as_of=as_of, persist_proposals=False)
        for tr in opt.get("transfers", []):
            if tr["route_id"] in closed_set:
                continue
            all_transfers.append(tr)

    # Nearest-eligible-donor greedy baseline (same safety reserves & routes, picks closest donor per deficit)
    from backend.app.models import TransportRoute
    from backend.app.services.equity_planb import _solve_policy_cpsat

    routes_by_pair = {(r.from_facility_id, r.to_facility_id): r for r in db.scalars(select(TransportRoute)).all()}
    nearest_transfers: List[Dict[str, Any]] = []
    equity_transfers: List[Dict[str, Any]] = []
    for mid in meds_scope:
        eq_opt = _solve_policy_cpsat(db, mid, "equity_first", as_of=as_of, closed_routes=closed_set)
        for tr in eq_opt.get("transfers", []):
            equity_transfers.append({**tr, "medicine_id": mid, "travel_hours": 2.0})
        # Simple nearest eligible donor greedy baseline respecting same safety limits
        opt_base = optimize_redistribution_for_medicine(db, mid, as_of=as_of, persist_proposals=False)
        profiles = opt_base.get("facility_profiles", {})
        donor_rem = {fid: p["safe_surplus"] for fid, p in profiles.items() if p["safe_surplus"] > 0}
        need_rem = {fid: p["shortfall"] for fid, p in profiles.items() if p["shortfall"] > 0}
        med_obj = medicines[mid]
        for dst, need in sorted(need_rem.items()):
            cand_donors = []
            for src, surp in donor_rem.items():
                r = routes_by_pair.get((src, dst))
                if r and r.route_id not in closed_set and r.available and r.authorized and (not med_obj.cold_chain_required or r.cold_chain_capable):
                    cand_donors.append((r.distance_km, src, r))
            cand_donors.sort()
            for _, src, r in cand_donors:
                if need <= 0:
                    break
                take = min(need, donor_rem[src], r.capacity_units)
                if take <= 0:
                    continue
                src_batches = sorted(
                    [b for b in init_batches if b.facility_id == src and b.medicine_id == mid and b.quality_status == "usable" and b.expiry_date > as_of],
                    key=lambda b: b.expiry_date,
                )
                rem_t = take
                items_n = []
                for sb in src_batches:
                    if rem_t <= 0:
                        break
                    av = max(0, sb.quantity - sb.reserved_quantity)
                    q = min(av, rem_t)
                    if q > 0 and (sb.expiry_date - as_of).days - max(1, math.ceil(r.travel_hours / 24.0)) >= med_obj.demo_min_shelf_life_days:
                        items_n.append({"batch_id": sb.batch_id, "quantity": q, "expiry_date": sb.expiry_date.isoformat()})
                        rem_t -= q
                got = sum(i["quantity"] for i in items_n)
                if got > 0:
                    donor_rem[src] -= got
                    need -= got
                    nearest_transfers.append(
                        {
                            "from_facility_id": src,
                            "to_facility_id": dst,
                            "medicine_id": mid,
                            "route_id": r.route_id,
                            "travel_hours": r.travel_hours,
                            "transfer_cost_inr": r.fixed_trip_cost_inr,
                            "items": items_n,
                        }
                    )

    proc = generate_procurement_recommendations(db, as_of=as_of, medicine_filter=medicine_id, persist=False)
    sup_meds = {(sm.supplier_id, sm.medicine_id): sm.unit_price_inr for sm in db.scalars(select(SupplierMedicine)).all()}
    new_pos = []
    for r in proc["recommendations"]:
        cmp = r["strategy_comparison"]
        new_pos.append(
            {
                "facility_id": r["facility_id"],
                "medicine_id": r["medicine_id"],
                "proc_only_qty": cmp["procurement_only"]["order_qty"],
                "combined_qty": cmp["combined"]["order_qty"],
                "unit_price_inr": sup_meds.get((r["supplier_id"], r["medicine_id"]), medicines[r["medicine_id"]].unit_cost_inr),
                "predicted_lead_days": r["predicted_lead_days"],
            }
        )

    recalled_set = {recalled_batch_id} if recalled_batch_id else set()
    strategies = ["no_action", "nearest_donor", "redistribution_only", "procurement_only", "combined", "equity_combined"]
    results: Dict[str, Any] = {}
    for strat in strategies:
        strat_transfers = (
            nearest_transfers
            if strat == "nearest_donor"
            else equity_transfers
            if strat == "equity_combined"
            else all_transfers
        )
        sim_strat_mode = (
            "redistribution_only"
            if strat == "nearest_donor"
            else "combined"
            if strat == "equity_combined"
            else strat
        )
        results[strat] = _simulate_strategy_network(
            strategy=sim_strat_mode,
            as_of=as_of,
            horizon_days=horizon_days,
            seed=seed,
            facilities=facilities,
            medicines=medicines,
            init_batches=init_batches,
            forecasts=forecasts,
            reserves=reserves,
            incoming_pos=incoming_pos,
            transfers=strat_transfers,
            new_pos=new_pos,
            demand_increase_pct=demand_increase_pct,
            target_facility_id=facility_id,
            target_medicine_id=medicine_id,
            supplier_delay_days=supplier_delay_days,
            recalled_batch_ids=recalled_set,
        )
        results[strat]["strategy"] = strat

    base = results["no_action"]
    comb = results["combined"]
    # F049: Transparent Network Resilience Score (0-100)
    total_fm_days = max(1, horizon_days * len(facilities) * len(meds_scope))
    shortage_free_pct = max(0.0, 100.0 * (1.0 - comb["stockout_facility_medicine_days"] / total_fm_days))
    recovery_ratio = (
        ((base["unmet_medicine_units"] - comb["unmet_medicine_units"]) / base["unmet_medicine_units"]) * 100.0
        if base["unmet_medicine_units"] > 0
        else 100.0
    )
    resilience_score = round(
        0.5 * comb["demand_fulfilment_rate_pct"] + 0.3 * shortage_free_pct + 0.2 * max(0.0, min(100.0, recovery_ratio)),
        2,
    )

    impact_summary = {
        "unmet_units_reduced": base["unmet_medicine_units"] - comb["unmet_medicine_units"],
        "availability_index_before_pct": base["demand_fulfilment_rate_pct"],
        "availability_index_after_pct": comb["demand_fulfilment_rate_pct"],
        "stockout_days_prevented": base["stockout_facility_medicine_days"] - comb["stockout_facility_medicine_days"],
        "expired_units_reduced": base["expired_medicine_units"] - comb["expired_medicine_units"],
        "medicine_units_rescued": comb["medicine_units_rescued"],
        "cost_of_inaction_expiry_inr": base["expiry_loss_inr"],
        "combined_total_cost_inr": comb["total_cost_inr"],
        "net_cost_difference_inr": round(base["total_cost_inr"] - comb["total_cost_inr"], 2),
        "donor_safety_violations": comb["donor_safety_violations"],
        "network_resilience_score": resilience_score,
        "resilience_disclaimer": "Transparent simulated resilience index (50% fulfillment + 30% shortage-free days + 20% unmet recovery); NOT an externally validated clinical rating.",
        "disclaimer": "All figures are simulated operational metrics; MedRelay AI never claims lives saved from simulated inventory data.",
    }

    run_id = f"SIM-{uuid.uuid4().hex[:10].upper()}"
    payload = {
        "run_id": run_id,
        "as_of_date": as_of.isoformat(),
        "scenario_id": scenario_id,
        "medicine_id": medicine_id,
        "facility_id": facility_id,
        "horizon_days": horizon_days,
        "supplier_delay_days": supplier_delay_days,
        "demand_increase_pct": demand_increase_pct,
        "closed_route_id": closed_route_id,
        "recalled_batch_id": recalled_batch_id,
        "seed": seed,
        "strategies": results,
        "impact_summary": impact_summary,
    }

    if persist_run:
        db.add(
            SimulationRun(
                run_id=run_id,
                scenario_id=scenario_id,
                seed=seed,
                horizon_days=horizon_days,
                supplier_delay_override=supplier_delay_days,
                demand_increase_pct=demand_increase_pct,
                results_json=json.dumps(payload),
                created_by=actor,
            )
        )
        record_audit(
            db,
            actor=actor,
            role="system",
            action="RUN_DIGITAL_TWIN",
            entity_type="simulation_run",
            entity_id=run_id,
            details={"scenario_id": scenario_id, "medicine_id": medicine_id, "seed": seed},
        )
        # Bound runtime SQLite growth on ephemeral container filesystems (keep newest 50 runs).
        stale_ids = db.scalars(
            select(SimulationRun.run_id).order_by(desc(SimulationRun.created_at)).offset(50)
        ).all()
        if stale_ids:
            db.execute(delete(SimulationRun).where(SimulationRun.run_id.in_(stale_ids)))
        db.commit()

    return payload
