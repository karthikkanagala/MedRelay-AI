from __future__ import annotations

import copy
import datetime as dt
import json
import time
import uuid
from threading import Lock
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import (
    AuditLog,
    Facility,
    InventoryBatch,
    InventoryTransaction,
    Medicine,
    TransferItem,
    TransferProposal,
    User,
)
from backend.app.services.governance import ALLOWED_TRANSITIONS
from backend.app.services.safety_validator import verify_transfer_safety


class DemoSandboxStore:
    """Bounded in-memory per-session sandbox so interactive demos run end-to-end without mutating shared SQLite."""

    def __init__(self, max_sessions: int = 50, ttl_seconds: int = 3600) -> None:
        self._max_sessions = max_sessions
        self._ttl_seconds = ttl_seconds
        self._lock = Lock()
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def _prune_locked(self, now: float) -> None:
        expired = [sid for sid, state in self._sessions.items() if now - state["touched"] > self._ttl_seconds]
        for sid in expired:
            del self._sessions[sid]
        while len(self._sessions) >= self._max_sessions:
            oldest_sid = min(self._sessions.keys(), key=lambda k: self._sessions[k]["touched"])
            del self._sessions[oldest_sid]

    def _get_or_init_session(self, db: Session, session_id: str) -> Dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            state = self._sessions.get(session_id)
            if state is not None:
                state["touched"] = now
                return state

        # Seed initial read-only baseline proposals outside the lock
        facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
        medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
        props = db.scalars(select(TransferProposal).order_by(desc(TransferProposal.created_at))).all()
        proposals_map: Dict[str, Dict[str, Any]] = {}
        for p in props:
            med = medicines[p.medicine_id]
            items = db.scalars(select(TransferItem).where(TransferItem.proposal_id == p.proposal_id)).all()
            proposals_map[p.proposal_id] = {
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
                "sandbox_isolated": True,
            }

        with self._lock:
            existing = self._sessions.get(session_id)
            if existing is not None:
                existing["touched"] = now
                return existing
            self._prune_locked(now)
            state = {
                "touched": now,
                "proposals": proposals_map,
                "audit_logs": [],
                "offline_synced_ids": set(),
            }
            self._sessions[session_id] = state
            return state

    def list_proposals(
        self,
        db: Session,
        session_id: str,
        *,
        status_filter: Optional[str] = None,
        medicine_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        state = self._get_or_init_session(db, session_id)
        with self._lock:
            out = list(state["proposals"].values())
            if status_filter:
                out = [p for p in out if p["status"] == status_filter]
            if medicine_id:
                out = [p for p in out if p["medicine_id"] == medicine_id]
            out.sort(key=lambda p: p["created_at"], reverse=True)
            return copy.deepcopy(out)

    def create_proposals_from_optimizer(
        self,
        db: Session,
        session_id: str,
        *,
        opt_result: Dict[str, Any],
        actor: str,
    ) -> int:
        state = self._get_or_init_session(db, session_id)
        facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
        med = db.get(Medicine, opt_result["medicine_id"])
        med_name = f"{med.generic_name} {med.strength}" if med else opt_result["medicine_id"]
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        created = 0
        with self._lock:
            for tr in opt_result.get("transfers", []):
                pid = f"TP-{opt_result['medicine_id']}-{tr['from_facility_id']}-{tr['to_facility_id']}-SBX-{uuid.uuid4().hex[:6].upper()}"
                safety = tr.get("safety_report") or {"passed": True, "checks": [], "violations": []}
                state["proposals"][pid] = {
                    "proposal_id": pid,
                    "from_facility_id": tr["from_facility_id"],
                    "from_facility_name": facilities.get(tr["from_facility_id"], tr["from_facility_id"]),
                    "to_facility_id": tr["to_facility_id"],
                    "to_facility_name": facilities.get(tr["to_facility_id"], tr["to_facility_id"]),
                    "medicine_id": opt_result["medicine_id"],
                    "medicine_name": med_name,
                    "route_id": tr["route_id"],
                    "quantity": tr["quantity"],
                    "status": "PROPOSED",
                    "transfer_cost_inr": tr["transfer_cost_inr"],
                    "expiry_rescue_units": tr["expiry_rescue_units"],
                    "solver_status": opt_result.get("solver_status", "OPTIMAL"),
                    "safety_verified": bool(safety.get("passed", True)),
                    "safety_report": safety,
                    "explanation": tr.get("explanation", {}),
                    "created_by": actor,
                    "approved_by": None,
                    "created_at": now_iso,
                    "updated_at": now_iso,
                    "items": tr.get("items", []),
                    "sandbox_isolated": True,
                }
                self._append_audit_locked(
                    state,
                    actor=actor,
                    role="demo_reviewer",
                    action="CREATE_TRANSFER_PROPOSAL",
                    entity_type="transfer_proposal",
                    entity_id=pid,
                    details={"quantity": tr["quantity"], "sandbox": True},
                )
                created += 1
        return created

    def get_safety_report(self, db: Session, session_id: str, proposal_id: str) -> Dict[str, Any]:
        state = self._get_or_init_session(db, session_id)
        with self._lock:
            prop = copy.deepcopy(state["proposals"].get(proposal_id))
        if prop is None:
            raise HTTPException(status_code=404, detail="Transfer proposal not found")
        if prop["status"] in ("IN_TRANSIT", "RECEIVED"):
            return prop["safety_report"]
        return verify_transfer_safety(
            db,
            from_facility_id=prop["from_facility_id"],
            to_facility_id=prop["to_facility_id"],
            medicine_id=prop["medicine_id"],
            route_id=prop["route_id"],
            items=[{"batch_id": it["batch_id"], "quantity": it["quantity"]} for it in prop["items"]],
        )

    def transition_proposal(
        self,
        db: Session,
        session_id: str,
        *,
        proposal_id: str,
        target_status: str,
        user: User,
        reason: str | None = None,
    ) -> Dict[str, Any]:
        state = self._get_or_init_session(db, session_id)
        with self._lock:
            prop = copy.deepcopy(state["proposals"].get(proposal_id))
        if prop is None:
            raise HTTPException(status_code=404, detail="Transfer proposal not found")
        if prop["status"] == target_status:
            return prop
        if target_status not in ALLOWED_TRANSITIONS.get(prop["status"], set()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Invalid transition {prop['status']} -> {target_status}",
            )

        # Always run real safety constraints before approval, reservation, or dispatch.
        if target_status in ("APPROVED", "RESERVED", "IN_TRANSIT"):
            safety = verify_transfer_safety(
                db,
                from_facility_id=prop["from_facility_id"],
                to_facility_id=prop["to_facility_id"],
                medicine_id=prop["medicine_id"],
                route_id=prop["route_id"],
                items=[{"batch_id": it["batch_id"], "quantity": it["quantity"]} for it in prop["items"]],
            )
            if not safety["passed"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"message": "Safety verification failed", "violations": safety["violations"]},
                )
        else:
            safety = prop["safety_report"]

        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._lock:
            cur = state["proposals"].get(proposal_id)
            if cur is None:
                raise HTTPException(status_code=404, detail="Transfer proposal not found")
            cur["status"] = target_status
            cur["safety_verified"] = bool(safety.get("passed", True))
            cur["safety_report"] = safety
            if target_status == "APPROVED":
                cur["approved_by"] = user.username
            cur["updated_at"] = now_iso
            self._append_audit_locked(
                state,
                actor=user.username,
                role=user.role,
                action=f"TRANSFER_{target_status}",
                entity_type="transfer_proposal",
                entity_id=proposal_id,
                details={"reason": reason, "quantity": cur["quantity"], "sandbox": True},
            )
            return copy.deepcopy(cur)

    def list_audit_logs(
        self,
        db: Session,
        session_id: str,
        *,
        limit: int = 100,
        action: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        state = self._get_or_init_session(db, session_id)
        with self._lock:
            sbx_logs = copy.deepcopy(state["audit_logs"])
        if action:
            sbx_logs = [entry for entry in sbx_logs if entry["action"] == action]

        q = select(AuditLog).order_by(desc(AuditLog.id))
        if action:
            q = q.where(AuditLog.action == action)
        rows = db.scalars(q.limit(limit)).all()
        db_logs = [
            {
                "id": r.id,
                "timestamp": r.timestamp.isoformat(),
                "actor": r.actor,
                "role": r.role,
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "details": json.loads(r.details_json),
            }
            for r in rows
        ]
        return (sbx_logs + db_logs)[:limit]

    def sync_offline_sandbox(
        self,
        db: Session,
        session_id: str,
        *,
        records: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Validate offline cycle-count payloads against current batches inside the isolated demo sandbox."""
        state = self._get_or_init_session(db, session_id)
        synced = []
        conflicts = []
        skipped_idempotent = []

        for rec in records:
            tx_id = str(rec.get("tx_id", "")).strip()
            bid = str(rec.get("batch_id", "")).strip()
            observed_qty = rec.get("observed_quantity")
            expected_version_qty = rec.get("expected_version_qty")
            expected_rev = rec.get("expected_revision")
            action_type = str(rec.get("action_type", "CYCLE_COUNT")).upper()

            if action_type in ("APPROVE_TRANSFER", "RESERVE_TRANSFER", "DISPATCH_TRANSFER"):
                conflicts.append({"tx_id": tx_id, "batch_id": bid, "reason": "Offline transfer approvals are strictly forbidden by safety policy."})
                continue
            if not tx_id or not bid:
                conflicts.append({"tx_id": tx_id, "batch_id": bid, "reason": "Missing tx_id or batch_id"})
                continue

            with self._lock:
                already_sbx = tx_id in state["offline_synced_ids"]
            already_db = db.scalar(select(InventoryTransaction).where(InventoryTransaction.reference_id == tx_id))
            if already_sbx or already_db is not None:
                skipped_idempotent.append({"tx_id": tx_id, "batch_id": bid, "status": "already_synced"})
                continue

            batch = db.get(InventoryBatch, bid)
            if batch is None:
                conflicts.append({"tx_id": tx_id, "batch_id": bid, "reason": f"Batch {bid} not found"})
                continue

            current_rev = db.scalar(
                select(InventoryTransaction.id)
                .where(InventoryTransaction.batch_id == bid)
                .order_by(desc(InventoryTransaction.id))
                .limit(1)
            ) or 0
            if expected_rev is not None and int(expected_rev) != int(current_rev):
                conflicts.append(
                    {
                        "tx_id": tx_id,
                        "batch_id": bid,
                        "reason": f"Revision conflict: expected rev {expected_rev}, current server rev is {current_rev}",
                    }
                )
                continue
            if expected_version_qty is not None and int(expected_version_qty) != batch.quantity:
                conflicts.append(
                    {
                        "tx_id": tx_id,
                        "batch_id": bid,
                        "reason": f"Version conflict: expected qty {expected_version_qty}, current server qty is {batch.quantity}",
                    }
                )
                continue

            obs = int(observed_qty) if observed_qty is not None else batch.quantity
            if obs < batch.reserved_quantity:
                conflicts.append(
                    {
                        "tx_id": tx_id,
                        "batch_id": bid,
                        "reason": f"Observed qty {obs} cannot be below reserved qty {batch.reserved_quantity}",
                    }
                )
                continue

            with self._lock:
                state["offline_synced_ids"].add(tx_id)
            synced.append({"tx_id": tx_id, "batch_id": bid, "old_qty": batch.quantity, "new_qty": obs, "sandbox": True})

        return {
            "synced_count": len(synced),
            "conflict_count": len(conflicts),
            "skipped_idempotent_count": len(skipped_idempotent),
            "synced": synced,
            "conflicts": conflicts,
            "skipped_idempotent": skipped_idempotent,
            "sandbox_isolated": True,
            "policy_note": "Validated in session-isolated demo sandbox; shared inventory ledger unchanged.",
        }

    def _append_audit_locked(
        self,
        state: Dict[str, Any],
        *,
        actor: str,
        role: str,
        action: str,
        entity_type: str,
        entity_id: str,
        details: Dict[str, Any],
    ) -> None:
        idx = 900000 + len(state["audit_logs"]) + 1
        state["audit_logs"].insert(
            0,
            {
                "id": idx,
                "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                "actor": actor,
                "role": role,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "details": details,
            },
        )
        if len(state["audit_logs"]) > 100:
            state["audit_logs"] = state["audit_logs"][:100]


demo_sandbox = DemoSandboxStore()
