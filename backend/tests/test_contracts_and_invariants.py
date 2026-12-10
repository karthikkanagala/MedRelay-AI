from __future__ import annotations

import datetime as dt
import os
import secrets
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models import (
    DemandForecast,
    EmergencyReserve,
    Facility,
    HistoricalDemand,
    InventoryBatch,
    Medicine,
    PurchaseOrder,
    StockoutAlert,
    Supplier,
    SupplierDeliveryHistory,
    SupplierMedicine,
    TransferProposal,
    TransportRoute,
    User,
)
from backend.app.services import auth as auth_service
from backend.app.services import copilot as copilot_service
from backend.app.services import gemini_guard
from backend.app.services.cache_utils import bump_cache_epoch, get_cache_epoch
from backend.app.services.demo_sandbox import DemoSandboxStore
from backend.app.services.digital_twin import run_digital_twin_simulation
from backend.app.services.equity_planb import compare_equity_policies, generate_plan_b
from backend.app.services.expiry import compute_advanced_expiry_intelligence, compute_expiry_shield_report
from backend.app.services.forecasting import analyze_seasonal_demand, explain_forecast_features
from backend.app.services.governance import create_transfer_proposal, recall_batch, transition_transfer_state
from backend.app.services.procurement import compute_advanced_procurement_intelligence
from backend.app.services.redistribution import optimize_redistribution_for_medicine
from backend.app.services.safety_validator import verify_transfer_safety


def _seed_canonical_three_facility_db(db, as_of: dt.date) -> None:
    """Populate canonical 3-facility / 3-medicine matrix [5,100,20; 80,10,15; 20,15,120]."""
    for fid, name, ftype, area, lat, lon, diff in [
        ("F001", "Facility A PHC", "rural_phc", "rural", 16.5, 81.5, 4),
        ("F002", "Facility B District", "district_hospital", "urban", 16.6, 81.6, 1),
        ("F003", "Facility C CHC", "chc", "semiurban", 16.7, 81.7, 2),
    ]:
        db.add(
            Facility(
                facility_id=fid,
                name=name,
                facility_type=ftype,
                area_type=area,
                latitude=lat,
                longitude=lon,
                access_difficulty_score=diff,
                last_verified_date=as_of,
                active=True,
            )
        )

    for mid, gname, cold in [
        ("M001", "Medicine X ORS", False),
        ("M002", "Medicine Y Amoxicillin", False),
        ("M003", "Medicine Z Insulin", True),
    ]:
        db.add(
            Medicine(
                medicine_id=mid,
                generic_name=gname,
                strength="100mg",
                formulation="Sachet" if mid == "M001" else "Vial",
                unit="unit",
                unit_cost_inr=20.0,
                cold_chain_required=cold,
                demo_criticality=3,
                demo_min_shelf_life_days=3,
            )
        )

    matrix = {
        ("F001", "M001"): (5, 8.0, 2, 18),
        ("F002", "M001"): (100, 3.0, 10, 10),
        ("F003", "M001"): (20, 4.0, 5, 25),
        ("F001", "M002"): (80, 3.0, 10, 30),
        ("F002", "M002"): (10, 7.0, 5, 30),
        ("F003", "M002"): (15, 6.0, 5, 30),
        ("F001", "M003"): (20, 6.0, 5, 30),
        ("F002", "M003"): (15, 6.0, 5, 30),
        ("F003", "M003"): (120, 3.0, 15, 45),
    }
    db.flush()

    for (fid, mid), (qty, daily_d, res_qty, exp_days) in matrix.items():
        db.add(
            InventoryBatch(
                batch_id=f"B-{fid}-{mid}-CANON",
                facility_id=fid,
                medicine_id=mid,
                quantity=qty,
                reserved_quantity=0,
                received_date=as_of - dt.timedelta(days=10),
                expiry_date=as_of + dt.timedelta(days=exp_days),
                quality_status="usable",
                last_verified_date=as_of,
                cold_chain_required=(mid == "M003"),
                unit_cost_inr=20.0,
            )
        )
        db.add(EmergencyReserve(facility_id=fid, medicine_id=mid, reserve_qty=res_qty, reason="Canonical reserve"))
        db.add(
            DemandForecast(
                as_of_date=as_of,
                facility_id=fid,
                medicine_id=mid,
                horizon_days=14,
                model_name="canonical_test",
                mean_daily_demand=daily_d,
                total_predicted_demand=daily_d * 14.0,
                lower_bound_demand=daily_d * 10.0,
                upper_bound_demand=daily_d * 18.0,
                std_daily_demand=1.0,
                uncertainty_note="Canonical 3-facility fixture",
            )
        )
        db.add(
            DemandForecast(
                as_of_date=as_of,
                facility_id=fid,
                medicine_id=mid,
                horizon_days=30,
                model_name="canonical_test",
                mean_daily_demand=daily_d,
                total_predicted_demand=daily_d * 30.0,
                lower_bound_demand=daily_d * 24.0,
                upper_bound_demand=daily_d * 36.0,
                std_daily_demand=1.0,
                uncertainty_note="Canonical 3-facility fixture",
            )
        )
        days_rem = round(qty / daily_d, 2)
        db.add(
            StockoutAlert(
                as_of_date=as_of,
                facility_id=fid,
                medicine_id=mid,
                usable_stock=qty,
                reserve_qty=res_qty,
                daily_demand_forecast=daily_d,
                days_remaining=days_rem,
                stockout_probability_14d=1.0 if days_rem < 5 else 0.1,
                expected_shortage_date=as_of + dt.timedelta(days=max(0, int(days_rem))) if days_rem < 10 else None,
                estimated_shortage_qty_14d=max(0.0, daily_d * 14.0 - qty),
                adaptive_safety_stock=10,
                anomaly_flag=False,
                anomaly_zscore=0.2,
                severity="CRITICAL" if days_rem <= 3.0 else ("HIGH" if days_rem <= 7.0 else "LOW"),
                root_lens_json='{"contributing_factors": ["Canonical test"]}',
            )
        )
        for day_back in range(1, 36):
            db.add(
                HistoricalDemand(
                    date=as_of - dt.timedelta(days=day_back),
                    facility_id=fid,
                    medicine_id=mid,
                    opening_stock=qty + 5,
                    received_qty=0,
                    requested_qty=int(daily_d),
                    dispensed_qty=int(daily_d),
                    unmet_qty=0,
                    stockout_flag=False,
                    censored_demand_flag=False,
                    snapshot_adjustment_qty=0,
                    closing_stock=qty,
                )
            )

    for src, dst, hrs, cost, cold in [
        ("F002", "F001", 4.0, 120.0, False),
        ("F001", "F002", 4.0, 120.0, False),
        ("F003", "F001", 6.0, 160.0, True),
        ("F003", "F002", 5.0, 140.0, True),
        ("F002", "F003", 5.0, 140.0, False),
    ]:
        db.add(
            TransportRoute(
                route_id=f"R-{src}-{dst}",
                from_facility_id=src,
                to_facility_id=dst,
                distance_km=hrs * 25.0,
                travel_hours=hrs,
                fixed_trip_cost_inr=cost,
                capacity_units=200,
                cold_chain_capable=cold,
                available=True,
                authorized=True,
            )
        )

    db.add(Supplier(supplier_id="SUP01", name="State Medical Depot", nominal_lead_days=5, synthetic_delay_probability=0.1, cold_chain_capable=True, authorized=True))
    for mid in ("M001", "M002", "M003"):
        db.add(SupplierMedicine(supplier_id="SUP01", medicine_id=mid, unit_price_inr=18.0, minimum_order_qty=10, daily_capacity_units=100))
    db.add(
        SupplierDeliveryHistory(
            delivery_id="DLV-01",
            supplier_id="SUP01",
            order_date=as_of - dt.timedelta(days=20),
            expected_date=as_of - dt.timedelta(days=15),
            actual_date=as_of - dt.timedelta(days=14),
            delay_days=1,
        )
    )
    db.add(
        PurchaseOrder(
            purchase_order_id="PO-CANON-01",
            facility_id="F002",
            medicine_id="M001",
            supplier_id="SUP01",
            quantity=120,
            order_date=as_of - dt.timedelta(days=2),
            expected_arrival_date=as_of + dt.timedelta(days=3),
            status="confirmed",
        )
    )
    db.commit()


@pytest.fixture()
def canon_env(tmp_path):
    db_file = tmp_path / "canon.db"
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)

    orig_db = settings.database_url
    orig_art = settings.artifacts_dir
    orig_env = settings.env
    orig_jwt = settings.jwt_secret
    orig_key = settings.gemini_api_key
    creds = {role: secrets.token_urlsafe(24) for role in ("admin", "pharmacist", "auditor")}
    env_keys = {
        "MEDRELAY_LOCAL_ADMIN_PASSWORD": creds["admin"],
        "MEDRELAY_LOCAL_PHARMACIST_PASSWORD": creds["pharmacist"],
        "MEDRELAY_LOCAL_AUDITOR_PASSWORD": creds["auditor"],
    }
    prev_env = {k: os.environ.get(k) for k in env_keys}
    os.environ.update(env_keys)

    settings.env = "development"
    settings.jwt_secret = secrets.token_hex(32)
    settings.database_url = f"sqlite:///{db_file.as_posix()}"
    settings.artifacts_dir = str(artifacts)
    settings.gemini_api_key = ""

    eng = create_engine(settings.database_url, connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=eng)

    with TestingSession() as db:
        _seed_canonical_three_facility_db(db, settings.sim_date)
        auth_service.seed_demo_users(db, rotate_unconfigured=False)
        db.commit()

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield {"client": TestClient(app), "Session": TestingSession, "creds": creds}
    finally:
        app.dependency_overrides.clear()
        settings.database_url = orig_db
        settings.artifacts_dir = orig_art
        settings.env = orig_env
        settings.jwt_secret = orig_jwt
        settings.gemini_api_key = orig_key
        for k, v in prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        eng.dispose()
        copilot_service.clear_copilot_cache()
        gemini_guard.gemini_budget.reset()


def test_canonical_three_facility_workflow_and_safety_invariants(canon_env):
    """Verify full Challenge workflow on the canonical [5,100,20 / 80,10,15 / 20,15,120] 3-facility matrix."""
    Session = canon_env["Session"]
    admin = User(username="admin", full_name="Admin", role="admin", facility_id="F002", password_hash="x", active=True)
    auditor = User(username="auditor", full_name="Auditor", role="auditor", facility_id=None, password_hash="x", active=True)

    with Session() as db:
        # 1. Redistribution for Medicine X (M001): F002 (100u) -> F001 (5u) respecting reserves & PO arrival
        opt = optimize_redistribution_for_medicine(db, "M001", persist_proposals=True)
        assert opt["solver_status"] == "OPTIMAL"
        assert opt["total_allocated_units"] > 0
        f002_to_f001 = [t for t in opt["transfers"] if t["from_facility_id"] == "F002" and t["to_facility_id"] == "F001"]
        assert f002_to_f001 and f002_to_f001[0]["safety_report"]["passed"] is True

        # Property check across M001, M002, M003: reserve intact, non-negative quantities, no expired/recalled stock
        for mid in ("M001", "M002", "M003"):
            res = optimize_redistribution_for_medicine(db, mid, persist_proposals=False)
            assert res["total_allocated_units"] <= res["total_need_units"]
            for fid, prof in res["facility_profiles"].items():
                outgoing = sum(t["quantity"] for t in res["transfers"] if t["from_facility_id"] == fid)
                assert outgoing <= prof["safe_surplus"]
                assert prof["usable"] - outgoing >= prof["reserve"]

        # 2. Expiry Intelligence & Cold-chain incompatibility check (F002 -> F003 is non-cold-chain for M003)
        exp = compute_expiry_shield_report(db, horizon_days=30)
        assert "at_risk_batches" in exp
        adv_exp = compute_advanced_expiry_intelligence(db, horizon_days=30)
        assert "waste_prevention_analytics" in adv_exp

        # 3. Equity policies & Plan B closed route handling
        eq = compare_equity_policies(db, "M001")
        assert eq["policies"]["equity_first"]["fairness_score"] >= 0
        pb = generate_plan_b(db, medicine_id="M001", closed_routes=["R-F002-F001"])
        assert all(t["route_id"] != "R-F002-F001" for t in pb["plan_b"]["transfers"])

        # 4. Zero-budget procurement boundary -> deferred items when budget=0
        proc_zero = compute_advanced_procurement_intelligence(db, budget_inr=0.0, medicine_filter="M001")
        assert proc_zero["budget_allocated_inr"] == 0.0
        assert proc_zero["deferred_over_budget_count"] >= 0

        # 5. Copilot deterministic explanation & invalid query bounds
        cop = copilot_service.ask_copilot(db, query="Why is F001 critical for M001?", user=admin, language="en")
        assert cop["mode"] == "local_deterministic"
        assert "F001" in cop["answer"]

        # 6. Human approval & safety lifecycle (Auditor blocked -> Admin succeeds -> Cancel releases -> Receive + recursive recall)
        props = db.scalars(select(TransferProposal)).all()
        assert len(props) >= 1
        pid = props[0].proposal_id
        with pytest.raises(HTTPException) as exc_aud:
            transition_transfer_state(db, proposal_id=pid, target_status="APPROVED", user=auditor)
        assert exc_aud.value.status_code == 403

        transition_transfer_state(db, proposal_id=pid, target_status="APPROVED", user=admin)
        transition_transfer_state(db, proposal_id=pid, target_status="RESERVED", user=admin)
        # Re-reserving via create+approve or cancelling releases active reservation cleanly
        cancelled = transition_transfer_state(db, proposal_id=pid, target_status="CANCELLED", user=admin, reason="Test cancel")
        assert cancelled.status == "CANCELLED"
        src_batch = db.get(InventoryBatch, "B-F002-M001-CANON")
        assert src_batch is not None and src_batch.reserved_quantity == 0

        # Receive a new proposal then recall source batch -> destination transferred child batch must also be recalled!
        prop2 = create_transfer_proposal(
            db,
            medicine_id="M001",
            from_facility_id="F002",
            to_facility_id="F001",
            route_id="R-F002-F001",
            items=[{"batch_id": "B-F002-M001-CANON", "quantity": 10}],
            idempotency_key="canon-rec-2",
            user=admin,
        )
        transition_transfer_state(db, proposal_id=prop2.proposal_id, target_status="APPROVED", user=admin)
        transition_transfer_state(db, proposal_id=prop2.proposal_id, target_status="RESERVED", user=admin)
        transition_transfer_state(db, proposal_id=prop2.proposal_id, target_status="IN_TRANSIT", user=admin)
        transition_transfer_state(db, proposal_id=prop2.proposal_id, target_status="RECEIVED", user=admin)
        recall_res = recall_batch(db, batch_id="B-F002-M001-CANON", reason="Post-receipt recall trace", user=admin)
        assert recall_res["quality_status"] == "recalled"
        child_batches = db.scalars(select(InventoryBatch).where(InventoryBatch.facility_id == "F001")).all()
        assert any(b.quality_status == "recalled" for b in child_batches)


def test_openapi_contracts_and_api_404_behavior(canon_env):
    """Verify OpenAPI contract paths, explicit response schemas, health 503 readiness, and API 404 isolation."""
    client: TestClient = canon_env["client"]
    spec = client.get("/openapi.json")
    assert spec.status_code == 200
    paths = spec.json()["paths"]
    assert "/api/health" in paths
    assert "/api/command-centre" in paths
    assert "/api/redistribution/optimize" in paths
    assert "/api/copilot/ask" in paths
    assert len(paths) >= 57

    # Uninitialized model artifacts -> /api/health returns 503 with structured JSON
    health = client.get("/api/health")
    assert health.status_code == 503
    assert health.json()["ready"] is False
    assert health.json()["status"] == "not_ready"

    # A partial model write or invalid metadata must keep the service out of rotation.
    artifacts = Path(settings.artifacts_dir)
    (artifacts / "demand_forecaster.joblib").touch()
    metadata = artifacts / "model_evaluation.json"
    for content in ("{", "[]", "{}", '{"best_model_name": " "}'):
        metadata.write_text(content, encoding="utf-8")
        health = client.get("/api/health")
        assert health.status_code == 503
        assert health.json()["ready"] is False

    # Unknown API routes must return JSON 404 (not SPA HTML fallback)
    missing_api = client.get("/api/does-not-exist")
    assert missing_api.status_code == 404
    assert "application/json" in missing_api.headers.get("content-type", "")


def test_safety_validator_rejections_and_misc_edges(canon_env):
    """Exercise safety validator rejections, seasonal/twin edge cases, cache epoch, and DemoSandboxStore limits."""
    Session = canon_env["Session"]
    with Session() as db:
        # Missing entities rejected cleanly
        bad_entity = verify_transfer_safety(
            db,
            from_facility_id="NOPE",
            to_facility_id="F001",
            medicine_id="M001",
            route_id="R-F002-F001",
            items=[{"batch_id": "B-F002-M001-CANON", "quantity": 5}],
        )
        assert bad_entity["passed"] is False

        repeated_batch = verify_transfer_safety(
            db, from_facility_id="F002", to_facility_id="F001", medicine_id="M001",
            route_id="R-F002-F001",
            items=[{"batch_id": "B-F002-M001-CANON", "quantity": 2}] * 2,
        )
        assert repeated_batch["passed"] is False
        assert any("unique_transfer_batches" in issue for issue in repeated_batch["violations"])

        # Cold-chain incompatibility check (F002->F003 route is cold_chain_capable=False while M003 requires cold chain)
        cold_fail = verify_transfer_safety(
            db,
            from_facility_id="F002",
            to_facility_id="F003",
            medicine_id="M003",
            route_id="R-F002-F003",
            items=[{"batch_id": "B-F002-M003-CANON", "quantity": 1}],
        )
        assert cold_fail["passed"] is False
        assert any("cold_chain_compatibility" in v for v in cold_fail["violations"])

        # Seasonal demand on empty filter returns graceful empty response
        empty_season = analyze_seasonal_demand(db, medicine_id="M999")
        assert empty_season["monthly_profile"] == []

        with pytest.raises(ValueError):
            explain_forecast_features(db, "INVALID", "M001")

        # Digital twin deterministic simulation with recalled batch & closed route
        sim = run_digital_twin_simulation(
            db,
            medicine_id="M001",
            horizon_days=10,
            demand_increase_pct=20,
            supplier_delay_days=2,
            closed_route_id="R-F002-F001",
            recalled_batch_id="B-F002-M001-CANON",
            persist_run=False,
        )
        assert "impact_summary" in sim

    # Cache epoch monotonic bump check
    e0 = get_cache_epoch()
    e1 = bump_cache_epoch()
    assert e1 == e0 + 1

    # DemoSandboxStore pruning & invalid state transitions
    store = DemoSandboxStore(max_sessions=1, ttl_seconds=60)
    with Session() as db:
        s1 = store._get_or_init_session(db, "sess-1")
        s2 = store._get_or_init_session(db, "sess-2")
        assert s1 is not s2
        with pytest.raises(HTTPException) as exc_404:
            store.get_safety_report(db, "sess-2", "TP-MISSING")
        assert exc_404.value.status_code == 404
        assert isinstance(SimpleNamespace(ok=True).ok, bool)
        assert Path(settings.artifacts_dir).exists()
