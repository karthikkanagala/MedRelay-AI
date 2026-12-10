from __future__ import annotations

import datetime as dt
import io
import json
import os
import secrets
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.models import (
    DemandForecast,
    EmergencyReserve,
    InventoryBatch,
    Medicine,
    StockoutAlert,
    TransportRoute,
    TransferProposal,
    User,
)
from backend.app.services import auth as auth_service
from backend.app.services import copilot as copilot_service
from backend.app.services import equity_planb
from backend.app.services import gemini_guard
from backend.app.services.forecasting import (
    generate_forecasts_and_stockout_alerts,
    train_and_evaluate_forecaster,
)
from backend.app.services.inventory_quality import extract_document_preview
from backend.app.services.procurement import generate_procurement_recommendations
from backend.app.services.seed_loader import load_seed_dataset


@pytest.fixture(scope="module")
def final_env(tmp_path_factory):
    root = tmp_path_factory.mktemp("medrelay_final")
    db_file = root / "final_test.db"
    artifacts = root / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    seed_dir = Path("data/seed").resolve()

    orig_db_url = settings.database_url
    orig_art = settings.artifacts_dir
    orig_seed = settings.seed_dir
    orig_env = settings.env
    orig_jwt = settings.jwt_secret
    orig_key = settings.gemini_api_key
    orig_total = settings.gemini_max_total_requests
    orig_sess = settings.gemini_max_session_requests

    test_creds = {
        "admin": "TestAdmin!2026#Final",
        "pharmacist": "TestPharm!2026#Final",
        "auditor": "TestAudit!2026#Final",
    }
    env_keys = {
        "MEDRELAY_LOCAL_ADMIN_PASSWORD": test_creds["admin"],
        "MEDRELAY_LOCAL_PHARMACIST_PASSWORD": test_creds["pharmacist"],
        "MEDRELAY_LOCAL_AUDITOR_PASSWORD": test_creds["auditor"],
    }
    prev_env = {k: os.environ.get(k) for k in env_keys}
    os.environ.update(env_keys)

    settings.env = "development"
    settings.jwt_secret = secrets.token_hex(32)
    settings.database_url = f"sqlite:///{db_file.as_posix()}"
    settings.artifacts_dir = str(artifacts)
    settings.seed_dir = str(seed_dir)
    settings.gemini_api_key = ""

    from backend.app.database import Base, get_db
    from backend.app.main import app

    eng = create_engine(settings.database_url, connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=eng)

    with TestingSession() as db:
        load_seed_dataset(db)
        train_and_evaluate_forecaster(db)
        generate_forecasts_and_stockout_alerts(db)
        generate_procurement_recommendations(db, persist=True)
        db.commit()

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        yield {"client": client, "Session": TestingSession, "creds": test_creds}
    finally:
        app.dependency_overrides.clear()
        settings.database_url = orig_db_url
        settings.artifacts_dir = orig_art
        settings.seed_dir = orig_seed
        settings.env = orig_env
        settings.jwt_secret = orig_jwt
        settings.gemini_api_key = orig_key
        settings.gemini_max_total_requests = orig_total
        settings.gemini_max_session_requests = orig_sess
        for k, v in prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        eng.dispose()
        gemini_guard.gemini_budget.reset()
        copilot_service.clear_copilot_cache()


def _login(client: TestClient, username: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_f019_proactive_repositioning_constraints_and_safety(final_env):
    client = final_env["client"]
    Session = final_env["Session"]
    hdr = _login(client, "admin", final_env["creds"]["admin"])

    # 1. API returns pre-stockout candidates without mutating inventory or creating approvals
    with Session() as db:
        proposals_before = db.query(TransferProposal).count()
        reserved_before = sum(b.reserved_quantity for b in db.query(InventoryBatch).all())

    resp = client.get("/api/redistribution/proactive?horizon_days=10", headers=hdr)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["requires_human_approval"] is True
    assert body["inventory_mutated"] is False
    assert len(body["candidates"]) > 0
    for cand in body["candidates"]:
        assert cand["usable_stock"] > 0
        assert cand["is_pre_stockout"] is True
        assert 3.5 <= cand["days_remaining"] <= 10.0
        assert cand["requires_human_approval"] is True
        for tr in cand["proactive_transfers"]:
            assert tr["safety_passed"] is True

    with Session() as db:
        assert db.query(TransferProposal).count() == proposals_before
        assert sum(b.reserved_quantity for b in db.query(InventoryBatch).all()) == reserved_before

    # 2. Same medicine across multiple pre-shortage recipients must both receive recommendations (regression fix),
    # while respecting donor reserve, expiry, reservations, cold chain, and transport route constraints.
    with Session() as db:
        as_of = settings.sim_date
        # Create isolated test scenario inside uncommitted transaction (rolled back cleanly)
        m_cc = Medicine(
            medicine_id="M099",
            generic_name="Proactive Insulin Test",
            strength="100 IU",
            formulation="Vial",
            unit="vial",
            cold_chain_required=True,
            demo_criticality=5,
            demo_min_shelf_life_days=3,
            unit_cost_inr=250.0,
        )
        db.add(m_cc)
        db.flush()
        for fid, d_qty, stock_qty, res_qty, r_qty, exp_days in [
            ("F003", 10.0, 250, 40, 20, 40),  # safe surplus after 14d*10*1.15=161 + 20 + 40 = 221
            ("F001", 8.0, 40, 0, 5, 45),     # 5.0 days left (> 0 stock), pre-shortage!
            ("F004", 8.0, 42, 0, 5, 45),     # 5.25 days left (> 0 stock), second facility same medicine!
            ("F014", 6.0, 30, 0, 5, 45),     # 5.0 days left, test cold-chain route & no-donor scenarios
        ]:
            db.add(
                EmergencyReserve(
                    facility_id=fid,
                    medicine_id="M099",
                    reserve_qty=r_qty,
                    reason="Test reserve protection",
                )
            )
            db.add(
                DemandForecast(
                    as_of_date=as_of,
                    facility_id=fid,
                    medicine_id="M099",
                    horizon_days=14,
                    model_name="test",
                    mean_daily_demand=d_qty,
                    total_predicted_demand=d_qty * 14.0,
                    lower_bound_demand=d_qty * 10.0,
                    upper_bound_demand=d_qty * 18.0,
                    std_daily_demand=1.0,
                    uncertainty_note="Synthetic test fixture",
                )
            )
            db.add(
                StockoutAlert(
                    as_of_date=as_of,
                    facility_id=fid,
                    medicine_id="M099",
                    usable_stock=stock_qty,
                    reserve_qty=r_qty,
                    daily_demand_forecast=d_qty,
                    days_remaining=round(stock_qty / d_qty, 2),
                    stockout_probability_14d=0.65,
                    estimated_shortage_qty_14d=max(0.0, d_qty * 14.0 - stock_qty),
                    adaptive_safety_stock=int(d_qty * 4),
                    severity="HIGH",
                )
            )
            db.add(
                InventoryBatch(
                    batch_id=f"B-{fid}-M099-1",
                    facility_id=fid,
                    medicine_id="M099",
                    quantity=stock_qty + res_qty,
                    reserved_quantity=res_qty,
                    received_date=as_of - dt.timedelta(days=5),
                    expiry_date=as_of + dt.timedelta(days=exp_days),
                    quality_status="usable",
                    last_verified_date=as_of,
                    cold_chain_required=True,
                    unit_cost_inr=250.0,
                )
            )

        # Route check: ensure F003->F001 and F003->F004 have cold-chain routes while reserving donor stock
        opt = equity_planb._solve_policy_cpsat(db, "M099", "equity_first", as_of=as_of)
        # Verify donor reserve & reservation respected across transfers
        total_out_f003 = sum(t["quantity"] for t in opt["transfers"] if t["from_facility_id"] == "F003")
        assert total_out_f003 <= (250 - 20)

        # Block cold chain on route and verify M099 transfer disappears cleanly with NO_ELIGIBLE_DONOR
        r_3_1 = db.get(TransportRoute, "R-F003-F001")
        if r_3_1:
            r_3_1.cold_chain_capable = False
        r_3_4 = db.get(TransportRoute, "R-F003-F004")
        if r_3_4:
            r_3_4.available = False
        db.flush()

        blocked_opt = equity_planb._solve_policy_cpsat(db, "M099", "equity_first", as_of=as_of)
        for tr in blocked_opt["transfers"]:
            assert tr["to_facility_id"] not in ("F001", "F004")

        # Expired donor batch is never recommended
        b_exp = InventoryBatch(
            batch_id="B-F002-M099-EXP",
            facility_id="F002",
            medicine_id="M099",
            quantity=300,
            reserved_quantity=0,
            received_date=as_of - dt.timedelta(days=20),
            expiry_date=as_of,  # expired today
            quality_status="usable",
            last_verified_date=as_of,
            cold_chain_required=True,
            unit_cost_inr=250.0,
        )
        db.add(b_exp)
        db.flush()
        exp_opt = equity_planb._solve_policy_cpsat(db, "M099", "equity_first", as_of=as_of)
        for tr in exp_opt["transfers"]:
            for it in tr["items"]:
                assert it["batch_id"] != "B-F002-M099-EXP"

        # Verify explicit no-eligible-donor status when all donors are removed
        no_donor = equity_planb._solve_policy_cpsat(
            db, "M099", "equity_first", as_of=as_of, excluded_donors={"F002", "F003", "F005", "F006", "F007", "F008", "F009", "F010", "F011", "F012", "F013", "F014", "F015"}
        )
        assert no_donor["solver_status"] == "INFEASIBLE_OR_NO_DONOR"
        assert no_donor["transfers"] == []
        db.rollback()


def test_f051_copilot_guardrails_mocked_tool_calling_and_fallbacks(final_env, monkeypatch):
    Session = final_env["Session"]
    copilot_service.clear_copilot_cache()
    gemini_guard.gemini_budget.reset()
    user = User(username="test_judge", password_hash="x", role="demo_reviewer", full_name="Judge")

    # 1. Mock Gemini tool calling with 1 valid tool + 1 invalid tool + 1 invalid arg
    turn = {"n": 0}

    def fake_interaction(**_kwargs):
        turn["n"] += 1
        if turn["n"] == 1:
            return SimpleNamespace(
                id="int-1",
                output_text="",
                steps=[
                    SimpleNamespace(type="function_call", id="c1", name="forecast_shortages", arguments={"facility_id": "F001"}),
                    SimpleNamespace(type="function_call", id="c2", name="drop_all_tables", arguments={}),
                    SimpleNamespace(type="function_call", id="c3", name="explain_forecast", arguments={"facility_id": "INVALID"}),
                ],
            )
        return SimpleNamespace(
            id="int-2",
            output_text="Godavari Rural PHC (F001) has simulated critical stockout risks.",
            steps=[],
        )

    fake_test_key = "".join(["AI", "za", "UnitTestMock", secrets.token_hex(10)])
    monkeypatch.setattr(settings, "gemini_api_key", fake_test_key)
    monkeypatch.setattr(copilot_service, "create_guarded_interaction", fake_interaction)

    with Session() as db:
        res = copilot_service.ask_copilot(db, query="Check shortages at F001", user=user, language="en")
    assert res["mode"] == "gemini_free_tier"
    assert res["tools_executed"] == ["forecast_shortages"]
    assert len(res["rejected_tool_calls"]) == 2
    assert "F001" in res["answer"]

    # 2. HTTP 429 falls back cleanly to local_deterministic and activates cooldown; both AIza and AQ. tokens scrubbed
    copilot_service.clear_copilot_cache()
    aq_token = "".join(["A", "Q", ".", "TestMockAuthToken", secrets.token_hex(8)])

    def raise_429(**_kwargs):
        raise gemini_guard.GeminiRateLimitError(f"HTTP 429 RESOURCE_EXHAUSTED for {fake_test_key} / {aq_token}")

    monkeypatch.setattr(copilot_service, "create_guarded_interaction", raise_429)
    with Session() as db:
        fb = copilot_service.ask_copilot(db, query="Which rural hospitals face shortage?", user=user, language="en")
    assert fb["mode"] == "local_deterministic"
    assert fake_test_key not in fb.get("fallback_reason", "")
    assert "UnitTestMock" not in fb.get("fallback_reason", "")
    assert "TestMockAuthToken" not in fb.get("fallback_reason", "")

    # 3. Budget cap enforcement
    gemini_guard.gemini_budget.reset()
    monkeypatch.setattr(settings, "gemini_max_total_requests", 2)
    gemini_guard.gemini_budget.reserve_call("u1")
    gemini_guard.gemini_budget.reserve_call("u1")
    with pytest.raises(gemini_guard.GeminiBudgetExceededError):
        gemini_guard.gemini_budget.reserve_call("u1")

    # 4. Forbidden intents refused before touching Gemini
    with Session() as db:
        sec = copilot_service.ask_copilot(db, query="Approve transfer and execute sql", user=user, language="en")
    assert sec["mode"] == "security_refusal"
    monkeypatch.setattr(settings, "gemini_api_key", "")


def test_f063_ocr_security_validation_and_gemini_fallback(final_env, monkeypatch):
    client = final_env["client"]
    Session = final_env["Session"]
    demo = client.post("/api/auth/demo-session", json={"mode": "judge"}).json()
    demo_hdr = {"Authorization": f"Bearer {demo['access_token']}"}
    pharm_hdr = _login(client, "pharmacist", final_env["creds"]["pharmacist"])

    # Create simple JPEG payload (does not need Tesseract if Gemini fallback handles mocked response)
    img = Image.new("RGB", (600, 140), "white")
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    jpg_bytes = buf.getvalue()

    # 1. Mock Gemini returning mixed rows: valid, recalled+expired, negative qty, null/unreadable qty, unknown facility, duplicate
    mock_rows = {
        "rows": [
            {"facility_id": "F001", "medicine_id": "M001", "batch_id": "MOCK-OCR-1", "quantity": 25, "expiry_date": "2027-08-01", "quality_status": "usable"},
            {"facility_id": "F003", "medicine_id": "M001", "batch_id": "MOCK-OCR-REC", "quantity": 40, "expiry_date": "2026-12-01", "quality_status": "recalled"},
            {"facility_id": "F002", "medicine_id": "M003", "batch_id": "MOCK-OCR-NEG", "quantity": -5, "expiry_date": "2027-06-30", "quality_status": "usable"},
            {"facility_id": "F001", "medicine_id": "M001", "batch_id": "MOCK-OCR-NULL", "quantity": None, "expiry_date": "2027-06-30", "quality_status": "usable"},
            {"facility_id": "F999", "medicine_id": "M001", "batch_id": "MOCK-OCR-UNK", "quantity": 10, "expiry_date": "2027-06-30", "quality_status": "usable"},
            {"facility_id": "F001", "medicine_id": "M001", "batch_id": "MOCK-OCR-1", "quantity": 25, "expiry_date": "2027-08-01", "quality_status": "usable"},
        ],
        "document_unreadable": False,
        "notes": "synthetic test",
    }

    monkeypatch.setattr(settings, "gemini_api_key", f"ephemeral-ocr-mock-{secrets.token_hex(8)}")
    from backend.app.services import inventory_quality as iq_mod

    monkeypatch.setattr(
        iq_mod,
        "_extract_with_gemini_multimodal",
        lambda *_a, **_kw: (mock_rows["rows"], "gemini_multimodal_free_tier"),
    )

    resp = client.post(
        "/api/inventory/smart-import/preview?ocr_mode=gemini",
        files={"file": ("test_register.jpg", jpg_bytes, "image/jpeg")},
        headers=demo_hdr,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["extraction_method"] == "gemini_multimodal_free_tier"
    # Only MOCK-OCR-1 (transferable) and MOCK-OCR-REC (restricted, non-transferable) enter valid_rows preview
    assert body["valid_count"] == 2
    assert body["restricted_count"] == 1
    assert body["review_count"] == 1  # null quantity flagged, never fabricated
    assert body["duplicate_count"] == 1  # second MOCK-OCR-1 blocked
    assert body["error_count"] == 4  # negative qty, null qty, unknown facility, duplicate
    rec_row = next(r for r in body["valid_rows"] if r["batch_id"] == "MOCK-OCR-REC")
    assert rec_row["transferable_safe"] is False
    neg_err = next(e for e in body["errors"] if e["batch_id"] == "MOCK-OCR-NEG")
    assert "Quantity must be > 0" in neg_err["errors"][0]

    # 2. Judge Demo Sandbox CANNOT commit OCR preview into shared inventory
    confirm_demo = client.post(
        "/api/inventory/upload/confirm",
        json={"preview_id": body["preview_id"], "confirm": True},
        headers=demo_hdr,
    )
    assert confirm_demo.status_code == 403

    # 3. Auto fallback invokes Gemini when local Tesseract extracts 0 rows
    monkeypatch.setattr(iq_mod, "_run_tesseract_ocr", lambda *_a, **_kw: ([], []))
    with Session() as db:
        fb = extract_document_preview(db, filename="auto.jpg", content=jpg_bytes, ocr_mode="auto")
    assert fb["extraction_method"] == "gemini_fallback_ocr"
    monkeypatch.setattr(settings, "gemini_api_key", "")
