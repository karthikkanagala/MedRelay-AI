from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import PROJECT_ROOT, settings
from backend.app.database import Base, SessionLocal, engine
from backend.app.models import DemandForecast, ProcurementRecommendation, StockoutAlert
from backend.app.routers import ALL_ROUTERS
from backend.app.services.forecasting import generate_forecasts_and_stockout_alerts, load_or_train_model_bundle
from backend.app.services.procurement import generate_procurement_recommendations
from backend.app.services.seed_loader import load_seed_dataset


def ensure_system_initialized(db: Session) -> None:
    """Ensure schema, seed data, trained model, forecasts, alerts, and procurement recommendations exist."""
    Base.metadata.create_all(bind=engine)
    load_seed_dataset(db)
    as_of = settings.sim_date
    model_path = settings.artifacts_path / "demand_forecaster.joblib"
    eval_path = settings.artifacts_path / "model_evaluation.json"
    fc_count = db.scalar(select(func.count()).select_from(DemandForecast).where(DemandForecast.as_of_date == as_of)) or 0
    al_count = db.scalar(select(func.count()).select_from(StockoutAlert).where(StockoutAlert.as_of_date == as_of)) or 0
    if not model_path.is_file() or not eval_path.is_file():
        load_or_train_model_bundle(db)
    if fc_count == 0 or al_count == 0:
        generate_forecasts_and_stockout_alerts(db, sim_date=as_of)
    pr_count = (
        db.scalar(
            select(func.count()).select_from(ProcurementRecommendation).where(ProcurementRecommendation.as_of_date == as_of)
        )
        or 0
    )
    if pr_count == 0:
        generate_procurement_recommendations(db, as_of=as_of, persist=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.validate_runtime_security()
    db = SessionLocal()
    try:
        ensure_system_initialized(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="MedRelay AI",
    description="Predict. Redistribute. Prevent. — Healthcare Supply Chain Intelligence Platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next) -> Response:
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
        "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'",
    )
    if request.url.path.startswith("/api/auth"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


for _router in ALL_ROUTERS:
    app.include_router(_router)


@app.api_route(
    "/api/{rest_of_path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=False,
)
def unknown_api_route(rest_of_path: str) -> Response:
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"API endpoint not found: /api/{rest_of_path}")


FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
FRONTEND_ASSETS = FRONTEND_DIST / "assets"

if FRONTEND_ASSETS.is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_ASSETS), name="frontend-assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"API endpoint not found: /{full_path}")
    index_file = FRONTEND_DIST / "index.html"
    if not index_file.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Frontend build not found. Run 'npm run build' inside frontend/ or use Vite dev server.",
        )
    if full_path:
        dist_root = FRONTEND_DIST.resolve()
        candidate = (FRONTEND_DIST / full_path).resolve()
        if candidate.is_relative_to(dist_root) and candidate.is_file():
            return FileResponse(candidate)
    return FileResponse(index_file)
