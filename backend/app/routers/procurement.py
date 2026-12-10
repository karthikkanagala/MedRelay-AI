from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.dependencies import db_scope_key
from backend.app.models import (
    Facility,
    Medicine,
    ProcurementRecommendation,
    PurchaseOrder,
    Supplier,
    User,
)
from backend.app.schemas import GenericPayloadResponse, PurchaseOrderResponse
from backend.app.services.auth import get_current_user, require_roles
from backend.app.services.cache_utils import bump_cache_epoch, cached_epoch_call
from backend.app.services.procurement import (
    compute_advanced_procurement_intelligence,
    generate_procurement_recommendations,
    predict_supplier_lead_times,
)

router = APIRouter(tags=["Procurement & Purchase Orders"])


@router.get("/api/procurement/recommendations", response_model=GenericPayloadResponse)
def get_procurement(
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    as_of = settings.sim_date
    lead_info = predict_supplier_lead_times(db)
    facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    suppliers = {s.supplier_id: s.name for s in db.scalars(select(Supplier)).all()}
    q = select(ProcurementRecommendation).where(ProcurementRecommendation.as_of_date == as_of)
    if medicine_id:
        q = q.where(ProcurementRecommendation.medicine_id == medicine_id)
    rows = db.scalars(q).all()
    recs = []
    for r in rows:
        med = medicines[r.medicine_id]
        cmp = json.loads(r.strategy_comparison_json)
        recs.append(
            {
                "id": r.id,
                "facility_id": r.facility_id,
                "facility_name": facilities.get(r.facility_id, r.facility_id),
                "medicine_id": r.medicine_id,
                "medicine_name": f"{med.generic_name} {med.strength}",
                "supplier_id": r.supplier_id,
                "supplier_name": suppliers.get(r.supplier_id, r.supplier_id),
                "recommended_qty": r.recommended_qty,
                "reorder_point": r.reorder_point,
                "predicted_lead_days": r.predicted_lead_days,
                "estimated_cost_inr": r.estimated_cost_inr,
                "can_arrive_in_time": r.can_arrive_in_time,
                "recommended_strategy": cmp.get("recommended_strategy", "procurement_only"),
                "strategy_comparison": cmp,
                "explanation": r.explanation,
            }
        )
    recs.sort(key=lambda x: (x["can_arrive_in_time"], -x["estimated_cost_inr"]))
    return {
        "as_of_date": as_of.isoformat(),
        "lead_time_evaluation": lead_info,
        "total_recommendations": len(recs),
        "total_recommended_spend_inr": round(sum(x["estimated_cost_inr"] for x in recs), 2),
        "recommendations": recs,
    }


@router.post("/api/procurement/refresh", response_model=GenericPayloadResponse)
def refresh_procurement(
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    res = generate_procurement_recommendations(db, medicine_filter=medicine_id, persist=True)
    bump_cache_epoch()
    return res


@router.get("/api/procurement/advanced", response_model=GenericPayloadResponse)
def procurement_advanced(
    budget_inr: Optional[float] = Query(default=None, ge=0),
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    budget = settings.procurement_budget_inr if budget_inr is None else budget_inr
    return cached_epoch_call(
        ("advanced_procurement", db_scope_key(db), settings.simulation_date, medicine_id, budget),
        lambda: compute_advanced_procurement_intelligence(db, budget_inr=budget, medicine_filter=medicine_id),
    )


@router.get("/api/purchase-orders", response_model=List[PurchaseOrderResponse])
def list_purchase_orders(
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    q = select(PurchaseOrder).order_by(PurchaseOrder.expected_arrival_date)
    if medicine_id:
        q = q.where(PurchaseOrder.medicine_id == medicine_id)
    rows = db.scalars(q).all()
    return [
        {
            "purchase_order_id": po.purchase_order_id,
            "facility_id": po.facility_id,
            "medicine_id": po.medicine_id,
            "supplier_id": po.supplier_id,
            "quantity": po.quantity,
            "order_date": po.order_date.isoformat(),
            "expected_arrival_date": po.expected_arrival_date.isoformat(),
            "status": po.status,
        }
        for po in rows
    ]
