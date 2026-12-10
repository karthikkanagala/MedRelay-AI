from __future__ import annotations

import datetime as dt
import json
import os
import secrets
from pathlib import Path
from typing import Dict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import PROJECT_ROOT, settings
from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models import (
    DemandForecast,
    Facility,
    HistoricalDemand,
    InventoryBatch,
    InventoryReservation,
    Medicine,
    StockoutAlert,
    TransferProposal,
)
from backend.app.services.auth import seed_demo_users
from backend.app.services.digital_twin import run_digital_twin_simulation
from backend.app.services.expiry import compute_expiry_shield_report, simulate_fefo_consumption
from backend.app.services.forecasting import (
    generate_forecasts_and_stockout_alerts,
    train_and_evaluate_forecaster,
)
from backend.app.services.governance import recall_batch, transition_transfer_state
from backend.app.services.inventory_quality import (
    confirm_inventory_upload,
    get_inventory_reconciliation_and_staleness,
    preview_inventory_upload,
)
from backend.app.services.procurement import generate_procurement_recommendations
from backend.app.services.redistribution import optimize_redistribution_for_medicine
from backend.app.services.safety_validator import verify_transfer_safety
from backend.app.services.seed_loader import load_seed_dataset


@pytest.fixture(scope="module")
def test_env(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("medrelay_test")
    db_path = tmp_dir / "test_medrelay.db"
    test_engine = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    orig_artifacts = settings.artifacts_dir
    orig_gemini_key = settings.gemini_api_key
    settings.artifacts_dir = str(tmp_dir / "artifacts")
    settings.gemini_api_key = ""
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

    try:
        db = TestingSession()
        seed_res = load_seed_dataset(db)
        eval_res = train_and_evaluate_forecaster(db)
        fc_res = generate_forecasts_and_stockout_alerts(db)
        proc_res = generate_procurement_recommendations(db, persist=True)
        db.commit()
        db.close()

        def override_get_db():
            s = TestingSession()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = override_get_db
        client = TestClient(app)

        yield {
            "client": client,
            "Session": TestingSession,
            "creds": creds,
            "seed_res": seed_res,
            "eval_res": eval_res,
            "fc_res": fc_res,
            "proc_res": proc_res,
        }
    finally:
        app.dependency_overrides.clear()
        settings.artifacts_dir = orig_artifacts
        settings.gemini_api_key = orig_gemini_key
        for k, v in prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        test_engine.dispose()


def _auth_headers(client: TestClient, username: str, password: str) -> Dict[str, str]:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_seed_import_and_idempotency(test_env):
    SessionCls = test_env["Session"]
    with SessionCls() as db:
        assert db.scalar(select(func.count()).select_from(Facility)) == 15
        assert db.scalar(select(func.count()).select_from(Medicine)) == 30
        assert db.scalar(select(func.count()).select_from(InventoryBatch)) == 897
        assert db.scalar(select(func.count()).select_from(HistoricalDemand)) == 164250

        # Censored rows preserve NULL requested_qty (never 0)
        censored_null = db.scalar(
            select(func.count()).select_from(HistoricalDemand).where(
                HistoricalDemand.censored_demand_flag.is_(True),
                HistoricalDemand.requested_qty.is_(None),
            )
        )
        assert censored_null > 0

        # Idempotent re-load does not duplicate rows
        res2 = load_seed_dataset(db)
        assert res2["status"] == "already_loaded"
        assert db.scalar(select(func.count()).select_from(InventoryBatch)) == 897

        # Reconciliation matches opening snapshot exactly
        recon = get_inventory_reconciliation_and_staleness(db)
        assert recon["reconciliation_status"] == "RECONCILED"
        assert recon["reconciliation_mismatch_count"] == 0


def test_chronological_forecasting_and_reproducibility(test_env):
    eval_res = test_env["eval_res"]
    assert eval_res["split"]["train_days"] == 255
    assert eval_res["split"]["val_days"] == 55
    assert eval_res["split"]["test_days"] == 55
    assert eval_res["split"]["censored_excluded"] > 0

    for model_key in ("moving_average_7d", "moving_average_14d", "seasonal_naive_7d", "xgboost_cpu"):
        assert model_key in eval_res["metrics"]
        assert eval_res["metrics"][model_key]["val_mae"] > 0
        assert eval_res["metrics"][model_key]["test_wape"] > 0

    SessionCls = test_env["Session"]
    with SessionCls() as db:
        # 15 * 30 * 4 horizons = 1800 forecast records
        assert db.scalar(select(func.count()).select_from(DemandForecast)) == 1800
        # M001 F001 alert should be CRITICAL with high stockout prob and ~3 days left
        a1 = db.scalar(
            select(StockoutAlert).where(
                StockoutAlert.facility_id == "F001",
                StockoutAlert.medicine_id == "M001",
            )
        )
        assert a1 is not None
        assert a1.usable_stock == 30
        assert a1.severity == "CRITICAL"
        assert a1.stockout_probability_14d >= 0.8

        # Verify Monte Carlo reproducibility by running again
        prob_before = a1.stockout_probability_14d
        generate_forecasts_and_stockout_alerts(db)
        a1_after = db.scalar(
            select(StockoutAlert).where(
                StockoutAlert.facility_id == "F001",
                StockoutAlert.medicine_id == "M001",
            )
        )
        assert a1_after.stockout_probability_14d == prob_before


def test_fefo_consumption_and_expiry_shield(test_env):
    as_of = dt.date(2026, 12, 8)
    res = simulate_fefo_consumption(
        batches=[
            ("B1", as_of + dt.timedelta(days=5), 20),
            ("B2", as_of + dt.timedelta(days=30), 50),
        ],
        daily_demand=3.0,
        as_of=as_of,
        horizon_days=10,
    )
    # In 5 days, 15 units of B1 are consumed -> 5 expire unused
    b1 = next(b for b in res["batches"] if b["batch_id"] == "B1")
    assert b1["consumed"] == 15
    assert b1["expired_unused"] == 5

    SessionCls = test_env["Session"]
    with SessionCls() as db:
        report = compute_expiry_shield_report(db)
        # B-F003-M001-1 (160 units expiring Dec 22) must appear as at-risk
        f003_risk = [x for x in report["at_risk_batches"] if x["batch_id"] == "B-F003-M001-1"]
        assert len(f003_risk) == 1
        assert f003_risk[0]["predicted_wastage_units"] > 100
        # Rescue matches exist for B-F003-M001-1 -> F001 or F004
        matches = [m for m in report["rescue_matches"] if m["batch_id"] == "B-F003-M001-1"]
        assert len(matches) >= 1


def test_redistribution_m001_multi_donor_multi_recipient_and_safety(test_env):
    SessionCls = test_env["Session"]
    with SessionCls() as db:
        opt = optimize_redistribution_for_medicine(db, "M001", persist_proposals=False)
        assert opt["solver_status"] in ("OPTIMAL", "FEASIBLE")
        assert opt["total_allocated_units"] > 0
        # Multi-recipient (F001 and F004)
        rec_fids = {t["to_facility_id"] for t in opt["transfers"]}
        assert "F001" in rec_fids
        assert "F004" in rec_fids
        # F003 expiry rescue should be selected
        assert opt["total_expiry_rescued_units"] > 0
        # Every transfer must pass independent safety verification
        for t in opt["transfers"]:
            assert t["safety_report"]["passed"] is True

        # Negative safety tests: wrong medicine identity
        wrong_med = verify_transfer_safety(
            db,
            from_facility_id="F003",
            to_facility_id="F001",
            medicine_id="M002",
            route_id="R-F003-F001",
            items=[{"batch_id": "B-F003-M001-1", "quantity": 10}],
        )
        assert wrong_med["passed"] is False
        assert any("medicine_identity" in v for v in wrong_med["violations"])

        # Negative safety test: breach donor emergency reserve (F002 reserve is 20, stock 100, demand 13/day)
        breach_res = verify_transfer_safety(
            db,
            from_facility_id="F002",
            to_facility_id="F001",
            medicine_id="M001",
            route_id="R-F002-F001",
            items=[{"batch_id": "B-F002-M001-1", "quantity": 90}],
        )
        assert breach_res["passed"] is False

        # Negative safety test: transport capacity exceeded
        over_cap = verify_transfer_safety(
            db,
            from_facility_id="F003",
            to_facility_id="F001",
            medicine_id="M001",
            route_id="R-F003-F001",
            items=[{"batch_id": "B-F003-M001-1", "quantity": 9999}],
        )
        assert over_cap["passed"] is False

        # Negative safety test: cold chain incompatibility on M014 (Insulin regular requires cold chain)
        non_cold_route = db.scalar(
            select(
                __import__("backend.app.models", fromlist=["TransportRoute"]).TransportRoute
            ).where(
                __import__("backend.app.models", fromlist=["TransportRoute"]).TransportRoute.cold_chain_capable.is_(False)
            )
        )
        if non_cold_route:
            cc_check = verify_transfer_safety(
                db,
                from_facility_id=non_cold_route.from_facility_id,
                to_facility_id=non_cold_route.to_facility_id,
                medicine_id="M014",
                route_id=non_cold_route.route_id,
                items=[{"batch_id": "B-F001-M001-1", "quantity": 1}],
            )
            assert cc_check["passed"] is False
            assert any("cold_chain" in v for v in cc_check["violations"])


def test_procurement_and_digital_twin_isolation(test_env):
    SessionCls = test_env["Session"]
    with SessionCls() as db:
        proc = generate_procurement_recommendations(db, medicine_filter="M001", persist=False)
        assert proc["total_recommendations"] >= 1
        f001_rec = next((r for r in proc["recommendations"] if r["facility_id"] == "F001"), None)
        assert f001_rec is not None
        assert f001_rec["can_arrive_in_time"] is False
        assert "combined" in f001_rec["strategy_comparison"]

        # Snapshot operational inventory before Digital Twin run
        before_total = db.scalar(select(func.sum(InventoryBatch.quantity)))
        sim1 = run_digital_twin_simulation(db, scenario_id="SC02", medicine_id="M001", seed=20261208)
        sim2 = run_digital_twin_simulation(db, scenario_id="SC02", medicine_id="M001", seed=20261208)
        after_total = db.scalar(select(func.sum(InventoryBatch.quantity)))

        # Digital twin must NEVER mutate operational inventory
        assert before_total == after_total
        # Same seed + same scenario must produce identical simulation outputs
        assert sim1["strategies"]["no_action"]["unmet_medicine_units"] == sim2["strategies"]["no_action"]["unmet_medicine_units"]
        assert sim1["strategies"]["combined"]["unmet_medicine_units"] <= sim1["strategies"]["no_action"]["unmet_medicine_units"]
        assert sim1["impact_summary"]["donor_safety_violations"] == 0


def test_governance_rbac_atomic_reservation_conservation_and_recall(test_env):
    client = test_env["client"]
    creds = test_env["creds"]
    admin_hdr = _auth_headers(client, "admin", creds["admin"])
    auditor_hdr = _auth_headers(client, "auditor", creds["auditor"])

    # Run optimization & persist M001 proposals
    opt_r = client.post(
        "/api/redistribution/optimize",
        json={"medicine_id": "M001", "horizon_days": 14, "persist_proposals": True},
        headers=admin_hdr,
    )
    assert opt_r.status_code == 200
    transfers = opt_r.json()["transfers"]
    assert len(transfers) >= 1
    pid = transfers[0]["proposal_id"]
    qty = transfers[0]["quantity"]

    # Auditor cannot approve (403)
    forb = client.post(
        f"/api/transfers/{pid}/transition",
        json={"target_status": "APPROVED"},
        headers=auditor_hdr,
    )
    assert forb.status_code == 403

    SessionCls = test_env["Session"]
    with SessionCls() as db:
        total_before = db.scalar(select(func.sum(InventoryBatch.quantity)))

    # Transition PROPOSED -> APPROVED -> RESERVED -> IN_TRANSIT -> RECEIVED
    for st in ("APPROVED", "RESERVED", "IN_TRANSIT", "RECEIVED"):
        tr = client.post(
            f"/api/transfers/{pid}/transition",
            json={"target_status": st},
            headers=admin_hdr,
        )
        assert tr.status_code == 200, tr.text
        assert tr.json()["status"] == st

    with SessionCls() as db:
        total_after = db.scalar(select(func.sum(InventoryBatch.quantity)))
        # Total physical units across the network are strictly conserved
        assert total_before == total_after
        # No lingering active reservation for completed proposal
        active_res = db.scalar(
            select(func.count()).select_from(InventoryReservation).where(
                InventoryReservation.proposal_id == pid,
                InventoryReservation.status == "ACTIVE",
            )
        )
        assert active_res == 0

        # Reconciliation remains valid after transfer
        recon = get_inventory_reconciliation_and_staleness(db)
        assert recon["reconciliation_status"] == "RECONCILED"


def test_csv_upload_preview_and_batch_recall(test_env):
    client = test_env["client"]
    admin_hdr = _auth_headers(client, "admin", test_env["creds"]["admin"])

    # Preview sample_import.csv -> should flag existing batches as duplicates without mutating DB
    sample_path = settings.seed_path / "sample_import.csv"
    with sample_path.open("rb") as f:
        prev = client.post(
            "/api/inventory/upload/preview",
            files={"file": ("sample_import.csv", f, "text/csv")},
            headers=admin_hdr,
        )
    assert prev.status_code == 200
    assert prev.json()["duplicate_count"] == 10
    assert prev.json()["valid_count"] == 0

    # Valid new batch upload + confirm + recall
    csv_bytes = (
        "facility_id,medicine_id,batch_id,quantity,expiry_date,quality_status\n"
        "F005,M001,B-TEST-IMPORT-01,45,2027-08-01,usable\n"
    ).encode("utf-8")
    p2 = client.post(
        "/api/inventory/upload/preview",
        files={"file": ("new_batch.csv", csv_bytes, "text/csv")},
        headers=admin_hdr,
    )
    assert p2.status_code == 200
    assert p2.json()["valid_count"] == 1
    pid = p2.json()["preview_id"]

    # Confirm without confirm=True fails
    bad_conf = client.post(
        "/api/inventory/upload/confirm",
        json={"preview_id": pid, "confirm": False},
        headers=admin_hdr,
    )
    assert bad_conf.status_code == 400

    # Confirm with confirm=True succeeds
    good_conf = client.post(
        "/api/inventory/upload/confirm",
        json={"preview_id": pid, "confirm": True},
        headers=admin_hdr,
    )
    assert good_conf.status_code == 200
    assert good_conf.json()["inserted_batches"] == 1

    # Recall the imported batch
    rec = client.post(
        "/api/inventory/batches/B-TEST-IMPORT-01/recall",
        json={"reason": "Simulated quality alert test"},
        headers=admin_hdr,
    )
    assert rec.status_code == 200
    assert rec.json()["quality_status"] == "recalled"


def test_duplicate_reservation_and_concurrent_allocation(test_env):
    client = test_env["client"]
    admin_hdr = _auth_headers(client, "admin", test_env["creds"]["admin"])
    SessionCls = test_env["Session"]

    # Create a manual proposal using almost all remaining unreserved stock of B-F003-M001-2 (50 units)
    p1 = client.post(
        "/api/redistribution/proposals",
        json={
            "idempotency_key": "idem-concurrent-1",
            "from_facility_id": "F003",
            "to_facility_id": "F004",
            "medicine_id": "M001",
            "route_id": "R-F003-F004",
            "items": [{"batch_id": "B-F003-M001-2", "quantity": 40}],
        },
        headers=admin_hdr,
    )
    assert p1.status_code == 200, p1.text
    pid1 = p1.json()["proposal_id"]

    # Idempotency check: same key returns same proposal without creating duplicate
    p1_dup = client.post(
        "/api/redistribution/proposals",
        json={
            "idempotency_key": "idem-concurrent-1",
            "from_facility_id": "F003",
            "to_facility_id": "F004",
            "medicine_id": "M001",
            "route_id": "R-F003-F004",
            "items": [{"batch_id": "B-F003-M001-2", "quantity": 40}],
        },
        headers=admin_hdr,
    )
    assert p1_dup.status_code == 200
    assert p1_dup.json()["proposal_id"] == pid1

    # Second competing proposal for 30 units on the same 50-unit batch
    p2 = client.post(
        "/api/redistribution/proposals",
        json={
            "idempotency_key": "idem-concurrent-2",
            "from_facility_id": "F003",
            "to_facility_id": "F001",
            "medicine_id": "M001",
            "route_id": "R-F003-F001",
            "items": [{"batch_id": "B-F003-M001-2", "quantity": 30}],
        },
        headers=admin_hdr,
    )
    assert p2.status_code == 200, p2.text
    pid2 = p2.json()["proposal_id"]

    # Approve and Reserve p1 (locks 40 units)
    assert client.post(f"/api/transfers/{pid1}/transition", json={"target_status": "APPROVED"}, headers=admin_hdr).status_code == 200
    assert client.post(f"/api/transfers/{pid1}/transition", json={"target_status": "RESERVED"}, headers=admin_hdr).status_code == 200

    # Attempting to approve/reserve competing p2 (30 units when only 10 unreserved remain) MUST fail!
    r2 = client.post(f"/api/transfers/{pid2}/transition", json={"target_status": "APPROVED"}, headers=admin_hdr)
    assert r2.status_code in (400, 409)

    # Cancel p1 to release reservation cleanly and verify batch reserved_quantity returns to 0
    assert client.post(f"/api/transfers/{pid1}/transition", json={"target_status": "CANCELLED"}, headers=admin_hdr).status_code == 200
    with SessionCls() as db:
        b = db.get(InventoryBatch, "B-F003-M001-2")
        assert b is not None
        assert b.reserved_quantity == 0
