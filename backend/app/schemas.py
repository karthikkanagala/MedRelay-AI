from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class DemoSessionRequest(BaseModel):
    persona: str = Field(default="judge_reviewer", pattern=r"^(judge_reviewer|demo_reviewer)$")


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    full_name: str
    role: str
    facility_id: Optional[str] = None
    sandbox_isolated: bool = False
    expires_in_minutes: Optional[int] = None


class TransferItemInput(BaseModel):
    batch_id: str
    quantity: int = Field(gt=0)


class CreateTransferProposalRequest(BaseModel):
    idempotency_key: str
    from_facility_id: str
    to_facility_id: str
    medicine_id: str
    route_id: str
    items: List[TransferItemInput]


class TransitionRequest(BaseModel):
    target_status: str
    reason: Optional[str] = None


class BatchRecallRequest(BaseModel):
    reason: str = Field(min_length=3)


class ConfirmImportRequest(BaseModel):
    preview_id: str
    confirm: bool = False


class OptimizeRedistributionRequest(BaseModel):
    medicine_id: str = "M001"
    horizon_days: int = Field(default=14, ge=1, le=90)
    persist_proposals: bool = True


class SimulationRequest(BaseModel):
    scenario_id: Optional[str] = None
    medicine_id: Optional[str] = "M001"
    facility_id: Optional[str] = None
    horizon_days: int = Field(default=30, ge=7, le=90)
    supplier_delay_days: int = Field(default=0, ge=0, le=30)
    demand_increase_pct: int = Field(default=0, ge=0, le=300)
    closed_route_id: Optional[str] = None
    recalled_batch_id: Optional[str] = None
    seed: int = 20261208


class ResetDatabaseRequest(BaseModel):
    confirm: bool = False


class PlanBRequest(BaseModel):
    medicine_id: str = "M001"
    policy: str = "equity_first"
    declined_donors: List[str] = Field(default_factory=list)
    closed_routes: List[str] = Field(default_factory=list)
    recalled_batches: List[str] = Field(default_factory=list)
    supplier_delay_days: int = Field(default=0, ge=0, le=30)
    unreliable_facilities: List[str] = Field(default_factory=list)


class CopilotRequest(BaseModel):
    query: str = Field(min_length=2, max_length=600)
    language: str = Field(default="en", pattern=r"^(en|te|hi)$")


class QrDecodeRequest(BaseModel):
    payload_text: str = Field(min_length=2, max_length=300)


class OfflineSyncRecord(BaseModel):
    tx_id: str
    batch_id: str
    observed_quantity: int = Field(ge=0)
    expected_version_qty: Optional[int] = None
    expected_revision: Optional[int] = None
    action_type: str = "CYCLE_COUNT"


class OfflineSyncRequest(BaseModel):
    records: List[OfflineSyncRecord]


class OrchestrateRequest(BaseModel):
    medicine_id: str = "M001"
    persist_proposals: bool = False
