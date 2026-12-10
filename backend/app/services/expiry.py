from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Tuple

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
    TransportRoute,
)
from backend.app.services.redistribution import _compute_safe_surplus_for_facility


def simulate_fefo_consumption(
    batches: List[Tuple[str, dt.date, int]],
    daily_demand: float,
    as_of: dt.date,
    horizon_days: int = 30,
    incoming_pos: List[Tuple[dt.date, int]] | None = None,
    deliveries: List[Tuple[int, str, dt.date, int]] | None = None,
) -> Dict[str, Any]:
    """Run deterministic FEFO consumption across eligible batches.

    batches: list of (batch_id, expiry_date, available_qty) — already filtered to usable & unexpired.
    incoming_pos: optional list of (expected_arrival_date, qty), assumed 180-day shelf life.
    """
    sorted_batches = sorted(batches, key=lambda x: (x[1], x[0]))
    pool: List[Dict[str, Any]] = [
        {"batch_id": bid, "expiry_date": exp, "remaining": qty, "initial": qty, "expired_unused": 0, "consumed": 0}
        for bid, exp, qty in sorted_batches
        if qty > 0 and exp > as_of
    ]
    po_map: Dict[int, int] = {}
    for arr_date, qty in incoming_pos or []:
        offset = (arr_date - as_of).days
        if 0 <= offset < horizon_days and qty > 0:
            po_map[offset] = po_map.get(offset, 0) + qty

    total_expired = 0
    total_consumed = 0
    unmet_demand = 0.0
    daily_float = max(0.0, daily_demand)
    carry_frac = 0.0

    for d in range(horizon_days):
        cur_date = as_of + dt.timedelta(days=d)
        for arrival, bid, expiry, qty in deliveries or []:
            if arrival == d:
                pool.append(dict(batch_id=bid, expiry_date=expiry, remaining=qty, initial=qty,
                                 expired_unused=0, consumed=0))
                pool.sort(key=lambda x: (x["expiry_date"], x["batch_id"]))
        if d in po_map:
            pool.append(
                {
                    "batch_id": f"PO-DAY-{d}",
                    "expiry_date": cur_date + dt.timedelta(days=180),
                    "remaining": po_map[d],
                    "initial": po_map[d],
                    "expired_unused": 0,
                    "consumed": 0,
                }
            )
            pool.sort(key=lambda x: x["expiry_date"])

        # Expire batches whose expiry_date <= cur_date
        for b in pool:
            if b["remaining"] > 0 and b["expiry_date"] <= cur_date:
                b["expired_unused"] += b["remaining"]
                total_expired += b["remaining"]
                b["remaining"] = 0

        # Integer daily demand with remainder carry so fractional demand (e.g. 2.1/day) is accurate
        carry_frac += daily_float
        need = math.floor(carry_frac + 1e-9)
        carry_frac -= need

        for b in pool:
            if need <= 0:
                break
            if b["remaining"] > 0:
                take = min(b["remaining"], need)
                b["remaining"] -= take
                b["consumed"] += take
                need -= take
                total_consumed += take

        if need > 0:
            unmet_demand += need

    batch_results = [b for b in pool if not str(b["batch_id"]).startswith("PO-DAY-")]
    return {
        "total_consumed": total_consumed,
        "total_expired": total_expired,
        "unmet_demand": round(unmet_demand, 2),
        "batches": batch_results,
    }


def _collect_rescue_matches_for_batch(
    *,
    fid: str,
    mid: str,
    med: Medicine,
    bres: Dict[str, Any],
    facilities: Dict[str, Facility],
    routes: Dict[Tuple[str, str], TransportRoute],
    forecasts: Dict[Tuple[str, str], DemandForecast],
    eligible_by_fm: Dict[Tuple[str, str], List[InventoryBatch]],
    as_of: dt.date,
) -> List[Dict[str, Any]]:
    days_to_exp = (bres["expiry_date"] - as_of).days
    waste_units = bres["expired_unused"]
    matches: List[Dict[str, Any]] = []
    for dest_fid, dest_fac in facilities.items():
        if dest_fid == fid or not dest_fac.active:
            continue
        route = routes.get((fid, dest_fid))
        if not route or not route.available or not route.authorized:
            continue
        if med.cold_chain_required and not route.cold_chain_capable:
            continue
        transit_days = max(1, math.ceil(route.travel_hours / 24.0))
        remaining_shelf_at_arrival = days_to_exp - transit_days
        if remaining_shelf_at_arrival < med.demo_min_shelf_life_days:
            continue
        dest_fc = forecasts.get((dest_fid, mid))
        dest_daily = dest_fc.mean_daily_demand if dest_fc else 0.0
        if dest_daily <= 0.05:
            continue
        earlier_qty = sum(
            db_b.quantity - db_b.reserved_quantity
            for db_b in eligible_by_fm.get((dest_fid, mid), [])
            if db_b.expiry_date <= bres["expiry_date"]
        )
        dest_consumable_window = math.floor(dest_daily * max(0, remaining_shelf_at_arrival))
        rescuable = min(waste_units, max(0, dest_consumable_window - earlier_qty), route.capacity_units)
        if rescuable > 0:
            matches.append(
                {
                    "batch_id": bres["batch_id"],
                    "from_facility_id": fid,
                    "to_facility_id": dest_fid,
                    "to_facility_name": dest_fac.name,
                    "medicine_id": mid,
                    "medicine_name": f"{med.generic_name} {med.strength}",
                    "expiry_date": bres["expiry_date"].isoformat(),
                    "transit_days": transit_days,
                    "remaining_shelf_life_on_arrival_days": remaining_shelf_at_arrival,
                    "destination_earlier_expiring_qty": earlier_qty,
                    "destination_daily_demand": round(dest_daily, 2),
                    "verified_rescuable_units": rescuable,
                    "potential_savings_inr": round(rescuable * med.unit_cost_inr, 2),
                    "route_cost_inr": route.fixed_trip_cost_inr,
                }
            )
    return matches


def compute_expiry_shield_report(
    db: Session,
    sim_date: dt.date | None = None,
    horizon_days: int = 30,
) -> Dict[str, Any]:
    """F021-F027: Track batch expiries, FEFO predicted wastage, and verified rescue matches."""
    as_of = sim_date or settings.sim_date
    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    all_batches = db.scalars(select(InventoryBatch)).all()
    routes = {(r.from_facility_id, r.to_facility_id): r for r in db.scalars(select(TransportRoute)).all()}
    forecasts = {
        (f.facility_id, f.medicine_id): f
        for f in db.scalars(
            select(DemandForecast).where(DemandForecast.as_of_date == as_of, DemandForecast.horizon_days == 30)
        ).all()
    }
    pos_by_fm: Dict[Tuple[str, str], List[Tuple[dt.date, int]]] = {}
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.status == "confirmed")).all():
        if po.expected_arrival_date >= as_of:
            pos_by_fm.setdefault((po.facility_id, po.medicine_id), []).append((po.expected_arrival_date, po.quantity))

    eligible_by_fm: Dict[Tuple[str, str], List[InventoryBatch]] = {}
    ineligible_batches: List[Dict[str, Any]] = []
    for b in all_batches:
        if b.expiry_date <= as_of or b.quality_status != "usable":
            ineligible_batches.append(
                {
                    "batch_id": b.batch_id,
                    "facility_id": b.facility_id,
                    "medicine_id": b.medicine_id,
                    "quantity": b.quantity,
                    "expiry_date": b.expiry_date.isoformat(),
                    "quality_status": b.quality_status,
                    "reason": "expired" if b.expiry_date <= as_of else f"quality_status={b.quality_status}",
                }
            )
        elif (b.quantity - b.reserved_quantity) > 0:
            eligible_by_fm.setdefault((b.facility_id, b.medicine_id), []).append(b)

    at_risk_batches: List[Dict[str, Any]] = []
    rescue_matches: List[Dict[str, Any]] = []
    for (fid, mid), blist in eligible_by_fm.items():
        fc = forecasts.get((fid, mid))
        daily_d = fc.mean_daily_demand if fc else 1.0
        sim = simulate_fefo_consumption(
            [(b.batch_id, b.expiry_date, b.quantity - b.reserved_quantity) for b in blist],
            daily_d,
            as_of,
            horizon_days=horizon_days,
            incoming_pos=pos_by_fm.get((fid, mid), []),
        )
        med, fac = medicines[mid], facilities[fid]
        for bres in sim["batches"]:
            if bres["expired_unused"] <= 0:
                continue
            waste_units = bres["expired_unused"]
            at_risk_batches.append(
                {
                    "batch_id": bres["batch_id"],
                    "facility_id": fid,
                    "facility_name": fac.name,
                    "medicine_id": mid,
                    "medicine_name": f"{med.generic_name} {med.strength}",
                    "available_qty": bres["initial"],
                    "expiry_date": bres["expiry_date"].isoformat(),
                    "days_to_expiry": (bres["expiry_date"] - as_of).days,
                    "local_daily_demand": round(daily_d, 2),
                    "predicted_consumed_before_expiry": bres["consumed"],
                    "predicted_wastage_units": waste_units,
                    "predicted_wastage_cost_inr": round(waste_units * med.unit_cost_inr, 2),
                }
            )
            rescue_matches.extend(
                _collect_rescue_matches_for_batch(
                    fid=fid,
                    mid=mid,
                    med=med,
                    bres=bres,
                    facilities=facilities,
                    routes=routes,
                    forecasts=forecasts,
                    eligible_by_fm=eligible_by_fm,
                    as_of=as_of,
                )
            )

    at_risk_batches.sort(key=lambda x: (-x["predicted_wastage_units"], x["days_to_expiry"]))
    rescue_matches.sort(key=lambda x: (-x["verified_rescuable_units"], x["route_cost_inr"]))

    return {
        "as_of_date": as_of.isoformat(),
        "horizon_days": horizon_days,
        "total_at_risk_batches": len(at_risk_batches),
        "total_predicted_wastage_units": sum(x["predicted_wastage_units"] for x in at_risk_batches),
        "total_predicted_wastage_inr": round(sum(x["predicted_wastage_cost_inr"] for x in at_risk_batches), 2),
        "ineligible_excluded_count": len(ineligible_batches),
        "at_risk_batches": at_risk_batches,
        "ineligible_batches": ineligible_batches,
        "rescue_matches": rescue_matches,
    }


def _build_heatmap_and_calendar(
    base: Dict[str, Any],
    medicines: Dict[str, Medicine],
    multi_batch_fm: Dict[Tuple[str, str], int],
    as_of: dt.date,
) -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], List[Dict[str, Any]], Dict[str, int]]:
    heatmap_cells: Dict[Tuple[str, str], Dict[str, Any]] = {}
    rescue_calendar: List[Dict[str, Any]] = []
    root_causes: Dict[str, int] = {"over_stocking_vs_demand": 0, "rotation_order_or_short_shelf_life": 0, "low_local_burn": 0}
    for rb in base["at_risk_batches"]:
        key = (rb["facility_id"], rb["medicine_id"])
        cell = heatmap_cells.setdefault(
            key,
            {
                "facility_id": rb["facility_id"],
                "facility_name": rb["facility_name"],
                "medicine_id": rb["medicine_id"],
                "medicine_name": rb["medicine_name"],
                "wastage_units": 0,
                "wastage_inr": 0.0,
                "earliest_expiry": rb["expiry_date"],
            },
        )
        cell["wastage_units"] += rb["predicted_wastage_units"]
        cell["wastage_inr"] = round(cell["wastage_inr"] + rb["predicted_wastage_cost_inr"], 2)
        if rb["expiry_date"] < cell["earliest_expiry"]:
            cell["earliest_expiry"] = rb["expiry_date"]

        med = medicines[rb["medicine_id"]]
        latest_dispatch = dt.date.fromisoformat(rb["expiry_date"]) - dt.timedelta(days=med.demo_min_shelf_life_days + 1)
        if rb["local_daily_demand"] <= 3.0:
            cause = "Low local daily consumption relative to batch size"
            root_causes["low_local_burn"] += 1
        elif multi_batch_fm.get(key, 1) > 1:
            cause = "Over-ordered stock / staggered batch accumulation ahead of FEFO rotation"
            root_causes["over_stocking_vs_demand"] += 1
        else:
            cause = "Short remaining shelf life at snapshot"
            root_causes["rotation_order_or_short_shelf_life"] += 1

        rescue_calendar.append(
            {
                "batch_id": rb["batch_id"],
                "facility_id": rb["facility_id"],
                "facility_name": rb["facility_name"],
                "medicine_id": rb["medicine_id"],
                "medicine_name": rb["medicine_name"],
                "expiry_date": rb["expiry_date"],
                "latest_feasible_rescue_date": latest_dispatch.isoformat(),
                "days_until_rescue_deadline": (latest_dispatch - as_of).days,
                "predicted_wastage_units": rb["predicted_wastage_units"],
                "predicted_wastage_cost_inr": rb["predicted_wastage_cost_inr"],
                "likely_root_cause": cause,
            }
        )
    rescue_calendar.sort(key=lambda x: x["days_until_rescue_deadline"])
    return heatmap_cells, rescue_calendar, root_causes


def _allocate_rescue_plan(
    *,
    base: Dict[str, Any],
    stock: Dict[Tuple[str, str], List[InventoryBatch]],
    incoming: Dict[Tuple[str, str], List[PurchaseOrder]],
    reserve: Dict[Tuple[str, str], int],
    forecast: Dict[Tuple[str, str], float],
    routes: Dict[Tuple[str, str], TransportRoute],
    as_of: dt.date,
) -> Tuple[List[Dict[str, Any]], Dict[str, int], Dict[Tuple[str, str], List[Tuple[int, str, dt.date, int]]]]:
    donor_capacity: Dict[Tuple[str, str], int] = {}
    deliveries: Dict[Tuple[str, str], List[Tuple[int, str, dt.date, int]]] = {}
    used_capacity: Dict[Tuple[str, str], int] = {}
    demand_used: Dict[Tuple[str, str, int], int] = {}
    rescued: Dict[str, int] = {}
    plan: List[Dict[str, Any]] = []
    risk = {r["batch_id"]: r for r in base["at_risk_batches"]}
    ordered_matches = sorted(
        base["rescue_matches"],
        key=lambda m: (m["expiry_date"], -m["verified_rescuable_units"], m["route_cost_inr"]),
    )
    for match in ordered_matches:
        bid, dst, mid = match["batch_id"], match["to_facility_id"], match["medicine_id"]
        pair = (match["from_facility_id"], dst)
        donor = (pair[0], mid)
        if donor not in donor_capacity:
            donor_capacity[donor], _ = _compute_safe_surplus_for_facility(
                stock.get(donor, []),
                reserve.get(donor, 0),
                forecast.get(donor, 1.0),
                incoming.get(donor, []),
                as_of,
                protection_days=max(settings.donor_protection_days, 14),
            )
        available = min(
            donor_capacity[donor],
            risk[bid]["predicted_wastage_units"] - rescued.get(bid, 0),
            routes[pair].capacity_units - used_capacity.get(pair, 0),
            match["verified_rescuable_units"],
        )
        if available <= 0:
            continue
        expiry_day = (dt.date.fromisoformat(match["expiry_date"]) - as_of).days
        daily = match["destination_daily_demand"]
        earlier = match["destination_earlier_expiring_qty"]
        transferred = 0
        for day in range(match["transit_days"], expiry_day):
            daily_slots = math.floor((day + 1) * daily) - math.floor(day * daily)
            protected = min(earlier, daily_slots)
            earlier -= protected
            key = (dst, mid, day)
            spare = max(0, daily_slots - protected - demand_used.get(key, 0))
            take = min(available - transferred, spare)
            demand_used[key] = demand_used.get(key, 0) + take
            transferred += take
            if transferred == available:
                break
        if transferred:
            donor_capacity[donor] -= transferred
            deliveries.setdefault((dst, mid), []).append(
                (match["transit_days"], bid, dt.date.fromisoformat(match["expiry_date"]), transferred)
            )
            rescued[bid] = rescued.get(bid, 0) + transferred
            used_capacity[pair] = used_capacity.get(pair, 0) + transferred
            plan.append({"batch_id": bid, "to_facility_id": dst, "projected_units": transferred})
    return plan, rescued, deliveries


def compute_advanced_expiry_intelligence(
    db: Session,
    sim_date: dt.date | None = None,
    horizon_days: int = 30,
) -> Dict[str, Any]:
    """F025, F026, F028, F029, F030: Expiry heatmap, rescue calendar, root-cause diagnosis & waste prevention analytics."""
    as_of = sim_date or settings.sim_date
    base = compute_expiry_shield_report(db, sim_date=as_of, horizon_days=horizon_days)
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    all_batches = db.scalars(select(InventoryBatch)).all()

    multi_batch_fm: Dict[Tuple[str, str], int] = {}
    stock: Dict[Tuple[str, str], List[InventoryBatch]] = {}
    for b in all_batches:
        if b.quality_status == "usable" and b.expiry_date > as_of:
            multi_batch_fm[(b.facility_id, b.medicine_id)] = multi_batch_fm.get((b.facility_id, b.medicine_id), 0) + 1
            stock.setdefault((b.facility_id, b.medicine_id), []).append(b)

    heatmap_cells, rescue_calendar, root_causes = _build_heatmap_and_calendar(base, medicines, multi_batch_fm, as_of)

    routes = {(r.from_facility_id, r.to_facility_id): r for r in db.scalars(select(TransportRoute))}
    incoming: Dict[Tuple[str, str], List[PurchaseOrder]] = {}
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.status == "confirmed")):
        incoming.setdefault((po.facility_id, po.medicine_id), []).append(po)
    reserve = {(r.facility_id, r.medicine_id): r.reserve_qty for r in db.scalars(select(EmergencyReserve))}
    forecast = {
        (f.facility_id, f.medicine_id): f.mean_daily_demand
        for f in db.scalars(select(DemandForecast).where(DemandForecast.as_of_date == as_of, DemandForecast.horizon_days == 30))
    }
    plan, rescued, deliveries = _allocate_rescue_plan(
        base=base, stock=stock, incoming=incoming, reserve=reserve, forecast=forecast, routes=routes, as_of=as_of
    )

    residual_units = 0
    residual_cost = 0.0
    for key in stock.keys() | deliveries.keys():
        batches = [(b.batch_id, b.expiry_date, b.quantity - b.reserved_quantity - rescued.get(b.batch_id, 0)) for b in stock.get(key, [])]
        replay = simulate_fefo_consumption(
            batches,
            forecast.get(key, 1.0),
            as_of,
            horizon_days,
            [(po.expected_arrival_date, po.quantity) for po in incoming.get(key, [])],
            deliveries.get(key, []),
        )
        residual_units += replay["total_expired"]
        residual_cost += replay["total_expired"] * medicines[key[1]].unit_cost_inr

    total_rescuable_units = base["total_predicted_wastage_units"] - residual_units
    total_rescuable_inr = base["total_predicted_wastage_inr"] - residual_cost
    return {
        **base,
        "projected_rescue_plan": plan,
        "heatmap_cells": sorted(heatmap_cells.values(), key=lambda x: -x["wastage_inr"]),
        "rescue_calendar": rescue_calendar[:50],
        "root_cause_summary": root_causes,
        "waste_prevention_analytics": {
            "baseline_predicted_wastage_units": base["total_predicted_wastage_units"],
            "baseline_predicted_wastage_inr": base["total_predicted_wastage_inr"],
            "verified_rescuable_units": total_rescuable_units,
            "verified_rescuable_inr": round(total_rescuable_inr, 2),
            "post_rescue_residual_wastage_units": max(0, base["total_predicted_wastage_units"] - total_rescuable_units),
            "wastage_reduction_pct": round((total_rescuable_units / max(1, base["total_predicted_wastage_units"])) * 100.0, 2),
        },
    }
