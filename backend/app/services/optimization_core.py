from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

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
from backend.app.services.safety_validator import verify_transfer_safety

_DEFAULT_SHELF_LIFE_PO_DAYS = 180
_EXPIRY_RESCUE_WINDOW_DAYS = 30
_MIN_PROTECTION_DAYS = 14
_HOURS_PER_DAY = 24.0


@dataclass
class OptimizationContext:
    medicine: Medicine
    sim_date: dt.date
    horizon_days: int
    facilities: Dict[str, Facility]
    alerts: Dict[str, StockoutAlert]
    routes: Dict[Tuple[str, str], TransportRoute]
    batches_by_fac: Dict[str, List[InventoryBatch]]
    excluded_batches: List[Dict[str, Any]]
    recipient_need: Dict[str, int]
    donor_surplus: Dict[str, int]
    gross_demand: Dict[str, int]
    usable_map: Dict[str, int]
    facility_profiles: Dict[str, Dict[str, Any]]
    rejected_donors: List[Dict[str, Any]]


@dataclass
class CpsatModelBundle:
    model: cp_model.CpModel
    x: Dict[Tuple[str, str], cp_model.IntVar]
    y: Dict[Tuple[str, str], cp_model.IntVar]
    eligible_batch_map: Dict[str, InventoryBatch]
    pair_batches: Dict[Tuple[str, str], List[InventoryBatch]]


def _is_donation_safe(
    sorted_batches: List[InventoryBatch],
    donate_qty: int,
    reserve_qty: int,
    buffered_daily: float,
    po_by_day: Dict[int, int],
    as_of: dt.date,
    protection_days: int,
) -> bool:
    rem_to_donate = donate_qty
    sim_pool: List[List[Any]] = []
    for b in sorted_batches:
        avail = max(0, b.quantity - b.reserved_quantity)
        take = min(avail, rem_to_donate)
        rem_to_donate -= take
        left = avail - take
        if left > 0:
            sim_pool.append([b.expiry_date, left])

    carry = 0.0
    for d in range(protection_days):
        cur = as_of + dt.timedelta(days=d)
        if d in po_by_day:
            sim_pool.append([cur + dt.timedelta(days=_DEFAULT_SHELF_LIFE_PO_DAYS), po_by_day[d]])
            sim_pool.sort(key=lambda item: item[0])
        sim_pool = [p for p in sim_pool if p[0] > cur and p[1] > 0]
        carry += buffered_daily
        need = math.floor(carry + 1e-9)
        carry -= need
        for p in sim_pool:
            if need <= 0:
                break
            taken = min(p[1], need)
            p[1] -= taken
            need -= taken
        if need > 0 or sum(p[1] for p in sim_pool) < reserve_qty:
            return False
    return True


def compute_safe_surplus_for_facility(
    batches: List[InventoryBatch],
    reserve_qty: int,
    daily_demand: float,
    incoming_pos: List[PurchaseOrder],
    as_of: dt.date,
    protection_days: int = 14,
    demand_buffer_pct: float = 0.15,
) -> Tuple[int, Dict[str, Any]]:
    """F011 & F013: Determine maximum units a facility can donate without breaching reserve or causing secondary shortage."""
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
        if _is_donation_safe(sorted_batches, mid, reserve_qty, buffered_daily, po_by_day, as_of, protection_days):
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


def _partition_batches(
    all_batches: List[InventoryBatch],
    sim_date: dt.date,
    excl_batches: Set[str],
) -> Tuple[Dict[str, List[InventoryBatch]], List[Dict[str, Any]]]:
    batches_by_fac: Dict[str, List[InventoryBatch]] = {}
    excluded_batches: List[Dict[str, Any]] = []
    for b in all_batches:
        avail = b.quantity - b.reserved_quantity
        if b.batch_id in excl_batches or b.quality_status != "usable" or b.expiry_date <= sim_date or avail <= 0:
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
    return batches_by_fac, excluded_batches


def _load_purchase_orders(
    db: Session,
    medicine_id: str,
    sim_date: dt.date,
    supplier_delay_days: int,
) -> Dict[str, List[PurchaseOrder]]:
    pos_by_fac: Dict[str, List[PurchaseOrder]] = {}
    rows = db.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.medicine_id == medicine_id,
            PurchaseOrder.status == "confirmed",
            PurchaseOrder.expected_arrival_date >= sim_date,
        )
    ).all()
    for po in rows:
        item = (
            PurchaseOrder(
                purchase_order_id=po.purchase_order_id,
                facility_id=po.facility_id,
                medicine_id=po.medicine_id,
                supplier_id=po.supplier_id,
                quantity=po.quantity,
                order_date=po.order_date,
                expected_arrival_date=po.expected_arrival_date + dt.timedelta(days=supplier_delay_days),
                status=po.status,
            )
            if supplier_delay_days
            else po
        )
        pos_by_fac.setdefault(item.facility_id, []).append(item)
    return pos_by_fac


def _compute_facility_supply_profiles(
    *,
    facilities: Dict[str, Facility],
    batches_by_fac: Dict[str, List[InventoryBatch]],
    reserves: Dict[str, int],
    forecasts: Dict[str, DemandForecast],
    pos_by_fac: Dict[str, List[PurchaseOrder]],
    sim_date: dt.date,
    horizon_days: int,
    prot_days: int,
    excl_donors: Set[str],
    unrel_facs: Set[str],
) -> Dict[str, Any]:
    recipient_need: Dict[str, int] = {}
    donor_surplus: Dict[str, int] = {}
    gross_demand: Dict[str, int] = {}
    usable_map: Dict[str, int] = {}
    facility_profiles: Dict[str, Dict[str, Any]] = {}
    rejected_donors: List[Dict[str, Any]] = []

    for fid, fac in sorted(facilities.items()):
        blist = batches_by_fac.get(fid, [])
        usable = sum(b.quantity - b.reserved_quantity for b in blist)
        usable_map[fid] = usable
        reserve = reserves.get(fid, 0)
        fc = forecasts.get(fid)
        daily_d = fc.mean_daily_demand if fc else 1.0
        pos = pos_by_fac.get(fid, [])

        next_po_day = min([(po.expected_arrival_date - sim_date).days for po in pos], default=horizon_days)
        eval_days = max(1, min(horizon_days, next_po_day))
        demand_before_po = math.ceil(daily_d * eval_days) + reserve
        po_in_horizon = sum(po.quantity for po in pos if (po.expected_arrival_date - sim_date).days < horizon_days)
        demand_full_h = math.ceil(daily_d * horizon_days) + reserve
        gross_demand[fid] = max(1, demand_before_po)
        shortfall = max(0, demand_before_po - usable, demand_full_h - usable - po_in_horizon)

        surplus, surp_info = compute_safe_surplus_for_facility(
            blist, reserve, daily_d, pos, sim_date, protection_days=prot_days
        )
        if shortfall > 0:
            recipient_need[fid] = shortfall
        if surplus > 0 and fid not in excl_donors and fid not in unrel_facs:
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
    return {
        "recipient_need": recipient_need,
        "donor_surplus": donor_surplus,
        "gross_demand": gross_demand,
        "usable_map": usable_map,
        "facility_profiles": facility_profiles,
        "rejected_donors": rejected_donors,
    }


def load_optimization_context(
    db: Session,
    medicine_id: str,
    *,
    as_of: Optional[dt.date] = None,
    horizon_days: int = 14,
    supplier_delay_days: int = 0,
    excluded_donors: Optional[Set[str]] = None,
    recalled_batches: Optional[Set[str]] = None,
    unreliable_facilities: Optional[Set[str]] = None,
) -> OptimizationContext:
    """Load facility inventory, demand forecasts, and RippleGuard donor surplus/need profiles."""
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
            select(StockoutAlert).where(StockoutAlert.as_of_date == sim_date, StockoutAlert.medicine_id == medicine_id)
        ).all()
    }
    routes = {(r.from_facility_id, r.to_facility_id): r for r in db.scalars(select(TransportRoute)).all()}
    pos_by_fac = _load_purchase_orders(db, medicine_id, sim_date, supplier_delay_days)
    all_batches = list(db.scalars(select(InventoryBatch).where(InventoryBatch.medicine_id == medicine_id)).all())
    batches_by_fac, excluded_batches = _partition_batches(all_batches, sim_date, recalled_batches or set())

    profiles = _compute_facility_supply_profiles(
        facilities=facilities,
        batches_by_fac=batches_by_fac,
        reserves=reserves,
        forecasts=forecasts,
        pos_by_fac=pos_by_fac,
        sim_date=sim_date,
        horizon_days=horizon_days,
        prot_days=max(settings.donor_protection_days, _MIN_PROTECTION_DAYS),
        excl_donors=excluded_donors or set(),
        unrel_facs=unreliable_facilities or set(),
    )
    return OptimizationContext(
        medicine=med,
        sim_date=sim_date,
        horizon_days=horizon_days,
        facilities=facilities,
        alerts=alerts,
        routes=routes,
        batches_by_fac=batches_by_fac,
        excluded_batches=excluded_batches,
        **profiles,
    )


def _route_rejection_reason(
    route: Optional[TransportRoute],
    med: Medicine,
    closed_routes: Set[str],
) -> Optional[str]:
    if not route or route.route_id in closed_routes:
        return None
    if not route.available or not route.authorized:
        return f"Route {route.route_id} unavailable or unauthorized."
    if med.cold_chain_required and not route.cold_chain_capable:
        return f"Route {route.route_id} lacks required cold-chain capability."
    return None


def _max_absorbable_ub(
    ctx: OptimizationContext,
    batch: InventoryBatch,
    src_surplus: int,
    dst_fid: str,
    dst_need: int,
    route: TransportRoute,
) -> int:
    transit_days = max(1, math.ceil(route.travel_hours / _HOURS_PER_DAY))
    rem_shelf = (batch.expiry_date - ctx.sim_date).days - transit_days
    if rem_shelf < ctx.medicine.demo_min_shelf_life_days:
        return 0
    dst_daily = ctx.facility_profiles[dst_fid]["daily_demand"]
    earlier_at_dst = sum(
        db_b.quantity - db_b.reserved_quantity
        for db_b in ctx.batches_by_fac.get(dst_fid, [])
        if db_b.expiry_date <= batch.expiry_date
    )
    days_left = max(0, (batch.expiry_date - ctx.sim_date).days - transit_days)
    max_absorbable = max(0, math.floor(dst_daily * days_left) - earlier_at_dst)
    b_avail = batch.quantity - batch.reserved_quantity
    return min(b_avail, src_surplus, dst_need, route.capacity_units, max_absorbable)


def _add_conservation_constraints(bundle: CpsatModelBundle, ctx: OptimizationContext) -> None:
    model = bundle.model
    x = bundle.x
    for bid, b in bundle.eligible_batch_map.items():
        vars_for_b = [var for (b_id, _), var in x.items() if b_id == bid]
        if vars_for_b:
            model.add(sum(vars_for_b) <= (b.quantity - b.reserved_quantity))

    for src_fid, surplus in ctx.donor_surplus.items():
        vars_from_src = [var for (bid, _), var in x.items() if bundle.eligible_batch_map[bid].facility_id == src_fid]
        if vars_from_src:
            model.add(sum(vars_from_src) <= surplus)

    for dst_fid, need in ctx.recipient_need.items():
        vars_to_dst = [var for (_, d_fid), var in x.items() if d_fid == dst_fid]
        if vars_to_dst:
            model.add(sum(vars_to_dst) <= need)

    for (src_fid, dst_fid), blist in bundle.pair_batches.items():
        route = ctx.routes[(src_fid, dst_fid)]
        yv = model.new_bool_var(f"y_{src_fid}_{dst_fid}")
        bundle.y[(src_fid, dst_fid)] = yv
        flow = sum(x[(b.batch_id, dst_fid)] for b in blist)
        model.add(flow <= route.capacity_units * yv)
        model.add(flow >= yv)


def _add_policy_objective(bundle: CpsatModelBundle, ctx: OptimizationContext, policy: str) -> None:
    model = bundle.model
    obj_terms = []
    if policy == "cost_first":
        for (bid, _dst_fid), var in bundle.x.items():
            b = bundle.eligible_batch_map[bid]
            bonus = 200 if (b.expiry_date - ctx.sim_date).days <= _EXPIRY_RESCUE_WINDOW_DAYS else 0
            obj_terms.append((120 + bonus) * var)
        for (src_fid, dst_fid), yv in bundle.y.items():
            obj_terms.append(-round(ctx.routes[(src_fid, dst_fid)].fixed_trip_cost_inr * 20) * yv)
    elif policy == "equity_first":
        min_fulfill_pct = model.new_int_var(0, 1000, "min_fulfill_pct")
        for dst_fid in ctx.recipient_need:
            vd = [var for (_, d_fid), var in bundle.x.items() if d_fid == dst_fid]
            alloc_expr = sum(vd) if vd else 0
            model.add((ctx.usable_map[dst_fid] + alloc_expr) * 1000 >= min_fulfill_pct * ctx.gross_demand[dst_fid])
            access_w = ctx.facilities[dst_fid].access_difficulty_score
            for var in vd:
                obj_terms.append((800 + access_w * 8) * var)
        obj_terms.append(2500 * min_fulfill_pct)
        for (src_fid, dst_fid), yv in bundle.y.items():
            obj_terms.append(-round(ctx.routes[(src_fid, dst_fid)].fixed_trip_cost_inr) * yv)
    else:
        for (bid, dst_fid), var in bundle.x.items():
            b = bundle.eligible_batch_map[bid]
            days_to_exp = (b.expiry_date - ctx.sim_date).days
            alert = ctx.alerts.get(dst_fid)
            crit_weight = 1000 * ctx.medicine.demo_criticality
            if alert and alert.severity == "CRITICAL":
                crit_weight += 500
            elif alert and alert.severity == "HIGH":
                crit_weight += 250
            rescue_bonus = 400 if days_to_exp <= _EXPIRY_RESCUE_WINDOW_DAYS else 0
            obj_terms.append((crit_weight + rescue_bonus) * var)
        for (src_fid, dst_fid), yv in bundle.y.items():
            obj_terms.append(-round(ctx.routes[(src_fid, dst_fid)].fixed_trip_cost_inr) * yv)

    model.maximize(sum(obj_terms))


def build_cpsat_model(
    ctx: OptimizationContext,
    *,
    policy: str = "shortage_first",
    closed_routes: Optional[Set[str]] = None,
) -> CpsatModelBundle:
    """Build CP-SAT flow variables, safety constraints, and policy objective."""
    excl_routes = closed_routes or set()
    model = cp_model.CpModel()
    x: Dict[Tuple[str, str], cp_model.IntVar] = {}
    y: Dict[Tuple[str, str], cp_model.IntVar] = {}
    eligible_batch_map: Dict[str, InventoryBatch] = {}
    pair_batches: Dict[Tuple[str, str], List[InventoryBatch]] = {}

    for src_fid, surplus in ctx.donor_surplus.items():
        for b in ctx.batches_by_fac.get(src_fid, []):
            if (b.quantity - b.reserved_quantity) <= 0:
                continue
            for dst_fid, need in ctx.recipient_need.items():
                if dst_fid == src_fid:
                    continue
                route = ctx.routes.get((src_fid, dst_fid))
                if not route or route.route_id in excl_routes:
                    continue
                rej_reason = _route_rejection_reason(route, ctx.medicine, excl_routes)
                if rej_reason:
                    ctx.rejected_donors.append(
                        {"facility_id": src_fid, "target_facility_id": dst_fid, "reason": rej_reason}
                    )
                    continue
                ub = _max_absorbable_ub(ctx, b, surplus, dst_fid, need, route)
                if ub <= 0:
                    continue
                eligible_batch_map[b.batch_id] = b
                x[(b.batch_id, dst_fid)] = model.new_int_var(0, ub, f"x_{b.batch_id}_{dst_fid}")
                pair_batches.setdefault((src_fid, dst_fid), []).append(b)

    bundle = CpsatModelBundle(
        model=model,
        x=x,
        y=y,
        eligible_batch_map=eligible_batch_map,
        pair_batches=pair_batches,
    )
    if x:
        _add_conservation_constraints(bundle, ctx)
        _add_policy_objective(bundle, ctx, policy)
    return bundle


def solve_cpsat_and_extract(
    db: Session,
    ctx: OptimizationContext,
    bundle: CpsatModelBundle,
    *,
    time_limit_seconds: float = 5.0,
    relative_gap_limit: float = 0.0,
) -> Tuple[str, List[Dict[str, Any]], Dict[str, int]]:
    """Solve CP-SAT model and return (status_name, validated_transfers, received_by_dst)."""
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_seconds
    if relative_gap_limit > 0.0:
        solver.parameters.relative_gap_limit = relative_gap_limit
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 20261208
    status_code = solver.solve(bundle.model)
    status_name = solver.status_name(status_code)

    transfers: List[Dict[str, Any]] = []
    received_by_dst: Dict[str, int] = {k: 0 for k in ctx.recipient_need}
    if status_code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return status_name, transfers, received_by_dst

    for (src_fid, dst_fid), blist in sorted(bundle.pair_batches.items()):
        items_out: List[Dict[str, Any]] = []
        for b in sorted(blist, key=lambda item: item.expiry_date):
            qty = int(solver.value(bundle.x[(b.batch_id, dst_fid)]))
            if qty > 0:
                items_out.append(
                    {
                        "batch_id": b.batch_id,
                        "quantity": qty,
                        "expiry_date": b.expiry_date.isoformat(),
                        "days_to_expiry": (b.expiry_date - ctx.sim_date).days,
                    }
                )
        if not items_out:
            continue
        qty_sum = sum(i["quantity"] for i in items_out)
        received_by_dst[dst_fid] = received_by_dst.get(dst_fid, 0) + qty_sum
        route = ctx.routes[(src_fid, dst_fid)]
        safety_report = verify_transfer_safety(
            db,
            from_facility_id=src_fid,
            to_facility_id=dst_fid,
            medicine_id=ctx.medicine.medicine_id,
            route_id=route.route_id,
            items=items_out,
            as_of=ctx.sim_date,
        )
        transfers.append(
            {
                "from_facility_id": src_fid,
                "to_facility_id": dst_fid,
                "route": route,
                "quantity": qty_sum,
                "items": items_out,
                "safety_report": safety_report,
            }
        )
    return status_name, transfers, received_by_dst
