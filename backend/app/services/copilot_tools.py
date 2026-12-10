from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import Facility, InventoryBatch, Medicine, StockoutAlert
from backend.app.services.digital_twin import run_digital_twin_simulation
from backend.app.services.equity_planb import compare_equity_policies
from backend.app.services.expiry import compute_expiry_shield_report
from backend.app.services.forecasting import explain_forecast_features
from backend.app.services.procurement import generate_procurement_recommendations
from backend.app.services.redistribution import optimize_redistribution_for_medicine


class ToolFacilityMedArgs(BaseModel):
    facility_id: Optional[str] = Field(default=None, pattern=r"^F\d{3}$")
    medicine_id: Optional[str] = Field(default=None, pattern=r"^M\d{3}$")


class ToolExplainArgs(BaseModel):
    facility_id: str = Field(default="F001", pattern=r"^F\d{3}$")
    medicine_id: str = Field(default="M001", pattern=r"^M\d{3}$")


class ToolMedicineArgs(BaseModel):
    medicine_id: str = Field(default="M001", pattern=r"^M\d{3}$")


class ToolSimArgs(BaseModel):
    scenario_id: Optional[str] = Field(default=None, pattern=r"^SC\d{2}$")
    medicine_id: Optional[str] = Field(default="M001", pattern=r"^M\d{3}$")
    facility_id: Optional[str] = Field(default=None, pattern=r"^F\d{3}$")
    demand_increase_pct: int = Field(default=0, ge=0, le=250)
    supplier_delay_days: int = Field(default=0, ge=0, le=30)
    closed_route_id: Optional[str] = Field(default=None, max_length=32)


def sanitize_text(val: str) -> str:
    """Strip control characters and bound query length."""
    return re.sub(r"[\x00-\x1f\x7f]", " ", val).strip()[:500]


def _tool_get_inventory(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolFacilityMedArgs(**args)
    as_of = settings.sim_date
    q = select(InventoryBatch).where(InventoryBatch.quality_status == "usable", InventoryBatch.expiry_date > as_of)
    if parsed.facility_id:
        q = q.where(InventoryBatch.facility_id == parsed.facility_id)
    if parsed.medicine_id:
        q = q.where(InventoryBatch.medicine_id == parsed.medicine_id)
    batches = db.scalars(q).all()
    total_usable = sum(max(0, b.quantity - b.reserved_quantity) for b in batches)
    return {
        "as_of_date": as_of.isoformat(),
        "facility_id": parsed.facility_id,
        "medicine_id": parsed.medicine_id,
        "batch_count": len(batches),
        "total_usable_units": total_usable,
        "top_batches": [
            {
                "batch_id": b.batch_id,
                "facility_id": b.facility_id,
                "medicine_id": b.medicine_id,
                "available": b.quantity - b.reserved_quantity,
                "expiry_date": b.expiry_date.isoformat(),
            }
            for b in sorted(batches, key=lambda x: x.expiry_date)[:10]
        ],
    }


def _tool_get_facility_status(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolFacilityMedArgs(**args)
    fid = parsed.facility_id or "F001"
    fac = db.get(Facility, fid)
    if not fac:
        raise ValueError(f"Facility {fid} not found")
    alerts = db.scalars(
        select(StockoutAlert).where(StockoutAlert.as_of_date == settings.sim_date, StockoutAlert.facility_id == fid)
    ).all()
    critical = [a.medicine_id for a in alerts if a.severity == "CRITICAL"]
    return {
        "facility_id": fac.facility_id,
        "name": fac.name,
        "facility_type": fac.facility_type,
        "area_type": fac.area_type,
        "access_difficulty_score": fac.access_difficulty_score,
        "critical_medicines": critical,
        "total_alerts": len(alerts),
    }


def _tool_forecast_shortages(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolFacilityMedArgs(**args)
    q = select(StockoutAlert).where(StockoutAlert.as_of_date == settings.sim_date)
    if parsed.facility_id:
        q = q.where(StockoutAlert.facility_id == parsed.facility_id)
    if parsed.medicine_id:
        q = q.where(StockoutAlert.medicine_id == parsed.medicine_id)
    alerts = db.scalars(q).all()
    facilities = {f.facility_id: f for f in db.scalars(select(Facility)).all()}
    medicines = {m.medicine_id: m for m in db.scalars(select(Medicine)).all()}
    rural_alerts = [
        a
        for a in sorted(alerts, key=lambda x: (-x.stockout_probability_14d, x.days_remaining))
        if a.severity in ("CRITICAL", "HIGH")
    ]
    return {
        "as_of_date": settings.sim_date.isoformat(),
        "total_critical_high": len(rural_alerts),
        "top_shortages": [
            {
                "facility_id": a.facility_id,
                "facility_name": facilities[a.facility_id].name,
                "area_type": facilities[a.facility_id].area_type,
                "medicine_id": a.medicine_id,
                "medicine_name": medicines[a.medicine_id].generic_name,
                "usable_stock": a.usable_stock,
                "days_remaining": a.days_remaining,
                "stockout_probability_14d": a.stockout_probability_14d,
                "severity": a.severity,
            }
            for a in rural_alerts[:12]
        ],
    }


def _tool_explain_forecast(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolExplainArgs(**args)
    return explain_forecast_features(db, parsed.facility_id, parsed.medicine_id)


def _tool_find_safe_surplus(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolMedicineArgs(**args)
    opt = optimize_redistribution_for_medicine(db, parsed.medicine_id, persist_proposals=False)
    return {
        "medicine_id": parsed.medicine_id,
        "facility_profiles": {
            fid: prof for fid, prof in opt["facility_profiles"].items() if prof["safe_surplus"] > 0 or prof["reserve"] > 0
        },
        "rejected_donors": opt["rejected_donors"][:8],
    }


def _tool_predict_expiry_waste(db: Session, _args: Dict[str, Any]) -> Dict[str, Any]:
    rep = compute_expiry_shield_report(db, horizon_days=30)
    return {
        "total_at_risk_batches": rep["total_at_risk_batches"],
        "total_predicted_wastage_units": rep["total_predicted_wastage_units"],
        "total_predicted_wastage_inr": rep["total_predicted_wastage_inr"],
        "top_at_risk": rep["at_risk_batches"][:6],
        "top_rescue_matches": rep["rescue_matches"][:6],
    }


def _tool_optimize_redistribution(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolMedicineArgs(**args)
    opt = optimize_redistribution_for_medicine(db, parsed.medicine_id, persist_proposals=False)
    return {
        "medicine_id": parsed.medicine_id,
        "solver_status": opt["solver_status"],
        "total_need_units": opt["total_need_units"],
        "total_allocated_units": opt["total_allocated_units"],
        "total_expiry_rescued_units": opt["total_expiry_rescued_units"],
        "transfers": opt["transfers"],
    }


def _tool_generate_procurement_plan(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolMedicineArgs(**args)
    proc = generate_procurement_recommendations(db, medicine_filter=parsed.medicine_id, persist=False)
    return {
        "medicine_id": parsed.medicine_id,
        "total_recommendations": proc["total_recommendations"],
        "total_recommended_spend_inr": proc["total_recommended_spend_inr"],
        "recommendations": proc["recommendations"][:8],
    }


def _tool_simulate_emergency(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolSimArgs(**args)
    sim = run_digital_twin_simulation(
        db,
        scenario_id=parsed.scenario_id,
        medicine_id=parsed.medicine_id,
        facility_id=parsed.facility_id,
        demand_increase_pct=parsed.demand_increase_pct,
        supplier_delay_days=parsed.supplier_delay_days,
        closed_route_id=parsed.closed_route_id,
        persist_run=False,
    )
    return {
        "scenario_id": sim["scenario_id"],
        "medicine_id": sim["medicine_id"],
        "demand_increase_pct": sim["demand_increase_pct"],
        "supplier_delay_days": sim["supplier_delay_days"],
        "closed_route_id": sim["closed_route_id"],
        "impact_summary": sim["impact_summary"],
        "strategies": {
            k: {kk: vv for kk, vv in v.items() if kk != "daily_timeline"}
            for k, v in sim["strategies"].items()
        },
    }


def _tool_compare_interventions(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolMedicineArgs(**args)
    cmp = compare_equity_policies(db, parsed.medicine_id)
    return {
        "medicine_id": parsed.medicine_id,
        "policies": {
            k: {kk: vv for kk, vv in v.items() if kk != "transfers"}
            for k, v in cmp["policies"].items()
        },
    }


def _tool_explain_rejected_options(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolMedicineArgs(**args)
    opt = optimize_redistribution_for_medicine(db, parsed.medicine_id, persist_proposals=False)
    return {
        "medicine_id": parsed.medicine_id,
        "rejected_donors": opt["rejected_donors"],
        "excluded_batches": opt["excluded_batches"][:10],
    }


def _tool_generate_impact_report(db: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = ToolMedicineArgs(**args)
    sim = run_digital_twin_simulation(db, medicine_id=parsed.medicine_id, persist_run=False)
    return {"medicine_id": parsed.medicine_id, "impact_summary": sim["impact_summary"]}


VALIDATED_TOOLS: Dict[str, Callable[[Session, Dict[str, Any]], Dict[str, Any]]] = {
    "get_inventory": _tool_get_inventory,
    "get_facility_status": _tool_get_facility_status,
    "forecast_shortages": _tool_forecast_shortages,
    "explain_forecast": _tool_explain_forecast,
    "find_safe_surplus": _tool_find_safe_surplus,
    "predict_expiry_waste": _tool_predict_expiry_waste,
    "optimize_redistribution": _tool_optimize_redistribution,
    "generate_procurement_plan": _tool_generate_procurement_plan,
    "simulate_emergency": _tool_simulate_emergency,
    "compare_interventions": _tool_compare_interventions,
    "explain_rejected_options": _tool_explain_rejected_options,
    "generate_impact_report": _tool_generate_impact_report,
}


def execute_tool(db: Session, tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Validate tool name and arguments strictly against the 12 allowlisted backend tools."""
    if tool_name not in VALIDATED_TOOLS:
        raise ValueError(f"Unauthorized or unknown tool: {tool_name}")
    try:
        return VALIDATED_TOOLS[tool_name](db, args)
    except ValidationError as exc:
        raise ValueError(f"Invalid arguments for {tool_name}: {exc}") from exc


def _make_schema_params(properties: Dict[str, Any], required: Optional[List[str]] = None) -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        **({"required": required} if required else {}),
    }


GEMINI_TOOL_DECLARATIONS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "name": "get_inventory",
        "description": "Inspect usable unexpired inventory batches for an optional facility_id and/or medicine_id.",
        "parameters": _make_schema_params(
            {
                "facility_id": {"type": "string", "description": "Facility ID like F001..F015."},
                "medicine_id": {"type": "string", "description": "Medicine ID like M001..M030."},
            }
        ),
    },
    {
        "type": "function",
        "name": "get_facility_status",
        "description": "Inspect facility type, rural/urban area_type, access difficulty, and critical alerts.",
        "parameters": _make_schema_params(
            {"facility_id": {"type": "string", "description": "Facility ID like F001..F015."}},
            required=["facility_id"],
        ),
    },
    {
        "type": "function",
        "name": "forecast_shortages",
        "description": "List predicted CRITICAL and HIGH stockout risks across healthcare facilities.",
        "parameters": _make_schema_params(
            {
                "facility_id": {"type": "string", "description": "Optional facility ID like F001..F015."},
                "medicine_id": {"type": "string", "description": "Optional medicine ID like M001..M030."},
            }
        ),
    },
    {
        "type": "function",
        "name": "explain_forecast",
        "description": "Explain XGBoost demand forecast drivers and perturbation sensitivities for a facility and medicine.",
        "parameters": _make_schema_params(
            {
                "facility_id": {"type": "string", "description": "Facility ID like F001."},
                "medicine_id": {"type": "string", "description": "Medicine ID like M001."},
            },
            required=["facility_id", "medicine_id"],
        ),
    },
    {
        "type": "function",
        "name": "find_safe_surplus",
        "description": "Show safe donor surplus after RippleGuard 14-day reserve protection and list rejected donors.",
        "parameters": _make_schema_params(
            {"medicine_id": {"type": "string", "description": "Medicine ID like M001."}},
            required=["medicine_id"],
        ),
    },
    {
        "type": "function",
        "name": "predict_expiry_waste",
        "description": "Inspect ExpiryShield at-risk expiring batches, projected INR wastage, and rescue matches.",
        "parameters": _make_schema_params({}),
    },
    {
        "type": "function",
        "name": "optimize_redistribution",
        "description": "Compute OR-Tools CP-SAT donor-safe redistribution recommendations for a medicine (read-only preview).",
        "parameters": _make_schema_params(
            {"medicine_id": {"type": "string", "description": "Medicine ID like M001."}},
            required=["medicine_id"],
        ),
    },
    {
        "type": "function",
        "name": "generate_procurement_plan",
        "description": "Generate budget-aware procurement recommendations and supplier checks (advisory only).",
        "parameters": _make_schema_params(
            {"medicine_id": {"type": "string", "description": "Medicine ID like M001."}},
            required=["medicine_id"],
        ),
    },
    {
        "type": "function",
        "name": "simulate_emergency",
        "description": "Run CrisisTwin what-if simulation for demand surge, supplier delay, or closed route (e.g. R-F003-F001).",
        "parameters": _make_schema_params(
            {
                "scenario_id": {"type": "string", "description": "Optional scenario ID SC01..SC06."},
                "medicine_id": {"type": "string", "description": "Medicine ID like M001."},
                "facility_id": {"type": "string", "description": "Optional facility ID like F001."},
                "demand_increase_pct": {"type": "integer", "description": "Demand surge percentage (0..250)."},
                "supplier_delay_days": {"type": "integer", "description": "Supplier delay in days (0..30)."},
                "closed_route_id": {"type": "string", "description": "Route ID like R-F003-F001."},
            }
        ),
    },
    {
        "type": "function",
        "name": "compare_interventions",
        "description": "Compare shortage_first, cost_first, and equity_first OR-Tools policies for a medicine.",
        "parameters": _make_schema_params(
            {"medicine_id": {"type": "string", "description": "Medicine ID like M001."}},
            required=["medicine_id"],
        ),
    },
    {
        "type": "function",
        "name": "explain_rejected_options",
        "description": "Explain why candidate donors or batches were excluded by RippleGuard reserve, expiry, or safety rules.",
        "parameters": _make_schema_params(
            {"medicine_id": {"type": "string", "description": "Medicine ID like M001."}},
            required=["medicine_id"],
        ),
    },
    {
        "type": "function",
        "name": "generate_impact_report",
        "description": "Summarize simulated ImpactProof availability, unmet demand reduction, and cost comparison.",
        "parameters": _make_schema_params(
            {"medicine_id": {"type": "string", "description": "Medicine ID like M001."}},
            required=["medicine_id"],
        ),
    },
]
