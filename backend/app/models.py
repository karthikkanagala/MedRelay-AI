from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base


class Facility(Base):
    __tablename__ = "facilities"

    facility_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    facility_type: Mapped[str] = mapped_column(String(64), nullable=False)
    area_type: Mapped[str] = mapped_column(String(32), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    access_difficulty_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_verified_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    parent_facility_id: Mapped[Optional[str]] = mapped_column(
        String(32), ForeignKey("facilities.facility_id", ondelete="SET NULL"), nullable=True
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    parent: Mapped[Optional["Facility"]] = relationship("Facility", remote_side=[facility_id])


class Medicine(Base):
    __tablename__ = "medicines"

    medicine_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    generic_name: Mapped[str] = mapped_column(String(200), nullable=False)
    strength: Mapped[str] = mapped_column(String(64), nullable=False)
    formulation: Mapped[str] = mapped_column(String(64), nullable=False)
    unit: Mapped[str] = mapped_column(String(64), nullable=False)
    unit_cost_inr: Mapped[float] = mapped_column(Float, nullable=False)
    cold_chain_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    demo_criticality: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    demo_min_shelf_life_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)

    __table_args__ = (
        UniqueConstraint("generic_name", "strength", "formulation", "unit", name="uq_medicine_identity"),
    )


class InventoryBatch(Base):
    __tablename__ = "inventory_batches"

    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    received_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    expiry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    quality_status: Mapped[str] = mapped_column(String(32), nullable=False, default="usable")
    last_verified_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    cold_chain_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    unit_cost_inr: Mapped[float] = mapped_column(Float, nullable=False)

    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_batch_quantity_nonneg"),
        CheckConstraint("reserved_quantity >= 0", name="ck_batch_reserved_nonneg"),
        CheckConstraint("reserved_quantity <= quantity", name="ck_batch_reserved_le_qty"),
        Index("ix_batch_fac_med", "facility_id", "medicine_id"),
        Index("ix_batch_status_expiry", "quality_status", "expiry_date"),
    )


class InventoryTransaction(Base):
    __tablename__ = "inventory_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tx_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    batch_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("inventory_batches.batch_id"), nullable=True)
    tx_type: Mapped[str] = mapped_column(String(64), nullable=False)  # OPENING_SNAPSHOT, TRANSFER_OUT, TRANSFER_IN, DISPENSE, ADJUSTMENT, IMPORT, RECALL
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reference_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, default=lambda: dt.datetime.now(dt.timezone.utc))

    __table_args__ = (
        Index("ix_tx_batch_id", "batch_id"),
        Index("ix_tx_fac_type", "facility_id", "tx_type"),
    )


class HistoricalDemand(Base):
    """Historical daily consumption & demand log.

    requested_qty and unmet_qty may be NULL on censored rows; NULL means unknown, NEVER zero.
    """

    __tablename__ = "historical_demand"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    opening_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    received_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    dispensed_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    unmet_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    stockout_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    censored_demand_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    snapshot_adjustment_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    closing_stock: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("date", "facility_id", "medicine_id", name="uq_hist_date_fac_med"),
        Index("ix_hist_fac_med_date", "facility_id", "medicine_id", "date"),
        Index("ix_hist_date", "date"),
    )


class Supplier(Base):
    __tablename__ = "suppliers"

    supplier_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    nominal_lead_days: Mapped[int] = mapped_column(Integer, nullable=False)
    synthetic_delay_probability: Mapped[float] = mapped_column(Float, nullable=False)
    cold_chain_capable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SupplierMedicine(Base):
    __tablename__ = "supplier_medicines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supplier_id: Mapped[str] = mapped_column(String(32), ForeignKey("suppliers.supplier_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    unit_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    minimum_order_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    daily_capacity_units: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (UniqueConstraint("supplier_id", "medicine_id", name="uq_sup_med"),)


class SupplierDeliveryHistory(Base):
    __tablename__ = "supplier_delivery_history"

    delivery_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    supplier_id: Mapped[str] = mapped_column(String(32), ForeignKey("suppliers.supplier_id"), nullable=False)
    order_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    expected_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    actual_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    delay_days: Mapped[int] = mapped_column(Integer, nullable=False)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    purchase_order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    supplier_id: Mapped[str] = mapped_column(String(32), ForeignKey("suppliers.supplier_id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    order_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    expected_arrival_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)


class TransportRoute(Base):
    __tablename__ = "transport_routes"

    route_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    from_facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    to_facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    travel_hours: Mapped[float] = mapped_column(Float, nullable=False)
    fixed_trip_cost_inr: Mapped[float] = mapped_column(Float, nullable=False)
    capacity_units: Mapped[int] = mapped_column(Integer, nullable=False)
    cold_chain_capable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (UniqueConstraint("from_facility_id", "to_facility_id", name="uq_route_pair"),)


class EmergencyReserve(Base):
    __tablename__ = "emergency_reserves"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    reserve_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)

    __table_args__ = (UniqueConstraint("facility_id", "medicine_id", name="uq_reserve_fac_med"),)


class ScenarioPreset(Base):
    __tablename__ = "scenarios"

    scenario_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    scenario_type: Mapped[str] = mapped_column(String(64), nullable=False)
    facility_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    medicine_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    demand_increase_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    supplier_delay_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    affected_entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class DemandForecast(Base):
    __tablename__ = "demand_forecasts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    as_of_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    mean_daily_demand: Mapped[float] = mapped_column(Float, nullable=False)
    total_predicted_demand: Mapped[float] = mapped_column(Float, nullable=False)
    lower_bound_demand: Mapped[float] = mapped_column(Float, nullable=False)
    upper_bound_demand: Mapped[float] = mapped_column(Float, nullable=False)
    std_daily_demand: Mapped[float] = mapped_column(Float, nullable=False)
    uncertainty_note: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("as_of_date", "facility_id", "medicine_id", "horizon_days", name="uq_forecast_key"),
        Index("ix_forecast_date_horizon", "as_of_date", "horizon_days"),
    )


class StockoutAlert(Base):
    __tablename__ = "stockout_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    as_of_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    usable_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    reserve_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    daily_demand_forecast: Mapped[float] = mapped_column(Float, nullable=False)
    days_remaining: Mapped[float] = mapped_column(Float, nullable=False)
    stockout_probability_14d: Mapped[float] = mapped_column(Float, nullable=False)
    expected_shortage_date: Mapped[Optional[dt.date]] = mapped_column(Date, nullable=True)
    estimated_shortage_qty_14d: Mapped[float] = mapped_column(Float, nullable=False)
    adaptive_safety_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    anomaly_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    anomaly_zscore: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # CRITICAL, HIGH, MEDIUM, LOW
    root_lens_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    __table_args__ = (
        UniqueConstraint("as_of_date", "facility_id", "medicine_id", name="uq_alert_key"),
        Index("ix_alert_date_sev", "as_of_date", "severity"),
    )


class TransferProposal(Base):
    __tablename__ = "transfer_proposals"

    proposal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    from_facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    to_facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    route_id: Mapped[str] = mapped_column(String(64), ForeignKey("transport_routes.route_id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PROPOSED")
    transfer_cost_inr: Mapped[float] = mapped_column(Float, nullable=False)
    expiry_rescue_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    solver_status: Mapped[str] = mapped_column(String(64), nullable=False, default="OPTIMAL")
    safety_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    safety_report_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    explanation_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, default=lambda: dt.datetime.now(dt.timezone.utc))
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, default=lambda: dt.datetime.now(dt.timezone.utc))

    __table_args__ = (
        Index("ix_proposal_status_med", "status", "medicine_id"),
    )

    items: Mapped[list["TransferItem"]] = relationship("TransferItem", back_populates="proposal", cascade="all, delete-orphan")


class TransferItem(Base):
    __tablename__ = "transfer_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    proposal_id: Mapped[str] = mapped_column(String(64), ForeignKey("transfer_proposals.proposal_id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), ForeignKey("inventory_batches.batch_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    expiry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)

    proposal: Mapped["TransferProposal"] = relationship("TransferProposal", back_populates="items")


class InventoryReservation(Base):
    __tablename__ = "inventory_reservations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    proposal_id: Mapped[str] = mapped_column(String(64), ForeignKey("transfer_proposals.proposal_id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), ForeignKey("inventory_batches.batch_id"), nullable=False)
    facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    reserved_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")  # ACTIVE, RELEASED, CONSUMED
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, default=lambda: dt.datetime.now(dt.timezone.utc))

    __table_args__ = (
        UniqueConstraint("proposal_id", "batch_id", name="uq_res_proposal_batch"),
        CheckConstraint("reserved_qty > 0", name="ck_res_qty_positive"),
    )


class ProcurementRecommendation(Base):
    __tablename__ = "procurement_recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    as_of_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    facility_id: Mapped[str] = mapped_column(String(32), ForeignKey("facilities.facility_id"), nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(32), ForeignKey("medicines.medicine_id"), nullable=False)
    supplier_id: Mapped[str] = mapped_column(String(32), ForeignKey("suppliers.supplier_id"), nullable=False)
    recommended_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    reorder_point: Mapped[int] = mapped_column(Integer, nullable=False)
    predicted_lead_days: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_cost_inr: Mapped[float] = mapped_column(Float, nullable=False)
    strategy_comparison_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    can_arrive_in_time: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index("ix_proc_date_med", "as_of_date", "medicine_id"),
    )


class SimulationRun(Base):
    __tablename__ = "simulation_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scenario_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False)
    supplier_delay_override: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    demand_increase_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    results_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, default=lambda: dt.datetime.now(dt.timezone.utc))


class User(Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # admin, pharmacist, auditor
    facility_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    @property
    def demo_session_id(self) -> Optional[str]:
        return getattr(self, "_demo_session_id", None)

    @demo_session_id.setter
    def demo_session_id(self, value: Optional[str]) -> None:
        object.__setattr__(self, "_demo_session_id", value)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, default=lambda: dt.datetime.now(dt.timezone.utc))
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    __table_args__ = (
        Index("ix_audit_action_id", "action", "id"),
    )
