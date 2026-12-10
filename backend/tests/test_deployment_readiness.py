from __future__ import annotations

import datetime as dt
import os
import secrets

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from backend.app.config import INSECURE_DEV_JWT_SECRETS, PROJECT_ROOT, Settings, settings
from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models import TransferProposal
from backend.app.services.auth import seed_demo_users
from backend.app.services.forecasting import generate_forecasts_and_stockout_alerts, train_and_evaluate_forecaster
from backend.app.services.procurement import generate_procurement_recommendations
from backend.app.services.rate_limit import rate_limiter
from backend.app.services.seed_loader import load_seed_dataset


@pytest.fixture(scope="module")
def deploy_env(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("medrelay_deploy")
    db_path = tmp_dir / "deploy_test.db"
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
        client = TestClient(app)
        yield {"client": client, "Session": TestingSession, "creds": creds, "tmp_dir": tmp_dir}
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


def test_production_jwt_secret_validation():
    for bad_secret in INSECURE_DEV_JWT_SECRETS:
        invalid = Settings(env="production", jwt_secret=bad_secret)
        with pytest.raises(RuntimeError, match="MEDRELAY_JWT_SECRET"):
            invalid.validate_runtime_security()

    short = Settings(env="production", jwt_secret="x" * 16)
    with pytest.raises(RuntimeError, match="MEDRELAY_JWT_SECRET"):
        short.validate_runtime_security()

    strong = Settings(env="production", jwt_secret=secrets.token_hex(32))
    strong.validate_runtime_security()


def test_health_readiness_and_api_404(deploy_env):
    client = deploy_env["client"]
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["ready"] is True
    assert body["facilities"] == 15
    assert body["medicines"] == 30
    assert body["forecasts"] > 0
    assert body["alerts"] > 0

    missing_api = client.get("/api/does-not-exist")
    assert missing_api.status_code == 404
    assert "API endpoint not found" in missing_api.json()["detail"]

    missing_post = client.post("/api/does-not-exist", json={})
    assert missing_post.status_code == 404
    assert "API endpoint not found" in missing_post.json()["detail"]


def test_spa_routes_and_static_assets_when_dist_present(deploy_env):
    dist_dir = PROJECT_ROOT / "frontend" / "dist"
    dist_index = dist_dir / "index.html"
    if not dist_index.is_file():
        pytest.skip("frontend/dist not built yet")
    client = deploy_env["client"]

    for route in ("/", "/login", "/command-centre", "/crisistwin", "/approvals"):
        res = client.get(route)
        assert res.status_code == 200, route
        assert "text/html" in res.headers.get("content-type", "")
        assert '<div id="root">' in res.text

    fav = client.get("/favicon.svg")
    assert fav.status_code == 200

    # Verify zero reusable credentials or JWT secrets in production JS bundle
    legacy_markers = ("medrelay-local-dev-secret", "MedRelay" + "Admin!2026", "MedRelay" + "Pharm!2026", "MedRelay" + "Audit!2026")
    for js_file in (dist_dir / "assets").glob("*.js"):
        bundle_text = js_file.read_text(encoding="utf-8", errors="ignore")
        for marker in legacy_markers:
            assert marker not in bundle_text, f"Unexpected credential marker in {js_file.name}"


def test_auth_token_validation_expiry_and_legacy_password_rejection(deploy_env, monkeypatch):
    client = deploy_env["client"]
    SessionCls = deploy_env["Session"]

    # Unauthenticated inventory modification rejected
    assert client.post("/api/inventory/upload/confirm", json={"preview_id": "x", "confirm": True}).status_code == 401
    assert client.post("/api/inventory/batches/B-F001-M001-1/recall", json={"reason": "test"}).status_code == 401

    # Invalid & expired tokens rejected
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-valid-jwt"}).status_code == 401

    expired_admin = jwt.encode(
        {
            "sub": "admin",
            "role": "admin",
            "exp": int((dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).timestamp()),
        },
        settings.effective_jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_admin}"}).status_code == 401

    expired_demo = jwt.encode(
        {
            "sub": "demo-expired",
            "role": "demo_reviewer",
            "is_demo": True,
            "demo_session_id": "expired-sid",
            "exp": int((dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).timestamp()),
        },
        settings.effective_jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    assert client.get("/api/command-centre", headers={"Authorization": f"Bearer {expired_demo}"}).status_code == 401

    # Previously exposed dev JWT secret rejected in production
    monkeypatch.setattr(settings, "env", "production")
    monkeypatch.setattr(settings, "jwt_secret", secrets.token_hex(32))
    legacy_signed = jwt.encode(
        {
            "sub": "admin",
            "role": "admin",
            "exp": int((dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=30)).timestamp()),
        },
        "medrelay-local-dev-secret-change-me",
        algorithm="HS256",
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {legacy_signed}"}).status_code == 401

    # Previously exposed demo admin password cannot authenticate when rotated for production
    monkeypatch.delenv("MEDRELAY_LOCAL_ADMIN_PASSWORD", raising=False)
    with SessionCls() as db:
        seed_demo_users(db, rotate_unconfigured=True)
        db.commit()
    legacy_pw = "MedRelay" + "Admin!2026"
    assert client.post("/api/auth/login", json={"username": "admin", "password": legacy_pw}).status_code == 401

    # Re-seed with the fixture's random password so subsequent tests in module remain unaffected
    monkeypatch.setenv("MEDRELAY_LOCAL_ADMIN_PASSWORD", deploy_env["creds"]["admin"])
    with SessionCls() as db:
        seed_demo_users(db)
        db.commit()


def test_safe_judge_demo_sandbox_isolation_and_restrictions(deploy_env, monkeypatch):
    client = deploy_env["client"]
    SessionCls = deploy_env["Session"]

    # Disabled demo mode returns 403
    monkeypatch.setattr(settings, "demo_mode_enabled", False)
    assert client.post("/api/auth/demo-session", json={"persona": "judge_reviewer"}).status_code == 403

    monkeypatch.setattr(settings, "demo_mode_enabled", True)
    demo_r = client.post("/api/auth/demo-session", json={"persona": "judge_reviewer"})
    assert demo_r.status_code == 200
    demo_body = demo_r.json()
    assert demo_body["role"] == "demo_reviewer"
    assert demo_body["sandbox_isolated"] is True
    assert demo_body["expires_in_minutes"] == settings.demo_token_expire_minutes
    demo_hdr = {"Authorization": f"Bearer {demo_body['access_token']}"}

    # Count shared proposals before sandbox run
    with SessionCls() as db:
        before_cnt = db.scalar(select(func.count()).select_from(TransferProposal))

    # Judge demo can optimize, persist into isolated sandbox, inspect safety, and transition
    opt = client.post(
        "/api/redistribution/optimize",
        json={"medicine_id": "M001", "horizon_days": 14, "persist_proposals": True},
        headers=demo_hdr,
    )
    assert opt.status_code == 200
    assert opt.json()["sandbox_isolated"] is True
    assert opt.json()["proposals_created"] >= 1

    # Shared SQLite transfer_proposals remains untouched
    with SessionCls() as db:
        after_cnt = db.scalar(select(func.count()).select_from(TransferProposal))
        assert after_cnt == before_cnt

    sbx_props = client.get("/api/redistribution/proposals", headers=demo_hdr).json()
    sbx_pid = next(p["proposal_id"] for p in sbx_props if p["proposal_id"].startswith("TP-M001-") and "-SBX-" in p["proposal_id"])
    assert client.get(f"/api/transfers/{sbx_pid}/safety-report", headers=demo_hdr).status_code == 200
    assert client.post(f"/api/transfers/{sbx_pid}/transition", json={"target_status": "APPROVED"}, headers=demo_hdr).status_code == 200

    # A second independent demo session cannot see or mutate the first judge's sandbox proposals
    demo_r2 = client.post("/api/auth/demo-session", json={"persona": "judge_reviewer"}).json()
    demo_hdr2 = {"Authorization": f"Bearer {demo_r2['access_token']}"}
    sbx_props2 = client.get("/api/redistribution/proposals", headers=demo_hdr2).json()
    assert all(p["proposal_id"] != sbx_pid for p in sbx_props2)

    # Judge demo cannot run admin reset, retrain, batch recall, or commit stock imports
    assert client.post("/api/admin/reset", json={"confirm": True}, headers=demo_hdr).status_code == 403
    assert client.post("/api/models/safe-retrain", headers=demo_hdr).status_code == 403
    assert client.post("/api/inventory/batches/B-F001-M001-1/recall", json={"reason": "blocked"}, headers=demo_hdr).status_code == 403
    assert client.post("/api/inventory/upload/confirm", json={"preview_id": "x", "confirm": True}, headers=demo_hdr).status_code == 403


def test_public_demo_maintenance_lock_rate_limit_and_upload_cap(deploy_env):
    client = deploy_env["client"]
    creds = deploy_env["creds"]
    login_r = client.post("/api/auth/login", json={"username": "admin", "password": creds["admin"]})
    assert login_r.status_code == 200
    hdr = {"Authorization": f"Bearer {login_r.json()['access_token']}"}

    aud_r = client.post("/api/auth/login", json={"username": "auditor", "password": creds["auditor"]})
    assert aud_r.status_code == 200
    aud_hdr = {"Authorization": f"Bearer {aud_r.json()['access_token']}"}

    # Auditor cannot modify stock
    assert client.post("/api/inventory/upload/confirm", json={"preview_id": "x", "confirm": True}, headers=aud_hdr).status_code == 403
    assert client.post("/api/inventory/batches/B-F001-M001-1/recall", json={"reason": "blocked"}, headers=aud_hdr).status_code == 403

    # Gemini disabled fallback
    cop = client.get("/api/copilot/status", headers=hdr)
    assert cop.status_code == 200
    assert cop.json()["active_mode"] in ("local_deterministic", "gemini_free_tier")

    # Maintenance lock in production
    orig_maint = settings.admin_maintenance_enabled
    orig_key = settings.admin_key
    try:
        settings.admin_maintenance_enabled = False
        settings.admin_key = "ops-secret-key"
        assert client.post("/api/admin/reset", json={"confirm": True}, headers=hdr).status_code == 403
        assert client.post("/api/models/safe-retrain", headers=hdr).status_code == 403
    finally:
        settings.admin_maintenance_enabled = orig_maint
        settings.admin_key = orig_key

    # Upload size limit (> 5 MB) on both SmartImport and CSV/XLSX upload preview
    oversized = b"x" * (settings.max_upload_bytes + 128)
    assert client.post(
        "/api/inventory/smart-import/preview",
        files={"file": ("huge.csv", oversized, "text/csv")},
        headers=hdr,
    ).status_code == 413
    assert client.post(
        "/api/inventory/upload/preview",
        files={"file": ("huge.csv", oversized, "text/csv")},
        headers=hdr,
    ).status_code == 413

    # Rate limit enforcement on login and demo-session
    orig_rl = settings.rate_limit_enabled
    try:
        rate_limiter.reset()
        settings.rate_limit_enabled = True
        for _ in range(20):
            res = client.post("/api/auth/login", json={"username": "admin", "password": creds["admin"]})
            assert res.status_code == 200
        blocked = client.post("/api/auth/login", json={"username": "admin", "password": creds["admin"]})
        assert blocked.status_code == 429

        for _ in range(15):
            assert client.post("/api/auth/demo-session", json={"persona": "judge_reviewer"}).status_code == 200
        assert client.post("/api/auth/demo-session", json={"persona": "judge_reviewer"}).status_code == 429
    finally:
        settings.rate_limit_enabled = orig_rl
        rate_limiter.reset()


def test_dockerfile_cloud_run_defaults():
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "PORT=8080" in dockerfile
    assert "EXPOSE 8080" in dockerfile
    assert "--host 0.0.0.0" in dockerfile
    assert "--port ${PORT:-8080}" in dockerfile
    assert "--workers 1" in dockerfile
    assert "USER appuser" in dockerfile
    assert "MEDRELAY_ENV=development python scripts/bootstrap.py" in dockerfile
    non_comment_lines = [ln for ln in dockerfile.splitlines() if not ln.lstrip().startswith("#")]
    assert all("MEDRELAY_JWT_SECRET" not in ln for ln in non_comment_lines)
