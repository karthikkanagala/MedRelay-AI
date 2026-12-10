from __future__ import annotations

import csv
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from backend.app.config import PROJECT_ROOT, settings
from backend.app.database import Base, engine
from backend.app.models import (
    AuditLog,
    DemandForecast,
    EmergencyReserve,
    Facility,
    HistoricalDemand,
    InventoryBatch,
    InventoryReservation,
    InventoryTransaction,
    Medicine,
    ProcurementRecommendation,
    PurchaseOrder,
    ScenarioPreset,
    SimulationRun,
    StockoutAlert,
    Supplier,
    SupplierDeliveryHistory,
    SupplierMedicine,
    TransferItem,
    TransferProposal,
    TransportRoute,
    User,
)
from backend.app.services.auth import record_audit, seed_demo_users

REQUIRED_CSVS = [
    "facilities.csv",
    "medicines.csv",
    "suppliers.csv",
    "supplier_medicines.csv",
    "supplier_delivery_history.csv",
    "transport_routes.csv",
    "daily_consumption.csv",
    "inventory_batches.csv",
    "emergency_reserves.csv",
    "purchase_orders.csv",
    "scenarios.csv",
    "manifest.json",
]


def ensure_seed_files(seed_dir: Path | None = None) -> Path:
    target = seed_dir or settings.seed_path
    missing = [name for name in REQUIRED_CSVS if not (target / name).exists()]
    if missing:
        generator = PROJECT_ROOT / "scripts" / "generate_dataset.py"
        if not generator.exists():
            raise FileNotFoundError(f"Seed files missing ({missing}) and generator {generator} not found")
        target.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(generator), "--output", str(target), "--overwrite"]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        if res.returncode != 0:
            raise RuntimeError(f"Dataset generation failed: {res.stderr}")
    return target


def _parse_opt_int(val: str) -> int | None:
    if val is None or val.strip() == "":
        return None
    return int(val)


def _parse_bool(val: str) -> bool:
    return str(val).strip() in ("1", "true", "True", "yes")


def _parse_date(val: str) -> dt.date:
    return dt.date.fromisoformat(val.strip())


def reset_database(db: Session, confirm: bool = False) -> None:
    if not confirm:
        raise ValueError("Explicit confirmation (confirm=True) is required to reset the database.")
    for model in [
        AuditLog,
        SimulationRun,
        ProcurementRecommendation,
        InventoryReservation,
        TransferItem,
        TransferProposal,
        StockoutAlert,
        DemandForecast,
        InventoryTransaction,
        InventoryBatch,
        HistoricalDemand,
        EmergencyReserve,
        PurchaseOrder,
        TransportRoute,
        SupplierDeliveryHistory,
        SupplierMedicine,
        Supplier,
        ScenarioPreset,
        Medicine,
        Facility,
        User,
    ]:
        db.execute(delete(model))
    db.commit()


def _load_reference_entities(db: Session, target_dir: Path, counts: Dict[str, int]) -> None:
    parent_links: list[tuple[str, str]] = []
    with (target_dir / "facilities.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            pid = row["parent_facility_id"].strip()
            if pid:
                parent_links.append((row["facility_id"].strip(), pid))
            db.add(
                Facility(
                    facility_id=row["facility_id"].strip(),
                    name=row["name"].strip(),
                    facility_type=row["facility_type"].strip(),
                    area_type=row["area_type"].strip(),
                    latitude=float(row["latitude"]),
                    longitude=float(row["longitude"]),
                    access_difficulty_score=int(row["access_difficulty_score"]),
                    last_verified_date=_parse_date(row["last_verified_date"]),
                    parent_facility_id=None,
                    active=_parse_bool(row["active"]),
                )
            )
            counts["facilities"] = counts.get("facilities", 0) + 1
    db.flush()
    for fid, pid in parent_links:
        fac = db.get(Facility, fid)
        if fac is not None:
            fac.parent_facility_id = pid
    db.flush()

    with (target_dir / "medicines.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            db.add(
                Medicine(
                    medicine_id=row["medicine_id"].strip(),
                    generic_name=row["generic_name"].strip(),
                    strength=row["strength"].strip(),
                    formulation=row["formulation"].strip(),
                    unit=row["unit"].strip(),
                    unit_cost_inr=float(row["unit_cost_inr"]),
                    cold_chain_required=_parse_bool(row["cold_chain_required"]),
                    demo_criticality=int(row["demo_criticality"]),
                    demo_min_shelf_life_days=int(row["demo_min_shelf_life_days"]),
                )
            )
            counts["medicines"] = counts.get("medicines", 0) + 1
    db.flush()

    with (target_dir / "suppliers.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            db.add(
                Supplier(
                    supplier_id=row["supplier_id"].strip(),
                    name=row["name"].strip(),
                    nominal_lead_days=int(row["nominal_lead_days"]),
                    synthetic_delay_probability=float(row["synthetic_delay_probability"]),
                    cold_chain_capable=_parse_bool(row["cold_chain_capable"]),
                    authorized=_parse_bool(row["authorized"]),
                )
            )
            counts["suppliers"] = counts.get("suppliers", 0) + 1
    db.flush()

    with (target_dir / "supplier_medicines.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            db.add(
                SupplierMedicine(
                    supplier_id=row["supplier_id"].strip(),
                    medicine_id=row["medicine_id"].strip(),
                    unit_price_inr=float(row["unit_price_inr"]),
                    minimum_order_qty=int(row["minimum_order_qty"]),
                    daily_capacity_units=int(row["daily_capacity_units"]),
                )
            )
            counts["supplier_medicines"] = counts.get("supplier_medicines", 0) + 1

    with (target_dir / "supplier_delivery_history.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            db.add(
                SupplierDeliveryHistory(
                    delivery_id=row["delivery_id"].strip(),
                    supplier_id=row["supplier_id"].strip(),
                    order_date=_parse_date(row["order_date"]),
                    expected_date=_parse_date(row["expected_date"]),
                    actual_date=_parse_date(row["actual_date"]),
                    delay_days=int(row["delay_days"]),
                )
            )
            counts["supplier_delivery_history"] = counts.get("supplier_delivery_history", 0) + 1


def _load_network_policies(db: Session, target_dir: Path, counts: Dict[str, int]) -> None:
    with (target_dir / "transport_routes.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            db.add(
                TransportRoute(
                    route_id=row["route_id"].strip(),
                    from_facility_id=row["from_facility_id"].strip(),
                    to_facility_id=row["to_facility_id"].strip(),
                    distance_km=float(row["distance_km"]),
                    travel_hours=float(row["travel_hours"]),
                    fixed_trip_cost_inr=float(row["fixed_trip_cost_inr"]),
                    capacity_units=int(row["capacity_units"]),
                    cold_chain_capable=_parse_bool(row["cold_chain_capable"]),
                    available=_parse_bool(row["available"]),
                    authorized=_parse_bool(row["authorized"]),
                )
            )
            counts["transport_routes"] = counts.get("transport_routes", 0) + 1

    with (target_dir / "emergency_reserves.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            db.add(
                EmergencyReserve(
                    facility_id=row["facility_id"].strip(),
                    medicine_id=row["medicine_id"].strip(),
                    reserve_qty=int(row["reserve_qty"]),
                    reason=row["reason"].strip(),
                )
            )
            counts["emergency_reserves"] = counts.get("emergency_reserves", 0) + 1

    with (target_dir / "purchase_orders.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            db.add(
                PurchaseOrder(
                    purchase_order_id=row["purchase_order_id"].strip(),
                    facility_id=row["facility_id"].strip(),
                    medicine_id=row["medicine_id"].strip(),
                    supplier_id=row["supplier_id"].strip(),
                    quantity=int(row["quantity"]),
                    order_date=_parse_date(row["order_date"]),
                    expected_arrival_date=_parse_date(row["expected_arrival_date"]),
                    status=row["status"].strip(),
                )
            )
            counts["purchase_orders"] = counts.get("purchase_orders", 0) + 1

    with (target_dir / "scenarios.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            db.add(
                ScenarioPreset(
                    scenario_id=row["scenario_id"].strip(),
                    name=row["name"].strip(),
                    scenario_type=row["scenario_type"].strip(),
                    facility_id=row["facility_id"].strip() or None,
                    medicine_id=row["medicine_id"].strip() or None,
                    demand_increase_pct=int(row["demand_increase_pct"]),
                    supplier_delay_days=int(row["supplier_delay_days"]),
                    affected_entity_id=row["affected_entity_id"].strip() or None,
                )
            )
            counts["scenarios"] = counts.get("scenarios", 0) + 1


def _load_batches_and_history(
    db: Session,
    target_dir: Path,
    manifest: Dict[str, Any],
    counts: Dict[str, int],
) -> None:
    sim_date = dt.date.fromisoformat(manifest.get("as_of_date", settings.simulation_date))
    batch_totals: dict[tuple[str, str], int] = {}
    with (target_dir / "inventory_batches.csv").open("r", encoding="utf-8") as f:
        tx_rows: list[dict[str, Any]] = []
        batch_rows: list[dict[str, Any]] = []
        for row in csv.DictReader(f):
            qty = int(row["quantity"])
            fid = row["facility_id"].strip()
            mid = row["medicine_id"].strip()
            bid = row["batch_id"].strip()
            batch_totals[(fid, mid)] = batch_totals.get((fid, mid), 0) + qty
            batch_rows.append(
                {
                    "batch_id": bid,
                    "facility_id": fid,
                    "medicine_id": mid,
                    "quantity": qty,
                    "reserved_quantity": 0,
                    "received_date": _parse_date(row["received_date"]),
                    "expiry_date": _parse_date(row["expiry_date"]),
                    "quality_status": row["quality_status"].strip(),
                    "last_verified_date": _parse_date(row["last_verified_date"]),
                    "cold_chain_required": _parse_bool(row["cold_chain_required"]),
                    "unit_cost_inr": float(row["unit_cost_inr"]),
                }
            )
            tx_rows.append(
                {
                    "tx_date": sim_date,
                    "facility_id": fid,
                    "medicine_id": mid,
                    "batch_id": bid,
                    "tx_type": "OPENING_SNAPSHOT",
                    "quantity_delta": qty,
                    "reference_id": "SEED_SNAPSHOT",
                    "notes": "Initial opening batch balance",
                    "created_at": dt.datetime.now(dt.timezone.utc),
                }
            )
            counts["inventory_batches"] = counts.get("inventory_batches", 0) + 1
    if batch_rows:
        db.execute(insert(InventoryBatch), batch_rows)
    if tx_rows:
        db.execute(insert(InventoryTransaction), tx_rows)

    hist_end = dt.date.fromisoformat(manifest["history_end"])
    last_closing: dict[tuple[str, str], int] = {}
    hist_mappings: list[dict[str, Any]] = []
    with (target_dir / "daily_consumption.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = _parse_date(row["date"])
            fid = row["facility_id"].strip()
            mid = row["medicine_id"].strip()
            opening = int(row["opening_stock"])
            received = int(row["received_qty"])
            dispensed = int(row["dispensed_qty"])
            adj = int(row["snapshot_adjustment_qty"])
            closing = int(row["closing_stock"])
            if opening + received - dispensed + adj != closing or closing < 0:
                raise ValueError(f"Inventory conservation failed on {d} {fid} {mid}")
            req = _parse_opt_int(row["requested_qty"])
            unmet = _parse_opt_int(row["unmet_qty"])
            if req is not None and unmet is not None and (req - dispensed != unmet):
                raise ValueError(f"Demand reconciliation failed on {d} {fid} {mid}")
            if d == hist_end:
                last_closing[(fid, mid)] = closing
            hist_mappings.append(
                {
                    "date": d,
                    "facility_id": fid,
                    "medicine_id": mid,
                    "opening_stock": opening,
                    "received_qty": received,
                    "requested_qty": req,
                    "dispensed_qty": dispensed,
                    "unmet_qty": unmet,
                    "stockout_flag": _parse_bool(row["stockout_flag"]),
                    "censored_demand_flag": _parse_bool(row["censored_demand_flag"]),
                    "snapshot_adjustment_qty": adj,
                    "closing_stock": closing,
                }
            )
            counts["daily_consumption"] = counts.get("daily_consumption", 0) + 1
            if len(hist_mappings) >= 10000:
                db.execute(insert(HistoricalDemand), hist_mappings)
                hist_mappings.clear()
        if hist_mappings:
            db.execute(insert(HistoricalDemand), hist_mappings)

    for k, closing in last_closing.items():
        batch_sum = batch_totals.get(k, 0)
        if batch_sum != closing:
            raise ValueError(f"Batch total mismatch for {k}: batches={batch_sum}, closing={closing}")


def load_seed_dataset(
    db: Session,
    *,
    seed_dir: Path | None = None,
    force_reload: bool = False,
    confirm_reset: bool = False,
) -> Dict[str, Any]:
    """Idempotently load the MedRelay AI seed CSVs into SQLite with full validation."""
    Base.metadata.create_all(bind=engine)
    target_dir = ensure_seed_files(seed_dir)
    manifest = json.loads((target_dir / "manifest.json").read_text(encoding="utf-8"))

    existing_facilities = db.scalar(select(func.count()).select_from(Facility)) or 0
    existing_history = db.scalar(select(func.count()).select_from(HistoricalDemand)) or 0
    existing_batches = db.scalar(select(func.count()).select_from(InventoryBatch)) or 0

    if existing_facilities > 0 and existing_history > 0 and existing_batches > 0 and not force_reload:
        users_created = seed_demo_users(db, rotate_unconfigured=settings.is_production)
        db.commit()
        return {
            "status": "already_loaded",
            "message": "Seed dataset already present; skipped duplicate import.",
            "users_created": users_created,
            "counts": {
                "facilities": existing_facilities,
                "medicines": db.scalar(select(func.count()).select_from(Medicine)) or 0,
                "inventory_batches": existing_batches,
                "daily_consumption": existing_history,
            },
            "as_of_date": manifest.get("as_of_date"),
        }

    if force_reload:
        reset_database(db, confirm=confirm_reset)

    counts: Dict[str, int] = {}
    _load_reference_entities(db, target_dir, counts)
    _load_network_policies(db, target_dir, counts)
    _load_batches_and_history(db, target_dir, manifest, counts)

    expected_counts = manifest.get("row_counts", {})
    for key, exp in expected_counts.items():
        if key == "sample_import":
            continue
        if counts.get(key) != exp:
            raise ValueError(f"Manifest count mismatch for {key}: expected {exp}, got {counts.get(key)}")

    users_created = seed_demo_users(db, rotate_unconfigured=settings.is_production)
    record_audit(
        db,
        actor="system",
        role="admin",
        action="SEED_IMPORT",
        entity_type="dataset",
        entity_id=manifest.get("as_of_date", settings.simulation_date),
        details={"counts": counts, "validation": "passed"},
    )
    db.commit()

    return {
        "status": "loaded",
        "counts": counts,
        "users_created": users_created,
        "as_of_date": manifest.get("as_of_date"),
        "validation_passed": True,
    }
