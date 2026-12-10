from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import Facility, Medicine, StockoutAlert
from backend.app.services.optimization_core import (
    OptimizationContext,
    build_cpsat_model,
    load_optimization_context,
    solve_cpsat_and_extract,
)


def _compute_fairness_metrics(
    ctx: OptimizationContext,
    alloc_by_dst: Dict[str, int],
) -> tuple[float, float | None, float]:
    fulfilment_rates: List[float] = []
    rural_rates: List[float] = []
    for dst_fid in ctx.recipient_need:
        rate = min(
            100.0,
            ((ctx.usable_map[dst_fid] + alloc_by_dst.get(dst_fid, 0)) / ctx.gross_demand[dst_fid]) * 100.0,
        )
        fulfilment_rates.append(rate)
        if ctx.facilities[dst_fid].area_type == "rural":
            rural_rates.append(rate)

    worst_pct = round(min(fulfilment_rates), 2) if fulfilment_rates else 100.0
    max_pct = round(max(fulfilment_rates), 2) if fulfilment_rates else 100.0
    fairness_score = round(max(0.0, 100.0 - round(max_pct - worst_pct, 2)), 2)
    rural_mean = round(sum(rural_rates) / len(rural_rates), 2) if rural_rates else None
    return worst_pct, rural_mean, fairness_score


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
    ctx = load_optimization_context(
        db,
        medicine_id,
        as_of=as_of,
        horizon_days=horizon_days,
        supplier_delay_days=supplier_delay_days,
        excluded_donors=excluded_donors,
        recalled_batches=recalled_batches,
        unreliable_facilities=unreliable_facilities,
    )
    bundle = build_cpsat_model(ctx, policy=policy, closed_routes=closed_routes)
    if not bundle.x or not ctx.recipient_need:
        total_need = sum(ctx.recipient_need.values())
        return {
            "policy": policy,
            "solver_status": "NO_TRANSFER_NEEDED" if not ctx.recipient_need else "INFEASIBLE_OR_NO_DONOR",
            "total_need_units": total_need,
            "total_allocated_units": 0,
            "remaining_unmet_units": total_need,
            "total_transport_cost_inr": 0.0,
            "estimated_co2_kg": 0.0,
            "worst_facility_fulfilment_pct": 100.0 if not ctx.recipient_need else 0.0,
            "fairness_score": 100.0 if not ctx.recipient_need else 0.0,
            "transfers": [],
        }

    status_name, raw_transfers, alloc_by_dst = solve_cpsat_and_extract(
        db,
        ctx,
        bundle,
        time_limit_seconds=time_limit_seconds,
        relative_gap_limit=relative_gap_limit,
    )

    transfers: List[Dict[str, Any]] = []
    total_cost = 0.0
    total_co2 = 0.0
    total_allocated = 0
    for raw in raw_transfers:
        route = raw["route"]
        qty_sum = raw["quantity"]
        total_allocated += qty_sum
        total_cost += route.fixed_trip_cost_inr
        total_co2 += route.distance_km * settings.co2_kg_per_km
        transfers.append(
            {
                "from_facility_id": raw["from_facility_id"],
                "from_facility_name": ctx.facilities[raw["from_facility_id"]].name,
                "to_facility_id": raw["to_facility_id"],
                "to_facility_name": ctx.facilities[raw["to_facility_id"]].name,
                "route_id": route.route_id,
                "quantity": qty_sum,
                "distance_km": route.distance_km,
                "transfer_cost_inr": route.fixed_trip_cost_inr,
                "estimated_co2_kg": round(route.distance_km * settings.co2_kg_per_km, 2),
                "safety_passed": raw["safety_report"]["passed"],
                "items": [
                    {"batch_id": it["batch_id"], "quantity": it["quantity"], "expiry_date": it["expiry_date"]}
                    for it in raw["items"]
                ],
            }
        )

    worst_pct, rural_mean, fairness_score = _compute_fairness_metrics(ctx, alloc_by_dst)
    total_need = sum(ctx.recipient_need.values())
    return {
        "policy": policy,
        "solver_status": status_name,
        "total_need_units": total_need,
        "total_allocated_units": total_allocated,
        "remaining_unmet_units": max(0, total_need - total_allocated),
        "total_transport_cost_inr": round(total_cost, 2),
        "estimated_co2_kg": round(total_co2, 2),
        "co2_disclaimer": f"Estimated at configurable {settings.co2_kg_per_km} kg CO2/km; not measured tailpipe emissions.",
        "worst_facility_fulfilment_pct": worst_pct,
        "rural_mean_fulfilment_pct": rural_mean,
        "fairness_score": fairness_score,
        "per_recipient": [
            {
                "facility_id": fid,
                "facility_name": ctx.facilities[fid].name,
                "area_type": ctx.facilities[fid].area_type,
                "access_difficulty_score": ctx.facilities[fid].access_difficulty_score,
                "need_units": ctx.recipient_need[fid],
                "allocated_units": alloc_by_dst.get(fid, 0),
                "post_transfer_fulfilment_pct": round(
                    min(100.0, ((ctx.usable_map[fid] + alloc_by_dst.get(fid, 0)) / ctx.gross_demand[fid]) * 100.0), 2
                ),
            }
            for fid in sorted(ctx.recipient_need)
        ],
        "transfers": transfers,
    }


def compare_equity_policies(db: Session, medicine_id: str = "M001") -> Dict[str, Any]:
    """F017, F093, F094, F096: Compare shortage-first, cost-first, and equity-first policies side by side."""
    as_of = settings.sim_date
    policies = {p: _solve_policy_cpsat(db, medicine_id, p, as_of=as_of) for p in ("shortage_first", "cost_first", "equity_first")}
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
            else "No donor facility holds safe post-reserve surplus with an eligible unexpired batch and authorized route."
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
