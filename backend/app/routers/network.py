from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models import User
from backend.app.schemas import GenericPayloadResponse
from backend.app.services.auth import get_current_user
from backend.app.services.network import build_network_graph, compute_facility_health_and_propagation
from backend.app.services.orchestrator import get_historical_shortage_atlas

router = APIRouter(tags=["Network & Atlas"])


@router.get("/api/network", response_model=GenericPayloadResponse)
def get_network(
    medicine_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return build_network_graph(db, medicine_id=medicine_id)


@router.get("/api/network/facility-health", response_model=GenericPayloadResponse)
def network_facility_health(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return compute_facility_health_and_propagation(db)


@router.get("/api/atlas/shortages", response_model=GenericPayloadResponse)
def shortage_atlas(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_historical_shortage_atlas(db)
