from __future__ import annotations

import csv
import datetime as dt
import io
import uuid
from contextlib import closing
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import openpyxl
from fastapi import HTTPException
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import Facility, InventoryBatch, InventoryTransaction, Medicine, User
from backend.app.services.auth import record_audit
from backend.app.services.cache_utils import bump_cache_epoch
from backend.app.services.forecasting import refresh_inventory_alerts

# In-memory staged upload previews (single-process local monolith)
_STAGED_IMPORTS: Dict[str, Dict[str, Any]] = {}

VALID_QUALITY = {"usable", "quarantined", "recalled", "damaged"}
_UNREADABLE_TOKENS = ("?", "??", "???", "null", "none", "unreadable", "[unreadable]")
_UNREADABLE_QTY_TOKENS = (*_UNREADABLE_TOKENS, "nan")
MAX_UPLOAD_ROWS = 10000


def parse_upload_rows(filename: str, content: bytes) -> List[Dict[str, Any]]:
    """Parse uploaded CSV or Excel workbook rows within row-count safety bounds."""
    lower = filename.lower()
    if lower.endswith(".csv"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="CSV files must use UTF-8 encoding") from exc
        rows_out: List[Dict[str, Any]] = []
        for idx, row in enumerate(csv.DictReader(io.StringIO(text))):
            if idx >= MAX_UPLOAD_ROWS:
                raise HTTPException(status_code=400, detail=f"CSV exceeds {MAX_UPLOAD_ROWS}-row limit per upload")
            rows_out.append(dict(row))
        return rows_out

    if lower.endswith((".xlsx", ".xlsm")):
        try:
            return _read_workbook_rows(content)
        except (BadZipFile, KeyError, ParseError, ValueError, OSError, InvalidFileException) as exc:
            raise HTTPException(status_code=400, detail="Unable to read the spreadsheet") from exc

    raise HTTPException(status_code=400, detail="Unsupported file type; please upload .csv or .xlsx")


def _read_workbook_rows(content: bytes) -> List[Dict[str, Any]]:
    with closing(openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)) as workbook:
        sheet = workbook.active
        if sheet is None:
            return []
        rows = iter(sheet.iter_rows(values_only=True))
        headers = [str(value).strip() if value is not None else "" for value in next(rows, ())]
        records = []
        for index, row in enumerate(rows):
            if index >= MAX_UPLOAD_ROWS:
                raise HTTPException(status_code=400, detail=f"Spreadsheet exceeds {MAX_UPLOAD_ROWS}-row limit per upload")
            if any(value is not None for value in row):
                records.append({key: "" if value is None else str(value).strip() for key, value in zip(headers, row, strict=False)})
        return records


def _validate_quality_field(raw_qual: Any, *, strict_quality: bool, row_errs: List[str]) -> Tuple[str, bool]:
    qual_str = "" if raw_qual is None else str(raw_qual).strip().lower()
    if not qual_str:
        if strict_quality:
            row_errs.append("Missing or unreadable quality_status — manual review required (never defaulted to usable)")
            return "", True
        return "usable", False
    if qual_str in _UNREADABLE_TOKENS:
        row_errs.append(f"Unreadable quality_status '{qual_str}' — manual review required (never defaulted to usable)")
        return qual_str, True
    if qual_str not in VALID_QUALITY:
        row_errs.append(f"Invalid quality_status '{qual_str}'")
        return qual_str, True
    return qual_str, False


def _validate_identifier_fields(
    fid: str,
    mid: str,
    suggested: Dict[str, Any],
    facilities: set[str],
    medicines: Dict[str, Medicine],
    row_errs: List[str],
) -> bool:
    needs_review = False
    if not fid or fid not in facilities:
        sug_fac = suggested.get("facility_id", {}).get("possible_candidate") if isinstance(suggested.get("facility_id"), dict) else None
        if sug_fac:
            needs_review = True
            row_errs.append(f"Unknown facility_id '{fid}' (possible candidate: {sug_fac} — human verification required)")
        else:
            row_errs.append(f"Unknown facility_id '{fid}'")
    if not mid or mid not in medicines:
        sug_med = suggested.get("medicine_id", {}).get("possible_candidate") if isinstance(suggested.get("medicine_id"), dict) else None
        if sug_med:
            needs_review = True
            row_errs.append(f"Unknown medicine_id '{mid}' (possible candidate: {sug_med} — human verification required)")
        else:
            row_errs.append(
                f"Unknown medicine_id '{mid}' (exact identity required; strengths/formulations are never auto-merged)"
            )
    return needs_review


def _validate_batch_identity(
    bid: str,
    seen_batch_ids: set[str],
    existing_batches: set[str],
    row_errs: List[str],
) -> Tuple[bool, bool]:
    if not bid:
        row_errs.append("Missing batch_id")
        return False, True
    is_duplicate = False
    if bid in seen_batch_ids:
        row_errs.append(f"Duplicate batch_id '{bid}' inside file")
        is_duplicate = True
    elif bid in existing_batches:
        row_errs.append(f"Batch '{bid}' already exists in ledger (preventing double-count)")
        is_duplicate = True
    seen_batch_ids.add(bid)
    return is_duplicate, False


def _validate_quantity_field(raw_qty_val: Any, row_errs: List[str]) -> Tuple[Optional[int], bool]:
    qty_raw = "" if raw_qty_val is None else str(raw_qty_val).strip()
    if qty_raw == "" or qty_raw.lower() in _UNREADABLE_QTY_TOKENS:
        row_errs.append("Unreadable or missing quantity — manual review required (never fabricated)")
        return None, True
    try:
        number = Decimal(qty_raw)
    except InvalidOperation:
        number = Decimal("NaN")
    # SQLite quantities are signed 64-bit integers. Preserve exact whole units.
    if not number.is_finite() or not -(2**63) <= number < 2**63 or number != number.to_integral_value():
        row_errs.append(f"Invalid integer quantity '{qty_raw}'")
        return None, True
    parsed_qty = int(number)
    if parsed_qty <= 0:
        row_errs.append(f"Quantity must be > 0 (got {parsed_qty})")
    return parsed_qty, False


def _validate_expiry_field(raw_exp: Any, row_errs: List[str]) -> Tuple[Optional[dt.date], str, bool]:
    exp_raw = "" if raw_exp is None else str(raw_exp).strip()
    if not exp_raw or exp_raw.lower() in ("null", "none", "unreadable"):
        row_errs.append("Unreadable or missing expiry_date — manual review required")
        return None, exp_raw, True
    try:
        return dt.date.fromisoformat(exp_raw[:10]), exp_raw, False
    except ValueError:
        row_errs.append(f"Invalid ISO expiry_date '{exp_raw}'")
        return None, exp_raw, True


def _build_failed_row_outcome(
    *,
    idx: int,
    fid: str,
    mid: str,
    bid: str,
    parsed_qty: Optional[int],
    exp_date: Optional[dt.date],
    exp_raw: str,
    qual: str,
    row_errs: List[str],
    suggested: Dict[str, Any],
    is_duplicate: bool,
    needs_review: bool,
) -> Dict[str, Any]:
    disposition = "duplicate" if is_duplicate else ("review" if needs_review else "invalid")
    exp_repr = exp_date.isoformat() if exp_date else (exp_raw or None)
    error_entry = {"row": idx, "batch_id": bid, "disposition": disposition, "errors": row_errs}
    review_entry = (
        {
            "row": idx,
            "facility_id": fid or None,
            "medicine_id": mid or None,
            "batch_id": bid or None,
            "quantity": parsed_qty,
            "expiry_date": exp_repr,
            "quality_status": qual or None,
            "reasons": row_errs,
            **({"suggested_candidates": suggested} if suggested else {}),
        }
        if needs_review
        else None
    )
    extracted_entry = {
        "facility_id": fid or None,
        "medicine_id": mid or None,
        "batch_id": bid or None,
        "quantity": parsed_qty,
        "expiry_date": exp_repr,
        "quality_status": qual or None,
        "disposition": disposition,
        "transferable_safe": False,
        "errors": row_errs,
        **({"suggested_candidates": suggested} if suggested else {}),
    }
    return {
        "duplicate_bid": bid if is_duplicate else None,
        "error_entry": error_entry,
        "review_entry": review_entry,
        "valid_entry": None,
        "restricted_entry": None,
        "extracted_entry": extracted_entry,
    }


def _build_valid_row_outcome(
    *,
    idx: int,
    fid: str,
    mid: str,
    bid: str,
    parsed_qty: Optional[int],
    exp_date: Optional[dt.date],
    qual: str,
    as_of: dt.date,
    med: Medicine,
    expired_on_arrival: bool,
    restricted_quality: bool,
    transferable_safe: bool,
) -> Dict[str, Any]:
    if exp_date is None or parsed_qty is None:
        raise ValueError(f"Validated row {idx} missing expiry_date or quantity")
    restriction_reasons: List[str] = []
    if expired_on_arrival:
        restriction_reasons.append(f"Expired on arrival ({exp_date.isoformat()} <= {as_of.isoformat()})")
    if restricted_quality:
        restriction_reasons.append(f"Non-usable status '{qual}' — never transferable")
    disposition = "restricted" if restriction_reasons else "valid"
    valid_entry = {
        "facility_id": fid,
        "medicine_id": mid,
        "medicine_identity": f"{med.generic_name} | {med.strength} | {med.formulation} | {med.unit}",
        "batch_id": bid,
        "quantity": parsed_qty,
        "expiry_date": exp_date.isoformat(),
        "quality_status": qual,
        "expired_on_arrival": expired_on_arrival,
        "transferable_safe": transferable_safe,
        "disposition": disposition,
        "restriction_reason": "; ".join(restriction_reasons) if restriction_reasons else None,
    }
    extracted_entry = {
        "facility_id": fid,
        "medicine_id": mid,
        "batch_id": bid,
        "quantity": parsed_qty,
        "expiry_date": exp_date.isoformat(),
        "quality_status": qual,
        "disposition": disposition,
        "transferable_safe": transferable_safe,
        "errors": [],
    }
    return {
        "duplicate_bid": None,
        "error_entry": None,
        "review_entry": None,
        "valid_entry": valid_entry,
        "restricted_entry": valid_entry if restriction_reasons else None,
        "extracted_entry": extracted_entry,
    }


def _validate_single_row(
    idx: int,
    row: Dict[str, Any],
    *,
    as_of: dt.date,
    facilities: set[str],
    medicines: Dict[str, Medicine],
    existing_batches: set[str],
    seen_batch_ids: set[str],
    strict_quality: bool,
) -> Dict[str, Any]:
    fid = "" if row.get("facility_id") is None else str(row.get("facility_id", "")).strip().upper()
    mid = "" if row.get("medicine_id") is None else str(row.get("medicine_id", "")).strip().upper()
    bid = "" if row.get("batch_id") is None else str(row.get("batch_id", "")).strip()
    raw_suggested = row.get("suggested_candidates")
    suggested: Dict[str, Any] = dict(raw_suggested) if isinstance(raw_suggested, dict) else {}

    row_errs: List[str] = []
    needs_review = bool(row.get("human_verification_required"))
    if needs_review:
        row_errs.append("Uncertain OCR reading — human verification required")

    qual, qual_review = _validate_quality_field(row.get("quality_status"), strict_quality=strict_quality, row_errs=row_errs)
    id_review = _validate_identifier_fields(fid, mid, suggested, facilities, medicines, row_errs)
    is_duplicate, batch_review = _validate_batch_identity(bid, seen_batch_ids, existing_batches, row_errs)
    parsed_qty, qty_review = _validate_quantity_field(row.get("quantity"), row_errs)
    exp_date, exp_raw, exp_review = _validate_expiry_field(row.get("expiry_date"), row_errs)
    needs_review = needs_review or qual_review or id_review or batch_review or qty_review or exp_review

    expired_on_arrival = bool(exp_date is not None and exp_date <= as_of)
    restricted_quality = qual in ("recalled", "quarantined", "damaged")
    transferable_safe = (not row_errs) and (qual == "usable") and (not expired_on_arrival)

    if row_errs:
        return _build_failed_row_outcome(
            idx=idx,
            fid=fid,
            mid=mid,
            bid=bid,
            parsed_qty=parsed_qty,
            exp_date=exp_date,
            exp_raw=exp_raw,
            qual=qual,
            row_errs=row_errs,
            suggested=suggested,
            is_duplicate=is_duplicate,
            needs_review=needs_review,
        )

    return _build_valid_row_outcome(
        idx=idx,
        fid=fid,
        mid=mid,
        bid=bid,
        parsed_qty=parsed_qty,
        exp_date=exp_date,
        qual=qual,
        as_of=as_of,
        med=medicines[mid],
        expired_on_arrival=expired_on_arrival,
        restricted_quality=restricted_quality,
        transferable_safe=transferable_safe,
    )


def validate_structured_rows(
    db: Session,
    *,
    filename: str,
    raw_rows: List[Dict[str, Any]],
    extraction_method: str = "tabular",
    diagnostics: Optional[Dict[str, Any]] = None,
    strict_quality: bool = False,
) -> Dict[str, Any]:
    """Validate structured inventory rows without modifying SQLite stock."""
    as_of = settings.sim_date
    facilities = {f.facility_id for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    existing_batches = {b.batch_id for b in db.scalars(select(InventoryBatch)).all()}

    seen_batch_ids: set[str] = set()
    valid_rows: List[Dict[str, Any]] = []
    restricted_rows: List[Dict[str, Any]] = []
    review_rows: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    duplicates: List[str] = []
    extracted_rows: List[Dict[str, Any]] = []

    for idx, row in enumerate(raw_rows, start=2):
        outcome = _validate_single_row(
            idx,
            row,
            as_of=as_of,
            facilities=facilities,
            medicines=medicines,
            existing_batches=existing_batches,
            seen_batch_ids=seen_batch_ids,
            strict_quality=strict_quality,
        )
        extracted_rows.append(outcome["extracted_entry"])
        if outcome["duplicate_bid"]:
            duplicates.append(outcome["duplicate_bid"])
        if outcome["error_entry"]:
            errors.append(outcome["error_entry"])
        if outcome["review_entry"]:
            review_rows.append(outcome["review_entry"])
        if outcome["valid_entry"]:
            valid_rows.append(outcome["valid_entry"])
        if outcome["restricted_entry"]:
            restricted_rows.append(outcome["restricted_entry"])

    preview_id = f"IMP-{uuid.uuid4().hex[:10].upper()}"
    while len(_STAGED_IMPORTS) >= 25:
        del _STAGED_IMPORTS[next(iter(_STAGED_IMPORTS))]
    _STAGED_IMPORTS[preview_id] = {
        "filename": filename,
        "valid_rows": valid_rows,
        "errors": errors,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }

    manual_review_required = len(review_rows) > 0 or (len(raw_rows) == 0)
    return {
        "preview_id": preview_id,
        "filename": filename,
        "extraction_method": extraction_method,
        "total_rows": len(raw_rows),
        "valid_count": len(valid_rows),
        "restricted_count": len(restricted_rows),
        "review_count": len(review_rows),
        "error_count": len(errors),
        "duplicate_count": len(duplicates),
        "manual_review_required": manual_review_required,
        "can_commit": len(valid_rows) > 0,
        "valid_rows": valid_rows[:50],
        "restricted_rows": restricted_rows[:50],
        "review_rows": review_rows[:50],
        "errors": errors[:50],
        "extracted_rows": extracted_rows[:50],
        "diagnostics": diagnostics or {},
        "note": "Preview only — no inventory has been modified. Explicit confirmation is required to commit valid rows.",
    }


def preview_inventory_upload(db: Session, *, filename: str, content: bytes) -> Dict[str, Any]:
    """F061 & F070: Parse and validate CSV/Excel inventory upload without modifying database stock."""
    raw_rows = parse_upload_rows(filename, content)
    return validate_structured_rows(db, filename=filename, raw_rows=raw_rows, extraction_method="tabular_local")


def confirm_inventory_upload(db: Session, *, preview_id: str, confirm: bool, user: User) -> Dict[str, Any]:
    """Commit validated rows from a staged upload after explicit confirmation."""
    if user.role not in ("admin", "pharmacist"):
        raise HTTPException(status_code=403, detail="Only admin or pharmacist can commit inventory imports")
    if not confirm:
        raise HTTPException(status_code=400, detail="Explicit confirm=true is required to save imported records")

    staged = _STAGED_IMPORTS.get(preview_id)
    if not staged:
        raise HTTPException(status_code=404, detail="Upload preview not found or already committed")

    as_of = settings.sim_date
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    inserted = 0

    for row in staged["valid_rows"]:
        if db.get(InventoryBatch, row["batch_id"]) is not None:
            continue
        med = medicines[row["medicine_id"]]
        db.add(
            InventoryBatch(
                batch_id=row["batch_id"],
                facility_id=row["facility_id"],
                medicine_id=row["medicine_id"],
                quantity=row["quantity"],
                reserved_quantity=0,
                received_date=as_of,
                expiry_date=dt.date.fromisoformat(row["expiry_date"]),
                quality_status=row["quality_status"],
                last_verified_date=as_of,
                cold_chain_required=med.cold_chain_required,
                unit_cost_inr=med.unit_cost_inr,
            )
        )
        db.add(
            InventoryTransaction(
                tx_date=as_of,
                facility_id=row["facility_id"],
                medicine_id=row["medicine_id"],
                batch_id=row["batch_id"],
                tx_type="IMPORT",
                quantity_delta=row["quantity"],
                reference_id=preview_id,
                notes=f"Confirmed upload from {staged['filename']}",
            )
        )
        inserted += 1

    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action="CONFIRM_INVENTORY_IMPORT",
        entity_type="upload_preview",
        entity_id=preview_id,
        details={"filename": staged["filename"], "inserted_batches": inserted},
    )
    refresh_inventory_alerts(db, {(r["facility_id"], r["medicine_id"]) for r in staged["valid_rows"]})
    db.commit()
    bump_cache_epoch()
    _STAGED_IMPORTS.pop(preview_id, None)
    return {"preview_id": preview_id, "inserted_batches": inserted, "status": "committed"}
