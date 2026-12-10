from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.dependencies import db_scope_key, limit_heavy_concurrency
from backend.app.models import ScenarioPreset, SimulationRun, TransferProposal, User
from backend.app.schemas import (
    GenericPayloadResponse,
    ScenarioResponse,
    SimulationRequest,
    SimulationRunSummaryResponse,
)
from backend.app.services.auth import get_current_user
from backend.app.services.cache_utils import cached_epoch_call
from backend.app.services.digital_twin import run_digital_twin_simulation
from backend.app.services.orchestrator import compute_outcome_learning
from backend.app.services.rate_limit import limit_requests
from backend.app.services.reports import build_impact_csv_bytes, build_impact_pdf_bytes

router = APIRouter(tags=["CrisisTwin & ImpactProof"])


def _get_cached_digital_twin(db: Session, medicine_id: Optional[str], horizon_days: int) -> Dict[str, Any]:
    return cached_epoch_call(
        ("digital_twin", db_scope_key(db), medicine_id or "ALL_NETWORK", horizon_days, settings.monte_carlo_seed),
        lambda: run_digital_twin_simulation(
            db,
            medicine_id=medicine_id,
            horizon_days=horizon_days,
            seed=settings.monte_carlo_seed,
            actor="cached_analytics",
            persist_run=False,
        ),
    )


@router.get("/api/scenarios", response_model=List[ScenarioResponse])
def list_scenarios(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = db.scalars(select(ScenarioPreset).order_by(ScenarioPreset.scenario_id)).all()
    return [
        {
            "scenario_id": s.scenario_id,
            "name": s.name,
            "scenario_type": s.scenario_type,
            "facility_id": s.facility_id,
            "medicine_id": s.medicine_id,
            "demand_increase_pct": s.demand_increase_pct,
            "supplier_delay_days": s.supplier_delay_days,
            "affected_entity_id": s.affected_entity_id,
        }
        for s in rows
    ]


@router.post(
    "/api/simulations/run",
    response_model=GenericPayloadResponse,
    dependencies=[Depends(limit_requests("simulations_run", 30)), Depends(limit_heavy_concurrency)],
)
def run_simulation(
    payload: SimulationRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return run_digital_twin_simulation(
        db,
        scenario_id=payload.scenario_id,
        medicine_id=payload.medicine_id,
        facility_id=payload.facility_id,
        horizon_days=payload.horizon_days,
        supplier_delay_days=payload.supplier_delay_days,
        demand_increase_pct=payload.demand_increase_pct,
        closed_route_id=payload.closed_route_id,
        recalled_batch_id=payload.recalled_batch_id,
        seed=payload.seed,
        actor=user.username,
        persist_run=(user.role != "demo_reviewer"),
    )


@router.get("/api/simulations/runs", response_model=List[SimulationRunSummaryResponse])
def list_simulation_runs(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = db.scalars(select(SimulationRun).order_by(desc(SimulationRun.created_at)).limit(20)).all()
    return [
        {
            "run_id": r.run_id,
            "scenario_id": r.scenario_id,
            "seed": r.seed,
            "horizon_days": r.horizon_days,
            "supplier_delay_override": r.supplier_delay_override,
            "demand_increase_pct": r.demand_increase_pct,
            "created_by": r.created_by,
            "created_at": r.created_at.isoformat(),
            "summary": json.loads(r.results_json).get("impact_summary", {}),
        }
        for r in rows
    ]


@router.get("/api/impact/analytics", response_model=GenericPayloadResponse)
def impact_analytics(
    medicine_id: Optional[str] = Query(default=None),
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """F091-F097: Simulated network-wide or medicine-scoped impact & cost-of-inaction metrics."""
    sim = _get_cached_digital_twin(db, medicine_id, horizon_days)
    executed_transfers = db.scalars(
        select(TransferProposal).where(TransferProposal.status == "RECEIVED")
    ).all()
    return {
        "as_of_date": settings.simulation_date,
        "scope_medicine_id": medicine_id or "ALL_NETWORK",
        "horizon_days": horizon_days,
        "impact_summary": sim["impact_summary"],
        "strategies": {
            k: {key: val for key, val in v.items() if key != "daily_timeline"}
            for k, v in sim["strategies"].items()
        },
        "timelines": {k: v["daily_timeline"] for k, v in sim["strategies"].items()},
        "executed_transfers_count": len(executed_transfers),
        "executed_units_transferred": sum(t.quantity for t in executed_transfers),
    }


@router.get("/api/impact/outcome-learning", response_model=GenericPayloadResponse)
def impact_outcome_learning(
    medicine_id: str = Query(default="M001"),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_outcome_learning(db, medicine_id=medicine_id)


@router.get("/api/impact/export/pdf", dependencies=[Depends(limit_requests("impact_export", 20))])
def export_impact_pdf(
    medicine_id: Optional[str] = Query(default="M001"),
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Response:
    sim = _get_cached_digital_twin(db, medicine_id, horizon_days)
    sim_copy = {**sim, "scope_medicine_id": medicine_id or "ALL_NETWORK"}
    pdf_bytes = build_impact_pdf_bytes(sim_copy)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="medrelay-impact-{medicine_id or "network"}.pdf"'},
    )


@router.get("/api/impact/export/csv", dependencies=[Depends(limit_requests("impact_export", 20))])
def export_impact_csv(
    medicine_id: Optional[str] = Query(default="M001"),
    horizon_days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Response:
    sim = _get_cached_digital_twin(db, medicine_id, horizon_days)
    csv_bytes = build_impact_csv_bytes(sim)
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="medrelay-impact-{medicine_id or "network"}.csv"'},
    )
