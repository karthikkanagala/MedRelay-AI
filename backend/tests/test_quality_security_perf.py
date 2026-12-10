from __future__ import annotations

import datetime as dt
import os
import secrets
from typing import Dict

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models import (
    AuditLog,
    DemandForecast,
    EmergencyReserve,
    Facility,
    HistoricalDemand,
    InventoryBatch,
    Medicine,
    PurchaseOrder,
    StockoutAlert,
    Supplier,
    SupplierMedicine,
    TransportRoute,
)
from backend.app.services.auth import seed_demo_users
from backend.app.services.cache_utils import get_cache_epoch
from backend.app.services.forecasting import (
    clear_forecast_caches,
    generate_forecasts_and_stockout_alerts,
    train_and_evaluate_forecaster,
)
from backend.app.services.gemini_guard import (
    GeminiBudgetExceededError,
    GeminiRateLimitError,
    gemini_budget,
    redact_gemini_secrets,
)
from backend.app.services.procurement import generate_procurement_recommendations
from backend.app.services.rate_limit import SlidingWindowRateLimiter, rate_limiter
from backend.app.services.redistribution import optimize_redistribution_for_medicine
from backend.app.services.reports import build_impact_csv_bytes
from backend.app.services.safety_validator import verify_transfer_safety
from backend.app.services.seed_loader import load_seed_dataset


@pytest.fixture(scope="module")
def qsp_env(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("medrelay_qsp")
    db_path = tmp_dir / "qsp.db"
    test_engine = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    orig_artifacts = settings.artifacts_dir
    orig_gemini_key = settings.gemini_api_key
    orig_jwt = settings.jwt_secret
    settings.artifacts_dir = str(tmp_dir / "artifacts")
    settings.gemini_api_key = ""
    settings.jwt_secret = secrets.token_urlsafe(40)
    Base.metadata.create_all(bind=test_engine)

    creds = {
        "admin": secrets.token_urlsafe(18),
        "pharmacist": secrets.token_urlsafe(18),
        "auditor": secrets.token_urlsafe(18),
    }
    env_keys = {
        "MEDRELAY_LOCAL_ADMIN_PASSWORD": creds["admin"],
        "MEDRELAY_LOCAL_PHARMACIST_PASSWORD": creds["pharmacist"],
        "MEDRELAY_LOCAL_AUDITOR_PASSWORD": creds["auditor"],
    }
    prev_env = {k: os.environ.get(k) for k in env_keys}
    os.environ.update(env_keys)

    with TestingSession() as db:
        load_seed_dataset(db)
        train_and_evaluate_forecaster(db)
        generate_forecasts_and_stockout_alerts(db)
        generate_procurement_recommendations(db, persist=True)

    def _override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    yield {"engine": test_engine, "Session": TestingSession, "creds": creds, "tmp_dir": tmp_dir}

    app.dependency_overrides.clear()
    settings.artifacts_dir = orig_artifacts
    settings.gemini_api_key = orig_gemini_key
    settings.jwt_secret = orig_jwt
    clear_forecast_caches()
    rate_limiter.reset()
    gemini_budget.reset()
    for k, v in prev_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _login(client: TestClient, username: str, password: str) -> Dict[str, str]:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_security_headers_and_csv_formula_protection(qsp_env):
    client = TestClient(app)
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.headers.get("x-content-type-options") == "nosniff"
    assert h.headers.get("x-frame-options") == "DENY"
    assert h.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    csp = h.headers.get("content-security-policy", "")
    assert "frame-ancestors 'none'" in csp and "object-src 'none'" in csp

    login_r = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": qsp_env["creds"]["admin"]},
    )
    assert login_r.status_code == 200
    assert "no-store" in login_r.headers.get("cache-control", "")

    csv_bytes = build_impact_csv_bytes(
        {
            "strategies": {
                "=CMD|' /C calc'!A0": {
                    "demand_fulfilment_rate_pct": -12.5,
                    "unmet_medicine_units": "@SUM(1,2)",
                    "stockout_facility_medicine_days": "+1+1",
                    "expired_medicine_units": "-evil",
                }
            }
        }
    ).decode("utf-8")
    lines = csv_bytes.splitlines()
    assert lines[1].startswith("'=CMD|")
    assert ",-12.5," in lines[1]
    assert "'@SUM(1,2)" in lines[1]
    assert ",'+1+1," in lines[1]
    assert ",'-evil," in lines[1]


def test_network_atlas_predictive_procurement_truststock_and_impact_endpoints(qsp_env):
    client = TestClient(app)
    hdr = _login(client, "admin", qsp_env["creds"]["admin"])

    assert client.get("/api/command-centre", headers=hdr).status_code == 200
    net = client.get("/api/network?medicine_id=M001", headers=hdr)
    assert net.status_code == 200 and net.json()["node_count"] == 15 and len(net.json()["edges"]) > 0
    fh = client.get("/api/network/facility-health", headers=hdr)
    assert fh.status_code == 200 and len(fh.json()["facilities"]) == 15

    assert client.get("/api/atlas/shortages", headers=hdr).status_code == 200
    assert client.get("/api/impact/outcome-learning?medicine_id=M001", headers=hdr).status_code == 200
    assert client.get("/api/forecasts/heatmap", headers=hdr).status_code == 200
    assert client.get("/api/forecasts/seasonal?medicine_id=M001", headers=hdr).status_code == 200
    assert client.get("/api/forecasts/censored-estimation?limit=20", headers=hdr).status_code == 200
    assert client.get("/api/forecasts/explain?facility_id=F001&medicine_id=M001", headers=hdr).status_code == 200
    assert client.get("/api/models/monitoring", headers=hdr).status_code == 200
    assert client.get("/api/expiry-shield/advanced?horizon_days=30", headers=hdr).status_code == 200
    assert client.get("/api/truststock", headers=hdr).status_code == 200
    assert client.get("/api/search?q=Godavari", headers=hdr).status_code == 200
    assert client.get("/api/notifications", headers=hdr).status_code == 200

    # Budget-constrained procurement defers excess orders when budget is tiny (INR 500)
    low_budget = client.get("/api/procurement/advanced?budget_inr=500", headers=hdr)
    assert low_budget.status_code == 200
    assert low_budget.json()["deferred_over_budget_count"] >= 1

    # Impact PDF & CSV export
    pdf_r = client.get("/api/impact/export/pdf?medicine_id=M001", headers=hdr)
    csv_r = client.get("/api/impact/export/csv?medicine_id=M001", headers=hdr)
    assert pdf_r.status_code == 200 and pdf_r.content.startswith(b"%PDF")
    assert csv_r.status_code == 200 and b"combined" in csv_r.content


def test_invalid_state_transitions_cold_chain_and_upload_bounds(qsp_env):
    client = TestClient(app)
    hdr = _login(client, "admin", qsp_env["creds"]["admin"])

    # Invalid file extension rejected (400)
    bad_ext = client.post(
        "/api/inventory/upload/preview",
        headers=hdr,
        files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    # Negative quantity row never converted to positive; flagged invalid
    neg_csv = "facility_id,medicine_id,batch_id,quantity,expiry_date,quality_status\nF001,M001,B-NEG-01,-25,2027-06-01,usable\n"
    neg_res = client.post(
        "/api/inventory/upload/preview",
        headers=hdr,
        files={"file": ("neg.csv", neg_csv.encode("utf-8"), "text/csv")},
    )
    assert neg_res.status_code == 200
    assert neg_res.json()["valid_count"] == 0 and neg_res.json()["error_count"] == 1

    # Cold-chain constraint enforcement on M006 (Insulins) using a non-cold-chain route
    with qsp_env["Session"]() as db:
        non_cc_route = db.scalar(select(TransportRoute).where(TransportRoute.cold_chain_capable.is_(False)))
        cc_med = db.scalar(select(Medicine).where(Medicine.cold_chain_required.is_(True)))
        cc_batch = db.scalar(select(InventoryBatch).where(InventoryBatch.medicine_id == cc_med.medicine_id))
        if non_cc_route and cc_med and cc_batch:
            report = verify_transfer_safety(
                db,
                from_facility_id=non_cc_route.from_facility_id,
                to_facility_id=non_cc_route.to_facility_id,
                medicine_id=cc_med.medicine_id,
                route_id=non_cc_route.route_id,
                items=[{"batch_id": cc_batch.batch_id, "quantity": 1}],
            )
            assert report["passed"] is False
            assert any("cold_chain" in v for v in report["violations"])

    # Invalid skipped state transition (PROPOSED -> RECEIVED directly) rejected with 409
    opt = client.post(
        "/api/redistribution/optimize",
        headers=hdr,
        json={"medicine_id": "M001", "horizon_days": 14, "persist_proposals": True},
    )
    assert opt.status_code == 200
    props = client.get("/api/redistribution/proposals", headers=hdr).json()
    prop_id = props[0]["proposal_id"]
    epoch_before = get_cache_epoch()
    bad_tr = client.post(
        f"/api/transfers/{prop_id}/transition",
        headers=hdr,
        json={"target_status": "RECEIVED"},
    )
    assert bad_tr.status_code == 409

    # Valid approve -> epoch increments cleanly
    ok_tr = client.post(
        f"/api/transfers/{prop_id}/transition",
        headers=hdr,
        json={"target_status": "APPROVED"},
    )
    assert ok_tr.status_code == 200
    assert get_cache_epoch() > epoch_before


def test_demo_isolation_expiry_rate_limit_and_gemini_guard_limits(qsp_env):
    client = TestClient(app)
    s1 = client.post("/api/auth/demo-session", json={"persona": "demo_reviewer"}).json()
    s2 = client.post("/api/auth/demo-session", json={"persona": "judge_reviewer"}).json()
    h1 = {"Authorization": f"Bearer {s1['access_token']}"}
    h2 = {"Authorization": f"Bearer {s2['access_token']}"}

    o1 = client.post(
        "/api/redistribution/optimize",
        headers=h1,
        json={"medicine_id": "M001", "horizon_days": 14, "persist_proposals": True},
    )
    assert o1.status_code == 200 and o1.json().get("sandbox_isolated") is True
    p1 = client.get("/api/redistribution/proposals", headers=h1).json()
    p2 = client.get("/api/redistribution/proposals", headers=h2).json()
    p1_sbx = [p for p in p1 if "-SBX-" in p["proposal_id"]]
    p2_sbx = [p for p in p2 if "-SBX-" in p["proposal_id"]]
    assert len(p1_sbx) >= 1 and len(p2_sbx) == 0

    # Session 2 cannot transition Session 1's isolated proposal
    cross = client.post(
        f"/api/transfers/{p1_sbx[0]['proposal_id']}/transition",
        headers=h2,
        json={"target_status": "APPROVED"},
    )
    assert cross.status_code == 404

    # Expired demo token rejected with 401
    expired_tok = jwt.encode(
        {
            "sub": "demo-expired",
            "role": "demo_reviewer",
            "is_demo": True,
            "demo_session_id": "expired123",
            "exp": int((dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).timestamp()),
        },
        settings.effective_jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_tok}"}).status_code == 401

    # SlidingWindowRateLimiter test (bounded per-IP enforcement without mutating global setting)
    limiter = SlidingWindowRateLimiter(max_clients=3)
    prev_rate = settings.rate_limit_enabled
    settings.rate_limit_enabled = True
    try:
        limiter.check("10.0.0.1", "login", max_requests=2, window_seconds=60)
        limiter.check("10.0.0.1", "login", max_requests=2, window_seconds=60)
        with pytest.raises(Exception) as exc_info:
            limiter.check("10.0.0.1", "login", max_requests=2, window_seconds=60)
        assert getattr(exc_info.value, "status_code", None) == 429
    finally:
        settings.rate_limit_enabled = prev_rate

    # Gemini guard secret redaction, budget exhaustion, and 429 cooldown
    gemini_budget.reset()
    fake_tok = "AQ." + "UnitTestRedactedToken000111222"
    assert fake_tok not in redact_gemini_secrets(f"Upstream failure for key {fake_tok}")
    gemini_budget.record_failure(RuntimeError("429 RESOURCE_EXHAUSTED"), is_429=True)
    with pytest.raises(GeminiRateLimitError):
        gemini_budget.reserve_call("sess-429")
    gemini_budget.reset()
    orig_max = settings.gemini_max_session_requests
    settings.gemini_max_session_requests = 1
    try:
        gemini_budget.reserve_call("sess-cap")
        with pytest.raises(GeminiBudgetExceededError):
            gemini_budget.reserve_call("sess-cap")
    finally:
        settings.gemini_max_session_requests = orig_max
        gemini_budget.reset()


def test_canonical_challenge_reference_workflow(tmp_path):
    """Verify the original 3-facility reference scenario end-to-end without hardcoded outputs:
    Facility A: 5u (depletes ~Day 4), Facility B: 100u (surplus + near-expiry), Facility C: 20u.
    """
    db_path = tmp_path / "canonical.db"
    eng = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
    SessionMaker = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=eng)

    as_of = dt.date(2026, 12, 8)
    orig_art = settings.artifacts_dir
    orig_gem = settings.gemini_api_key
    settings.artifacts_dir = str(tmp_path / "artifacts")
    settings.gemini_api_key = ""
    admin_pwd = secrets.token_urlsafe(16)
    os.environ["MEDRELAY_LOCAL_ADMIN_PASSWORD"] = admin_pwd

    try:
        with SessionMaker() as db:
            db.add_all(
                [
                    Facility(facility_id="F001", name="Facility A (PHC)", facility_type="PHC", area_type="rural", latitude=16.5, longitude=81.5, access_difficulty_score=80, last_verified_date=as_of),
                    Facility(facility_id="F002", name="Facility B (District)", facility_type="DISTRICT_HOSPITAL", area_type="urban", latitude=16.7, longitude=81.1, access_difficulty_score=20, last_verified_date=as_of),
                    Facility(facility_id="F003", name="Facility C (CHC)", facility_type="CHC", area_type="rural", latitude=16.6, longitude=81.3, access_difficulty_score=50, last_verified_date=as_of),
                ]
            )
            db.add(Medicine(medicine_id="M001", generic_name="Medicine X", strength="500 mg", formulation="Tablet", unit="strip", unit_cost_inr=12.0, cold_chain_required=False, demo_criticality=5, demo_min_shelf_life_days=7))
            db.add_all(
                [
                    EmergencyReserve(facility_id="F001", medicine_id="M001", reserve_qty=2, reason="Safety"),
                    EmergencyReserve(facility_id="F002", medicine_id="M001", reserve_qty=10, reason="District reserve"),
                    EmergencyReserve(facility_id="F003", medicine_id="M001", reserve_qty=5, reason="CHC reserve"),
                ]
            )
            db.add_all(
                [
                    InventoryBatch(batch_id="B-A-1", facility_id="F001", medicine_id="M001", quantity=5, reserved_quantity=0, received_date=as_of - dt.timedelta(days=10), expiry_date=as_of + dt.timedelta(days=90), quality_status="usable", last_verified_date=as_of, unit_cost_inr=12.0),
                    InventoryBatch(batch_id="B-B-1", facility_id="F002", medicine_id="M001", quantity=40, reserved_quantity=0, received_date=as_of - dt.timedelta(days=5), expiry_date=as_of + dt.timedelta(days=20), quality_status="usable", last_verified_date=as_of, unit_cost_inr=12.0),
                    InventoryBatch(batch_id="B-B-2", facility_id="F002", medicine_id="M001", quantity=60, reserved_quantity=0, received_date=as_of - dt.timedelta(days=2), expiry_date=as_of + dt.timedelta(days=180), quality_status="usable", last_verified_date=as_of, unit_cost_inr=12.0),
                    InventoryBatch(batch_id="B-C-1", facility_id="F003", medicine_id="M001", quantity=20, reserved_quantity=0, received_date=as_of - dt.timedelta(days=5), expiry_date=as_of + dt.timedelta(days=120), quality_status="usable", last_verified_date=as_of, unit_cost_inr=12.0),
                ]
            )
            db.add_all(
                [
                    TransportRoute(route_id="R-B-A", from_facility_id="F002", to_facility_id="F001", distance_km=42.0, travel_hours=3.0, fixed_trip_cost_inr=450.0, capacity_units=100, cold_chain_capable=True, available=True, authorized=True),
                    TransportRoute(route_id="R-C-A", from_facility_id="F003", to_facility_id="F001", distance_km=35.0, travel_hours=2.5, fixed_trip_cost_inr=380.0, capacity_units=60, cold_chain_capable=True, available=True, authorized=True),
                ]
            )
            db.add(Supplier(supplier_id="S001", name="Andhra Pharma", nominal_lead_days=7, synthetic_delay_probability=0.3, cold_chain_capable=True, authorized=True))
            db.add(SupplierMedicine(supplier_id="S001", medicine_id="M001", unit_price_inr=12.0, minimum_order_qty=10, daily_capacity_units=100))
            db.add(PurchaseOrder(purchase_order_id="PO-CAN-1", facility_id="F001", medicine_id="M001", supplier_id="S001", quantity=50, order_date=as_of - dt.timedelta(days=2), expected_arrival_date=as_of + dt.timedelta(days=10), status="confirmed"))

            # Construct 365 days of historical demand where Facility A averages ~1.25/d (5u => ~4 days remaining)
            for back in range(365, 0, -1):
                d = as_of - dt.timedelta(days=back)
                for fid, req in (("F001", 1 if back % 4 else 2), ("F002", 2), ("F003", 1)):
                    db.add(
                        HistoricalDemand(
                            date=d,
                            facility_id=fid,
                            medicine_id="M001",
                            opening_stock=50,
                            received_qty=0,
                            requested_qty=req,
                            dispensed_qty=req,
                            unmet_qty=0,
                            stockout_flag=False,
                            censored_demand_flag=False,
                            snapshot_adjustment_qty=0,
                            closing_stock=50 - req,
                        )
                    )
            seed_demo_users(db)
            db.commit()

            train_and_evaluate_forecaster(db, as_of=as_of)
            generate_forecasts_and_stockout_alerts(db, sim_date=as_of)
            alert_a = db.scalar(select(StockoutAlert).where(StockoutAlert.facility_id == "F001", StockoutAlert.medicine_id == "M001"))
            fc_a = db.scalar(select(DemandForecast).where(DemandForecast.facility_id == "F001", DemandForecast.medicine_id == "M001", DemandForecast.horizon_days == 14))
            assert alert_a is not None and fc_a is not None
            # Facility A holds 5 units at ~1.25/d (~4.0 days countdown) before PO arrives Day 10
            assert 2.5 <= alert_a.days_remaining <= 5.5
            assert alert_a.severity in ("CRITICAL", "HIGH")

            opt = optimize_redistribution_for_medicine(db, "M001", as_of=as_of, persist_proposals=True)
            assert opt["total_allocated_units"] > 0
            tr = next(t for t in opt["transfers"] if t["from_facility_id"] == "F002" and t["to_facility_id"] == "F001")
            assert tr["safety_report"]["passed"] is True
            # FEFO selects near-expiry batch B-B-1 from Facility B
            assert any(it["batch_id"] == "B-B-1" for it in tr["items"])

        def _override_canon():
            s = SessionMaker()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _override_canon
        c = TestClient(app)
        hdr = _login(c, "admin", admin_pwd)
        props = c.get("/api/redistribution/proposals", headers=hdr).json()
        pid = props[0]["proposal_id"]
        assert c.post(f"/api/transfers/{pid}/transition", headers=hdr, json={"target_status": "APPROVED"}).status_code == 200
        assert c.post(f"/api/transfers/{pid}/transition", headers=hdr, json={"target_status": "RESERVED"}).status_code == 200
        assert c.post(f"/api/transfers/{pid}/transition", headers=hdr, json={"target_status": "IN_TRANSIT"}).status_code == 200
        assert c.post(f"/api/transfers/{pid}/transition", headers=hdr, json={"target_status": "RECEIVED"}).status_code == 200
        with SessionMaker() as db:
            logs = db.scalars(select(AuditLog).where(AuditLog.entity_id == pid)).all()
            assert len(logs) >= 4
    finally:
        app.dependency_overrides.clear()
        settings.artifacts_dir = orig_art
        settings.gemini_api_key = orig_gem
        clear_forecast_caches()
        os.environ.pop("MEDRELAY_LOCAL_ADMIN_PASSWORD", None)
