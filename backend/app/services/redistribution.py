from __future__ import annotations

import datetime as dt
import json
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from backend.app.models import TransferItem, TransferProposal
from backend.app.services.auth import record_audit
from backend.app.services.optimization_core import (
    OptimizationContext,
    build_cpsat_model,
    compute_safe_surplus_for_facility,
    load_optimization_context,
    solve_cpsat_and_extract,
)

# Compatibility alias for modules/tests importing the established helper name.
_compute_safe_surplus_for_facility = compute_safe_surplus_for_facility

_EXPIRY_RESCUE_WINDOW_DAYS = 30


def _empty_redistribution_response(
    ctx: OptimizationContext,
    solver_status: str,
) -> Dict[str, Any]:
    total_need = sum(ctx.recipient_need.values())
    return {
        "medicine_id": ctx.medicine.medicine_id,
        "medicine_name": f"{ctx.medicine.generic_name} {ctx.medicine.strength}",
        "as_of_date": ctx.sim_date.isoformat(),
        "solver_status": solver_status,
        "total_need_units": total_need,
        "total_allocated_units": 0,
        "remaining_unmet_units": total_need,
        "proposals_created": 0,
        "transfers": [],
        "rejected_donors": ctx.rejected_donors,
        "excluded_batches": ctx.excluded_batches,
        "facility_profiles": ctx.facility_profiles,
    }


def _deduplicate_rejected(rejected_donors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    unique: List[Dict[str, Any]] = []
    for r in rejected_donors:
        key = (r.get("facility_id"), r.get("target_facility_id"), r.get("reason"))
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def _build_transfer_explanation(
    ctx: OptimizationContext,
    *,
    src_fid: str,
    dst_fid: str,
    route_id: str,
    qty_sum: int,
    rescue_units: int,
    safety_passed: bool,
) -> Dict[str, Any]:
    med = ctx.medicine
    return {
        "summary": (
            f"Transfer {qty_sum} units of {med.generic_name} ({med.strength}) from {ctx.facilities[src_fid].name} "
            f"to {ctx.facilities[dst_fid].name} via {route_id}."
        ),
        "why_recipient_needs": (
            f"{dst_fid} has {ctx.facility_profiles[dst_fid]['usable']} usable units and projected 14-day shortfall of "
            f"{ctx.recipient_need[dst_fid]} units (demand ~{ctx.facility_profiles[dst_fid]['daily_demand']}/day)."
        ),
        "why_donor_selected": (
            f"{src_fid} holds {ctx.facility_profiles[src_fid]['usable']} usable units with safe surplus "
            f"{ctx.donor_surplus[src_fid]} units above its {ctx.facility_profiles[src_fid]['reserve']}-unit emergency reserve."
        ),
        "expiry_rescue_note": (
            f"Rescues {rescue_units} near-expiry units expiring within 30 days."
            if rescue_units > 0
            else "Standard non-expiring surplus transfer."
        ),
        "donor_reserve_protected": safety_passed,
        "rejected_or_capped_donors": ctx.rejected_donors[:8],
    }


def _persist_proposal_record(
    db: Session,
    *,
    prop_id: str,
    src_fid: str,
    dst_fid: str,
    medicine_id: str,
    route_id: str,
    qty_sum: int,
    transfer_cost_inr: float,
    rescue_units: int,
    status_name: str,
    safety_report: Dict[str, Any],
    explanation: Dict[str, Any],
    items_out: List[Dict[str, Any]],
    actor: str,
) -> int:
    if db.get(TransferProposal, prop_id) is not None:
        return 0
    prop = TransferProposal(
        proposal_id=prop_id,
        idempotency_key=f"auto-{prop_id}",
        from_facility_id=src_fid,
        to_facility_id=dst_fid,
        medicine_id=medicine_id,
        route_id=route_id,
        quantity=qty_sum,
        status="PROPOSED",
        transfer_cost_inr=transfer_cost_inr,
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
    return 1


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
    ctx = load_optimization_context(db, medicine_id, as_of=as_of, horizon_days=horizon_days)
    if not ctx.recipient_need or not ctx.donor_surplus:
        solver_status = "NO_TRANSFER_NEEDED" if not ctx.recipient_need else "NO_SAFE_DONOR"
        return _empty_redistribution_response(ctx, solver_status)

    bundle = build_cpsat_model(ctx, policy="shortage_first")
    if not bundle.x:
        return _empty_redistribution_response(ctx, "INFEASIBLE_CONSTRAINTS")

    status_name, raw_transfers, received_by_dst = solve_cpsat_and_extract(db, ctx, bundle)
    created_count = 0
    transfers: List[Dict[str, Any]] = []
    total_allocated = 0

    for raw in raw_transfers:
        src_fid = raw["from_facility_id"]
        dst_fid = raw["to_facility_id"]
        route = raw["route"]
        items_out = raw["items"]
        qty_sum = raw["quantity"]
        safety_report = raw["safety_report"]
        total_allocated += qty_sum
        rescue_units = sum(i["quantity"] for i in items_out if i["days_to_expiry"] <= _EXPIRY_RESCUE_WINDOW_DAYS)

        explanation = _build_transfer_explanation(
            ctx,
            src_fid=src_fid,
            dst_fid=dst_fid,
            route_id=route.route_id,
            qty_sum=qty_sum,
            rescue_units=rescue_units,
            safety_passed=safety_report["passed"],
        )
        prop_id = f"TP-{medicine_id}-{src_fid}-{dst_fid}-{ctx.sim_date.strftime('%Y%m%d')}"
        if persist_proposals:
            created_count += _persist_proposal_record(
                db,
                prop_id=prop_id,
                src_fid=src_fid,
                dst_fid=dst_fid,
                medicine_id=medicine_id,
                route_id=route.route_id,
                qty_sum=qty_sum,
                transfer_cost_inr=route.fixed_trip_cost_inr,
                rescue_units=rescue_units,
                status_name=status_name,
                safety_report=safety_report,
                explanation=explanation,
                items_out=items_out,
                actor=actor,
            )

        transfers.append(
            {
                "proposal_id": prop_id,
                "from_facility_id": src_fid,
                "from_facility_name": ctx.facilities[src_fid].name,
                "to_facility_id": dst_fid,
                "to_facility_name": ctx.facilities[dst_fid].name,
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

    if persist_proposals and raw_transfers:
        db.commit()

    unique_rejected = _deduplicate_rejected(ctx.rejected_donors)
    total_need = sum(ctx.recipient_need.values())
    return {
        "medicine_id": medicine_id,
        "medicine_name": f"{ctx.medicine.generic_name} {ctx.medicine.strength}",
        "as_of_date": ctx.sim_date.isoformat(),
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
            for k, v in sorted(ctx.recipient_need.items())
        ],
        "proposals_created": created_count,
        "transfers": transfers,
        "rejected_donors": unique_rejected[:20],
        "excluded_batches": ctx.excluded_batches[:20],
        "facility_profiles": ctx.facility_profiles,
    }
