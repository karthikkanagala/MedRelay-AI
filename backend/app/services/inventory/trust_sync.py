from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import false, func, select, update
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import (
    Facility,
    InventoryBatch,
    InventoryTransaction,
    Medicine,
    User,
)
from backend.app.services.auth import record_audit
from backend.app.services.cache_utils import bump_cache_epoch
from backend.app.services.forecasting import refresh_inventory_alerts

_FORBIDDEN_SYNC_ACTIONS = ("APPROVE_TRANSFER", "RESERVE_TRANSFER", "DISPATCH_TRANSFER")


def get_inventory_reconciliation_and_staleness(db: Session) -> Dict[str, Any]:
    """F066 & F067: Reconcile batch quantities with ledger transactions and detect stale verifications."""
    as_of = settings.sim_date
    batches = db.scalars(select(InventoryBatch)).all()
    tx_sums: Dict[str, int] = {
        str(bid): int(total)
        for bid, total in db.execute(
            select(InventoryTransaction.batch_id, func.coalesce(func.sum(InventoryTransaction.quantity_delta), 0))
            .where(InventoryTransaction.batch_id.is_not(None))
            .group_by(InventoryTransaction.batch_id)
        ).all()
        if bid is not None
    }

    mismatches = []
    stale_batches = []
    for b in batches:
        ledger_qty = int(tx_sums.get(b.batch_id, 0))
        if ledger_qty != b.quantity:
            mismatches.append(
                {
                    "batch_id": b.batch_id,
                    "facility_id": b.facility_id,
                    "medicine_id": b.medicine_id,
                    "batch_quantity": b.quantity,
                    "ledger_sum": ledger_qty,
                    "delta": b.quantity - ledger_qty,
                }
            )
        age_days = (as_of - b.last_verified_date).days
        if age_days > settings.stale_inventory_days:
            stale_batches.append(
                {
                    "batch_id": b.batch_id,
                    "facility_id": b.facility_id,
                    "medicine_id": b.medicine_id,
                    "last_verified_date": b.last_verified_date.isoformat(),
                    "days_since_verified": age_days,
                    "policy": settings.stale_policy,
                }
            )

    return {
        "as_of_date": as_of.isoformat(),
        "stale_threshold_days": settings.stale_inventory_days,
        "stale_policy": settings.stale_policy,
        "total_batches_checked": len(batches),
        "reconciliation_mismatch_count": len(mismatches),
        "reconciliation_status": "RECONCILED" if not mismatches else "MISMATCH",
        "mismatches": mismatches,
        "stale_batch_count": len(stale_batches),
        "stale_batches": stale_batches[:50],
    }


def decode_batch_qr_payload(db: Session, *, payload_text: str) -> Dict[str, Any]:
    """F064: Decode structured QR/barcode batch tag or look up existing batch ID."""
    raw = payload_text.strip()
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) >= 6 and parts[0].upper() == "MEDRELAY":
        _, bid, fid, mid, qty_s, exp_s = parts[:6]
        qual = parts[6] if len(parts) > 6 else "usable"
        med = db.get(Medicine, mid)
        fac = db.get(Facility, fid)
        return {
            "decoded": True,
            "format": "MEDRELAY_QR_V1",
            "batch_id": bid,
            "facility_id": fid,
            "facility_exists": fac is not None,
            "medicine_id": mid,
            "medicine_identity": f"{med.generic_name} {med.strength}" if med else "UNKNOWN",
            "quantity": int(qty_s) if qty_s.isdigit() else 0,
            "expiry_date": exp_s,
            "quality_status": qual,
        }

    existing = db.get(InventoryBatch, raw)
    if existing:
        med = db.get(Medicine, existing.medicine_id)
        return {
            "decoded": True,
            "format": "EXISTING_BATCH_LOOKUP",
            "batch_id": existing.batch_id,
            "facility_id": existing.facility_id,
            "facility_exists": True,
            "medicine_id": existing.medicine_id,
            "medicine_identity": f"{med.generic_name} {med.strength}" if med else existing.medicine_id,
            "quantity": existing.quantity,
            "expiry_date": existing.expiry_date.isoformat(),
            "quality_status": existing.quality_status,
        }
    return {
        "decoded": False,
        "format": "UNRECOGNIZED",
        "raw": raw,
        "note": "Use format MEDRELAY|BATCH_ID|F001|M001|50|2027-06-30|usable or an existing batch ID.",
    }


def compute_trust_stock_scores(db: Session) -> Dict[str, Any]:
    """F065 & F079: Transparent facility TrustStock score (0-100) + unusual stock movement flags."""
    as_of = settings.sim_date
    facilities = db.scalars(select(Facility).order_by(Facility.facility_id)).all()
    batches = db.scalars(select(InventoryBatch)).all()
    recon = get_inventory_reconciliation_and_staleness(db)
    mismatch_facs = {m["facility_id"] for m in recon["mismatches"]}

    txs = db.scalars(select(InventoryTransaction)).all()
    anomalous_movements: List[Dict[str, Any]] = []
    fac_anomaly_count: Dict[str, int] = {}
    for tx in txs:
        if tx.tx_type in ("ADJUSTMENT", "DISPENSE") and tx.quantity_delta <= -50:
            fac_anomaly_count[tx.facility_id] = fac_anomaly_count.get(tx.facility_id, 0) + 1
            anomalous_movements.append(
                {
                    "tx_id": tx.id,
                    "tx_date": tx.tx_date.isoformat(),
                    "facility_id": tx.facility_id,
                    "medicine_id": tx.medicine_id,
                    "batch_id": tx.batch_id,
                    "tx_type": tx.tx_type,
                    "quantity_delta": tx.quantity_delta,
                    "note": "Flagged for audit review (unusual movement magnitude; not an accusation of misconduct).",
                }
            )

    batches_by_fac: Dict[str, List[InventoryBatch]] = {}
    for b in batches:
        batches_by_fac.setdefault(b.facility_id, []).append(b)

    facility_scores: List[Dict[str, Any]] = []
    for f in facilities:
        flist = batches_by_fac.get(f.facility_id, [])
        stale_days = (as_of - f.last_verified_date).days
        freshness_pts = max(0.0, 25.0 - max(0, stale_days) * 5.0)
        completeness_pts = 20.0 if all(b.expiry_date and b.quality_status for b in flist) else 10.0
        duplicate_pts = 15.0  # enforced by PK + upload validation
        recon_pts = 0.0 if f.facility_id in mismatch_facs else 20.0
        anom_cnt = fac_anomaly_count.get(f.facility_id, 0)
        movement_pts = max(0.0, 10.0 - anom_cnt * 5.0)
        verify_pts = 10.0 if stale_days <= settings.stale_inventory_days else 4.0

        score = round(freshness_pts + completeness_pts + duplicate_pts + recon_pts + movement_pts + verify_pts, 1)
        band = "HIGH_TRUST" if score >= 85 else "MODERATE_TRUST" if score >= 65 else "UNRELIABLE"
        facility_scores.append(
            {
                "facility_id": f.facility_id,
                "facility_name": f.name,
                "trust_score": score,
                "band": band,
                "last_verified_date": f.last_verified_date.isoformat(),
                "stale_days": stale_days,
                "batch_count": len(flist),
                "reconciled": f.facility_id not in mismatch_facs,
                "unusual_movements": anom_cnt,
                "recommendation_warning": score < 70,
            }
        )

    return {
        "as_of_date": as_of.isoformat(),
        "scoring_weights": {
            "freshness_25": "25 pts (deducts 5/day past simulation date)",
            "completeness_20": "20 pts (expiry & quality metadata complete)",
            "deduplication_15": "15 pts (unique batch enforcement)",
            "reconciliation_20": "20 pts (batch ledger matches transaction sums)",
            "movement_stability_10": "10 pts (absence of unusual unexplained adjustments)",
            "manual_verification_10": "10 pts (verified within stale threshold)",
        },
        "disclaimer": "TrustStock is a deterministic data-quality score (0-100), distinct from statistical demand/stockout probabilities.",
        "network_average_trust_score": round(sum(x["trust_score"] for x in facility_scores) / max(1, len(facility_scores)), 1),
        "facility_scores": facility_scores,
        "unusual_movements": anomalous_movements[:30],
    }


def _process_single_sync_record(
    db: Session,
    rec: Dict[str, Any],
    *,
    as_of: dt.date,
) -> Tuple[str, Dict[str, Any], Optional[tuple[str, str]]]:
    tx_id = str(rec.get("tx_id", "")).strip()
    bid = str(rec.get("batch_id", "")).strip()
    observed_qty = rec.get("observed_quantity")
    expected_version_qty = rec.get("expected_version_qty")
    action_type = str(rec.get("action_type", "CYCLE_COUNT")).upper()

    if action_type in _FORBIDDEN_SYNC_ACTIONS:
        return "conflict", {"tx_id": tx_id, "batch_id": bid, "reason": "Offline transfer approvals are strictly forbidden by safety policy."}, None
    if not tx_id or not bid:
        return "conflict", {"tx_id": tx_id, "batch_id": bid, "reason": "Missing tx_id or batch_id"}, None

    already = db.scalar(select(InventoryTransaction).where(InventoryTransaction.reference_id == tx_id))
    if already is not None:
        return "skipped", {"tx_id": tx_id, "batch_id": bid, "status": "already_synced"}, None

    batch = db.get(InventoryBatch, bid)
    if batch is None:
        return "conflict", {"tx_id": tx_id, "batch_id": bid, "reason": f"Batch {bid} not found"}, None

    revision = rec.get("expected_revision")
    server_revision = db.scalar(select(func.max(InventoryTransaction.id)).where(InventoryTransaction.batch_id == bid)) or 0
    if expected_version_qty is None or int(expected_version_qty) != batch.quantity or (
        revision is not None and revision != server_revision
    ):
        return (
            "conflict",
            {
                "tx_id": tx_id,
                "batch_id": bid,
                "reason": "Batch snapshot has changed or is missing. Review the current stock and recount.",
            },
            None,
        )

    if observed_qty is None or int(observed_qty) < batch.reserved_quantity:
        return (
            "conflict",
            {
                "tx_id": tx_id,
                "batch_id": bid,
                "reason": f"Invalid observed_quantity ({observed_qty}) below reserved_quantity ({batch.reserved_quantity})",
            },
            None,
        )

    delta = int(observed_qty) - batch.quantity
    batch.quantity = int(observed_qty)
    batch.last_verified_date = as_of
    db.add(
        InventoryTransaction(
            tx_date=as_of,
            facility_id=batch.facility_id,
            medicine_id=batch.medicine_id,
            batch_id=batch.batch_id,
            tx_type="ADJUSTMENT",
            quantity_delta=delta,
            reference_id=tx_id,
            notes=f"Offline sync cycle count ({action_type})",
        )
    )
    db.flush()
    return (
        "synced",
        {"tx_id": tx_id, "batch_id": bid, "delta": delta, "new_qty": batch.quantity},
        (batch.facility_id, batch.medicine_id),
    )


def sync_offline_records(db: Session, *, records: List[Dict[str, Any]], user: User) -> Dict[str, Any]:
    """F068 & F069: Idempotent offline-first inventory count/verification synchronization with conflict detection."""
    if user.role not in ("admin", "pharmacist"):
        raise HTTPException(status_code=403, detail="Only admin or pharmacist can sync offline inventory logs")

    as_of = settings.sim_date
    synced: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    skipped_idempotent: List[Dict[str, Any]] = []
    affected: set[tuple[str, str]] = set()

    # Take SQLite's writer lock before reading prior sync IDs and batch revisions.
    db.execute(update(InventoryBatch).where(false()).values(quantity=InventoryBatch.quantity))
    for rec in records:
        outcome, payload, fm_key = _process_single_sync_record(db, rec, as_of=as_of)
        if outcome == "synced":
            synced.append(payload)
            if fm_key is not None:
                affected.add(fm_key)
        elif outcome == "conflict":
            conflicts.append(payload)
        else:
            skipped_idempotent.append(payload)

    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action="OFFLINE_INVENTORY_SYNC",
        entity_type="sync_batch",
        entity_id=str(len(records)),
        details={"synced": len(synced), "conflicts": len(conflicts), "idempotent_skipped": len(skipped_idempotent)},
    )
    refresh_inventory_alerts(db, affected)
    db.commit()
    bump_cache_epoch()
    return {
        "synced_count": len(synced),
        "conflict_count": len(conflicts),
        "idempotent_skipped_count": len(skipped_idempotent),
        "synced": synced,
        "conflicts": conflicts,
        "skipped_idempotent": skipped_idempotent,
    }
