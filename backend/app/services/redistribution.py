from __future__ import annotations

import datetime as dt
import json
import math
import uuid
from typing import Any, Dict, List, Tuple

from ortools.sat.python import cp_model
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import (
    DemandForecast,
    EmergencyReserve,
    Facility,
    InventoryBatch,
    Medicine,
    PurchaseOrder,
    StockoutAlert,
    TransferItem,
    TransferProposal,
    TransportRoute,
)
from backend.app.services.auth import record_audit
from backend.app.services.safety_validator import verify_transfer_safety


def _compute_safe_surplus_for_facility(
    batches: List[InventoryBatch],
    reserve_qty: int,
    daily_demand: float,
    incoming_pos: List[PurchaseOrder],
    as_of: dt.date,
    protection_days: int = 14,
    demand_buffer_pct: float = 0.15,
) -> Tuple[int, Dict[str, Any]]:
    """F011 & F013: Determine maximum units a facility can donate without breaching emergency reserve or causing secondary shortage."""
    usable_total = sum(max(0, b.quantity - b.reserved_quantity) for b in batches)
    if usable_total <= reserve_qty:
        return 0, {"usable_total": usable_total, "reserve_qty": reserve_qty, "safe_surplus": 0}

    po_by_day: Dict[int, int] = {}
    for po in incoming_pos:
        off = (po.expected_arrival_date - as_of).days
        if 0 <= off < protection_days:
            po_by_day[off] = po_by_day.get(off, 0) + po.quantity

    buffered_daily = daily_demand * (1.0 + demand_buffer_pct)
    lo, hi = 0, usable_total - reserve_qty
    best = 0
    sorted_batches = sorted(batches, key=lambda b: b.expiry_date)

    while lo <= hi:
        mid = (lo + hi) // 2
        rem_to_donate = mid
        sim_pool: List[List[Any]] = []
        for b in sorted_batches:
            avail = max(0, b.quantity - b.reserved_quantity)
            take = min(avail, rem_to_donate)
            rem_to_donate -= take
            left = avail - take
            if left > 0:
                sim_pool.append([b.expiry_date, left])

        safe = True
        carry = 0.0
        for d in range(protection_days):
            cur = as_of + dt.timedelta(days=d)
            if d in po_by_day:
                sim_pool.append([cur + dt.timedelta(days=180), po_by_day[d]])
                sim_pool.sort(key=lambda x: x[0])
            sim_pool = [p for p in sim_pool if p[0] > cur and p[1] > 0]
            carry += buffered_daily
            need = int(math.floor(carry + 1e-9))
            carry -= need
            for p in sim_pool:
                if need <= 0:
                    break
                t = min(p[1], need)
                p[1] -= t
                need -= t
            end_stock = sum(p[1] for p in sim_pool)
            if need > 0 or end_stock < reserve_qty:
                safe = False
                break
        if safe:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1

    return best, {
        "usable_total": usable_total,
        "reserve_qty": reserve_qty,
        "daily_demand": round(daily_demand, 2),
        "protection_days": protection_days,
        "safe_surplus": best,
    }


def optimize_redistribution_for_medicine(
    db: Session,
    medicine_id: str,
    *,
    as_of: dt.date | None = None,
    horizon_days: int = 14,
    actor: str = "system",
    persist_proposals: bool = False,
) -> Dict[str, Any]:
    """F011-F018, F054, F056, F060: Run OR-Tools CP-SAT optimization for a single medicine."""
    sim_date = as_of or settings.sim_date
    med = db.get(Medicine, medicine_id)
    if med is None:
        raise ValueError(f"Unknown medicine_id: {medicine_id}")

    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all() if f.active}
    reserves = {
        r.facility_id: r.reserve_qty
        for r in db.scalars(select(EmergencyReserve).where(EmergencyReserve.medicine_id == medicine_id)).all()
    }
    forecasts = {
        f.facility_id: f
        for f in db.scalars(
            select(DemandForecast).where(
                DemandForecast.as_of_date == sim_date,
                DemandForecast.medicine_id == medicine_id,
                DemandForecast.horizon_days == horizon_days,
            )
        ).all()
    }
    alerts = {
        a.facility_id: a
        for a in db.scalars(
            select(StockoutAlert).where(
                StockoutAlert.as_of_date == sim_date,
                StockoutAlert.medicine_id == medicine_id,
            )
        ).all()
    }
    routes = {
        (r.from_facility_id, r.to_facility_id): r
        for r in db.scalars(select(TransportRoute)).all()
    }
    pos_by_fac: Dict[str, List[PurchaseOrder]] = {}
    for po in db.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.medicine_id == medicine_id,
            PurchaseOrder.status == "confirmed",
            PurchaseOrder.expected_arrival_date >= sim_date,
        )
    ).all():
        pos_by_fac.setdefault(po.facility_id, []).append(po)

    all_batches = db.scalars(
        select(InventoryBatch).where(InventoryBatch.medicine_id == medicine_id)
    ).all()

    batches_by_fac: Dict[str, List[InventoryBatch]] = {}
    excluded_batches: List[Dict[str, Any]] = []
    for b in all_batches:
        avail = b.quantity - b.reserved_quantity
        if b.quality_status != "usable" or b.expiry_date <= sim_date or avail <= 0:
            excluded_batches.append(
                {
                    "batch_id": b.batch_id,
                    "facility_id": b.facility_id,
                    "reason": f"Ineligible (status={b.quality_status}, expiry={b.expiry_date}, unreserved={avail})",
                }
            )
            continue
        stale_days = (sim_date - b.last_verified_date).days
        if settings.stale_policy == "block" and stale_days > settings.stale_inventory_days:
            excluded_batches.append(
                {
                    "batch_id": b.batch_id,
                    "facility_id": b.facility_id,
                    "reason": f"Blocked by stale inventory policy (verified {stale_days}d ago > {settings.stale_inventory_days}d)",
                }
            )
            continue
        batches_by_fac.setdefault(b.facility_id, []).append(b)

    # Calculate each facility's deficit (recipient need) and safe surplus (donor capacity)
    recipient_need: Dict[str, int] = {}
    donor_surplus: Dict[str, int] = {}
    facility_profiles: Dict[str, Dict[str, Any]] = {}
    rejected_donors: List[Dict[str, Any]] = []

    prot_days = max(settings.donor_protection_days, 14)

    for fid, fac in sorted(facilities.items()):
        blist = batches_by_fac.get(fid, [])
        usable = sum(b.quantity - b.reserved_quantity for b in blist)
        reserve = reserves.get(fid, 0)
        fc = forecasts.get(fid)
        daily_d = fc.mean_daily_demand if fc else 1.0
        pos = pos_by_fac.get(fid, [])

        # Calculate need before first PO (or over horizon_days if no PO before horizon)
        next_po_day = min([(po.expected_arrival_date - sim_date).days for po in pos], default=horizon_days)
        eval_days = max(1, min(horizon_days, next_po_day))
        demand_before_po = int(math.ceil(daily_d * eval_days)) + reserve
        # Also include shortfall over full 14d accounting for PO
        po_in_horizon = sum(po.quantity for po in pos if (po.expected_arrival_date - sim_date).days < horizon_days)
        demand_full_h = int(math.ceil(daily_d * horizon_days)) + reserve
        shortfall = max(max(0, demand_before_po - usable), max(0, demand_full_h - usable - po_in_horizon))

        surplus, surp_info = _compute_safe_surplus_for_facility(
            blist, reserve, daily_d, pos, sim_date, protection_days=prot_days
        )
        if shortfall > 0:
            recipient_need[fid] = shortfall
        if surplus > 0:
            donor_surplus[fid] = surplus
        elif usable > 0:
            rejected_donors.append(
                {
                    "facility_id": fid,
                    "facility_name": fac.name,
                    "usable_stock": usable,
                    "reserve_qty": reserve,
                    "daily_demand": round(daily_d, 2),
                    "reason": f"Zero safe surplus: usable stock ({usable}) needed to cover {prot_days}-day demand (~{round(daily_d * prot_days, 1)}) and {reserve}-unit emergency reserve.",
                }
            )
        facility_profiles[fid] = {
            "usable": usable,
            "reserve": reserve,
            "daily_demand": round(daily_d, 2),
            "shortfall": shortfall,
            "safe_surplus": surplus,
            "next_po_days": next_po_day if pos else None,
            **surp_info,
        }

    if not recipient_need or not donor_surplus:
        return {
            "medicine_id": medicine_id,
            "medicine_name": f"{med.generic_name} {med.strength}",
            "as_of_date": sim_date.isoformat(),
            "solver_status": "NO_TRANSFER_NEEDED" if not recipient_need else "NO_SAFE_DONOR",
            "total_need_units": sum(recipient_need.values()),
            "total_allocated_units": 0,
            "remaining_unmet_units": sum(recipient_need.values()),
            "proposals_created": 0,
            "transfers": [],
            "rejected_donors": rejected_donors,
            "excluded_batches": excluded_batches,
            "facility_profiles": facility_profiles,
        }

    # Build OR-Tools CP-SAT model
    model = cp_model.CpModel()
    x: Dict[Tuple[str, str], cp_model.IntVar] = {}  # (batch_id, dest_fid) -> qty
    y: Dict[Tuple[str, str], cp_model.IntVar] = {}  # (src_fid, dest_fid) -> route used binary

    eligible_batch_map: Dict[str, InventoryBatch] = {}
    pair_batches: Dict[Tuple[str, str], List[InventoryBatch]] = {}

    for src_fid, surplus in donor_surplus.items():
        for b in batches_by_fac.get(src_fid, []):
            b_avail = b.quantity - b.reserved_quantity
            if b_avail <= 0:
                continue
            for dst_fid, need in recipient_need.items():
                if dst_fid == src_fid:
                    continue
                route = routes.get((src_fid, dst_fid))
                if not route:
                    continue
                if not route.available or not route.authorized:
                    rejected_donors.append(
                        {
                            "facility_id": src_fid,
                            "target_facility_id": dst_fid,
                            "reason": f"Route {route.route_id} unavailable or unauthorized.",
                        }
                    )
                    continue
                if med.cold_chain_required and not route.cold_chain_capable:
                    rejected_donors.append(
                        {
                            "facility_id": src_fid,
                            "target_facility_id": dst_fid,
                            "reason": f"Route {route.route_id} lacks required cold-chain capability.",
                        }
                    )
                    continue
                transit_days = max(1, math.ceil(route.travel_hours / 24.0))
                rem_shelf = (b.expiry_date - sim_date).days - transit_days
                if rem_shelf < med.demo_min_shelf_life_days:
                    continue

                # Destination consumption capacity before batch expiry (F027)
                dst_daily = facility_profiles[dst_fid]["daily_demand"]
                earlier_at_dst = sum(
                    db_b.quantity - db_b.reserved_quantity
                    for db_b in batches_by_fac.get(dst_fid, [])
                    if db_b.expiry_date <= b.expiry_date
                )
                days_left = max(0, (b.expiry_date - sim_date).days - transit_days)
                max_absorbable = max(0, int(math.floor(dst_daily * days_left)) - earlier_at_dst)
                # Cap upper bound by need, batch avail, donor surplus, route capacity, and destination absorbable before expiry
                ub = min(b_avail, surplus, need, route.capacity_units, max_absorbable)
                if ub <= 0:
                    continue

                eligible_batch_map[b.batch_id] = b
                var = model.NewIntVar(0, ub, f"x_{b.batch_id}_{dst_fid}")
                x[(b.batch_id, dst_fid)] = var
                pair_batches.setdefault((src_fid, dst_fid), []).append(b)

    if not x:
        return {
            "medicine_id": medicine_id,
            "medicine_name": f"{med.generic_name} {med.strength}",
            "as_of_date": sim_date.isoformat(),
            "solver_status": "INFEASIBLE_CONSTRAINTS",
            "total_need_units": sum(recipient_need.values()),
            "total_allocated_units": 0,
            "remaining_unmet_units": sum(recipient_need.values()),
            "proposals_created": 0,
            "transfers": [],
            "rejected_donors": rejected_donors,
            "excluded_batches": excluded_batches,
            "facility_profiles": facility_profiles,
        }

    # Constraint 1: Batch availability
    for bid, b in eligible_batch_map.items():
        vars_for_b = [var for (b_id, _), var in x.items() if b_id == bid]
        if vars_for_b:
            model.Add(sum(vars_for_b) <= (b.quantity - b.reserved_quantity))

    # Constraint 2: Donor safe surplus (RippleGuard)
    for src_fid, surplus in donor_surplus.items():
        vars_from_src = [var for (bid, _), var in x.items() if eligible_batch_map[bid].facility_id == src_fid]
        if vars_from_src:
            model.Add(sum(vars_from_src) <= surplus)

    # Constraint 3: Recipient need cap (never over-ship beyond deficit)
    for dst_fid, need in recipient_need.items():
        vars_to_dst = [var for (_, d_fid), var in x.items() if d_fid == dst_fid]
        if vars_to_dst:
            model.Add(sum(vars_to_dst) <= need)

    # Constraint 4: Route capacity and binary trip activation
    for (src_fid, dst_fid), blist in pair_batches.items():
        route = routes[(src_fid, dst_fid)]
        yv = model.NewBoolVar(f"y_{src_fid}_{dst_fid}")
        y[(src_fid, dst_fid)] = yv
        flow = sum(x[(b.batch_id, dst_fid)] for b in blist)
        model.Add(flow <= route.capacity_units * yv)
        model.Add(flow >= yv)

    # Objective: Maximize unmet-demand reduction + expiry rescue bonus - scaled transport cost
    obj_terms = []
    for (bid, dst_fid), var in x.items():
        b = eligible_batch_map[bid]
        days_to_exp = (b.expiry_date - sim_date).days
        alert = alerts.get(dst_fid)
        crit_weight = 1000 * med.demo_criticality
        if alert and alert.severity == "CRITICAL":
            crit_weight += 500
        elif alert and alert.severity == "HIGH":
            crit_weight += 250
        # Expiry rescue incentive if batch expires within 30 days
        rescue_bonus = 400 if days_to_exp <= 30 else 0
        obj_terms.append((crit_weight + rescue_bonus) * var)

    for (src_fid, dst_fid), yv in y.items():
        route = routes[(src_fid, dst_fid)]
        obj_terms.append(-int(round(route.fixed_trip_cost_inr)) * yv)

    model.Maximize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 20261208
    status_code = solver.Solve(model)
    status_name = solver.StatusName(status_code)

    created_count = 0
    transfers: List[Dict[str, Any]] = []
    total_allocated = 0
    received_by_dst: Dict[str, int] = {k: 0 for k in recipient_need}

    if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for (src_fid, dst_fid), blist in sorted(pair_batches.items()):
            items_out: List[Dict[str, Any]] = []
            for b in sorted(blist, key=lambda item: item.expiry_date):
                qty = int(solver.Value(x[(b.batch_id, dst_fid)]))
                if qty > 0:
                    items_out.append(
                        {
                            "batch_id": b.batch_id,
                            "quantity": qty,
                            "expiry_date": b.expiry_date.isoformat(),
                            "days_to_expiry": (b.expiry_date - sim_date).days,
                        }
                    )
            if not items_out:
                continue
            qty_sum = sum(i["quantity"] for i in items_out)
            total_allocated += qty_sum
            received_by_dst[dst_fid] = received_by_dst.get(dst_fid, 0) + qty_sum
            route = routes[(src_fid, dst_fid)]
            rescue_units = sum(i["quantity"] for i in items_out if i["days_to_expiry"] <= 30)

            safety_report = verify_transfer_safety(
                db,
                from_facility_id=src_fid,
                to_facility_id=dst_fid,
                medicine_id=medicine_id,
                route_id=route.route_id,
                items=items_out,
                as_of=sim_date,
            )

            explanation = {
                "summary": (
                    f"Transfer {qty_sum} units of {med.generic_name} ({med.strength}) from {facilities[src_fid].name} "
                    f"to {facilities[dst_fid].name} via {route.route_id}."
                ),
                "why_recipient_needs": (
                    f"{dst_fid} has {facility_profiles[dst_fid]['usable']} usable units and projected 14-day shortfall of "
                    f"{recipient_need[dst_fid]} units (demand ~{facility_profiles[dst_fid]['daily_demand']}/day)."
                ),
                "why_donor_selected": (
                    f"{src_fid} holds {facility_profiles[src_fid]['usable']} usable units with safe surplus "
                    f"{donor_surplus[src_fid]} units above its {facility_profiles[src_fid]['reserve']}-unit emergency reserve."
                ),
                "expiry_rescue_note": (
                    f"Rescues {rescue_units} near-expiry units expiring within 30 days." if rescue_units > 0 else "Standard non-expiring surplus transfer."
                ),
                "donor_reserve_protected": safety_report["passed"],
                "rejected_or_capped_donors": rejected_donors[:8],
            }

            prop_id = f"TP-{medicine_id}-{src_fid}-{dst_fid}-{sim_date.strftime('%Y%m%d')}"
            if persist_proposals:
                existing = db.get(TransferProposal, prop_id)
                if existing is None:
                    created_count += 1
                    prop = TransferProposal(
                        proposal_id=prop_id,
                        idempotency_key=f"auto-{prop_id}",
                        from_facility_id=src_fid,
                        to_facility_id=dst_fid,
                        medicine_id=medicine_id,
                        route_id=route.route_id,
                        quantity=qty_sum,
                        status="PROPOSED",
                        transfer_cost_inr=route.fixed_trip_cost_inr,
                        expiry_rescue_units=rescue_units,
                        solver_status=status_name,
                        safety_verified=safety_report["passed"],
                        safety_report_json=json.dumps(safety_report),
                        explanation_json=json.dumps(explanation),
                        created_by=actor,
                    )
                    db.add(prop)
                    for it in items_out:
                        db.add(
                            TransferItem(
                                proposal_id=prop_id,
                                batch_id=it["batch_id"],
                                medicine_id=medicine_id,
                                quantity=it["quantity"],
                                expiry_date=dt.date.fromisoformat(it["expiry_date"]),
                            )
                        )
                    record_audit(
                        db,
                        actor=actor,
                        role="system",
                        action="PROPOSE_TRANSFER",
                        entity_type="transfer_proposal",
                        entity_id=prop_id,
                        details={"quantity": qty_sum, "safety_verified": safety_report["passed"]},
                    )

            transfers.append(
                {
                    "proposal_id": prop_id,
                    "from_facility_id": src_fid,
                    "from_facility_name": facilities[src_fid].name,
                    "to_facility_id": dst_fid,
                    "to_facility_name": facilities[dst_fid].name,
                    "medicine_id": medicine_id,
                    "route_id": route.route_id,
                    "quantity": qty_sum,
                    "transfer_cost_inr": route.fixed_trip_cost_inr,
                    "travel_hours": route.travel_hours,
                    "expiry_rescue_units": rescue_units,
                    "items": items_out,
                    "safety_report": safety_report,
                    "explanation": explanation,
                }
            )
        if persist_proposals:
            db.commit()

    # Deduplicate rejected donor messages
    seen_rej = set()
    unique_rejected = []
    for r in rejected_donors:
        key = (r.get("facility_id"), r.get("target_facility_id"), r.get("reason"))
        if key not in seen_rej:
            seen_rej.add(key)
            unique_rejected.append(r)

    total_need = sum(recipient_need.values())
    return {
        "medicine_id": medicine_id,
        "medicine_name": f"{med.generic_name} {med.strength}",
        "as_of_date": sim_date.isoformat(),
        "solver_status": status_name,
        "total_need_units": total_need,
        "total_allocated_units": total_allocated,
        "remaining_unmet_units": max(0, total_need - total_allocated),
        "total_transport_cost_inr": round(sum(t["transfer_cost_inr"] for t in transfers), 2),
        "total_expiry_rescued_units": sum(t["expiry_rescue_units"] for t in transfers),
        "recipient_summary": [
            {
                "facility_id": k,
                "need_units": v,
                "allocated_units": received_by_dst.get(k, 0),
                "remaining_unmet": max(0, v - received_by_dst.get(k, 0)),
            }
            for k, v in sorted(recipient_need.items())
        ],
        "proposals_created": created_count,
        "transfers": transfers,
        "rejected_donors": unique_rejected[:20],
        "excluded_batches": excluded_batches[:20],
        "facility_profiles": facility_profiles,
    }
