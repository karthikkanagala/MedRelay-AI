from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Set, Tuple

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
    TransportRoute,
)
from backend.app.services.redistribution import _compute_safe_surplus_for_facility
from backend.app.services.safety_validator import verify_transfer_safety


def _solve_policy_cpsat(
    db: Session,
    medicine_id: str,
    policy: str,
    *,
    as_of: dt.date,
    horizon_days: int = 14,
    excluded_donors: Set[str] | None = None,
    closed_routes: Set[str] | None = None,
    recalled_batches: Set[str] | None = None,
    supplier_delay_days: int = 0,
    unreliable_facilities: Set[str] | None = None,
    time_limit_seconds: float = 5.0,
    relative_gap_limit: float = 0.0,
) -> Dict[str, Any]:
    """Run OR-Tools CP-SAT for a named policy: shortage_first, cost_first, or equity_first."""
    med = db.get(Medicine, medicine_id)
    if not med:
        raise ValueError(f"Unknown medicine_id: {medicine_id}")

    excl_donors = excluded_donors or set()
    excl_routes = closed_routes or set()
    excl_batches = recalled_batches or set()
    unrel_facs = unreliable_facilities or set()

    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all() if f.active}
    reserves = {
        r.facility_id: r.reserve_qty
        for r in db.scalars(select(EmergencyReserve).where(EmergencyReserve.medicine_id == medicine_id)).all()
    }
    forecasts = {
        f.facility_id: f
        for f in db.scalars(
            select(DemandForecast).where(
                DemandForecast.as_of_date == as_of,
                DemandForecast.medicine_id == medicine_id,
                DemandForecast.horizon_days == horizon_days,
            )
        ).all()
    }
    alerts = {
        a.facility_id: a
        for a in db.scalars(
            select(StockoutAlert).where(
                StockoutAlert.as_of_date == as_of,
                StockoutAlert.medicine_id == medicine_id,
            )
        ).all()
    }
    routes = {(r.from_facility_id, r.to_facility_id): r for r in db.scalars(select(TransportRoute)).all()}
    pos_by_fac: Dict[str, List[PurchaseOrder]] = {}
    for po in db.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.medicine_id == medicine_id,
            PurchaseOrder.status == "confirmed",
            PurchaseOrder.expected_arrival_date >= as_of,
        )
    ).all():
        # Shift expected arrival by simulated supplier delay for Plan B
        shifted_po = PurchaseOrder(
            purchase_order_id=po.purchase_order_id,
            facility_id=po.facility_id,
            medicine_id=po.medicine_id,
            supplier_id=po.supplier_id,
            quantity=po.quantity,
            order_date=po.order_date,
            expected_arrival_date=po.expected_arrival_date + dt.timedelta(days=supplier_delay_days),
            status=po.status,
        )
        pos_by_fac.setdefault(po.facility_id, []).append(shifted_po)

    all_batches = db.scalars(select(InventoryBatch).where(InventoryBatch.medicine_id == medicine_id)).all()
    batches_by_fac: Dict[str, List[InventoryBatch]] = {}
    for b in all_batches:
        avail = b.quantity - b.reserved_quantity
        if b.batch_id in excl_batches or b.quality_status != "usable" or b.expiry_date <= as_of or avail <= 0:
            continue
        if settings.stale_policy == "block" and (as_of - b.last_verified_date).days > settings.stale_inventory_days:
            continue
        batches_by_fac.setdefault(b.facility_id, []).append(b)

    recipient_need: Dict[str, int] = {}
    gross_demand: Dict[str, int] = {}
    usable_map: Dict[str, int] = {}
    donor_surplus: Dict[str, int] = {}
    prot_days = max(settings.donor_protection_days, 14)

    for fid, _fac in sorted(facilities.items()):
        blist = batches_by_fac.get(fid, [])
        usable = sum(b.quantity - b.reserved_quantity for b in blist)
        usable_map[fid] = usable
        reserve = reserves.get(fid, 0)
        fc = forecasts.get(fid)
        daily_d = fc.mean_daily_demand if fc else 1.0
        pos = pos_by_fac.get(fid, [])
        next_po_day = min([(po.expected_arrival_date - as_of).days for po in pos], default=horizon_days)
        eval_days = max(1, min(horizon_days, next_po_day))
        demand_before_po = int(math.ceil(daily_d * eval_days)) + reserve
        po_in_h = sum(po.quantity for po in pos if (po.expected_arrival_date - as_of).days < horizon_days)
        demand_full_h = int(math.ceil(daily_d * horizon_days)) + reserve
        gross_demand[fid] = max(1, demand_before_po)
        shortfall = max(0, demand_before_po - usable, demand_full_h - usable - po_in_h)

        surplus, _ = _compute_safe_surplus_for_facility(blist, reserve, daily_d, pos, as_of, protection_days=prot_days)
        if shortfall > 0:
            recipient_need[fid] = shortfall
        if surplus > 0 and fid not in excl_donors and fid not in unrel_facs:
            donor_surplus[fid] = surplus

    model = cp_model.CpModel()
    x: Dict[Tuple[str, str], cp_model.IntVar] = {}
    y: Dict[Tuple[str, str], cp_model.IntVar] = {}
    eligible_batch_map: Dict[str, InventoryBatch] = {}
    pair_batches: Dict[Tuple[str, str], List[InventoryBatch]] = {}

    if recipient_need and donor_surplus:
        for src_fid, surplus in donor_surplus.items():
            for b in batches_by_fac.get(src_fid, []):
                b_avail = b.quantity - b.reserved_quantity
                for dst_fid, need in recipient_need.items():
                    if dst_fid == src_fid:
                        continue
                    route = routes.get((src_fid, dst_fid))
                    if not route or route.route_id in excl_routes or not route.available or not route.authorized:
                        continue
                    if med.cold_chain_required and not route.cold_chain_capable:
                        continue
                    transit_days = max(1, math.ceil(route.travel_hours / 24.0))
                    if (b.expiry_date - as_of).days - transit_days < med.demo_min_shelf_life_days:
                        continue
                    dst_daily = forecasts[dst_fid].mean_daily_demand if dst_fid in forecasts else 1.0
                    earlier = sum(
                        db_b.quantity - db_b.reserved_quantity
                        for db_b in batches_by_fac.get(dst_fid, [])
                        if db_b.expiry_date <= b.expiry_date
                    )
                    days_left = max(0, (b.expiry_date - as_of).days - transit_days)
                    max_abs = max(0, int(math.floor(dst_daily * days_left)) - earlier)
                    ub = min(b_avail, surplus, need, route.capacity_units, max_abs)
                    if ub <= 0:
                        continue
                    eligible_batch_map[b.batch_id] = b
                    x[(b.batch_id, dst_fid)] = model.NewIntVar(0, ub, f"x_{b.batch_id}_{dst_fid}")
                    pair_batches.setdefault((src_fid, dst_fid), []).append(b)

    if not x or not recipient_need:
        return {
            "policy": policy,
            "solver_status": "NO_TRANSFER_NEEDED" if not recipient_need else "INFEASIBLE_OR_NO_DONOR",
            "total_need_units": sum(recipient_need.values()),
            "total_allocated_units": 0,
            "remaining_unmet_units": sum(recipient_need.values()),
            "total_transport_cost_inr": 0.0,
            "estimated_co2_kg": 0.0,
            "worst_facility_fulfilment_pct": 100.0 if not recipient_need else 0.0,
            "fairness_score": 100.0 if not recipient_need else 0.0,
            "transfers": [],
        }

    for bid, b in eligible_batch_map.items():
        model.Add(sum(var for (b_id, _), var in x.items() if b_id == bid) <= (b.quantity - b.reserved_quantity))
    for src_fid, surplus in donor_surplus.items():
        vs = [var for (bid, _), var in x.items() if eligible_batch_map[bid].facility_id == src_fid]
        if vs:
            model.Add(sum(vs) <= surplus)
    for dst_fid, need in recipient_need.items():
        vd = [var for (_, d_fid), var in x.items() if d_fid == dst_fid]
        if vd:
            model.Add(sum(vd) <= need)

    for (src_fid, dst_fid), blist in pair_batches.items():
        route = routes[(src_fid, dst_fid)]
        yv = model.NewBoolVar(f"y_{src_fid}_{dst_fid}")
        y[(src_fid, dst_fid)] = yv
        flow = sum(x[(b.batch_id, dst_fid)] for b in blist)
        model.Add(flow <= route.capacity_units * yv)
        model.Add(flow >= yv)

    obj_terms = []
    if policy == "cost_first":
        # Prioritize minimizing transport cost per unit while fulfilling at least 60% of feasible need (or maximizing net value)
        for (bid, _dst_fid), var in x.items():
            b = eligible_batch_map[bid]
            bonus = 200 if (b.expiry_date - as_of).days <= 30 else 0
            obj_terms.append((120 + bonus) * var)
        for (src_fid, dst_fid), yv in y.items():
            route = routes[(src_fid, dst_fid)]
            obj_terms.append(-int(round(route.fixed_trip_cost_inr * 20)) * yv)
    elif policy == "equity_first":
        # Maximize minimum fulfillment percentage across all needy facilities + rural access weight
        min_fulfill_pct = model.NewIntVar(0, 1000, "min_fulfill_pct")
        for dst_fid in recipient_need:
            vd = [var for (_, d_fid), var in x.items() if d_fid == dst_fid]
            alloc_expr = sum(vd) if vd else 0
            # (usable + alloc) * 1000 / gross_demand >= min_fulfill_pct
            g = gross_demand[dst_fid]
            model.Add((usable_map[dst_fid] + alloc_expr) * 1000 >= min_fulfill_pct * g)
            access_w = facilities[dst_fid].access_difficulty_score
            if vd:
                for var in vd:
                    obj_terms.append((800 + access_w * 8) * var)
        obj_terms.append(2500 * min_fulfill_pct)
        for (src_fid, dst_fid), yv in y.items():
            obj_terms.append(-int(round(routes[(src_fid, dst_fid)].fixed_trip_cost_inr)) * yv)
    else:
        # shortage_first (default)
        for (bid, _dst_fid), var in x.items():
            b = eligible_batch_map[bid]
            alert = alerts.get(dst_fid)
            w = 1000 * med.demo_criticality + (500 if alert and alert.severity == "CRITICAL" else 200)
            if (b.expiry_date - as_of).days <= 30:
                w += 400
            obj_terms.append(w * var)
        for (src_fid, dst_fid), yv in y.items():
            obj_terms.append(-int(round(routes[(src_fid, dst_fid)].fixed_trip_cost_inr)) * yv)

    model.Maximize(sum(obj_terms))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_seconds
    if relative_gap_limit > 0.0:
        solver.parameters.relative_gap_limit = relative_gap_limit
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 20261208
    status_code = solver.Solve(model)
    status_name = solver.StatusName(status_code)

    transfers: List[Dict[str, Any]] = []
    alloc_by_dst: Dict[str, int] = {k: 0 for k in recipient_need}
    total_cost = 0.0
    total_co2 = 0.0
    total_allocated = 0

    if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for (src_fid, dst_fid), blist in sorted(pair_batches.items()):
            items_out = []
            for b in sorted(blist, key=lambda item: item.expiry_date):
                qty = int(solver.Value(x[(b.batch_id, dst_fid)]))
                if qty > 0:
                    items_out.append({"batch_id": b.batch_id, "quantity": qty, "expiry_date": b.expiry_date.isoformat()})
            if not items_out:
                continue
            qty_sum = sum(i["quantity"] for i in items_out)
            route = routes[(src_fid, dst_fid)]
            safety = verify_transfer_safety(
                db,
                from_facility_id=src_fid,
                to_facility_id=dst_fid,
                medicine_id=medicine_id,
                route_id=route.route_id,
                items=items_out,
                as_of=as_of,
            )
            total_allocated += qty_sum
            alloc_by_dst[dst_fid] = alloc_by_dst.get(dst_fid, 0) + qty_sum
            total_cost += route.fixed_trip_cost_inr
            total_co2 += route.distance_km * settings.co2_kg_per_km
            transfers.append(
                {
                    "from_facility_id": src_fid,
                    "from_facility_name": facilities[src_fid].name,
                    "to_facility_id": dst_fid,
                    "to_facility_name": facilities[dst_fid].name,
                    "route_id": route.route_id,
                    "quantity": qty_sum,
                    "distance_km": route.distance_km,
                    "transfer_cost_inr": route.fixed_trip_cost_inr,
                    "estimated_co2_kg": round(route.distance_km * settings.co2_kg_per_km, 2),
                    "safety_passed": safety["passed"],
                    "items": items_out,
                }
            )

    # Calculate fairness metrics across needy facilities
    fulfilment_rates = []
    rural_rates = []
    urban_rates = []
    for dst_fid in recipient_need:
        rate = min(100.0, ((usable_map[dst_fid] + alloc_by_dst.get(dst_fid, 0)) / gross_demand[dst_fid]) * 100.0)
        fulfilment_rates.append(rate)
        if facilities[dst_fid].area_type == "rural":
            rural_rates.append(rate)
        else:
            urban_rates.append(rate)

    worst_pct = round(min(fulfilment_rates), 2) if fulfilment_rates else 100.0
    max_pct = round(max(fulfilment_rates), 2) if fulfilment_rates else 100.0
    disparity = round(max_pct - worst_pct, 2)
    fairness_score = round(max(0.0, 100.0 - disparity), 2)

    return {
        "policy": policy,
        "solver_status": status_name,
        "total_need_units": sum(recipient_need.values()),
        "total_allocated_units": total_allocated,
        "remaining_unmet_units": max(0, sum(recipient_need.values()) - total_allocated),
        "total_transport_cost_inr": round(total_cost, 2),
        "estimated_co2_kg": round(total_co2, 2),
        "co2_disclaimer": f"Estimated at configurable {settings.co2_kg_per_km} kg CO2/km; not measured tailpipe emissions.",
        "worst_facility_fulfilment_pct": worst_pct,
        "rural_mean_fulfilment_pct": round(sum(rural_rates) / len(rural_rates), 2) if rural_rates else None,
        "fairness_score": fairness_score,
        "per_recipient": [
            {
                "facility_id": fid,
                "facility_name": facilities[fid].name,
                "area_type": facilities[fid].area_type,
                "access_difficulty_score": facilities[fid].access_difficulty_score,
                "need_units": recipient_need[fid],
                "allocated_units": alloc_by_dst.get(fid, 0),
                "post_transfer_fulfilment_pct": round(
                    min(100.0, ((usable_map[fid] + alloc_by_dst.get(fid, 0)) / gross_demand[fid]) * 100.0), 2
                ),
            }
            for fid in sorted(recipient_need)
        ],
        "transfers": transfers,
    }


def compare_equity_policies(db: Session, medicine_id: str = "M001") -> Dict[str, Any]:
    """F017, F093, F094, F096: Compare shortage-first, cost-first, and equity-first policies side by side."""
    as_of = settings.sim_date
    policies = {}
    for p in ("shortage_first", "cost_first", "equity_first"):
        policies[p] = _solve_policy_cpsat(db, medicine_id, p, as_of=as_of)

    return {
        "as_of_date": as_of.isoformat(),
        "medicine_id": medicine_id,
        "policies": policies,
    }


def generate_proactive_repositioning(db: Session, *, horizon_days: int = 10) -> Dict[str, Any]:
    """F019: Identify facilities approaching pre-stockout warning and suggest proactive transfers."""
    as_of = settings.sim_date
    alerts = db.scalars(
        select(StockoutAlert).where(
            StockoutAlert.as_of_date == as_of,
            StockoutAlert.usable_stock > 0,
            StockoutAlert.days_remaining >= 3.5,
            StockoutAlert.days_remaining <= float(horizon_days),
        )
    ).all()
    facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}

    proactive_candidates = []
    opt_by_med: Dict[str, Dict[str, Any]] = {}
    for a in sorted(alerts, key=lambda x: (x.days_remaining, x.facility_id, x.medicine_id))[:15]:
        med = medicines[a.medicine_id]
        if a.medicine_id not in opt_by_med:
            opt_by_med[a.medicine_id] = _solve_policy_cpsat(
                db,
                a.medicine_id,
                "equity_first",
                as_of=as_of,
                time_limit_seconds=0.6,
                relative_gap_limit=0.02,
            )
        opt = opt_by_med[a.medicine_id]
        plan = [t for t in opt["transfers"] if t["to_facility_id"] == a.facility_id]
        donor_status = "TRANSFER_RECOMMENDED" if plan else "NO_ELIGIBLE_DONOR"
        no_donor_reason = (
            None
            if plan
            else (
                "No donor facility holds safe post-reserve surplus with an eligible unexpired batch and authorized route."
            )
        )
        proactive_candidates.append(
            {
                "facility_id": a.facility_id,
                "facility_name": facilities.get(a.facility_id, a.facility_id),
                "medicine_id": a.medicine_id,
                "medicine_name": f"{med.generic_name} {med.strength}",
                "days_remaining": a.days_remaining,
                "usable_stock": a.usable_stock,
                "is_pre_stockout": a.usable_stock > 0,
                "adaptive_safety_stock": a.adaptive_safety_stock,
                "solver_status": opt["solver_status"],
                "donor_status": donor_status,
                "no_eligible_donor_reason": no_donor_reason,
                "requires_human_approval": True,
                "proactive_transfers": plan,
            }
        )
    return {
        "as_of_date": as_of.isoformat(),
        "horizon_days": horizon_days,
        "requires_human_approval": True,
        "inventory_mutated": False,
        "candidates": proactive_candidates,
    }


def generate_plan_b(
    db: Session,
    *,
    medicine_id: str = "M001",
    policy: str = "equity_first",
    declined_donors: List[str] | None = None,
    closed_routes: List[str] | None = None,
    recalled_batches: List[str] | None = None,
    supplier_delay_days: int = 0,
    unreliable_facilities: List[str] | None = None,
) -> Dict[str, Any]:
    """F020: Plan B Engine — regenerate feasible alternative plans under donor refusal, route closure, recall, or delay."""
    as_of = settings.sim_date
    plan_a = _solve_policy_cpsat(db, medicine_id, policy, as_of=as_of)
    plan_b = _solve_policy_cpsat(
        db,
        medicine_id,
        policy,
        as_of=as_of,
        excluded_donors=set(declined_donors or []),
        closed_routes=set(closed_routes or []),
        recalled_batches=set(recalled_batches or []),
        supplier_delay_days=supplier_delay_days,
        unreliable_facilities=set(unreliable_facilities or []),
    )
    return {
        "as_of_date": as_of.isoformat(),
        "medicine_id": medicine_id,
        "policy": policy,
        "disruptions": {
            "declined_donors": declined_donors or [],
            "closed_routes": closed_routes or [],
            "recalled_batches": recalled_batches or [],
            "supplier_delay_days": supplier_delay_days,
            "unreliable_facilities": unreliable_facilities or [],
        },
        "requires_new_authorization": True,
        "plan_a": plan_a,
        "plan_b": plan_b,
    }
