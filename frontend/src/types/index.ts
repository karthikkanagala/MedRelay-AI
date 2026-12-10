export interface AuthUser {
  username: string;
  full_name: string;
  role: "admin" | "pharmacist" | "auditor" | "demo_reviewer";
  facility_id: string | null;
}

export interface TokenResponse extends AuthUser {
  access_token: string;
  token_type: string;
}

export interface Facility {
  facility_id: string;
  name: string;
  facility_type: string;
  area_type: string;
  latitude: number;
  longitude: number;
  access_difficulty_score: number;
  last_verified_date: string;
  parent_facility_id: string | null;
  active: boolean;
}

export interface Medicine {
  medicine_id: string;
  generic_name: string;
  strength: string;
  formulation: string;
  unit: string;
  unit_cost_inr: number;
  cold_chain_required: boolean;
  demo_criticality: number;
  demo_min_shelf_life_days: number;
}

export interface ScenarioPreset {
  scenario_id: string;
  name: string;
  scenario_type: string;
  facility_id: string | null;
  medicine_id: string | null;
  demand_increase_pct: number;
  supplier_delay_days: number;
  affected_entity_id: string | null;
}

export interface DailyTimelinePoint {
  date: string;
  unmet_units: number;
}

export interface StrategySimulationMetrics {
  strategy: string;
  demand_fulfilment_rate_pct: number;
  unmet_medicine_units: number;
  stockout_facility_medicine_days: number;
  expired_medicine_units: number;
  medicine_units_rescued: number;
  total_cost_inr: number;
  procurement_cost_inr?: number;
  transportation_cost_inr?: number;
  expiry_loss_inr?: number;
  daily_timeline: DailyTimelinePoint[];
}

export interface CrisisSimulationResponse {
  run_id: string;
  seed: number;
  impact_summary: {
    network_resilience_score: number;
    availability_index_before_pct: number;
    availability_index_after_pct: number;
    unmet_units_reduced: number;
    stockout_days_prevented: number;
    medicine_units_rescued: number;
    cost_of_inaction_expiry_inr: number;
    donor_safety_violations: number;
    disclaimer?: string;
    resilience_disclaimer?: string;
  };
  strategies: Record<string, StrategySimulationMetrics>;
}

export interface ImpactAnalyticsResponse extends CrisisSimulationResponse {
  executed_units_transferred: number;
}

export interface RescueCalendarEntry {
  batch_id: string;
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  expiry_date: string;
  latest_feasible_rescue_date: string;
  days_until_rescue_deadline: number;
  predicted_wastage_units: number;
  predicted_wastage_cost_inr: number;
  likely_root_cause: string;
}

export interface RescueMatchEntry {
  batch_id: string;
  from_facility_id: string;
  to_facility_id: string;
  medicine_id: string;
  medicine_name: string;
  remaining_shelf_life_on_arrival_days: number;
  verified_rescuable_units: number;
  potential_savings_inr: number;
}

export interface ExpiryShieldResponse {
  total_predicted_wastage_units: number;
  total_predicted_wastage_inr: number;
  total_at_risk_batches: number;
  ineligible_excluded_count: number;
  waste_prevention_analytics?: {
    verified_rescuable_units?: number;
    verified_rescuable_inr?: number;
    wastage_reduction_pct?: number;
  };
  root_cause_summary?: {
    low_local_burn?: number;
    over_stocking_vs_demand?: number;
  };
  rescue_calendar?: RescueCalendarEntry[];
  rescue_matches: RescueMatchEntry[];
}

export interface NetworkNodeData {
  id: string;
  facility_id: string;
  name: string;
  facility_type: string;
  position: { x: number; y: number };
  severity: string;
  usable_stock: number;
  access_difficulty_score: number;
  centrality: number;
}

export interface NetworkEdgeData {
  id: string;
  source: string;
  target: string;
  active_transfer_qty: number;
  available: boolean;
  authorized: boolean;
}

export interface NetworkGraphResponse {
  nodes: NetworkNodeData[];
  edges: NetworkEdgeData[];
  node_count: number;
  total_routes_in_db: number;
  graph_connected: boolean;
}

export interface FacilityHealthEntry {
  facility_id: string;
  name: string;
  supply_health_score: number;
  usable_stock: number;
  critical_alerts: number;
  expiring_14d_units: number;
  access_difficulty_score: number;
}

export interface FacilityHealthResponse {
  facilities: FacilityHealthEntry[];
  propagation_timeline: Array<{ date: string; facilities_at_risk: number }>;
}

export interface ForecastSeriesResponse {
  alert?: {
    severity: string;
    stockout_probability_14d: number;
    days_remaining: number;
    usable_stock: number;
    reserve_qty: number;
    expected_shortage_date: string | null;
    root_lens: {
      contributing_factors: string[];
      note: string;
    };
  } | null;
  series: Array<{
    date: string;
    requested_qty: number | null;
    forecast_mean: number | null;
    forecast_high: number | null;
  }>;
}

export interface ForecastExplainResponse {
  causality_disclaimer: string;
  top_global_features: Array<{
    feature: string;
    global_importance: number;
    current_value: number;
  }>;
}

export interface ModelEvaluationResponse {
  best_model_name: string;
  metrics: Record<
    string,
    {
      val_mae: number;
      val_wape: number;
      test_mae: number;
      test_wape: number;
    }
  >;
}

export interface RiskHeatmapResponse {
  medicines: Array<{ medicine_id: string; generic_name: string; strength: string }>;
  facilities: Array<{ facility_id: string; name: string }>;
  cells: Array<{
    facility_id: string;
    medicine_id: string;
    severity: string;
    stockout_probability_14d: number;
  }>;
}

export interface SeasonalAnalysisResponse {
  limitation_warning: string;
  weekday_vs_weekend: { weekday_mean: number; weekend_mean: number };
  monsoon_vs_non_monsoon: { monsoon_shift_pct: number };
  observed_days: number;
  monthly_profile: Array<{ month_name: string; mean_daily_demand: number }>;
}

export interface CensoredEstimationResponse {
  total_censored_rows: number;
  total_observed_rows: number;
  masked_stockout_validation_mae: number;
  policy: string;
  records: Array<{
    date: string;
    facility_id: string;
    medicine_id: string;
    observed_dispensed_qty: number;
    imputed_requested_estimate: number;
    data_origin: string;
  }>;
}

export interface ModelMonitoringResponse {
  active_model_name: string;
  drift_status: string;
  recent_demand_anomalies: number;
  retrain_gate_policy: string;
}

export interface SafeRetrainResponse {
  accepted: boolean;
  reason: string;
  candidate_val_mae: number;
}

export interface SupplierReliabilityScore {
  supplier_id: string;
  name: string;
  reliability_score: number;
  nominal_lead_days: number;
  predicted_lead_days: number;
  on_time_rate_pct: number;
  p90_delay_days: number;
}

export interface ProcurementStrategyCost {
  order_qty?: number;
  transfer_qty?: number;
  estimated_cost_inr: number;
}

export interface ProcurementRecommendationItem {
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  can_arrive_in_time: boolean;
  recommended_strategy: string;
  explanation: string;
  strategy_comparison: {
    procurement_only: ProcurementStrategyCost;
    transfer_only: ProcurementStrategyCost;
    combined: ProcurementStrategyCost;
  };
}

export interface ProcurementAdvancedResponse {
  lead_time_evaluation: {
    chronological_test_mae_days: number;
    nominal_baseline_mae_days: number;
  };
  reliability_scores: SupplierReliabilityScore[];
  budget_allocated_inr: number;
  budget_inr: number;
  within_budget_count: number;
  deferred_over_budget_count: number;
  collaborative_pools: Array<Record<string, unknown>>;
  dependency_risks: Array<Record<string, unknown>>;
  total_recommendations: number;
  recommendations: ProcurementRecommendationItem[];
}

export interface TransferProposalPreview {
  proposal_id: string;
  from_facility_id: string;
  from_facility_name: string;
  to_facility_id: string;
  to_facility_name: string;
  route_id: string;
  travel_hours: number;
  transfer_cost_inr: number;
  quantity: number;
  safety_report: { passed: boolean };
  explanation: {
    why_recipient_needs: string;
    why_donor_selected: string;
    expiry_rescue_note: string;
  };
  items: Array<{ batch_id: string; expiry_date: string; quantity: number }>;
}

export interface RedistributionOptimizeResponse {
  solver_status: string;
  total_allocated_units: number;
  total_need_units: number;
  remaining_unmet_units: number;
  total_expiry_rescued_units: number;
  total_transport_cost_inr: number;
  proposals_created?: number;
  transfers: TransferProposalPreview[];
  rejected_donors: Array<{
    facility_id: string;
    target_facility_id?: string | null;
    reason: string;
  }>;
}

export interface ProactiveRepositioningResponse {
  horizon_days: number;
  candidates: Array<{
    facility_id: string;
    facility_name: string;
    medicine_id: string;
    medicine_name: string;
    usable_stock: number;
    days_remaining: number;
    proactive_transfers?: Array<{ from_facility_id: string; quantity: number }>;
    no_eligible_donor_reason?: string;
  }>;
}

export interface PlanBResponse {
  plan_a: { solver_status: string; total_allocated_units: number; total_transport_cost_inr: number };
  plan_b: {
    solver_status: string;
    total_allocated_units: number;
    total_transport_cost_inr: number;
    remaining_unmet_units: number;
  };
}

export interface OrchestrationResponse {
  stages: Array<{ stage: number; name: string } & Record<string, unknown>>;
}

export interface SmartImportPreviewResponse {
  preview_id?: string;
  filename: string;
  extraction_method?: string;
  valid_count: number;
  restricted_count?: number;
  review_count?: number;
  error_count: number;
  can_commit: boolean;
  note: string;
  diagnostics?: {
    blur_detected?: boolean;
    blur_variance?: number;
  };
  valid_rows: Array<{
    batch_id: string;
    facility_id: string;
    medicine_id: string;
    quantity: number;
    expiry_date: string;
    quality_status: string;
    transferable_safe?: boolean;
  }>;
  errors: Array<{
    row: number;
    batch_id: string;
    disposition?: string;
    errors: string[];
  }>;
}

export interface QrDecodeResponse {
  decoded: boolean;
  format: string;
  batch_id?: string;
  medicine_identity?: string;
  quantity?: number;
  note?: string;
}

export interface OfflineSyncResponse {
  synced?: Array<{ tx_id: string }>;
  skipped_idempotent?: Array<{ tx_id: string }>;
  conflicts?: Array<{ tx_id: string; batch_id: string; reason: string }>;
  synced_count: number;
  conflict_count: number;
}
