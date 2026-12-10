from __future__ import annotations

import io
import os
import secrets
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models import AuditLog, InventoryBatch, InventoryTransaction, TransferProposal, User
from backend.app.services import cache_utils, gemini_guard, inventory_quality
from backend.app.services import copilot as copilot_service
from backend.app.services.demo_sandbox import DemoSandboxStore
from backend.app.services.forecasting import (
    clear_forecast_caches,
    generate_forecasts_and_stockout_alerts,
    train_and_evaluate_forecaster,
)
from backend.app.services.localization import format_date_ddmmyyyy, format_inr, now_ist_iso
from backend.app.services.procurement import generate_procurement_recommendations
from backend.app.services.rate_limit import SlidingWindowRateLimiter, get_client_ip, rate_limiter
from backend.app.services.redistribution import optimize_redistribution_for_medicine
from backend.app.services.seed_loader import load_seed_dataset


@pytest.fixture(scope="module")
def trace_env(tmp_path_factory):
    root = tmp_path_factory.mktemp("medrelay_trace")
    db_file = root / "trace.db"
    artifacts = root / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    seed_dir = Path("data/seed").resolve()

    orig = {
        "database_url": settings.database_url,
        "artifacts_dir": settings.artifacts_dir,
        "seed_dir": settings.seed_dir,
        "env": settings.env,
        "jwt_secret": settings.jwt_secret,
        "gemini_api_key": settings.gemini_api_key,
        "admin_maint": settings.admin_maintenance_enabled,
        "gemini_max_total": settings.gemini_max_total_requests,
        "gemini_max_session": settings.gemini_max_session_requests,
        "gemini_rpm": settings.gemini_rpm_limit,
    }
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

    settings.env = "development"
    settings.jwt_secret = secrets.token_urlsafe(40)
    settings.database_url = f"sqlite:///{db_file.as_posix()}"
    settings.artifacts_dir = str(artifacts)
    settings.seed_dir = str(seed_dir)
    settings.gemini_api_key = ""
    settings.admin_maintenance_enabled = False

    eng = create_engine(settings.database_url, connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=eng)

    with TestingSession() as db:
        load_seed_dataset(db)
        train_and_evaluate_forecaster(db)
        generate_forecasts_and_stockout_alerts(db)
        generate_procurement_recommendations(db, persist=True)
        db.commit()

    def _override_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        yield {"client": TestClient(app), "Session": TestingSession, "creds": creds, "root": root}
    finally:
        app.dependency_overrides.clear()
        settings.database_url = orig["database_url"]
        settings.artifacts_dir = orig["artifacts_dir"]
        settings.seed_dir = orig["seed_dir"]
        settings.env = orig["env"]
        settings.jwt_secret = orig["jwt_secret"]
        settings.gemini_api_key = orig["gemini_api_key"]
        settings.admin_maintenance_enabled = orig["admin_maint"]
        settings.gemini_max_total_requests = orig["gemini_max_total"]
        settings.gemini_max_session_requests = orig["gemini_max_session"]
        settings.gemini_rpm_limit = orig["gemini_rpm"]
        for k, v in prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        eng.dispose()
        clear_forecast_caches()
        copilot_service.clear_copilot_cache()
        gemini_guard.gemini_budget.reset()
        rate_limiter.reset()


def _auth_header(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_cache_utils_epoch_race_and_eviction():
    """Concurrent bump_cache_epoch() during loader() must never poison the new epoch."""
    cache_utils.bump_cache_epoch()
    started = threading.Event()
    allow_finish = threading.Event()
    calls = 0

    def loader():
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            assert allow_finish.wait(timeout=3.0)
            return {"snapshot": "stale"}
        return {"snapshot": "fresh"}

    out: list[dict] = []

    def worker():
        out.append(cache_utils.cached_epoch_call(("race", "k"), loader))

    t = threading.Thread(target=worker)
    t.start()
    assert started.wait(timeout=3.0)
    cache_utils.bump_cache_epoch()
    allow_finish.set()
    t.join(timeout=3.0)

    assert out == [{"snapshot": "fresh"}], "Must recompute once and never return stale snapshot across epoch change"
    # Verify cache under the new epoch contains fresh value, never stale
    cached_hit = cache_utils.cached_epoch_call(("race", "k"), lambda: {"snapshot": "should_not_run"})
    assert cached_hit == {"snapshot": "fresh"}

    # Verify bounded capacity eviction + TTL=0 expiration
    for idx in range(70):
        val = cache_utils.cached_epoch_call(("evict", idx), lambda i=idx: {"v": i}, ttl_seconds=60.0)
        assert val == {"v": idx}
    expired_recomputed = cache_utils.cached_epoch_call(("evict", 69), lambda: {"v": 999}, ttl_seconds=0.0)
    assert expired_recomputed == {"v": 999}


def test_copilot_all_tools_gemini_mock_and_epoch_isolation(trace_env, monkeypatch):
    """Test all 12 Copilot tools, mocked Gemini multi-turn tool calling, validation rejections, and epoch guard."""
    Session = trace_env["Session"]
    user = User(username="trace_admin", full_name="Trace Admin", role="admin", facility_id=None, password_hash="x", active=True)

    with Session() as db:
        # Exercise every validated Copilot tool handler directly
        tool_cases = [
            ("get_inventory", {"facility_id": "F001", "medicine_id": "M001"}),
            ("get_facility_status", {"facility_id": "F001"}),
            ("forecast_shortages", {"facility_id": "F001"}),
            ("explain_forecast", {"facility_id": "F001", "medicine_id": "M001"}),
            ("find_safe_surplus", {"medicine_id": "M001"}),
            ("predict_expiry_waste", {}),
            ("optimize_redistribution", {"medicine_id": "M001"}),
            ("generate_procurement_plan", {"medicine_id": "M001"}),
            ("simulate_emergency", {"medicine_id": "M001", "demand_increase_pct": 25}),
            ("compare_interventions", {"medicine_id": "M001"}),
            ("explain_rejected_options", {"medicine_id": "M001"}),
            ("generate_impact_report", {"medicine_id": "M001"}),
        ]
        for tool_name, args in tool_cases:
            res = copilot_service._execute_tool(db, tool_name, args)
            assert isinstance(res, dict) and res

        with pytest.raises(ValueError):
            copilot_service._execute_tool(db, "get_facility_status", {"facility_id": "F999"})

        with pytest.raises(ValueError):
            copilot_service.ask_copilot(db, query="   ", user=user, language="en")

        # Test deterministic intents across TE, HI & EN plus cache hit
        for lang in ("te", "hi"):
            r1 = copilot_service.ask_copilot(db, query="Predict stockouts for F001 ORS", user=user, language=lang)
            assert r1["language"] == lang
            assert r1["mode"] == "local_deterministic"
            r2 = copilot_service.ask_copilot(db, query="Predict stockouts for F001 ORS", user=user, language=lang)
            assert r2.get("cached") is True

        for q in (
            "Simulate cyclone blocking route R-F003-F001 for M001",
            "Simulate 50% demand surge for M001 at F001",
            "Compare equity and cost policies for M001",
            "Which batches are expiring soon?",
            "Show procurement budget plan for M001",
            "Show impact report and savings for M001",
        ):
            ans = copilot_service.ask_copilot(db, query=q, user=user, language="en")
            assert ans["mode"] == "local_deterministic" and ans["tools_executed"]

        # Mock Gemini Interactions multi-turn function calling + unknown tool rejection + fallback
        monkeypatch.setattr(copilot_service, "has_gemini_api_key", lambda: True)
        turns = [
            SimpleNamespace(
                id="int-1",
                steps=[
                    SimpleNamespace(type="function_call", id="c1", name="forecast_shortages", arguments={"medicine_id": "M001"}),
                    SimpleNamespace(type="function_call", id="c2", name="execute_raw_sql", arguments={"sql": "DROP TABLE users"}),
                    SimpleNamespace(type="function_call", id="c3", name="get_facility_status", arguments={"facility_id": "F999"}),
                ],
                output_text="",
            ),
            SimpleNamespace(
                id="int-2",
                steps=[
                    SimpleNamespace(
                        type="model_output",
                        content=[SimpleNamespace(type="text", text="Simulated summary: F001 ORS is critically low.")],
                    )
                ],
                output_text="",
            ),
        ]
        monkeypatch.setattr(copilot_service, "create_guarded_interaction", lambda **kwargs: turns.pop(0))
        copilot_service.clear_copilot_cache()

        # Verify concurrent epoch bump prevents poisoned Copilot cache entry
        orig_runner = copilot_service._run_gemini_function_calling

        def runner_with_bump(s_db, *, query, language, session_key):
            out = orig_runner(s_db, query=query, language=language, session_key=session_key)
            cache_utils.bump_cache_epoch()
            return out

        monkeypatch.setattr(copilot_service, "_run_gemini_function_calling", runner_with_bump)
        gem_out = copilot_service.ask_copilot(db, query="Why is F001 critical?", user=user, language="en")
        assert gem_out["mode"] == "gemini_free_tier"
        assert gem_out["tools_executed"] == ["forecast_shortages"]
        assert len(gem_out["rejected_tool_calls"]) == 2

        # Next call under new epoch must NOT reuse bumped entry
        monkeypatch.setattr(copilot_service, "_run_gemini_function_calling", lambda *a, **k: (_ for _ in ()).throw(gemini_guard.GeminiRateLimitError("429 cap")))
        fallback_out = copilot_service.ask_copilot(db, query="Why is F001 critical?", user=user, language="en")
        assert fallback_out["mode"] == "local_deterministic"
        assert "429" in fallback_out.get("fallback_reason", "")


def test_gemini_guard_budget_rpm_redaction_and_retry(monkeypatch):
    """Verify AQ/AIza secret scrubbing, RPM window, session/total budgets, and bounded single retry."""
    orig_key = settings.gemini_api_key
    orig_total = settings.gemini_max_total_requests
    orig_sess = settings.gemini_max_session_requests
    orig_rpm = settings.gemini_rpm_limit
    orig_retries = settings.gemini_max_retries
    try:
        fake_aq_key = "AQ." + "x" * 24
        settings.gemini_api_key = fake_aq_key
        assert "[REDACTED_GEMINI_KEY]" in gemini_guard.redact_gemini_secrets(f"Failed with AIzaSyAbCdEfGhIjKlMnOp and {fake_aq_key}")

        mgr = gemini_guard.gemini_budget
        mgr.reset()
        settings.gemini_max_total_requests = 5
        settings.gemini_max_session_requests = 2
        settings.gemini_rpm_limit = 2

        mgr.reserve_call("sess-a")
        mgr.reserve_call("sess-a")
        with pytest.raises(gemini_guard.GeminiBudgetExceededError):
            mgr.reserve_call("sess-a")  # session cap=2
        with pytest.raises(gemini_guard.GeminiBudgetExceededError):
            mgr.reserve_call("sess-b")  # rpm cap=2

        mgr.reset()
        mgr.record_failure(RuntimeError("RESOURCE_EXHAUSTED 429"), is_429=True)
        with pytest.raises(gemini_guard.GeminiRateLimitError):
            mgr.reserve_call("sess-c")
        assert mgr.status("sess-c")["cooldown_active"] is True

        # Guarded retry succeeds on second attempt when transient error occurs once
        mgr.reset()
        settings.gemini_rpm_limit = 10
        settings.gemini_max_session_requests = 10
        settings.gemini_max_retries = 1
        attempts = {"n": 0}

        class FakeClient:
            class interactions:
                @staticmethod
                def create(**_kwargs):
                    attempts["n"] += 1
                    if attempts["n"] == 1:
                        raise TimeoutError("transient timeout")
                    return SimpleNamespace(output_text="ok")

        monkeypatch.setattr(gemini_guard, "build_gemini_client", FakeClient)
        res = gemini_guard.create_guarded_interaction(session_key="sess-retry", input="hello")
        assert res.output_text == "ok"
        assert attempts["n"] == 2
        assert mgr.status("sess-retry")["successful_requests"] == 1

        # 429 immediately raises GeminiRateLimitError without retrying
        class FakeClient429:
            class interactions:
                @staticmethod
                def create(**_kwargs):
                    err = RuntimeError("429 quota")
                    err.status_code = 429
                    raise err

        monkeypatch.setattr(gemini_guard, "build_gemini_client", FakeClient429)
        with pytest.raises(gemini_guard.GeminiRateLimitError):
            gemini_guard.create_guarded_interaction(session_key="sess-429", input="hello")
    finally:
        gemini_guard.gemini_budget.reset()
        settings.gemini_api_key = orig_key
        settings.gemini_max_total_requests = orig_total
        settings.gemini_max_session_requests = orig_sess
        settings.gemini_rpm_limit = orig_rpm
        settings.gemini_max_retries = orig_retries


def test_demo_sandbox_isolation_pruning_and_conflicts(trace_env):
    """Verify DemoSandboxStore multi-session isolation, lifecycle errors, audit filtering, and offline sync checks."""
    Session = trace_env["Session"]
    store = DemoSandboxStore(max_sessions=2, ttl_seconds=60)
    demo_a = User(username="demo_reviewer", full_name="Demo A", role="demo_reviewer", facility_id=None, password_hash="!", active=True)

    with Session() as db:
        opt = optimize_redistribution_for_medicine(db, "M001", persist_proposals=False)
        created = store.create_proposals_from_optimizer(db, "sbx-1", opt_result=opt, actor="demo_reviewer")
        assert created >= 1

        # Session 2 must NOT see Session 1 sandbox proposals
        sbx1_props = store.list_proposals(db, "sbx-1", medicine_id="M001")
        sbx2_props = store.list_proposals(db, "sbx-2", medicine_id="M001")
        assert any("-SBX-" in p["proposal_id"] for p in sbx1_props)
        assert not any("-SBX-" in p["proposal_id"] for p in sbx2_props)

        sbx_pid = next(p["proposal_id"] for p in sbx1_props if "-SBX-" in p["proposal_id"])
        rpt = store.get_safety_report(db, "sbx-1", sbx_pid)
        assert rpt["passed"] is True

        # Idempotent same-status & invalid transition 409 check
        same = store.transition_proposal(db, "sbx-1", proposal_id=sbx_pid, target_status="PROPOSED", user=demo_a)
        assert same["status"] == "PROPOSED"
        with pytest.raises(Exception) as exc_409:
            store.transition_proposal(db, "sbx-1", proposal_id=sbx_pid, target_status="RECEIVED", user=demo_a)
        assert getattr(exc_409.value, "status_code", None) == 409

        # Full state workflow inside sandbox + audit log filter
        store.transition_proposal(db, "sbx-1", proposal_id=sbx_pid, target_status="APPROVED", user=demo_a)
        logs = store.list_audit_logs(db, "sbx-1", action="TRANSFER_APPROVED")
        assert any(entry["entity_id"] == sbx_pid for entry in logs)

        # Offline sync conflict matrix in sandbox
        b_row = db.scalars(select(InventoryBatch).limit(1)).first()
        assert b_row is not None
        sync_out = store.sync_offline_sandbox(
            db,
            "sbx-1",
            records=[
                {"tx_id": "t-forbid", "batch_id": b_row.batch_id, "action_type": "APPROVE_TRANSFER"},
                {"tx_id": "", "batch_id": ""},
                {"tx_id": "t-missing", "batch_id": "NO-SUCH-BATCH"},
                {"tx_id": "t-rev", "batch_id": b_row.batch_id, "expected_revision": 999999},
                {"tx_id": "t-qty", "batch_id": b_row.batch_id, "expected_version_qty": b_row.quantity + 50},
                {"tx_id": "t-ok", "batch_id": b_row.batch_id, "observed_quantity": b_row.quantity, "expected_version_qty": b_row.quantity},
                {"tx_id": "t-ok", "batch_id": b_row.batch_id, "observed_quantity": b_row.quantity},
            ],
        )
        assert sync_out["synced_count"] == 1
        assert sync_out["conflict_count"] == 5
        assert sync_out["skipped_idempotent_count"] == 1

        # Bounded max_sessions=2 pruning evicts oldest session
        store.list_proposals(db, "sbx-3")
        assert len(store._sessions) <= 2


def test_inventory_quality_malformed_uploads_ocr_and_offline_conflicts(trace_env, monkeypatch):
    """Cover malformed PDF/image/XLSX rejection, QR lookup, OCR auto fallback, and offline sync conflict branches."""
    Session = trace_env["Session"]
    client = trace_env["client"]
    hdr_admin = _auth_header(client, "admin", trace_env["creds"]["admin"])
    hdr_auditor = _auth_header(client, "auditor", trace_env["creds"]["auditor"])

    with Session() as db:
        # Malformed PDF -> 400
        with pytest.raises(Exception) as exc_pdf:
            inventory_quality.extract_document_preview(db, filename="bad.pdf", content=b"%PDF-broken")
        assert getattr(exc_pdf.value, "status_code", None) == 400

        # Corrupt image -> 400
        with pytest.raises(Exception) as exc_img:
            inventory_quality.extract_document_preview(db, filename="bad.png", content=b"not-an-image")
        assert getattr(exc_img.value, "status_code", None) == 400

        # Unsupported mode & >5MB limit
        with pytest.raises(Exception) as exc_mode:
            inventory_quality.extract_document_preview(db, filename="x.png", content=b"x", ocr_mode="unknown")
        assert getattr(exc_mode.value, "status_code", None) == 400
        with pytest.raises(Exception) as exc_big:
            inventory_quality.extract_document_preview(db, filename="x.csv", content=b"a" * (5 * 1024 * 1024 + 10))
        assert getattr(exc_big.value, "status_code", None) == 413

        # Manual mode + mocked Gemini auto fallback when Tesseract yields empty/invalid data
        img_buf = io.BytesIO()
        Image.new("RGB", (120, 80), color=(255, 255, 255)).save(img_buf, format="PNG")
        img_bytes = img_buf.getvalue()

        manual = inventory_quality.extract_document_preview(db, filename="reg.png", content=img_bytes, ocr_mode="manual")
        assert manual["extraction_method"] == "manual_fallback_required"

        monkeypatch.setattr(inventory_quality, "_run_tesseract_ocr", lambda *_a, **_k: ([], ["BAD LINE"]))
        monkeypatch.setattr(inventory_quality, "has_gemini_api_key", lambda: True)
        monkeypatch.setattr(
            inventory_quality,
            "_extract_with_gemini_multimodal",
            lambda *_a, **_k: (
                [{"facility_id": "F001", "medicine_id": "M001", "batch_id": "B-AUTO-99", "quantity": 15, "expiry_date": "2027-08-01", "quality_status": "usable"}],
                "gemini_multimodal_free_tier",
            ),
        )
        auto_res = inventory_quality.extract_document_preview(db, filename="reg.png", content=img_bytes, ocr_mode="auto")
        assert auto_res["extraction_method"] == "gemini_fallback_ocr"
        assert auto_res["valid_count"] == 1

        # QR decoding (existing batch + unrecognized)
        b_row = db.scalars(select(InventoryBatch).limit(1)).first()
        assert b_row is not None
        assert inventory_quality.decode_batch_qr_payload(db, payload_text=b_row.batch_id)["format"] == "EXISTING_BATCH_LOOKUP"
        assert inventory_quality.decode_batch_qr_payload(db, payload_text="UNKNOWN-CODE")["decoded"] is False

        # Text register line parser + ambiguous O-vs-0 safety check + mocked Gemini multimodal extractor
        parsed_lines = inventory_quality._parse_text_lines_to_rows(
            [
                "facility_id, medicine_id, batch_id, quantity, expiry_date, quality_status",
                "F001, M001, B-DELIM-1, 45, 2027-05-01, usable",
                "F002 | M001 | B-DELIM-2 | -5 | 2027-05-01 | usable",
                "F001 M001 B-NOQTY ??? 2027-05-01 usable",
                "F003 M001 B-REC-9 20 2027-06-01 recalled",
            ]
        )
        assert len(parsed_lines) == 4
        assert parsed_lines[0]["quantity"] == "45"
        assert parsed_lines[2]["quantity"] is None

        ambig_rows = inventory_quality._parse_text_lines_to_rows(
            [
                "FOO1, M001, B-AMBIG-FOO1, 45, 2027-08-15, usable",
                "F001, MOO1, B-AMBIG-MOO1, 20, 2027-08-15, usable",
            ]
        )
        assert len(ambig_rows) == 2 and ambig_rows[0]["facility_id"] == "FOO1" and ambig_rows[1]["medicine_id"] == "MOO1"
        ambig_preview = inventory_quality._validate_structured_rows(
            db, filename="ambig.png", raw_rows=ambig_rows, extraction_method="tesseract_local_ocr"
        )
        assert ambig_preview["valid_count"] == 0 and ambig_preview["error_count"] == 2
        assert ambig_preview["can_commit"] is False
        assert any("FOO1" in msg for err in ambig_preview["errors"] for msg in err["errors"])
        assert any("MOO1" in msg for err in ambig_preview["errors"] for msg in err["errors"])
        assert db.get(InventoryBatch, "B-AMBIG-FOO1") is None
        commit_res = inventory_quality.confirm_inventory_upload(
            db,
            preview_id=ambig_preview["preview_id"],
            confirm=True,
            user=User(username="admin", full_name="Admin", role="admin", facility_id="F011", password_hash="x", active=True),
        )
        assert commit_res["inserted_batches"] == 0
        assert db.get(InventoryBatch, "B-AMBIG-FOO1") is None
        assert db.get(InventoryBatch, "B-AMBIG-MOO1") is None

        monkeypatch.setattr(
            inventory_quality,
            "create_guarded_interaction",
            lambda **_k: SimpleNamespace(
                output_text='{"rows":[{"facility_id":"F001","medicine_id":"M001","batch_id":"B-GEM-9","quantity":22,"expiry_date":"2027-09-01","quality_status":"usable"}],"document_unreadable":false,"notes":"clean"}'
            ),
        )
        diag_gem: dict = {}
        rgb = Image.new("RGB", (600, 400), color=(240, 240, 240))
        gem_rows, gem_method = inventory_quality._extract_with_gemini_multimodal(rgb, session_key="s-gem", diagnostics=diag_gem)
        assert gem_method == "gemini_multimodal_free_tier" and len(gem_rows) == 1

        # Unusual movement TrustStock flag
        db.add(
            InventoryTransaction(
                tx_date=settings.sim_date,
                facility_id=b_row.facility_id,
                medicine_id=b_row.medicine_id,
                batch_id=b_row.batch_id,
                tx_type="ADJUSTMENT",
                quantity_delta=-75,
                reference_id="UNUSUAL-75",
                notes="Large test adjustment",
            )
        )
        db.flush()
        trust = inventory_quality.compute_trust_stock_scores(db)
        assert any(m["quantity_delta"] == -75 for m in trust["unusual_movements"])
        db.rollback()

    # Auditor offline-sync forbidden (403) + Admin conflict validation
    r_aud = client.post("/api/inventory/offline-sync", headers=hdr_auditor, json={"records": []})
    assert r_aud.status_code == 403

    r_sync = client.post(
        "/api/inventory/offline-sync",
        headers=hdr_admin,
        json={
            "records": [
                {"tx_id": "sync-bad-1", "batch_id": "NO-BATCH", "observed_quantity": 10, "expected_version_qty": 10},
                {"tx_id": "sync-bad-2", "batch_id": "B-F001-M001-1", "action_type": "APPROVE_TRANSFER", "observed_quantity": 10},
                {"tx_id": "sync-bad-3", "batch_id": "B-F001-M001-1", "observed_quantity": 10, "expected_version_qty": 99999},
            ]
        },
    )
    assert r_sync.status_code == 200
    assert r_sync.json()["conflict_count"] == 3


def test_ocr_multivariant_tsv_field_inspection_and_strict_quality(trace_env, monkeypatch):
    """Multi-variant native-res OCR, TSV consensus, cropped suggestions, and strict quality checks."""
    monkeypatch.setattr(inventory_quality, "_find_tesseract_binary", lambda: "/usr/bin/tesseract")
    calls_seen: list[str] = []

    def fake_subprocess_run(cmd, **_kwargs):
        psm = cmd[cmd.index("--psm") + 1]
        has_wl = any("tessedit_char_whitelist" in str(x) for x in cmd)
        calls_seen.append(f"psm{psm}{'_wl' if has_wl else ''}")
        if has_wl:
            return SimpleNamespace(
                returncode=0,
                stdout="level\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t1\t1\t1\t0\t0\t60\t30\t91\tF001\n",
            )
        if psm in {"6", "4"}:
            conf_base = 94 if psm == "6" else 92
            tsv = (
                "level\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
                f"5\t1\t1\t1\t1\t60\t170\t80\t38\t{conf_base}\tF001,\n"
                f"5\t1\t1\t1\t2\t150\t170\t80\t38\t{conf_base - 1}\tM001,\n"
                f"5\t1\t1\t1\t3\t240\t170\t180\t38\t{conf_base - 2}\tB-TSV-1,\n"
                f"5\t1\t1\t1\t4\t430\t170\t40\t38\t{conf_base + 1}\t45,\n"
                f"5\t1\t1\t1\t5\t480\t170\t140\t38\t{conf_base + 2}\t2027-08-15,\n"
                f"5\t1\t1\t1\t6\t630\t170\t90\t38\t{conf_base + 1}\tusable\n"
            )
            return SimpleNamespace(returncode=0, stdout=tsv)
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(inventory_quality.subprocess, "run", fake_subprocess_run)
    big_png_buf = io.BytesIO()
    Image.new("RGB", (1560, 340), color=(255, 255, 255)).save(big_png_buf, format="PNG")
    diag_tsv: dict = {}
    orig_decoded = inventory_quality._decode_original_rgb(big_png_buf.getvalue())
    assert orig_decoded.size == (1560, 340)
    tsv_rows, _ = inventory_quality._run_tesseract_ocr(
        orig_decoded,
        diag_tsv,
        orig_img=orig_decoded,
        known_facilities={"F001"},
        known_medicines={"M001"},
    )
    assert len(tsv_rows) == 1 and tsv_rows[0]["batch_id"] == "B-TSV-1"
    assert diag_tsv["tesseract_variant"].startswith("orig_")
    assert diag_tsv["ocr_consensus_count"] >= 2 and "psm4" in calls_seen

    def fake_foo1_run(cmd, **_kwargs):
        has_wl = any("tessedit_char_whitelist=F0123456789" in str(x) for x in cmd)
        if has_wl:
            return SimpleNamespace(
                returncode=0,
                stdout="level\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t1\t1\t1\t0\t0\t80\t38\t89\tF001\n",
            )
        tsv = (
            "level\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
            "5\t1\t1\t1\t1\t60\t170\t80\t38\t61\tFOO1,\n"
            "5\t1\t1\t1\t2\t150\t170\t80\t38\t91\tM001,\n"
            "5\t1\t1\t1\t3\t240\t170\t180\t38\t90\tB-AMBIG-TSV,\n"
            "5\t1\t1\t1\t4\t430\t170\t40\t38\t92\t45,\n"
            "5\t1\t1\t1\t5\t480\t170\t140\t38\t93\t2027-08-15,\n"
            "5\t1\t1\t1\t6\t630\t170\t90\t38\t91\tusable\n"
        )
        return SimpleNamespace(returncode=0, stdout=tsv)

    monkeypatch.setattr(inventory_quality.subprocess, "run", fake_foo1_run)
    foo_rows, _ = inventory_quality._run_tesseract_ocr(
        orig_decoded,
        {},
        orig_img=orig_decoded,
        known_facilities={"F001"},
        known_medicines={"M001"},
    )
    assert foo_rows[0]["facility_id"] == "FOO1"
    assert foo_rows[0]["suggested_candidates"]["facility_id"]["possible_candidate"] == "F001"

    with trace_env["Session"]() as db:
        foo_val = inventory_quality._validate_structured_rows(
            db, filename="foo1.png", raw_rows=foo_rows, extraction_method="tesseract_local_ocr", strict_quality=True
        )
        assert foo_val["valid_count"] == 0 and foo_val["can_commit"] is False
        ambiguous = dict(tsv_rows[0], human_verification_required=True)
        flagged = inventory_quality._validate_structured_rows(
            db, filename="conflict.png", raw_rows=[ambiguous], extraction_method="tesseract_local_ocr", strict_quality=True
        )
        assert flagged["review_count"] == 1 and flagged["valid_rows"] == []
        assert not flagged["can_commit"]

        noq_rows = inventory_quality._parse_text_lines_to_rows(["F001 M001 B-NOQ-1 25 2027-08-15"])
        assert noq_rows[0]["quality_status"] is None
        noq_val = inventory_quality._validate_structured_rows(
            db, filename="noq.png", raw_rows=noq_rows, extraction_method="tesseract_local_ocr", strict_quality=True
        )
        assert noq_val["valid_count"] == 0 and noq_val["review_count"] == 1

    monkeypatch.setattr(
        inventory_quality.subprocess,
        "run",
        lambda *_a, **_k: (_ for _ in ()).throw(inventory_quality.subprocess.TimeoutExpired(cmd="tesseract", timeout=4)),
    )
    to_rows, to_lines = inventory_quality._run_tesseract_ocr(orig_decoded, {})
    assert to_rows == [] and to_lines == []


def test_end_to_end_api_surface_localization_and_rate_limiter(trace_env):
    """Smoke-verify remaining REST endpoints, demo sandbox API, safe-retrain, recall release, localization & rate limiting."""
    client = trace_env["client"]
    hdr_admin = _auth_header(client, "admin", trace_env["creds"]["admin"])
    hdr_pharm = _auth_header(client, "pharmacist", trace_env["creds"]["pharmacist"])

    # Demo reviewer sandbox end-to-end API surface
    demo_resp = client.post("/api/auth/demo-session", json={"persona": "judge_reviewer"})
    assert demo_resp.status_code == 200, demo_resp.text
    demo_tok = demo_resp.json()["access_token"]
    hdr_demo = {"Authorization": f"Bearer {demo_tok}"}
    opt_sbx = client.post("/api/redistribution/optimize", headers=hdr_demo, json={"medicine_id": "M001", "horizon_days": 14, "persist_proposals": True})
    assert opt_sbx.status_code == 200 and opt_sbx.json()["proposals_created"] >= 1
    sbx_props = client.get("/api/redistribution/proposals?status_filter=PROPOSED&medicine_id=M001", headers=hdr_demo).json()
    assert len(sbx_props) >= 1
    sbx_pid = sbx_props[0]["proposal_id"]
    assert client.get(f"/api/transfers/{sbx_pid}/safety-report", headers=hdr_demo).status_code == 200
    assert client.post(f"/api/transfers/{sbx_pid}/transition", headers=hdr_demo, json={"target_status": "APPROVED"}).status_code == 200
    assert client.get("/api/audit-logs?action=TRANSFER_APPROVED&limit=10", headers=hdr_demo).status_code == 200
    assert client.post(
        "/api/inventory/offline-sync",
        headers=hdr_demo,
        json={"records": [{"tx_id": "sbx-sync-1", "batch_id": "B-F001-M001-1", "observed_quantity": 30, "expected_version_qty": 30}]},
    ).status_code == 200

    endpoints = [
        "/api/health",
        "/api/facilities",
        "/api/medicines",
        "/api/network",
        "/api/network/facility-health",
        "/api/scenarios",
        "/api/command-centre",
        "/api/forecasts?facility_id=F001&horizon_days=14",
        "/api/forecasts/series?facility_id=F001&medicine_id=M001",
        "/api/forecasts/explain?facility_id=F001&medicine_id=M001",
        "/api/forecasts/seasonal?medicine_id=M001",
        "/api/forecasts/censored-estimation?limit=20",
        "/api/forecasts/heatmap",
        "/api/forecasts/model-evaluation",
        "/api/models/monitoring",
        "/api/alerts?severity=CRITICAL",
        "/api/expiry-shield?horizon_days=30",
        "/api/expiry-shield/advanced?horizon_days=30",
        "/api/redistribution/proposals",
        "/api/redistribution/proactive?horizon_days=10",
        "/api/equity/compare?medicine_id=M001",
        "/api/procurement/recommendations?medicine_id=M001",
        "/api/procurement/advanced?medicine_id=M001",
        "/api/copilot/status",
        "/api/notifications",
        "/api/search?q=ORS",
        "/api/atlas/shortages?medicine_id=M001",
        "/api/impact/outcome-learning?medicine_id=M001",
        "/api/impact/analytics?medicine_id=M001",
        "/api/impact/export/csv?medicine_id=M001",
        "/api/impact/export/pdf?medicine_id=M001",
        "/api/truststock",
        "/api/inventory/batches?facility_id=F001",
        "/api/inventory/reconciliation",
        "/api/audit-logs?limit=10",
    ]
    for path in endpoints:
        r = client.get(path, headers=hdr_admin)
        assert r.status_code == 200, f"GET {path} failed with {r.status_code}: {r.text}"

    # Unknown API routes must return JSON 404, not HTML
    r_404 = client.get("/api/nonexistent-endpoint-check", headers=hdr_admin)
    assert r_404.status_code == 404
    assert r_404.headers["content-type"].startswith("application/json")

    # Non-admin safe-retrain & maintenance reset forbidden; admin safe-retrain requires admin_maintenance_enabled
    assert client.post("/api/models/safe-retrain", headers=hdr_pharm).status_code == 403
    assert client.post("/api/models/safe-retrain", headers=hdr_admin).status_code == 403
    assert client.post("/api/admin/reset", headers=hdr_admin, json={"confirm": True}).status_code == 403
    settings.admin_maintenance_enabled = True
    try:
        assert client.post("/api/models/safe-retrain", headers=hdr_admin).status_code == 200
    finally:
        settings.admin_maintenance_enabled = False

    # POST orchestrate & manual proposal + batch recall releasing active reservation
    r_orch = client.post("/api/orchestrate", headers=hdr_admin, json={"medicine_id": "M001", "persist_proposals": False})
    assert r_orch.status_code == 200 and len(r_orch.json()["stages"]) >= 8

    manual_prop = client.post(
        "/api/redistribution/proposals",
        headers=hdr_admin,
        json={
            "idempotency_key": f"man-{secrets.token_hex(4)}",
            "from_facility_id": "F003",
            "to_facility_id": "F001",
            "medicine_id": "M001",
            "route_id": "R-F003-F001",
            "items": [{"batch_id": "B-F003-M001-1", "quantity": 5}],
        },
    )
    assert manual_prop.status_code == 200
    man_pid = manual_prop.json()["proposal_id"]
    assert client.post(f"/api/transfers/{man_pid}/transition", headers=hdr_admin, json={"target_status": "APPROVED"}).status_code == 200
    assert client.post(f"/api/transfers/{man_pid}/transition", headers=hdr_admin, json={"target_status": "RESERVED"}).status_code == 200
    r_rec = client.post("/api/inventory/batches/B-F003-M001-1/recall", headers=hdr_admin, json={"reason": "QA recall release test"})
    assert r_rec.status_code == 200 and man_pid in r_rec.json()["cancelled_proposals"]

    # Localization helpers
    assert format_inr(150000) == "₹1,50,000.00"
    assert format_inr(-2500.5) == "-₹2,500.50"
    assert format_date_ddmmyyyy("2026-12-08") == "08/12/2026"
    assert format_date_ddmmyyyy(None) == "—"
    assert "IST" in now_ist_iso()

    # Rate limiter bounding & forwarded IP parsing
    orig_rl = settings.rate_limit_enabled
    settings.rate_limit_enabled = True
    try:
        limiter = SlidingWindowRateLimiter(max_clients=2)
        limiter.check("10.0.0.1", "test", max_requests=2, window_seconds=60)
        limiter.check("10.0.0.2", "test", max_requests=2, window_seconds=60)
        limiter.check("10.0.0.3", "test", max_requests=2, window_seconds=60)
        assert len(limiter._buckets) == 2
    finally:
        settings.rate_limit_enabled = orig_rl

    fake_req = SimpleNamespace(headers={"x-forwarded-for": "203.0.113.5, 10.0.0.1"}, client=None)
    assert get_client_ip(fake_req) == "203.0.113.5"

    # Confirm AuditLog table stays populated
    with trace_env["Session"]() as db:
        assert db.scalars(select(AuditLog).limit(1)).first() is not None
        assert db.scalars(select(TransferProposal)).all() is not None
