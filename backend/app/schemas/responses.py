from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict


class _ExtensibleModel(BaseModel):
    """Base schema preserving additive keys while documenting primary contract fields."""

    model_config = ConfigDict(extra="allow")


class HealthResponse(_ExtensibleModel):
    status: str
    ready: bool
    environment: Optional[str] = None
    ephemeral_storage: Optional[bool] = None
    demo_mode_enabled: Optional[bool] = None
    admin_maintenance_enabled: Optional[bool] = None
    gemini_enabled: Optional[bool] = None
    simulation_date: Optional[str] = None
    facilities: Optional[int] = None
    medicines: Optional[int] = None
    batches: Optional[int] = None
    forecasts: Optional[int] = None
    alerts: Optional[int] = None
    active_model: Optional[str] = None
    error: Optional[str] = None


class AuthUserResponse(BaseModel):
    username: str
    full_name: str
    role: str
    facility_id: Optional[str] = None


class FacilityResponse(BaseModel):
    facility_id: str
    name: str
    facility_type: str
    area_type: str
    latitude: float
    longitude: float
    access_difficulty_score: int
    last_verified_date: str
    parent_facility_id: Optional[str] = None
    active: bool


class MedicineResponse(BaseModel):
    medicine_id: str
    generic_name: str
    strength: str
    formulation: str
    unit: str
    unit_cost_inr: float
    cold_chain_required: bool
    demo_criticality: int
    demo_min_shelf_life_days: int


class ScenarioResponse(BaseModel):
    scenario_id: str
    name: str
    scenario_type: str
    facility_id: Optional[str] = None
    medicine_id: Optional[str] = None
    demand_increase_pct: int
    supplier_delay_days: int
    affected_entity_id: Optional[str] = None


class CommandCentreKpisResponse(_ExtensibleModel):
    total_facilities: int
    total_medicines: int
    total_usable_units: int
    total_reserved_units: int
    critical_stockout_alerts: int
    high_stockout_alerts: int
    demand_anomalies: int
    expiring_within_14d_units: int
    predicted_expiry_wastage_units: int
    predicted_expiry_wastage_inr: float
    quarantined_or_recalled_units: int
    stale_batch_count: int
    open_transfer_proposals: int


class CommandCentreActionResponse(_ExtensibleModel):
    priority: str
    category: str
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    metric_label: str
    recommended_action: str
    target_route: str


class CommandCentreAlertResponse(_ExtensibleModel):
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    usable_stock: int
    reserve_qty: int
    daily_demand: float
    days_remaining: float
    stockout_probability_14d: float
    expected_shortage_date: Optional[str] = None
    estimated_shortage_qty_14d: float
    severity: str
    anomaly_flag: bool


class CommandCentreResponse(_ExtensibleModel):
    as_of_date: str
    kpis: CommandCentreKpisResponse
    priority_actions: List[CommandCentreActionResponse]
    top_alerts: List[CommandCentreAlertResponse]


class InventoryBatchResponse(BaseModel):
    batch_id: str
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    formulation: str
    unit: str
    quantity: int
    reserved_quantity: int
    revision: int
    available_quantity: int
    received_date: str
    expiry_date: str
    days_to_expiry: int
    quality_status: str
    last_verified_date: str
    is_stale: bool
    cold_chain_required: bool
    unit_cost_inr: float


class ReconciliationResponse(_ExtensibleModel):
    as_of_date: str
    stale_threshold_days: int
    stale_policy: str
    total_batches_checked: int
    reconciliation_mismatch_count: int
    reconciliation_status: str
    mismatches: List[Dict[str, Any]]
    stale_batch_count: int
    stale_batches: List[Dict[str, Any]]


class UploadPreviewResponse(_ExtensibleModel):
    preview_id: str
    filename: str
    extraction_method: str
    total_rows: int
    valid_count: int
    restricted_count: int
    review_count: int
    error_count: int
    duplicate_count: int
    manual_review_required: bool
    can_commit: bool
    valid_rows: List[Dict[str, Any]]
    restricted_rows: List[Dict[str, Any]]
    review_rows: List[Dict[str, Any]]
    errors: List[Dict[str, Any]]
    extracted_rows: List[Dict[str, Any]]
    diagnostics: Dict[str, Any]
    note: str


class ConfirmImportResponse(_ExtensibleModel):
    preview_id: str
    inserted_batches: int
    status: str


class BatchRecallResponse(_ExtensibleModel):
    batch_id: str
    quality_status: str
    cancelled_proposals: List[str]
    reason: str


class QrDecodeResponse(_ExtensibleModel):
    decoded: bool
    format: str
    batch_id: Optional[str] = None
    facility_id: Optional[str] = None
    facility_exists: Optional[bool] = None
    medicine_id: Optional[str] = None
    medicine_identity: Optional[str] = None
    quantity: Optional[int] = None
    expiry_date: Optional[str] = None
    quality_status: Optional[str] = None
    raw: Optional[str] = None
    note: Optional[str] = None


class OfflineSyncResponse(_ExtensibleModel):
    synced_count: int
    conflict_count: int
    synced: List[Dict[str, Any]]
    conflicts: List[Dict[str, Any]]
    skipped_idempotent: List[Dict[str, Any]]


class TrustStockResponse(_ExtensibleModel):
    as_of_date: str
    scoring_weights: Dict[str, str]
    disclaimer: str
    network_average_trust_score: float
    facility_scores: List[Dict[str, Any]]
    unusual_movements: List[Dict[str, Any]]


class ForecastItemResponse(_ExtensibleModel):
    as_of_date: str
    facility_id: str
    medicine_id: str
    horizon_days: int
    model_name: str
    mean_daily_demand: float
    total_predicted_demand: float
    lower_bound_demand: float
    upper_bound_demand: float
    std_daily_demand: float
    uncertainty_note: str


class ForecastSeriesResponse(_ExtensibleModel):
    facility_id: str
    medicine_id: str
    horizons: List[Dict[str, Any]]
    alert: Optional[Dict[str, Any]] = None
    series: List[Dict[str, Any]]


class StockoutAlertResponse(_ExtensibleModel):
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    usable_stock: int
    reserve_qty: int
    daily_demand_forecast: float
    days_remaining: float
    stockout_probability_14d: float
    expected_shortage_date: Optional[str] = None
    estimated_shortage_qty_14d: float
    adaptive_safety_stock: int
    anomaly_flag: bool
    anomaly_zscore: float
    severity: str
    root_lens: Dict[str, Any]


class ModelEvaluationResponse(_ExtensibleModel):
    best_model_name: str
    metrics: Dict[str, Dict[str, float]]
    split: Dict[str, Any]
    trained_at_sim_date: Optional[str] = None


class ModelMonitoringResponse(_ExtensibleModel):
    active_model_name: str
    trained_at_sim_date: str
    metrics: Dict[str, Any]
    split: Dict[str, Any]
    recent_demand_anomalies: int
    drift_status: str
    retrain_gate_policy: str


class SafeRetrainResponse(_ExtensibleModel):
    accepted: bool
    reason: str
    previous_val_mae: Optional[float] = None
    candidate_val_mae: float
    evaluation: Dict[str, Any]


class TransferItemResponse(BaseModel):
    batch_id: str
    quantity: int
    expiry_date: str


class TransferProposalResponse(_ExtensibleModel):
    proposal_id: str
    from_facility_id: str
    from_facility_name: str
    to_facility_id: str
    to_facility_name: str
    medicine_id: str
    medicine_name: str
    route_id: str
    quantity: int
    status: str
    transfer_cost_inr: float
    expiry_rescue_units: int
    solver_status: str
    safety_verified: bool
    safety_report: Dict[str, Any]
    explanation: Dict[str, Any]
    created_by: str
    approved_by: Optional[str] = None
    created_at: str
    updated_at: str
    items: List[TransferItemResponse]


class CreateTransferProposalResponse(_ExtensibleModel):
    proposal_id: str
    status: str
    safety_verified: bool


class TransferTransitionResponse(_ExtensibleModel):
    proposal_id: str
    status: str
    approved_by: Optional[str] = None
    safety_verified: bool
    updated_at: str
    sandbox_isolated: Optional[bool] = None


class TransferSafetyReportResponse(_ExtensibleModel):
    passed: bool
    disclaimer: str
    checks: List[Dict[str, Any]]
    violations: List[str]
    warnings: List[str]


class PurchaseOrderResponse(BaseModel):
    purchase_order_id: str
    facility_id: str
    medicine_id: str
    supplier_id: str
    quantity: int
    order_date: str
    expected_arrival_date: str
    status: str


class SimulationRunSummaryResponse(_ExtensibleModel):
    run_id: str
    scenario_id: Optional[str] = None
    seed: int
    horizon_days: int
    supplier_delay_override: int
    demand_increase_pct: int
    created_by: str
    created_at: str
    summary: Dict[str, Any]


class AuditLogResponse(_ExtensibleModel):
    id: int
    timestamp: str
    actor: str
    role: str
    action: str
    entity_type: str
    entity_id: str
    details: Dict[str, Any]


class SearchHitResponse(BaseModel):
    id: str
    label: str
    sub: str
    route: str


class SearchResponse(BaseModel):
    facilities: List[SearchHitResponse]
    medicines: List[SearchHitResponse]
    batches: List[SearchHitResponse]


class NotificationItemResponse(BaseModel):
    level: str
    title: str
    detail: str
    route: str


class NotificationsResponse(BaseModel):
    count: int
    items: List[NotificationItemResponse]


class CopilotStatusResponse(_ExtensibleModel):
    gemini_configured: bool
    gemini_model: str
    active_mode: str
    supported_languages: List[str]
    authorized_tools_count: int
    gemini_budget: Dict[str, Any]


class CopilotResponse(_ExtensibleModel):
    mode: str
    model: str
    language: str
    tools_executed: List[str]
    answer: str
    evidence: Dict[str, Any]
    recommendations: List[Dict[str, str]]
    fallback_reason: Optional[str] = None
    cached: Optional[bool] = None


class GenericPayloadResponse(_ExtensibleModel):
    """Flexible contract wrapper preserving arbitrary analytics/simulation payload structures."""
