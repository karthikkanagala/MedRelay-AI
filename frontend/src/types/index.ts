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
