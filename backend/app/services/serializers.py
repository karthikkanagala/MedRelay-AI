from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Sequence

from backend.app.models import AuditLog, Medicine, TransferItem, TransferProposal


def serialize_transfer_proposal(
    proposal: TransferProposal,
    items: Sequence[TransferItem],
    facilities: Mapping[str, str],
    medicines: Mapping[str, Medicine],
    *,
    sandbox_isolated: bool = False,
) -> Dict[str, Any]:
    """Serialize a transfer proposal ORM record with its batch items into API shape."""
    med = medicines[proposal.medicine_id]
    payload: Dict[str, Any] = {
        "proposal_id": proposal.proposal_id,
        "from_facility_id": proposal.from_facility_id,
        "from_facility_name": facilities.get(proposal.from_facility_id, proposal.from_facility_id),
        "to_facility_id": proposal.to_facility_id,
        "to_facility_name": facilities.get(proposal.to_facility_id, proposal.to_facility_id),
        "medicine_id": proposal.medicine_id,
        "medicine_name": f"{med.generic_name} {med.strength}",
        "route_id": proposal.route_id,
        "quantity": proposal.quantity,
        "status": proposal.status,
        "transfer_cost_inr": proposal.transfer_cost_inr,
        "expiry_rescue_units": proposal.expiry_rescue_units,
        "solver_status": proposal.solver_status,
        "safety_verified": proposal.safety_verified,
        "safety_report": json.loads(proposal.safety_report_json),
        "explanation": json.loads(proposal.explanation_json),
        "created_by": proposal.created_by,
        "approved_by": proposal.approved_by,
        "created_at": proposal.created_at.isoformat(),
        "updated_at": proposal.updated_at.isoformat(),
        "items": [
            {
                "batch_id": it.batch_id,
                "quantity": it.quantity,
                "expiry_date": it.expiry_date.isoformat(),
            }
            for it in items
        ],
    }
    if sandbox_isolated:
        payload["sandbox_isolated"] = True
    return payload


def serialize_audit_logs(rows: Sequence[AuditLog]) -> List[Dict[str, Any]]:
    """Serialize append-only audit log rows into API response entries."""
    return [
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
