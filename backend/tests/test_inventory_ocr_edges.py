from __future__ import annotations

import datetime as dt
import io
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from fastapi import HTTPException
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.database import Base
from backend.app.models import Facility, Medicine, User
from backend.app.services import inventory_quality as iq
from backend.app.services.inventory import ocr as ocr_mod
from backend.app.services.inventory import validation as val_mod


@pytest.fixture()
def iq_db(tmp_path):
    db_file = tmp_path / "iq_edges.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=eng)
    as_of = settings.sim_date
    with SessionLocal() as db:
        db.add(
            Facility(
                facility_id="F001",
                name="Edge PHC",
                facility_type="rural_phc",
                area_type="rural",
                latitude=16.5,
                longitude=81.5,
                access_difficulty_score=3,
                last_verified_date=as_of,
                active=True,
            )
        )
        db.add(
            Medicine(
                medicine_id="M001",
                generic_name="ORS",
                strength="20.5g",
                formulation="Sachet",
                unit="sachet",
                unit_cost_inr=12.0,
                cold_chain_required=False,
                demo_criticality=3,
                demo_min_shelf_life_days=3,
            )
        )
        db.commit()
    try:
        yield SessionLocal
    finally:
        iq._STAGED_IMPORTS.clear()
        eng.dispose()


def _make_xlsx_bytes(rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_import_preview_preserves_integer_units(iq_db):
    header = "facility_id,medicine_id,batch_id,quantity,expiry_date,quality_status"
    quantities = ["2.0", "0.75", "2.9", "Inf", "-Inf", "1e100", "-4", "0", "9007199254740993"]
    lines = [f"F001,M001,B-{i},{quantity},2027-08-01,usable" for i, quantity in enumerate(quantities)]
    with iq_db() as db:
        result = iq.preview_inventory_upload(db, filename="units.csv", content="\n".join([header, *lines]).encode())
        assert [row["quantity"] for row in result["valid_rows"]] == [2, 9007199254740993]
        assert result["error_count"] == 7


@pytest.mark.parametrize(("filename", "content"), [("invalid.csv", b"\xff"), ("invalid.xlsx", b"invalid workbook")])
def test_import_preview_reports_unreadable_file(iq_db, filename, content):
    with iq_db() as db, pytest.raises(HTTPException) as error:
        iq.preview_inventory_upload(db, filename=filename, content=content)
    assert error.value.status_code == 400


def test_tabular_upload_bounds_and_validation_invariants(iq_db, monkeypatch):
    """Cover CSV/XLSX parser bounds, missing quality review, expired/recalled rejection, and confirm guards."""
    monkeypatch.setattr(val_mod, "MAX_UPLOAD_ROWS", 3)

    # Exceeding CSV row limit raises 400
    big_csv = "facility_id,medicine_id,batch_id,quantity,expiry_date\n" + "\n".join(
        f"F001,M001,B-{i},10,2027-08-01" for i in range(5)
    )
    with pytest.raises(HTTPException) as exc_csv:
        val_mod.parse_upload_rows("over.csv", big_csv.encode("utf-8"))
    assert exc_csv.value.status_code == 400

    # Valid XLSX + exceeding XLSX limit
    ok_xlsx = _make_xlsx_bytes([["facility_id", "medicine_id", "batch_id", "quantity", "expiry_date"], ["F001", "M001", "B-XL-1", 10, "2027-08-01"]])
    parsed = val_mod.parse_upload_rows("ok.xlsx", ok_xlsx)
    assert len(parsed) == 1 and parsed[0]["batch_id"] == "B-XL-1"

    big_xlsx = _make_xlsx_bytes(
        [["facility_id", "medicine_id", "batch_id", "quantity", "expiry_date"]]
        + [["F001", "M001", f"BX-{i}", 5, "2027-08-01"] for i in range(5)]
    )
    with pytest.raises(HTTPException) as exc_xl:
        val_mod.parse_upload_rows("over.xlsx", big_xlsx)
    assert exc_xl.value.status_code == 400

    with pytest.raises(HTTPException) as exc_ext:
        val_mod.parse_upload_rows("bad.txt", b"hello")
    assert exc_ext.value.status_code == 400

    with iq_db() as db:
        # Strict validation never auto-defaults missing quality, blocks invalid dates/batches/qty, flags expired/recalled
        res = iq._validate_structured_rows(
            db,
            filename="strict.csv",
            raw_rows=[
                {"facility_id": "FOO1", "medicine_id": "M001", "batch_id": "B-1", "quantity": 10, "expiry_date": "2027-08-01", "quality_status": "", "suggested_candidates": {"facility_id": {"possible_candidate": "F001"}}},
                {"facility_id": "F001", "medicine_id": "MOO1", "batch_id": "", "quantity": "abc", "expiry_date": "not-a-date", "quality_status": "unknown_q", "suggested_candidates": {"medicine_id": {"possible_candidate": "M001"}}},
                {"facility_id": "F001", "medicine_id": "M001", "batch_id": "B-EXP", "quantity": 15, "expiry_date": (settings.sim_date - dt.timedelta(days=2)).isoformat(), "quality_status": "recalled"},
                {"facility_id": "F001", "medicine_id": "M001", "batch_id": "B-EXP", "quantity": 15, "expiry_date": "2027-08-01", "quality_status": "usable"},
            ],
            strict_quality=True,
        )
        assert res["review_count"] >= 2
        assert res["restricted_count"] == 1
        assert res["duplicate_count"] == 1
        assert res["restricted_rows"][0]["transferable_safe"] is False

        # Role & confirmation enforcement
        admin = User(username="admin", full_name="Admin", role="admin", facility_id="F001", password_hash="x", active=True)
        auditor = User(username="auditor", full_name="Auditor", role="auditor", facility_id=None, password_hash="x", active=True)
        with pytest.raises(HTTPException) as exc_403:
            iq.confirm_inventory_upload(db, preview_id=res["preview_id"], confirm=True, user=auditor)
        assert exc_403.value.status_code == 403
        with pytest.raises(HTTPException) as exc_400:
            iq.confirm_inventory_upload(db, preview_id=res["preview_id"], confirm=False, user=admin)
        assert exc_400.value.status_code == 400
        with pytest.raises(HTTPException) as exc_404:
            iq.confirm_inventory_upload(db, preview_id="IMP-MISSING", confirm=True, user=admin)
        assert exc_404.value.status_code == 404


def test_ocr_preprocessing_parsing_and_fallback_edges(iq_db, tmp_path, monkeypatch):
    """Exercise low-level OCR utilities, image size guards, candidate scoring, and Gemini steps fallback."""
    # Otsu empty array check & illumination normalize
    empty_img = Image.new("L", (0, 0))
    assert ocr_mod.otsu_threshold(empty_img).size == (0, 0)
    gray = Image.new("L", (80, 60), color=200)
    assert ocr_mod.illumination_normalize(gray).size == (80, 60)

    # Delimited parser edge cases
    assert iq._parse_delimited_date_row("facility_id, medicine_id, expiry_date") is None
    assert iq._parse_delimited_date_row("no iso date here") is None
    inline_qty = iq._parse_delimited_date_row("F001 | M001 | B-PIPE-1 | 33 2027-09-01 | usable")
    assert inline_qty is not None and inline_qty["quantity"] == "33"

    # Candidate suggestion mapping
    assert iq._suggest_id_candidate("FOO1", {"F001"}) == "F001"
    assert iq._suggest_id_candidate("ZZZ9", {"F001"}) is None

    # Corroborate printed row edge cases (mismatch length & no vertical line match)
    r_short = {"facility_id": "F001"}
    iq._corroborate_printed_row(r_short, [{"text": "F001", "bbox": (0, 0, 10, 10)}], [], gray)
    assert r_short["human_verification_required"] is True

    # Inspect field candidates timeout expired deadline branch
    rows_cand = [{"facility_id": "FOO1", "medicine_id": "M001", "batch_id": "B-TO-1"}]
    toks_cand = [[
        {"text": "FOO1,", "conf": 50.0, "bbox": (5, 5, 20, 15)},
        {"text": "M001,", "conf": 95.0, "bbox": (30, 5, 20, 15)},
        {"text": "B-TO-1,", "conf": 95.0, "bbox": (55, 5, 30, 15)},
        {"text": "10,", "conf": 95.0, "bbox": (90, 5, 15, 15)},
        {"text": "2027-08-01,", "conf": 95.0, "bbox": (110, 5, 50, 15)},
        {"text": "usable", "conf": 95.0, "bbox": (165, 5, 30, 15)},
    ]]
    iq._inspect_field_candidates(
        tess="/usr/bin/tesseract",
        crop_src=gray.convert("RGB"),
        parsed_rows=rows_cand,
        line_tokens=toks_cand,
        known_facilities={"F001"},
        known_medicines={"M001"},
        tmp_dir=tmp_path,
        deadline=0.0,
    )
    assert rows_cand[0].get("human_verification_required") is True

    # Missing Tesseract binary returns empty cleanly
    monkeypatch.setattr(iq, "_find_tesseract_binary", lambda: None)
    assert iq._run_tesseract_ocr(gray.convert("RGB"), {}) == ([], [])

    # Gemini multimodal extraction with `steps` text fallback
    monkeypatch.setattr(
        iq,
        "create_guarded_interaction",
        lambda **_k: SimpleNamespace(
            output_text="",
            steps=[
                SimpleNamespace(
                    type="model_output",
                    content=[SimpleNamespace(type="text", text='{"rows":[],"document_unreadable":true,"notes":"blurry"}')],
                )
            ],
        ),
    )
    diag: dict = {}
    rows_out, method = iq._extract_with_gemini_multimodal(gray.convert("RGB"), session_key="test-s", diagnostics=diag)
    assert rows_out == [] and method == "gemini_multimodal_free_tier"
    assert diag["gemini_document_unreadable"] is True

    # Unsupported extension & oversized cap check inside extract_document_preview
    with iq_db() as db:
        with pytest.raises(HTTPException) as exc_fmt:
            iq.extract_document_preview(db, filename="notes.docx", content=b"123")
        assert exc_fmt.value.status_code == 400
    assert Path(tmp_path).exists()
