from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Facility, Medicine
from backend.app.services.gemini_guard import (
    GeminiGuardError,
    create_guarded_interaction,
    has_gemini_api_key,
    redact_gemini_secrets,
)
from backend.app.services.inventory.ocr import (
    OCR_GEMINI_RESPONSE_SCHEMA,
)
from backend.app.services.inventory.ocr import (
    corroborate_printed_row as _corroborate_printed_row,
)
from backend.app.services.inventory.ocr import (
    decode_original_rgb as _decode_original_rgb,
)
from backend.app.services.inventory.ocr import (
    encode_bounded_jpeg as _encode_bounded_jpeg,
)
from backend.app.services.inventory.ocr import (
    extract_with_gemini_multimodal as _extract_with_gemini_multimodal_impl,
)
from backend.app.services.inventory.ocr import (
    find_tesseract_binary as _find_tesseract_binary_impl,
)
from backend.app.services.inventory.ocr import (
    illumination_normalize as _illumination_normalize,
)
from backend.app.services.inventory.ocr import (
    inspect_field_candidates as _inspect_field_candidates_impl,
)
from backend.app.services.inventory.ocr import (
    otsu_threshold as _otsu_threshold,
)
from backend.app.services.inventory.ocr import (
    parse_delimited_date_row as _parse_delimited_date_row,
)
from backend.app.services.inventory.ocr import (
    parse_text_lines_to_rows as _parse_text_lines_to_rows,
)
from backend.app.services.inventory.ocr import (
    preprocess_register_image as _preprocess_register_image,
)
from backend.app.services.inventory.ocr import (
    printed_glyphs as _printed_glyphs,
)
from backend.app.services.inventory.ocr import (
    row_quality_score as _row_quality_score,
)
from backend.app.services.inventory.ocr import (
    run_tesseract_ocr as _run_tesseract_ocr_impl,
)
from backend.app.services.inventory.ocr import (
    run_tesseract_tsv as _run_tesseract_tsv_impl,
)
from backend.app.services.inventory.ocr import (
    suggest_id_candidate as _suggest_id_candidate,
)
from backend.app.services.inventory.trust_sync import (
    compute_trust_stock_scores,
    decode_batch_qr_payload,
    get_inventory_reconciliation_and_staleness,
    sync_offline_records,
)
from backend.app.services.inventory.validation import (
    _STAGED_IMPORTS,
    MAX_UPLOAD_ROWS,
    VALID_QUALITY,
    confirm_inventory_upload,
    preview_inventory_upload,
)
from backend.app.services.inventory.validation import (
    parse_upload_rows as _parse_upload_rows,
)
from backend.app.services.inventory.validation import (
    validate_structured_rows as _validate_structured_rows,
)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024

__all__ = [
    "MAX_UPLOAD_BYTES",
    "MAX_UPLOAD_ROWS",
    "OCR_GEMINI_RESPONSE_SCHEMA",
    "VALID_QUALITY",
    "_STAGED_IMPORTS",
    "_corroborate_printed_row",
    "_decode_original_rgb",
    "_encode_bounded_jpeg",
    "_extract_with_gemini_multimodal",
    "_find_tesseract_binary",
    "_illumination_normalize",
    "_inspect_field_candidates",
    "_otsu_threshold",
    "_parse_delimited_date_row",
    "_parse_text_lines_to_rows",
    "_parse_upload_rows",
    "_preprocess_register_image",
    "_printed_glyphs",
    "_row_quality_score",
    "_run_tesseract_ocr",
    "_run_tesseract_tsv",
    "_suggest_id_candidate",
    "_validate_structured_rows",
    "compute_trust_stock_scores",
    "confirm_inventory_upload",
    "decode_batch_qr_payload",
    "extract_document_preview",
    "get_inventory_reconciliation_and_staleness",
    "preview_inventory_upload",
    "sync_offline_records",
]


def _find_tesseract_binary() -> Optional[str]:
    return _find_tesseract_binary_impl()


def _run_tesseract_tsv(
    tess: str,
    img_path: Path,
    psm: str,
    *,
    whitelist: Optional[str] = None,
    language: str = "eng",
    timeout: float = 4.0,
) -> Tuple[List[str], List[List[Dict[str, Any]]], float]:
    return _run_tesseract_tsv_impl(
        tess,
        img_path,
        psm,
        whitelist=whitelist,
        language=language,
        timeout=timeout,
        run_fn=subprocess.run,
    )


def _inspect_field_candidates(
    *,
    tess: str,
    crop_src: Image.Image,
    parsed_rows: List[Dict[str, Any]],
    line_tokens: List[List[Dict[str, Any]]],
    known_facilities: Optional[set[str]],
    known_medicines: Optional[set[str]],
    tmp_dir: Path,
    deadline: Optional[float] = None,
) -> None:
    _inspect_field_candidates_impl(
        tess=tess,
        crop_src=crop_src,
        parsed_rows=parsed_rows,
        line_tokens=line_tokens,
        known_facilities=known_facilities,
        known_medicines=known_medicines,
        tmp_dir=tmp_dir,
        deadline=deadline,
        tsv_runner=_run_tesseract_tsv,
    )


def _run_tesseract_ocr(
    rgb_img: Image.Image,
    diagnostics: Dict[str, Any],
    *,
    orig_img: Optional[Image.Image] = None,
    known_facilities: Optional[set[str]] = None,
    known_medicines: Optional[set[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    return _run_tesseract_ocr_impl(
        rgb_img,
        diagnostics,
        orig_img=orig_img,
        known_facilities=known_facilities,
        known_medicines=known_medicines,
        find_binary_fn=_find_tesseract_binary,
        tsv_runner=_run_tesseract_tsv,
    )


def _extract_with_gemini_multimodal(
    rgb_img: Image.Image,
    *,
    session_key: str,
    diagnostics: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], str]:
    return _extract_with_gemini_multimodal_impl(
        rgb_img,
        session_key=session_key,
        diagnostics=diagnostics,
        guarded_interaction_fn=create_guarded_interaction,
    )


def _extract_pdf_rows(content: bytes) -> Tuple[List[Dict[str, Any]], List[str], str]:
    raw_lines: List[str] = []
    try:
        reader = PdfReader(io.BytesIO(content))
        for page in reader.pages[:10]:
            raw_lines.extend((page.extract_text() or "").splitlines())
        return _parse_text_lines_to_rows(raw_lines), raw_lines, "pypdf_local"
    except (PdfReadError, ValueError, OSError, EOFError, IndexError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid or unreadable PDF file: {exc}") from exc


def _extract_image_rows(
    db: Session,
    *,
    filename: str,
    content: bytes,
    mode: str,
    session_key: str,
    diagnostics: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[str], str]:
    try:
        rgb_img, img_diag = _preprocess_register_image(content)
        orig_rgb = _decode_original_rgb(content)
        diagnostics.update(img_diag)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, ArithmeticError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid or unreadable image file: {exc}") from exc

    raw_rows: List[Dict[str, Any]] = []
    raw_lines: List[str] = []
    extraction_method = "none"

    if mode in ("auto", "tesseract"):
        known_facilities = {f.facility_id for f in db.scalars(select(Facility)).all()}
        known_medicines = {m.medicine_id for m in db.scalars(select(Medicine)).all()}
        t_rows, t_lines = _run_tesseract_ocr(
            rgb_img,
            diagnostics,
            orig_img=orig_rgb,
            known_facilities=known_facilities,
            known_medicines=known_medicines,
        )
        raw_lines = t_lines
        if t_rows:
            raw_rows = t_rows
            extraction_method = "tesseract_local_ocr"

    local_failed_validation = False
    if mode == "auto" and raw_rows:
        pre_check = _validate_structured_rows(
            db,
            filename=filename,
            raw_rows=raw_rows,
            extraction_method=extraction_method,
            diagnostics=diagnostics,
            strict_quality=True,
        )
        local_failed_validation = (pre_check["error_count"] > 0) or (pre_check["review_count"] > 0)

    needs_gemini = (mode == "gemini") or (
        mode == "auto" and (not raw_rows or local_failed_validation or bool(diagnostics.get("blur_detected")))
    )
    if needs_gemini and has_gemini_api_key():
        try:
            g_rows, g_method = _extract_with_gemini_multimodal(
                rgb_img, session_key=session_key, diagnostics=diagnostics
            )
            raw_rows = g_rows
            extraction_method = "gemini_fallback_ocr" if mode == "auto" else g_method
        except (GeminiGuardError, ValueError, json.JSONDecodeError, OSError, RuntimeError, TypeError) as exc:
            diagnostics["gemini_fallback_error"] = redact_gemini_secrets(str(exc))[:200]

    return raw_rows, raw_lines, extraction_method


def extract_document_preview(
    db: Session,
    *,
    filename: str,
    content: bytes,
    ocr_mode: str = "auto",
    session_key: str = "smart_import",
) -> Dict[str, Any]:
    """F062 & F063: Safely extract staged preview rows from CSV, XLSX, PDF, or image registers."""
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 5 MB safety limit.")

    mode = (ocr_mode or "auto").strip().lower()
    if mode not in ("auto", "tesseract", "gemini", "manual"):
        raise HTTPException(status_code=400, detail="Unsupported ocr_mode. Allowed: auto, tesseract, gemini, manual.")

    lower = filename.lower()
    if lower.endswith((".csv", ".xlsx", ".xlsm")):
        return preview_inventory_upload(db, filename=filename, content=content)

    diagnostics: Dict[str, Any] = {"requested_ocr_mode": mode}
    if lower.endswith(".pdf"):
        raw_rows, raw_lines, extraction_method = _extract_pdf_rows(content)
    elif lower.endswith((".png", ".jpg", ".jpeg", ".webp")):
        if mode == "manual":
            return _validate_structured_rows(
                db, filename=filename, raw_rows=[], extraction_method="manual_fallback_required", diagnostics=diagnostics
            )
        raw_rows, raw_lines, extraction_method = _extract_image_rows(
            db, filename=filename, content=content, mode=mode, session_key=session_key, diagnostics=diagnostics
        )
        if extraction_method == "none":
            res = _validate_structured_rows(
                db, filename=filename, raw_rows=[], extraction_method="manual_fallback_required", diagnostics=diagnostics
            )
            res["raw_lines_scanned"] = len(raw_lines)
            res["note"] = (
                "The image could not be reliably read automatically. "
                "Please enter batch records via QR/Manual Entry or upload a CSV/XLSX/PDF register."
            )
            return res
    else:
        raise HTTPException(status_code=400, detail="Unsupported file format. Allowed: .csv, .xlsx, .pdf, .png, .jpg")

    res = _validate_structured_rows(
        db,
        filename=filename,
        raw_rows=raw_rows,
        extraction_method=extraction_method,
        diagnostics=diagnostics,
        strict_quality=True,
    )
    res["raw_lines_scanned"] = len(raw_lines)
    if res["manual_review_required"] and res["valid_count"] == 0 and res["error_count"] == 0:
        res["note"] = "No valid batch rows were recognized. Check image clarity/orientation or upload a structured register."
    elif res["review_count"] > 0:
        res["note"] = (
            f"Manual review required for {res['review_count']} row(s) with missing/unreadable fields. "
            "No unreadable quantities or dates were fabricated."
        )
    elif res["restricted_count"] > 0:
        res["note"] = (
            f"Detected {res['restricted_count']} expired/recalled row(s). "
            "Restricted stock is never classified as safely transferable."
        )
    return res
