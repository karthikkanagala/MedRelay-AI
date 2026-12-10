from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List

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


def _validate_batch_items(
    db: Session,
    *,
    items: List[Dict[str, Any]],
    from_facility_id: str,
    medicine_id: str,
    med: Medicine,
    transit_days: int,
    sim_date: dt.date,
    owned: Dict[str, int],
    add_check: Any,
) -> None:
    for it in items:
        bid = it["batch_id"]
        qty = int(it["quantity"])
        batch = db.get(InventoryBatch, bid)
        if batch is None:
            add_check(f"batch_{bid}_exists", False, "Batch not found")
            continue
        add_check(
            f"batch_{bid}_medicine_identity",
            batch.medicine_id == medicine_id,
            f"batch medicine {batch.medicine_id} == expected {medicine_id}",
        )
        add_check(
            f"batch_{bid}_facility_ownership",
            batch.facility_id == from_facility_id,
            f"batch facility {batch.facility_id} == {from_facility_id}",
        )
        add_check(
            f"batch_{bid}_quality_usable",
            batch.quality_status == "usable",
            f"quality_status={batch.quality_status}",
        )
        avail = batch.quantity - batch.reserved_quantity + owned.get(bid, 0)
        add_check(
            f"batch_{bid}_available_qty",
            qty <= avail,
            f"requested={qty} <= unreserved_available={avail}",
        )
        rem_days_at_arrival = (batch.expiry_date - sim_date).days - transit_days
        add_check(
            f"batch_{bid}_min_shelf_life",
            rem_days_at_arrival >= med.demo_min_shelf_life_days,
            f"remaining_at_arrival={rem_days_at_arrival}d >= min={med.demo_min_shelf_life_days}d",
        )
        stale_days = (sim_date - batch.last_verified_date).days
        add_check(
            f"batch_{bid}_freshness",
            stale_days <= settings.stale_inventory_days,
            f"verified {stale_days}d ago (threshold={settings.stale_inventory_days}d, policy={settings.stale_policy})",
            fatal=(settings.stale_policy == "block"),
        )


def _validate_donor_reserves(
    db: Session,
    *,
    from_facility_id: str,
    medicine_id: str,
    total_qty: int,
    sim_date: dt.date,
    owned: Dict[str, int],
    add_check: Any,
) -> None:
    donor_batches = db.scalars(
        select(InventoryBatch).where(
            InventoryBatch.facility_id == from_facility_id,
            InventoryBatch.medicine_id == medicine_id,
            InventoryBatch.quality_status == "usable",
            InventoryBatch.expiry_date > sim_date,
        )
    ).all()
    donor_usable = sum(max(0, b.quantity - b.reserved_quantity + owned.get(b.batch_id, 0)) for b in donor_batches)
    res_row = db.scalar(
        select(EmergencyReserve).where(
            EmergencyReserve.facility_id == from_facility_id,
            EmergencyReserve.medicine_id == medicine_id,
        )
    )
    reserve_qty = res_row.reserve_qty if res_row else 0
    add_check(
        "donor_emergency_reserve_intact",
        (donor_usable - total_qty) >= reserve_qty,
        f"post_transfer_usable={donor_usable - total_qty} >= reserve={reserve_qty}",
    )

    fc = db.scalar(
        select(DemandForecast).where(
            DemandForecast.as_of_date == sim_date,
            DemandForecast.facility_id == from_facility_id,
            DemandForecast.medicine_id == medicine_id,
            DemandForecast.horizon_days == 14,
        )
    )
    donor_daily = fc.mean_daily_demand if fc else 0.0
    donor_pos = db.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.facility_id == from_facility_id,
            PurchaseOrder.medicine_id == medicine_id,
            PurchaseOrder.status == "confirmed",
            PurchaseOrder.expected_arrival_date >= sim_date,
        )
    ).all()
    po_map: Dict[int, int] = {}
    for po in donor_pos:
        d_off = (po.expected_arrival_date - sim_date).days
        po_map[d_off] = po_map.get(d_off, 0) + po.quantity

    prot_days = max(settings.donor_protection_days, 7)
    stock_sim = float(donor_usable - total_qty)
    min_projected = stock_sim
    for d in range(prot_days):
        if d in po_map:
            stock_sim += po_map[d]
        stock_sim -= donor_daily
        min_projected = min(min_projected, stock_sim)
    add_check(
        "rippleguard_donor_protection_window",
        min_projected >= reserve_qty - 1e-6,
        f"min_projected_stock_over_{prot_days}d={round(min_projected, 2)} >= reserve={reserve_qty}",
    )


def verify_transfer_safety(
    db: Session,
    *,
    from_facility_id: str,
    to_facility_id: str,
    medicine_id: str,
    route_id: str,
    items: List[Dict[str, Any]],
    owned_reservations: Dict[str, int] | None = None,
    as_of: dt.date | None = None,
) -> Dict[str, Any]:
    """F060 & F078: Independent deterministic safety validator for any proposed transfer.

    Does NOT depend on OR-Tools. Re-queries raw database rows and checks all hard constraints.
    Explicitly states that this is an internal simulation verification report, NOT a clinical/regulatory certificate.
    """
    sim_date = as_of or settings.sim_date
    owned = owned_reservations or {}
    checks: List[Dict[str, Any]] = []
    violations: List[str] = []
    warnings: List[str] = []

    def _add_check(name: str, passed: bool, detail: str, fatal: bool = True) -> None:
        checks.append({"check": name, "passed": passed, "detail": detail, "severity": "ERROR" if fatal else "WARNING"})
        if not passed:
            (violations if fatal else warnings).append(f"{name}: {detail}")

    med = db.get(Medicine, medicine_id)
    src_fac = db.get(Facility, from_facility_id)
    dst_fac = db.get(Facility, to_facility_id)
    route = db.get(TransportRoute, route_id)

    _add_check(
        "facilities_exist_and_active",
        bool(src_fac and dst_fac and src_fac.active and dst_fac.active and from_facility_id != to_facility_id),
        f"{from_facility_id} -> {to_facility_id}",
    )
    _add_check("medicine_exists", med is not None, f"medicine_id={medicine_id}")
    _add_check("route_exists", route is not None, f"route_id={route_id}")

    if not med or not src_fac or not dst_fac or not route:
        return {
            "passed": False,
            "disclaimer": "Internal simulation safety verification report only; NOT a regulatory or clinical certificate.",
            "checks": checks,
            "violations": violations,
            "warnings": warnings,
        }

    _add_check(
        "route_endpoints_match",
        route.from_facility_id == from_facility_id and route.to_facility_id == to_facility_id,
        f"Route connects {route.from_facility_id} -> {route.to_facility_id}",
    )
    _add_check(
        "route_available_and_authorized",
        bool(route.available and route.authorized),
        f"available={route.available}, authorized={route.authorized}",
    )
    _add_check(
        "cold_chain_compatibility",
        (not med.cold_chain_required) or bool(route.cold_chain_capable),
        f"medicine cold_chain_required={med.cold_chain_required}, route cold_chain_capable={route.cold_chain_capable}",
    )

    total_qty = sum(int(it["quantity"]) for it in items)
    batch_ids = [it["batch_id"] for it in items]
    _add_check("unique_transfer_batches", len(batch_ids) == len(set(batch_ids)), "Each batch must appear once per transfer")
    _add_check("positive_transfer_quantity", total_qty > 0 and all(int(it["quantity"]) > 0 for it in items), f"total_qty={total_qty}")
    _add_check("route_capacity", total_qty <= route.capacity_units, f"total_qty={total_qty} <= capacity={route.capacity_units}")

    transit_days = max(1, math.ceil(route.travel_hours / 24.0))
    _validate_batch_items(
        db,
        items=items,
        from_facility_id=from_facility_id,
        medicine_id=medicine_id,
        med=med,
        transit_days=transit_days,
        sim_date=sim_date,
        owned=owned,
        add_check=_add_check,
    )
    _validate_donor_reserves(
        db,
        from_facility_id=from_facility_id,
        medicine_id=medicine_id,
        total_qty=total_qty,
        sim_date=sim_date,
        owned=owned,
        add_check=_add_check,
    )

    return {
        "passed": len(violations) == 0,
        "verified_at_sim_date": sim_date.isoformat(),
        "disclaimer": "Internal simulation safety verification report only; NOT a regulatory or clinical certificate.",
        "checks": checks,
        "violations": violations,
        "warnings": warnings,
    }
