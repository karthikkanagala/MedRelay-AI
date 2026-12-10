from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.dependencies import read_bounded_upload
from backend.app.models import Facility, InventoryBatch, InventoryTransaction, Medicine, User
from backend.app.schemas import (
    BatchRecallRequest,
    BatchRecallResponse,
    ConfirmImportRequest,
    ConfirmImportResponse,
    FacilityResponse,
    InventoryBatchResponse,
    MedicineResponse,
    OfflineSyncRequest,
    OfflineSyncResponse,
    QrDecodeRequest,
    QrDecodeResponse,
    ReconciliationResponse,
    TrustStockResponse,
    UploadPreviewResponse,
)
from backend.app.services.auth import get_current_user, require_roles
from backend.app.services.demo_sandbox import demo_sandbox
from backend.app.services.governance import recall_batch
from backend.app.services.inventory_quality import (
    compute_trust_stock_scores,
    confirm_inventory_upload,
    decode_batch_qr_payload,
    extract_document_preview,
    get_inventory_reconciliation_and_staleness,
    preview_inventory_upload,
    sync_offline_records,
)
from backend.app.services.rate_limit import limit_requests

router = APIRouter(tags=["Inventory & TrustStock"])


@router.get("/api/facilities", response_model=List[FacilityResponse])
def list_facilities(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = db.scalars(select(Facility).order_by(Facility.facility_id)).all()
    return [
        {
            "facility_id": f.facility_id,
            "name": f.name,
            "facility_type": f.facility_type,
            "area_type": f.area_type,
            "latitude": f.latitude,
            "longitude": f.longitude,
            "access_difficulty_score": f.access_difficulty_score,
            "last_verified_date": f.last_verified_date.isoformat(),
            "parent_facility_id": f.parent_facility_id,
            "active": f.active,
        }
        for f in rows
    ]


@router.get("/api/medicines", response_model=List[MedicineResponse])
def list_medicines(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = db.scalars(select(Medicine).order_by(Medicine.medicine_id)).all()
    return [
        {
            "medicine_id": m.medicine_id,
            "generic_name": m.generic_name,
            "strength": m.strength,
            "formulation": m.formulation,
            "unit": m.unit,
            "unit_cost_inr": m.unit_cost_inr,
            "cold_chain_required": m.cold_chain_required,
            "demo_criticality": m.demo_criticality,
            "demo_min_shelf_life_days": m.demo_min_shelf_life_days,
        }
        for m in rows
    ]


@router.get("/api/inventory/batches", response_model=List[InventoryBatchResponse])
def list_batches(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    quality_status: Optional[str] = Query(default=None),
    expiring_within_days: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    as_of = settings.sim_date
    facilities = {f.facility_id: f.name for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    q = select(InventoryBatch).order_by(InventoryBatch.expiry_date)
    if facility_id:
        q = q.where(InventoryBatch.facility_id == facility_id)
    if medicine_id:
        q = q.where(InventoryBatch.medicine_id == medicine_id)
    if quality_status:
        q = q.where(InventoryBatch.quality_status == quality_status)
    rows = db.scalars(q).all()
    rev_rows = db.execute(
        select(InventoryTransaction.batch_id, func.max(InventoryTransaction.id)).group_by(InventoryTransaction.batch_id)
    ).all()
    revisions: Dict[str, int] = {str(bid): int(max_id or 0) for bid, max_id in rev_rows if bid is not None}

    out = []
    for b in rows:
        days_exp = (b.expiry_date - as_of).days
        if expiring_within_days is not None and days_exp > expiring_within_days:
            continue
        med = medicines[b.medicine_id]
        stale_days = (as_of - b.last_verified_date).days
        out.append(
            {
                "batch_id": b.batch_id,
                "facility_id": b.facility_id,
                "facility_name": facilities.get(b.facility_id, b.facility_id),
                "medicine_id": b.medicine_id,
                "medicine_name": f"{med.generic_name} {med.strength}",
                "formulation": med.formulation,
                "unit": med.unit,
                "quantity": b.quantity,
                "reserved_quantity": b.reserved_quantity,
                "revision": revisions.get(b.batch_id, 0),
                "available_quantity": max(0, b.quantity - b.reserved_quantity),
                "received_date": b.received_date.isoformat(),
                "expiry_date": b.expiry_date.isoformat(),
                "days_to_expiry": days_exp,
                "quality_status": b.quality_status,
                "last_verified_date": b.last_verified_date.isoformat(),
                "is_stale": stale_days > settings.stale_inventory_days,
                "cold_chain_required": b.cold_chain_required,
                "unit_cost_inr": b.unit_cost_inr,
            }
        )
    return out


@router.get("/api/inventory/reconciliation", response_model=ReconciliationResponse)
def inventory_reconciliation(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_inventory_reconciliation_and_staleness(db)


@router.post(
    "/api/inventory/upload/preview",
    response_model=UploadPreviewResponse,
    dependencies=[Depends(limit_requests("upload_preview", 15))],
)
async def upload_preview(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    content = await read_bounded_upload(file)
    return preview_inventory_upload(db, filename=file.filename or "upload.csv", content=content)


@router.post("/api/inventory/upload/confirm", response_model=ConfirmImportResponse)
def upload_confirm(
    payload: ConfirmImportRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    return confirm_inventory_upload(db, preview_id=payload.preview_id, confirm=payload.confirm, user=user)


@router.post("/api/inventory/batches/{batch_id}/recall", response_model=BatchRecallResponse)
def recall_inventory_batch(
    batch_id: str,
    payload: BatchRecallRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist")),
) -> Dict[str, Any]:
    return recall_batch(db, batch_id=batch_id, reason=payload.reason, user=user)


@router.get("/api/truststock", response_model=TrustStockResponse)
def truststock_scores(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_trust_stock_scores(db)


@router.post(
    "/api/inventory/smart-import/preview",
    response_model=UploadPreviewResponse,
    dependencies=[Depends(limit_requests("smart_import", 15))],
)
async def smart_import_preview(
    file: UploadFile = File(...),
    ocr_mode: str = Query(default="auto"),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist", "demo_reviewer")),
) -> Dict[str, Any]:
    content = await read_bounded_upload(file)
    session_key = getattr(user, "demo_session_id", None) or user.username
    return extract_document_preview(
        db,
        filename=file.filename or "document.csv",
        content=content,
        ocr_mode=ocr_mode,
        session_key=session_key,
    )


@router.post("/api/inventory/qr-decode", response_model=QrDecodeResponse)
def qr_decode(
    payload: QrDecodeRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return decode_batch_qr_payload(db, payload_text=payload.payload_text)


@router.post("/api/inventory/offline-sync", response_model=OfflineSyncResponse)
def offline_sync(
    payload: OfflineSyncRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "pharmacist", "demo_reviewer")),
) -> Dict[str, Any]:
    records = [r.model_dump() for r in payload.records]
    if user.role == "demo_reviewer":
        sid = getattr(user, "demo_session_id", user.username)
        return demo_sandbox.sync_offline_sandbox(db, sid, records=records)
    return sync_offline_records(db, records=records, user=user)
