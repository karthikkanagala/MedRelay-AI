from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any, Dict, List, Sequence, cast

from fastapi import HTTPException, status
from sqlalchemy import false, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import (
    InventoryBatch,
    InventoryReservation,
    InventoryTransaction,
    Medicine,
    TransferItem,
    TransferProposal,
    TransportRoute,
    User,
)
from backend.app.services.auth import record_audit
from backend.app.services.cache_utils import bump_cache_epoch
from backend.app.services.forecasting import refresh_inventory_alerts
from backend.app.services.safety_validator import verify_transfer_safety

ALLOWED_TRANSITIONS = {
    "PROPOSED": {"APPROVED", "REJECTED", "CANCELLED"},
    "APPROVED": {"RESERVED", "REJECTED", "CANCELLED"},
    "RESERVED": {"IN_TRANSIT", "CANCELLED"},
    "IN_TRANSIT": {"RECEIVED", "CANCELLED"},
    "RECEIVED": set(),
    "REJECTED": set(),
    "CANCELLED": set(),
}


def create_transfer_proposal(
    db: Session,
    *,
    idempotency_key: str,
    from_facility_id: str,
    to_facility_id: str,
    medicine_id: str,
    route_id: str,
    items: List[Dict[str, Any]],
    user: User,
) -> TransferProposal:
    existing = db.scalar(
        select(TransferProposal).where(TransferProposal.idempotency_key == idempotency_key)
    )
    if existing is not None:
        return existing

    safety = verify_transfer_safety(
        db,
        from_facility_id=from_facility_id,
        to_facility_id=to_facility_id,
        medicine_id=medicine_id,
        route_id=route_id,
        items=items,
    )
    if not safety["passed"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Transfer failed safety verification", "violations": safety["violations"]},
        )

    route = db.get(TransportRoute, route_id)
    total_qty = sum(int(i["quantity"]) for i in items)
    as_of = settings.sim_date
    rescue_units = 0
    prop_id = f"TP-{medicine_id}-{from_facility_id}-{to_facility_id}-{uuid.uuid4().hex[:6].upper()}"
    prop = TransferProposal(
        proposal_id=prop_id,
        idempotency_key=idempotency_key,
        from_facility_id=from_facility_id,
        to_facility_id=to_facility_id,
        medicine_id=medicine_id,
        route_id=route_id,
        quantity=total_qty,
        status="PROPOSED",
        transfer_cost_inr=route.fixed_trip_cost_inr if route else 0.0,
        expiry_rescue_units=0,
        solver_status="MANUAL",
        safety_verified=True,
        safety_report_json=json.dumps(safety),
        explanation_json=json.dumps({"summary": f"Manual proposal {from_facility_id} -> {to_facility_id} for {total_qty} units."}),
        created_by=user.username,
    )
    db.add(prop)
    db.flush()

    for it in items:
        batch = db.get(InventoryBatch, it["batch_id"])
        if batch is None:
            raise HTTPException(status_code=404, detail=f"Batch {it['batch_id']} not found")
        if (batch.expiry_date - as_of).days <= 30:
            rescue_units += int(it["quantity"])
        db.add(
            TransferItem(
                proposal_id=prop_id,
                batch_id=batch.batch_id,
                medicine_id=medicine_id,
                quantity=int(it["quantity"]),
                expiry_date=batch.expiry_date,
            )
        )
    prop.expiry_rescue_units = rescue_units
    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action="CREATE_TRANSFER_PROPOSAL",
        entity_type="transfer_proposal",
        entity_id=prop_id,
        details={"quantity": total_qty, "items": items},
    )
    db.commit()
    bump_cache_epoch()
    db.refresh(prop)
    return prop


def _revalidate_proposal_safety(
    db: Session,
    prop: TransferProposal,
    items: Sequence[TransferItem],
    *,
    target_status: str,
    as_of: dt.date,
) -> None:
    if target_status not in ("APPROVED", "RESERVED", "IN_TRANSIT"):
        return
    check_items = [{"batch_id": it.batch_id, "quantity": it.quantity} for it in items]
    owned: Dict[str, int] = {}
    if target_status == "IN_TRANSIT":
        reservations = db.scalars(
            select(InventoryReservation).where(
                InventoryReservation.proposal_id == prop.proposal_id,
                InventoryReservation.status == "ACTIVE",
            )
        ).all()
        owned = {r.batch_id: r.reserved_qty for r in reservations}
        if owned != {it.batch_id: it.quantity for it in items}:
            raise HTTPException(status_code=409, detail="Reservation no longer matches this shipment")
    safety = verify_transfer_safety(
        db,
        from_facility_id=prop.from_facility_id,
        to_facility_id=prop.to_facility_id,
        medicine_id=prop.medicine_id,
        route_id=prop.route_id,
        items=check_items,
        as_of=as_of,
        owned_reservations=owned,
    )
    prop.safety_verified = safety["passed"]
    prop.safety_report_json = json.dumps(safety)
    if not safety["passed"]:
        db.flush()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Safety verification failed", "violations": safety["violations"]},
        )


def _apply_reserved_state(db: Session, prop: TransferProposal, items: Sequence[TransferItem]) -> None:
    for it in items:
        dup = db.scalar(
            select(InventoryReservation).where(
                InventoryReservation.proposal_id == prop.proposal_id,
                InventoryReservation.batch_id == it.batch_id,
            )
        )
        if dup is not None:
            db.rollback()
            raise HTTPException(status_code=409, detail=f"Duplicate reservation for batch {it.batch_id}")

        upd = cast(
            CursorResult[Any],
            db.execute(
                update(InventoryBatch)
                .where(
                    InventoryBatch.batch_id == it.batch_id,
                    InventoryBatch.quality_status == "usable",
                    (InventoryBatch.quantity - InventoryBatch.reserved_quantity) >= it.quantity,
                )
                .values(reserved_quantity=InventoryBatch.reserved_quantity + it.quantity)
            ),
        )
        if upd.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"Insufficient unreserved stock on batch {it.batch_id} during atomic reservation",
            )
        db.add(
            InventoryReservation(
                proposal_id=prop.proposal_id,
                batch_id=it.batch_id,
                facility_id=prop.from_facility_id,
                medicine_id=prop.medicine_id,
                reserved_qty=it.quantity,
                status="ACTIVE",
            )
        )


def _apply_received_state(db: Session, prop: TransferProposal, items: Sequence[TransferItem], *, as_of: dt.date) -> None:
    med = db.get(Medicine, prop.medicine_id)
    for it in items:
        upd = cast(
            CursorResult[Any],
            db.execute(
                update(InventoryBatch)
                .where(
                    InventoryBatch.batch_id == it.batch_id,
                    InventoryBatch.quantity >= it.quantity,
                    InventoryBatch.reserved_quantity >= it.quantity,
                )
                .values(
                    quantity=InventoryBatch.quantity - it.quantity,
                    reserved_quantity=InventoryBatch.reserved_quantity - it.quantity,
                )
            ),
        )
        if upd.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail=f"Failed to deduct stock from batch {it.batch_id}")

        db.execute(
            update(InventoryReservation)
            .where(
                InventoryReservation.proposal_id == prop.proposal_id,
                InventoryReservation.batch_id == it.batch_id,
                InventoryReservation.status == "ACTIVE",
            )
            .values(status="CONSUMED")
        )
        src_batch = db.get(InventoryBatch, it.batch_id)
        quality_status = src_batch.quality_status if src_batch is not None else "usable"
        dest_batch_id = f"B-{prop.to_facility_id}-{prop.medicine_id}-TRF-{prop.proposal_id[-6:]}-{it.id}"
        db.add(
            InventoryBatch(
                batch_id=dest_batch_id,
                facility_id=prop.to_facility_id,
                medicine_id=prop.medicine_id,
                quantity=it.quantity,
                reserved_quantity=0,
                received_date=as_of,
                expiry_date=it.expiry_date,
                quality_status=quality_status,
                last_verified_date=as_of,
                cold_chain_required=med.cold_chain_required if med else False,
                unit_cost_inr=med.unit_cost_inr if med else 0.0,
            )
        )
        db.add(
            InventoryTransaction(
                tx_date=as_of,
                facility_id=prop.from_facility_id,
                medicine_id=prop.medicine_id,
                batch_id=it.batch_id,
                tx_type="TRANSFER_OUT",
                quantity_delta=-it.quantity,
                reference_id=prop.proposal_id,
                notes=f"Transferred to {prop.to_facility_id}",
            )
        )
        db.add(
            InventoryTransaction(
                tx_date=as_of,
                facility_id=prop.to_facility_id,
                medicine_id=prop.medicine_id,
                batch_id=dest_batch_id,
                tx_type="TRANSFER_IN",
                quantity_delta=it.quantity,
                reference_id=prop.proposal_id,
                notes=f"Received from {prop.from_facility_id} (source {it.batch_id})",
            )
        )


def _release_active_reservations(db: Session, proposal_id: str) -> None:
    active_res = db.scalars(
        select(InventoryReservation).where(
            InventoryReservation.proposal_id == proposal_id,
            InventoryReservation.status == "ACTIVE",
        )
    ).all()
    for r in active_res:
        db.execute(
            update(InventoryBatch)
            .where(
                InventoryBatch.batch_id == r.batch_id,
                InventoryBatch.reserved_quantity >= r.reserved_qty,
            )
            .values(reserved_quantity=InventoryBatch.reserved_quantity - r.reserved_qty)
        )
        r.status = "RELEASED"


def transition_transfer_state(
    db: Session,
    *,
    proposal_id: str,
    target_status: str,
    user: User,
    reason: str | None = None,
    commit: bool = True,
) -> TransferProposal:
    """Atomic state machine transition with conditional updates, reservation locking, and safety revalidation."""
    if user.role not in ("admin", "pharmacist"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admin or pharmacist roles may approve, reserve, dispatch, or receive transfers.",
        )

    # Serialize verification and state changes with recalls and competing reservations.
    db.execute(update(TransferProposal).where(false()).values(status=TransferProposal.status))
    prop = db.get(TransferProposal, proposal_id, populate_existing=True)
    if prop is None:
        raise HTTPException(status_code=404, detail="Transfer proposal not found")

    if prop.status == target_status:
        return prop

    if target_status not in ALLOWED_TRANSITIONS.get(prop.status, set()):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invalid transition {prop.status} -> {target_status}",
        )

    items = db.scalars(select(TransferItem).where(TransferItem.proposal_id == proposal_id)).all()
    if not items:
        raise HTTPException(status_code=400, detail="Proposal has no batch items")

    as_of = settings.sim_date
    _revalidate_proposal_safety(db, prop, items, target_status=target_status, as_of=as_of)

    res = cast(
        CursorResult[Any],
        db.execute(
            update(TransferProposal)
            .where(
                TransferProposal.proposal_id == proposal_id,
                TransferProposal.status == prop.status,
            )
            .values(
                status=target_status,
                approved_by=user.username if target_status == "APPROVED" else prop.approved_by,
                updated_at=dt.datetime.now(dt.timezone.utc),
            )
        ),
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Concurrent modification detected on transfer proposal")

    if target_status == "RESERVED":
        _apply_reserved_state(db, prop, items)
    elif target_status == "RECEIVED":
        _apply_received_state(db, prop, items, as_of=as_of)
    elif target_status in ("CANCELLED", "REJECTED"):
        _release_active_reservations(db, proposal_id)

    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action=f"TRANSFER_{target_status}",
        entity_type="transfer_proposal",
        entity_id=proposal_id,
        details={"target_status": target_status, "reason": reason},
    )
    if target_status in ("RESERVED", "RECEIVED", "CANCELLED", "REJECTED"):
        refresh_inventory_alerts(db, {(prop.from_facility_id, prop.medicine_id), (prop.to_facility_id, prop.medicine_id)})
    if commit:
        db.commit()
        bump_cache_epoch()
    else:
        db.flush()
    db.refresh(prop)
    return prop


def recall_batch(db: Session, *, batch_id: str, reason: str, user: User) -> Dict[str, Any]:
    """F074: Quarantine/recall a batch and cancel/release any open transfer proposals using it."""
    if user.role not in ("admin", "pharmacist"):
        raise HTTPException(status_code=403, detail="Insufficient permissions for batch recall")

    batch = db.get(InventoryBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail=f"Batch {batch_id} not found")

    pending = [batch]
    visited = set()
    affected = set()
    released_proposals = []
    while pending:
        current = pending.pop()
        if current.batch_id in visited:
            continue
        visited.add(current.batch_id)
        current.quality_status = "recalled"
        affected.add((current.facility_id, current.medicine_id))
        db.flush()
        for item in db.scalars(select(TransferItem).where(TransferItem.batch_id == current.batch_id)).all():
            prop = db.get(TransferProposal, item.proposal_id)
            if prop is None:
                continue
            if prop.status == "RECEIVED":
                # Receipt IDs also resolve lots created by older versions of the demo.
                child_id = f"B-{prop.to_facility_id}-{prop.medicine_id}-TRF-{prop.proposal_id[-6:]}-{item.id}"
                child = db.get(InventoryBatch, child_id)
                if child:
                    pending.append(child)
            elif prop.status in ("PROPOSED", "APPROVED", "RESERVED"):
                transition_transfer_state(db, proposal_id=prop.proposal_id, target_status="CANCELLED",
                                          user=user, reason=f"Lot recall: {batch_id}", commit=False)
                released_proposals.append(prop.proposal_id)
    refresh_inventory_alerts(db, affected)
    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action="BATCH_RECALL",
        entity_type="inventory_batch",
        entity_id=batch_id,
        details={"reason": reason, "cancelled_proposals": released_proposals},
    )
    db.commit()
    bump_cache_epoch()
    return {
        "batch_id": batch_id,
        "quality_status": batch.quality_status,
        "cancelled_proposals": released_proposals,
        "reason": reason,
    }
