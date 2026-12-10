from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.dependencies import db_scope_key, limit_heavy_concurrency
from backend.app.models import (
    Facility,
    InventoryReservation,
    Medicine,
    TransferItem,
    TransferProposal,
    User,
)
from backend.app.schemas import (
    CreateTransferProposalRequest,
    CreateTransferProposalResponse,
    GenericPayloadResponse,
    OptimizeRedistributionRequest,
    PlanBRequest,
    TransferProposalResponse,
    TransferSafetyReportResponse,
    TransferTransitionResponse,
    TransitionRequest,
)
from backend.app.services.auth import get_current_user, require_roles
from backend.app.services.cache_utils import cached_epoch_call
from backend.app.services.demo_sandbox import demo_sandbox
from backend.app.services.equity_planb import (
    compare_equity_policies,
    generate_plan_b,
    generate_proactive_repositioning,
)
from backend.app.services.expiry import compute_advanced_expiry_intelligence, compute_expiry_shield_report
from backend.app.services.governance import create_transfer_proposal, transition_transfer_state
from backend.app.services.rate_limit import limit_requests
from backend.app.services.redistribution import optimize_redistribution_for_medicine
from backend.app.services.safety_validator import verify_transfer_safety

router = APIRouter(tags=["ExpiryShield, Redistribution & Governance"])


@router.get("/api/expiry-shield", response_model=GenericPayloadResponse)
def expiry_shield(
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_expiry_shield_report(db, horizon_days=horizon_days)


@router.get("/api/expiry-shield/advanced", response_model=GenericPayloadResponse)
def expiry_shield_advanced(
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_advanced_expiry_intelligence(db, horizon_days=horizon_days)


@router.post(
    "/api/redistribution/optimize",
    response_model=GenericPayloadResponse,
    dependencies=[Depends(limit_requests("redistribution_optimize", 30)), Depends(limit_heavy_concurrency)],
)
def run_redistribution_optimizer(
    payload: OptimizeRedistributionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    if user.role == "demo_reviewer":
        res = optimize_redistribution_for_medicine(
            db,
            payload.medicine_id,
            horizon_days=payload.horizon_days,
            actor=user.username,
            persist_proposals=False,
        )
        if payload.persist_proposals:
            sid = getattr(user, "demo_session_id", user.username)
            res["proposals_created"] = demo_sandbox.create_proposals_from_optimizer(
                db, sid, opt_result=res, actor=user.username
            )
            res["sandbox_isolated"] = True
        return res
    if payload.persist_proposals and user.role not in ("admin", "pharmacist"):
        raise HTTPException(status_code=403, detail="Auditor role cannot persist new transfer proposals")
    return optimize_redistribution_for_medicine(
        db,
        payload.medicine_id,
        horizon_days=payload.horizon_days,
        actor=user.username,
        persist_proposals=payload.persist_proposals,
    )


@router.get("/api/redistribution/proposals", response_model=List[TransferProposalResponse])
def list_transfer_proposals(
    status_filter: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    if user.role == "demo_reviewer":
        sid = getattr(user, "demo_session_id", user.username)
        return demo_sandbox.list_proposals(db, sid, status_filter=status_filter, medicine_id=medicine_id)
    facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    q = select(TransferProposal).order_by(desc(TransferProposal.created_at))
    if status_filter:
        q = q.where(TransferProposal.status == status_filter)
    if medicine_id:
        q = q.where(TransferProposal.medicine_id == medicine_id)
    props = db.scalars(q).all()
    if not props:
        return []

    prop_ids = [p.proposal_id for p in props]
    items_by_prop: Dict[str, List[TransferItem]] = {}
    for item in db.scalars(select(TransferItem).where(TransferItem.proposal_id.in_(prop_ids))).all():
        items_by_prop.setdefault(item.proposal_id, []).append(item)

    out = []
    for p in props:
        med = medicines[p.medicine_id]
        items = items_by_prop.get(p.proposal_id, [])
        out.append(
            {
                "proposal_id": p.proposal_id,
                "from_facility_id": p.from_facility_id,
                "from_facility_name": facilities.get(p.from_facility_id, p.from_facility_id),
                "to_facility_id": p.to_facility_id,
                "to_facility_name": facilities.get(p.to_facility_id, p.to_facility_id),
                "medicine_id": p.medicine_id,
                "medicine_name": f"{med.generic_name} {med.strength}",
                "route_id": p.route_id,
                "quantity": p.quantity,
                "status": p.status,
                "transfer_cost_inr": p.transfer_cost_inr,
                "expiry_rescue_units": p.expiry_rescue_units,
                "solver_status": p.solver_status,
                "safety_verified": p.safety_verified,
                "safety_report": json.loads(p.safety_report_json),
                "explanation": json.loads(p.explanation_json),
                "created_by": p.created_by,
                "approved_by": p.approved_by,
                "created_at": p.created_at.isoformat(),
                "updated_at": p.updated_at.isoformat(),
                "items": [
                    {
                        "batch_id": it.batch_id,
                        "quantity": it.quantity,
                        "expiry_date": it.expiry_date.isoformat(),
                    }
                    for it in items
                ],
            }
        )
    return out


@router.post("/api/redistribution/proposals", response_model=CreateTransferProposalResponse)
def create_manual_proposal(
    payload: CreateTransferProposalRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    prop = create_transfer_proposal(
        db,
        idempotency_key=payload.idempotency_key,
        from_facility_id=payload.from_facility_id,
        to_facility_id=payload.to_facility_id,
        medicine_id=payload.medicine_id,
        route_id=payload.route_id,
        items=[it.model_dump() for it in payload.items],
        user=user,
    )
    return {"proposal_id": prop.proposal_id, "status": prop.status, "safety_verified": prop.safety_verified}


@router.post("/api/transfers/{proposal_id}/transition", response_model=TransferTransitionResponse)
def transition_proposal(
    proposal_id: str,
    payload: TransitionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist", "demo_reviewer")),
) -> Dict[str, Any]:
    if user.role == "demo_reviewer":
        sid = getattr(user, "demo_session_id", user.username)
        updated = demo_sandbox.transition_proposal(
            db,
            sid,
            proposal_id=proposal_id,
            target_status=payload.target_status,
            user=user,
            reason=payload.reason,
        )
        return {
            "proposal_id": updated["proposal_id"],
            "status": updated["status"],
            "approved_by": updated["approved_by"],
            "safety_verified": updated["safety_verified"],
            "updated_at": updated["updated_at"],
            "sandbox_isolated": True,
        }
    prop = transition_transfer_state(
        db,
        proposal_id=proposal_id,
        target_status=payload.target_status,
        user=user,
        reason=payload.reason,
    )
    return {
        "proposal_id": prop.proposal_id,
        "status": prop.status,
        "approved_by": prop.approved_by,
        "safety_verified": prop.safety_verified,
        "updated_at": prop.updated_at.isoformat(),
    }


@router.get("/api/transfers/{proposal_id}/safety-report", response_model=TransferSafetyReportResponse)
def get_transfer_safety_report(
    proposal_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    if user.role == "demo_reviewer":
        sid = getattr(user, "demo_session_id", user.username)
        return demo_sandbox.get_safety_report(db, sid, proposal_id)
    prop = db.get(TransferProposal, proposal_id)
    if prop is None:
        raise HTTPException(status_code=404, detail="Transfer proposal not found")
    items = db.scalars(select(TransferItem).where(TransferItem.proposal_id == proposal_id)).all()
    if prop.status in ("IN_TRANSIT", "RECEIVED"):
        return json.loads(prop.safety_report_json)
    owned = {}
    if prop.status == "RESERVED":
        owned = {
            r.batch_id: r.reserved_qty
            for r in db.scalars(
                select(InventoryReservation).where(
                    InventoryReservation.proposal_id == proposal_id,
                    InventoryReservation.status == "ACTIVE",
                )
            )
        }
    return verify_transfer_safety(
        db,
        from_facility_id=prop.from_facility_id,
        to_facility_id=prop.to_facility_id,
        medicine_id=prop.medicine_id,
        route_id=prop.route_id,
        items=[{"batch_id": it.batch_id, "quantity": it.quantity} for it in items],
        owned_reservations=owned,
    )


@router.get(
    "/api/equity/compare",
    response_model=GenericPayloadResponse,
    dependencies=[Depends(limit_heavy_concurrency)],
)
def equity_compare(
    medicine_id: str = Query(default="M001"),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compare_equity_policies(db, medicine_id=medicine_id)


@router.get("/api/redistribution/proactive", response_model=GenericPayloadResponse)
def proactive_repositioning(
    horizon_days: int = Query(default=10, ge=4, le=21),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return cached_epoch_call(
        ("proactive", db_scope_key(db), horizon_days),
        lambda: generate_proactive_repositioning(db, horizon_days=horizon_days),
    )


@router.post(
    "/api/redistribution/plan-b",
    response_model=GenericPayloadResponse,
    dependencies=[Depends(limit_requests("plan_b", 30)), Depends(limit_heavy_concurrency)],
)
def run_plan_b(
    payload: PlanBRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return generate_plan_b(
        db,
        medicine_id=payload.medicine_id,
        policy=payload.policy,
        declined_donors=payload.declined_donors,
        closed_routes=payload.closed_routes,
        recalled_batches=payload.recalled_batches,
        supplier_delay_days=payload.supplier_delay_days,
        unreliable_facilities=payload.unreliable_facilities,
    )
