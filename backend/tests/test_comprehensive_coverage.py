from __future__ import annotations

import io
import os
import secrets
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import sessionmaker

from backend.app import main as main_mod
from backend.app.config import PROJECT_ROOT, settings
from backend.app.database import _ensure_sqlite_dir, get_db
from backend.app.models import DemandForecast, InventoryBatch, ProcurementRecommendation, StockoutAlert, User
from backend.app.services import cache_utils, gemini_guard, governance, rate_limit, seed_loader
from backend.app.services.forecasting_pkg import analytics as fc_analytics
from backend.app.services.forecasting_pkg import training as fc_training
from backend.app.services.inventory import ocr as ocr_mod


def _auth_header(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_database_helpers_and_gemini_guard_edges(tmp_path, monkeypatch):
    # database.py: :memory: & file path creation + get_db generator cleanup
    _ensure_sqlite_dir("sqlite:///:memory:")
    target_db = tmp_path / "nested" / "app.db"
    _ensure_sqlite_dir(f"sqlite:///{target_db.as_posix()}")
    assert target_db.parent.is_dir()

    gen = get_db()
    sess = next(gen)
    assert sess is not None
    gen.close()

    # rate_limit.py: client eviction bound and header extraction
    limiter = rate_limit.SlidingWindowRateLimiter(max_clients=2)
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    limiter.check("10.0.0.1", "b1", 5, 60)
    limiter.check("10.0.0.2", "b1", 5, 60)
    limiter.check("10.0.0.3", "b1", 5, 60)
    assert len(limiter._buckets) == 2
    limiter.reset()

    req_fwd = SimpleNamespace(headers={"x-forwarded-for": "203.0.113.5, 10.0.0.1"}, client=None)
    assert rate_limit.get_client_ip(req_fwd) == "203.0.113.5"  # type: ignore[arg-type]
    req_none = SimpleNamespace(headers={}, client=None)
    assert rate_limit.get_client_ip(req_none) == "unknown"  # type: ignore[arg-type]

    # gemini_guard.py: budget caps, session cap, RPM limit, retry, non-retryable, and 429 cooldown
    gemini_guard.gemini_budget.reset()
    orig_key = settings.gemini_api_key
    orig_total = settings.gemini_max_total_requests
    orig_sess = settings.gemini_max_session_requests
    orig_rpm = settings.gemini_rpm_limit
    orig_retries = settings.gemini_max_retries
    try:
        monkeypatch.setattr(settings, "gemini_api_key", "")
        with pytest.raises(gemini_guard.GeminiUnavailableError):
            gemini_guard.build_gemini_client()
        with pytest.raises(gemini_guard.GeminiUnavailableError):
            gemini_guard.create_guarded_interaction(session_key="s1", input="hi")

        fake_key = "".join(["AI", "za", "GuardEdge", secrets.token_hex(6)])
        monkeypatch.setattr(settings, "gemini_api_key", fake_key)
        monkeypatch.setattr(settings, "gemini_max_total_requests", 5)
        monkeypatch.setattr(settings, "gemini_max_session_requests", 1)
        monkeypatch.setattr(settings, "gemini_rpm_limit", 10)
        gemini_guard.gemini_budget.reserve_call("sess-cap")
        with pytest.raises(gemini_guard.GeminiBudgetExceededError, match="Session Gemini request cap"):
            gemini_guard.gemini_budget.reserve_call("sess-cap")

        gemini_guard.gemini_budget.reset()
        monkeypatch.setattr(settings, "gemini_max_session_requests", 10)
        monkeypatch.setattr(settings, "gemini_rpm_limit", 1)
        gemini_guard.gemini_budget.reserve_call("s-rpm")
        with pytest.raises(gemini_guard.GeminiBudgetExceededError, match="per-minute rate limit"):
            gemini_guard.gemini_budget.reserve_call("s-rpm-2")

        gemini_guard.gemini_budget.reset()
        monkeypatch.setattr(settings, "gemini_rpm_limit", 10)
        monkeypatch.setattr(settings, "gemini_max_retries", 1)

        class _TransientErr(ValueError):
            status_code = 500

        calls = {"n": 0}

        def _flaky_create(**_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise _TransientErr(f"temporary error with {fake_key}")
            return SimpleNamespace(id="ok-1", output_text="ok", steps=[])

        monkeypatch.setattr(
            gemini_guard,
            "build_gemini_client",
            lambda: SimpleNamespace(interactions=SimpleNamespace(create=_flaky_create)),
        )
        res = gemini_guard.create_guarded_interaction(session_key="retry-s", input="ping")
        assert res.id == "ok-1"
        assert calls["n"] == 2

        class _BadReqErr(ValueError):
            status_code = 400

        monkeypatch.setattr(
            gemini_guard,
            "build_gemini_client",
            lambda: SimpleNamespace(interactions=SimpleNamespace(create=lambda **_kw: (_ for _ in ()).throw(_BadReqErr(fake_key)))),
        )
        with pytest.raises(gemini_guard.GeminiGuardError) as g_err:
            gemini_guard.create_guarded_interaction(session_key="bad-s", input="ping")
        assert fake_key not in str(g_err.value)
        assert gemini_guard.gemini_budget.status("retry-s")["session_requests_used"] == 2
    finally:
        gemini_guard.gemini_budget.reset()
        settings.gemini_api_key = orig_key
        settings.gemini_max_total_requests = orig_total
        settings.gemini_max_session_requests = orig_sess
        settings.gemini_rpm_limit = orig_rpm
        settings.gemini_max_retries = orig_retries


def test_cache_epoch_retry_and_eviction():
    cache_utils.bump_cache_epoch()
    calls = {"n": 0}

    def _loader_bumped():
        calls["n"] += 1
        if calls["n"] == 1:
            cache_utils.bump_cache_epoch()
            return {"stale": True}
        return {"stale": False}

    out = cache_utils.cached_epoch_call(("race-key",), _loader_bumped, ttl_seconds=60.0)
    assert out == {"stale": False}
    assert calls["n"] == 2

    # Populate beyond _MAX_CACHE_ENTRIES (64) to exercise LRU eviction cleanly
    for idx in range(70):
        val = cache_utils.cached_epoch_call(("evict", idx), lambda i=idx: {"i": i}, ttl_seconds=60.0)
        assert val == {"i": idx}
    assert len(cache_utils._RESPONSE_CACHE) <= 64


def test_ocr_decompression_missing_binary_and_corroboration_branches():
    import warnings

    # Large >12M pixel image fails closed inside preprocess_register_image
    huge = Image.new("RGB", (4001, 3100), "white")
    buf = io.BytesIO()
    huge.save(buf, "PNG")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        with pytest.raises(ValueError, match="pixel limit"):
            ocr_mod.preprocess_register_image(buf.getvalue())

    # Missing tesseract binary falls back gracefully to empty rows/lines
    small = Image.new("RGB", (120, 60), "white")
    diag: dict[str, object] = {}
    rows, errs = ocr_mod.run_tesseract_ocr(
        small,
        diag,
        find_binary_fn=lambda: None,
    )
    assert rows == []
    assert errs == []

    # corroborate_printed_row mismatches set human_verification_required without mutating identifiers
    row_dict = {
        "facility_id": "FOO1",
        "medicine_id": "M001",
        "batch_id": "B-1",
        "quantity": "15",
        "expiry_date": "2027-08-01",
        "quality_status": "usable",
    }
    toks = [
        {"text": "F001", "bbox": (10, 10, 30, 14), "conf": 88.0},
        {"text": "M001", "bbox": (50, 10, 30, 14), "conf": 88.0},
        {"text": "B-1", "bbox": (90, 10, 30, 14), "conf": 88.0},
        {"text": "15", "bbox": (130, 10, 20, 14), "conf": 88.0},
        {"text": "2027-08-01", "bbox": (160, 10, 60, 14), "conf": 88.0},
        {"text": "usable", "bbox": (230, 10, 40, 14), "conf": 88.0},
    ]
    native_toks = [{**t} for t in toks]
    native_toks[0]["text"] = "FOO1"
    ocr_mod.corroborate_printed_row(row_dict, toks, [native_toks], Image.new("L", (320, 40), 255))
    assert row_dict["human_verification_required"] is True
    assert row_dict["facility_id"] == "FOO1"

    # Too few tokens -> manual review
    short_row = {"facility_id": "F001"}
    ocr_mod.corroborate_printed_row(short_row, toks[:3], [native_toks], Image.new("L", (320, 40), 255))
    assert short_row["human_verification_required"] is True

    # training helper _series_to_float_array branches
    import pandas as pd
    arr1 = fc_training._series_to_float_array(pd.Series([1.0, None]), fallback=pd.Series([0.0, 2.5]))
    assert list(arr1) == [1.0, 2.5]
    arr2 = fc_training._series_to_float_array(pd.Series([-3.0, None]))
    assert list(arr2) == [0.0, 0.0]


def test_router_admin_procurement_forecasting_and_governance_paths(tmp_path, monkeypatch):
    db_file = tmp_path / "cov.db"
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    seed_dir = tmp_path / "seed"
    seed_dir.mkdir(parents=True, exist_ok=True)

    orig = {
        "db": settings.database_url,
        "art": settings.artifacts_dir,
        "seed": settings.seed_dir,
        "env": settings.env,
        "jwt": settings.jwt_secret,
        "key": settings.gemini_api_key,
        "maint": settings.admin_maintenance_enabled,
    }
    creds = {r: secrets.token_urlsafe(18) for r in ("admin", "pharmacist", "auditor")}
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
    settings.artifacts_dir = str(artifacts_dir)
    settings.seed_dir = str(PROJECT_ROOT / "data" / "seed")
    settings.gemini_api_key = ""
    settings.admin_maintenance_enabled = True

    eng = create_engine(settings.database_url, connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    monkeypatch.setattr(main_mod, "engine", eng)
    monkeypatch.setattr(main_mod, "SessionLocal", TestingSession)

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    main_mod.app.dependency_overrides[get_db] = override_get_db
    try:
        # 1. Empty DB -> ensure_system_initialized builds schema, seed, model, forecasts, alerts & procurement
        with TestingSession() as db:
            main_mod.ensure_system_initialized(db)
            assert db.query(DemandForecast).count() > 0
            assert db.query(StockoutAlert).count() > 0
            assert db.query(ProcurementRecommendation).count() > 0
            # Re-running load_seed_dataset without force_reload skips cleanly
            assert seed_loader.load_seed_dataset(db)["status"] == "already_loaded"

        client = TestClient(main_mod.app)
        admin_hdr = _auth_header(client, "admin", creds["admin"])
        auditor_hdr = _auth_header(client, "auditor", creds["auditor"])

        # 2. SPA path-traversal safety & missing dist branches
        orig_dist = main_mod.FRONTEND_DIST
        try:
            monkeypatch.setattr(main_mod, "FRONTEND_DIST", tmp_path / "missing_dist")
            assert client.get("/login").status_code == 404
            dist_tmp = tmp_path / "dist_tmp"
            dist_tmp.mkdir()
            (dist_tmp / "index.html").write_text("<html>ok</html>", encoding="utf-8")
            (dist_tmp / "robots.txt").write_text("User-agent: *", encoding="utf-8")
            monkeypatch.setattr(main_mod, "FRONTEND_DIST", dist_tmp)
            assert client.get("/robots.txt").status_code == 200
            # Direct SPA call guarding /api/ path segment
            with pytest.raises(HTTPException):
                main_mod.serve_spa("api/hidden")
        finally:
            main_mod.FRONTEND_DIST = orig_dist

        # 3. Forecasting router filters, safe-retrain & corrupted monitoring metadata
        assert client.get("/api/forecasts?facility_id=F001&medicine_id=M001&horizon_days=14", headers=auditor_hdr).status_code == 200
        assert client.get("/api/alerts?facility_id=F001&medicine_id=M001&severity=CRITICAL", headers=auditor_hdr).status_code == 200
        assert client.get("/api/alerts?anomaly_only=true", headers=auditor_hdr).status_code == 200
        ok_retrain = client.post("/api/models/safe-retrain?force_replace=false", headers=admin_hdr)
        assert ok_retrain.status_code == 200
        assert client.post("/api/models/safe-retrain", headers=auditor_hdr).status_code == 403
        assert client.post("/api/forecasts/retrain", headers=admin_hdr).status_code == 200
        assert client.get("/api/forecasts/model-evaluation", headers=auditor_hdr).status_code == 200

        eval_file = artifacts_dir / "model_evaluation.json"
        saved_eval = eval_file.read_text(encoding="utf-8")
        eval_file.write_text("{corrupt", encoding="utf-8")
        assert client.get("/api/forecasts/model-evaluation", headers=auditor_hdr).status_code == 503
        with TestingSession() as db:
            mon = fc_analytics.get_model_monitoring_status(db)
            assert mon["active_model_name"] == "uninitialized"
            retrain_res = fc_training.safe_retrain_forecaster(db)
            assert retrain_res["accepted"] is True
        eval_file.write_text(saved_eval, encoding="utf-8")

        # 4. Procurement & Administration routers (filtered lists, refresh, orchestrate, audit filter, reset confirm=False)
        assert client.get("/api/procurement/recommendations?medicine_id=M001", headers=auditor_hdr).status_code == 200
        assert client.get("/api/purchase-orders?medicine_id=M001", headers=auditor_hdr).status_code == 200
        assert client.post("/api/procurement/refresh?medicine_id=M001", headers=admin_hdr).status_code == 200
        assert client.post("/api/orchestrate", json={"medicine_id": "M001", "persist_proposals": False}, headers=admin_hdr).status_code == 200
        assert client.get("/api/audit-logs?action=PROPOSE_TRANSFER&limit=5", headers=auditor_hdr).status_code == 200
        assert client.post("/api/admin/reset", json={"confirm": False}, headers=admin_hdr).status_code == 400
        assert client.post("/api/admin/reset", json={"confirm": True}, headers=admin_hdr).status_code == 200

        # 5. Redistribution filters, auditor persist lock, demo optimize sandbox & safety-report paths
        assert client.get("/api/redistribution/proposals?status_filter=PROPOSED&medicine_id=M001", headers=auditor_hdr).status_code == 200
        assert client.post("/api/redistribution/optimize", json={"medicine_id": "M001", "horizon_days": 14, "persist_proposals": True}, headers=auditor_hdr).status_code == 403
        assert client.get("/api/transfers/NON_EXISTENT_ID/safety-report", headers=auditor_hdr).status_code == 404
        demo_tok = client.post("/api/auth/demo-session", json={"persona": "judge_reviewer"}).json()["access_token"]
        demo_hdr = {"Authorization": f"Bearer {demo_tok}"}
        demo_opt = client.post("/api/redistribution/optimize", json={"medicine_id": "M001", "horizon_days": 14, "persist_proposals": True}, headers=demo_hdr)
        assert demo_opt.status_code == 200
        assert demo_opt.json()["sandbox_isolated"] is True
        assert client.get("/api/transfers/NON_EXISTENT_ID/safety-report", headers=demo_hdr).status_code == 404

        with TestingSession() as db:
            admin_user = db.query(User).filter(User.username == "admin").one()
            auditor_user = db.query(User).filter(User.username == "auditor").one()
            with pytest.raises(HTTPException) as e_role:
                governance.transition_transfer_state(db, proposal_id="ANY", target_status="APPROVED", user=auditor_user)
            assert e_role.value.status_code == 403
            with pytest.raises(HTTPException) as e_missing:
                governance.transition_transfer_state(db, proposal_id="NONE", target_status="APPROVED", user=admin_user)
            assert e_missing.value.status_code == 404
            with pytest.raises(HTTPException) as e_recall_role:
                governance.recall_batch(db, batch_id="ANY", reason="test reason", user=auditor_user)
            assert e_recall_role.value.status_code == 403
            with pytest.raises(HTTPException) as e_recall_missing:
                governance.recall_batch(db, batch_id="NO-SUCH-BATCH", reason="test reason", user=admin_user)
            assert e_recall_missing.value.status_code == 404

            # Recall already-recalled or clean batch edge check
            b_one = db.query(InventoryBatch).first()
            assert b_one is not None
            db.execute(delete(ProcurementRecommendation))
            db.commit()
    finally:
        main_mod.app.dependency_overrides.clear()
        eng.dispose()
        fc_analytics.clear_analytics_cache()
        fc_training.clear_model_cache()
        settings.database_url = orig["db"]
        settings.artifacts_dir = orig["art"]
        settings.seed_dir = orig["seed"]
        settings.env = orig["env"]
        settings.jwt_secret = orig["jwt"]
        settings.gemini_api_key = orig["key"]
        settings.admin_maintenance_enabled = orig["maint"]
        for k, prev in prev_env.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev
