from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import Facility, HistoricalDemand, Medicine, StockoutAlert, User
from backend.app.services.auth import record_audit
from backend.app.services.digital_twin import run_digital_twin_simulation
from backend.app.services.equity_planb import compare_equity_policies
from backend.app.services.expiry import compute_advanced_expiry_intelligence
from backend.app.services.forecasting import (
    generate_forecasts_and_stockout_alerts,
    get_shortage_risk_heatmap,
)
from backend.app.services.inventory_quality import (
    compute_trust_stock_scores,
    get_inventory_reconciliation_and_staleness,
)
from backend.app.services.procurement import compute_advanced_procurement_intelligence
from backend.app.services.redistribution import optimize_redistribution_for_medicine


def get_historical_shortage_atlas(db: Session) -> Dict[str, Any]:
    """F099: Historical regional shortage atlas across 365 days by facility and medicine."""
    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}

    fac_rows = db.execute(
        select(
            HistoricalDemand.facility_id,
            func.sum(func.cast(HistoricalDemand.stockout_flag, __import__("sqlalchemy").Integer)),
            func.coalesce(func.sum(HistoricalDemand.unmet_qty), 0),
            func.sum(func.cast(HistoricalDemand.censored_demand_flag, __import__("sqlalchemy").Integer)),
            func.sum(HistoricalDemand.dispensed_qty),
        ).group_by(HistoricalDemand.facility_id)
    ).all()

    med_rows = db.execute(
        select(
            HistoricalDemand.medicine_id,
            func.sum(func.cast(HistoricalDemand.stockout_flag, __import__("sqlalchemy").Integer)),
            func.coalesce(func.sum(HistoricalDemand.unmet_qty), 0),
            func.sum(HistoricalDemand.dispensed_qty),
        ).group_by(HistoricalDemand.medicine_id)
    ).all()

    by_facility = [
        {
            "facility_id": fid,
            "facility_name": facilities[fid].name,
            "facility_type": facilities[fid].facility_type,
            "area_type": facilities[fid].area_type,
            "access_difficulty_score": facilities[fid].access_difficulty_score,
            "stockout_events": int(so or 0),
            "known_unmet_units": int(unmet or 0),
            "censored_events": int(cens or 0),
            "total_dispensed_units": int(disp or 0),
        }
        for fid, so, unmet, cens, disp in fac_rows
    ]
    by_facility.sort(key=lambda x: -x["stockout_events"])

    by_medicine = [
        {
            "medicine_id": mid,
            "medicine_name": f"{medicines[mid].generic_name} {medicines[mid].strength}",
            "criticality": medicines[mid].demo_criticality,
            "stockout_events": int(so or 0),
            "known_unmet_units": int(unmet or 0),
            "total_dispensed_units": int(disp or 0),
        }
        for mid, so, unmet, disp in med_rows
    ]
    by_medicine.sort(key=lambda x: -x["stockout_events"])

    return {
        "history_window": "2025-12-08 to 2026-12-07 (365 days)",
        "by_facility": by_facility,
        "by_medicine": by_medicine[:15],
    }


def compute_outcome_learning(db: Session, medicine_id: str = "M001") -> Dict[str, Any]:
    """F098: Compare forecast baseline predictions vs simulated intervention outcomes."""
    as_of = settings.sim_date
    alerts = db.scalars(
        select(StockoutAlert).where(StockoutAlert.as_of_date == as_of, StockoutAlert.medicine_id == medicine_id)
    ).all()
    predicted_shortage_sum = round(sum(a.estimated_shortage_qty_14d for a in alerts), 2)
    sim = run_digital_twin_simulation(db, medicine_id=medicine_id, horizon_days=14, persist_run=False)
    no_act = sim["strategies"]["no_action"]["unmet_medicine_units"]
    comb = sim["strategies"]["combined"]["unmet_medicine_units"]
    return {
        "as_of_date": as_of.isoformat(),
        "medicine_id": medicine_id,
        "predicted_14d_unmet_baseline": predicted_shortage_sum,
        "simulated_14d_no_action_unmet": no_act,
        "simulated_14d_combined_unmet": comb,
        "residual_gap_after_intervention": comb,
        "calibration_note": "Compares Monte Carlo baseline shortage expectations against CrisisTwin simulated outcomes to guide safety-stock tuning.",
    }


def run_automatic_intelligence_pipeline(
    db: Session,
    *,
    medicine_id: str = "M001",
    user: User,
    persist_proposals: bool = False,
) -> Dict[str, Any]:
    """F100: Execute the complete 12-stage intelligence pipeline end-to-end without auto-approving transfers."""
    stages: List[Dict[str, Any]] = []

    # 1. Validate inventory & TrustStock
    recon = get_inventory_reconciliation_and_staleness(db)
    trust = compute_trust_stock_scores(db)
    stages.append({"stage": 1, "name": "Validate inventory & TrustStock", "status": recon["reconciliation_status"], "avg_trust": trust["network_average_trust_score"]})

    # 2. Predict shortages
    alerts = db.scalars(select(StockoutAlert).where(StockoutAlert.as_of_date == settings.sim_date, StockoutAlert.medicine_id == medicine_id)).all()
    if not alerts:
        generate_forecasts_and_stockout_alerts(db)
        alerts = db.scalars(select(StockoutAlert).where(StockoutAlert.as_of_date == settings.sim_date, StockoutAlert.medicine_id == medicine_id)).all()
    stages.append({"stage": 2, "name": "Predict shortages", "critical_high_count": sum(1 for a in alerts if a.severity in ("CRITICAL", "HIGH"))})

    # 3. Detect expiry risk
    exp = compute_advanced_expiry_intelligence(db)
    stages.append({"stage": 3, "name": "Detect expiry risk", "at_risk_units": exp["total_predicted_wastage_units"]})

    # 4 & 5. Identify safe surplus & optimize redistribution
    opt = optimize_redistribution_for_medicine(db, medicine_id, actor=user.username, persist_proposals=persist_proposals)
    stages.append({"stage": 4, "name": "Identify safe surplus & optimize", "solver_status": opt["solver_status"], "allocated_units": opt["total_allocated_units"]})

    # 6. Evaluate procurement
    proc = compute_advanced_procurement_intelligence(db, medicine_filter=medicine_id)
    stages.append({"stage": 5, "name": "Evaluate procurement", "recommendations": proc["total_recommendations"]})

    # 7. Check fairness (EquityAI)
    eq = compare_equity_policies(db, medicine_id)
    stages.append({"stage": 6, "name": "Check fairness (EquityAI)", "equity_fairness_score": eq["policies"]["equity_first"]["fairness_score"]})

    # 8. Verify donor safety
    all_safe = all(t["safety_report"]["passed"] for t in opt["transfers"]) if opt["transfers"] else True
    stages.append({"stage": 7, "name": "Verify donor safety", "all_proposals_safe": all_safe})

    # 9 & 10. Simulate alternatives & calculate impact
    sim = run_digital_twin_simulation(db, medicine_id=medicine_id, actor=user.username, persist_run=False)
    stages.append({"stage": 8, "name": "Simulate alternatives & ImpactProof", "availability_after_pct": sim["impact_summary"]["availability_index_after_pct"]})

    # 11 & 12. Explain decisions & queue human approval
    stages.append({"stage": 9, "name": "Explain & await human approval", "auto_approved": False, "recommendations_generated": len(opt["transfers"]), "proposals_queued": opt["proposals_created"]})

    record_audit(
        db,
        actor=user.username,
        role=user.role,
        action="RUN_ORCHESTRATION_PIPELINE",
        entity_type="medicine",
        entity_id=medicine_id,
        details={"stages": len(stages), "recommendations_generated": len(opt["transfers"]), "proposals_queued": opt["proposals_created"], "persist_proposals": persist_proposals},
    )
    db.commit()
    return {
        "as_of_date": settings.simulation_date,
        "medicine_id": medicine_id,
        "human_approval_required": True,
        "stages": stages,
        "optimization": opt,
        "impact_summary": sim["impact_summary"],
    }
