from __future__ import annotations

import datetime as dt
import os
import secrets
from pathlib import Path
from typing import List, Optional

# Constrain numerical thread pools before NumPy/XGBoost/OR-Tools initialize to fit bounded cloud containers.
for _env_var in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
):
    os.environ.setdefault(_env_var, "1")

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Previously exposed or placeholder strings that must never be accepted in production.
INSECURE_DEV_JWT_SECRETS = {
    "",
    "medrelay-local-dev-secret-change-me",
    "dev-local-only-change-before-any-shared-deployment",
    "changeme",
    "secret",
}

# Process-ephemeral fallback secret used only in non-production when MEDRELAY_JWT_SECRET is unset.
_EPHEMERAL_DEV_JWT_SECRET = secrets.token_urlsafe(48)


class Settings(BaseSettings):
    """Application configuration loaded from environment or .env."""

    model_config = SettingsConfigDict(
        env_prefix="MEDRELAY_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: str = "development"
    simulation_date: str = "2026-12-08"
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'artifacts' / 'medrelay.db').as_posix()}"
    seed_dir: str = str(PROJECT_ROOT / "data" / "seed")
    artifacts_dir: str = str(PROJECT_ROOT / "artifacts")
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 480
    demo_mode_enabled: bool = True
    demo_token_expire_minutes: int = 60
    stale_inventory_days: int = 3
    stale_policy: str = "flag"  # "flag" or "block"
    donor_protection_days: int = 7
    procurement_budget_inr: float = 150000.0
    co2_kg_per_km: float = 0.21
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_max_total_requests: int = 25
    gemini_max_session_requests: int = 10
    gemini_rpm_limit: int = 10
    gemini_timeout_seconds: float = 15.0
    gemini_max_retries: int = 1
    gemini_max_output_tokens: int = 1024
    gemini_max_image_bytes: int = 2 * 1024 * 1024
    gemini_max_image_dim: int = 1600
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    monte_carlo_runs: int = 500
    monte_carlo_seed: int = 20261208
    ml_n_jobs: int = 1
    rate_limit_enabled: Optional[bool] = None
    admin_maintenance_enabled: Optional[bool] = None
    admin_key: str = ""
    max_upload_bytes: int = 5 * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.env.strip().lower() == "production"

    @property
    def effective_jwt_secret(self) -> str:
        secret = self.jwt_secret.strip()
        if self.is_production:
            if secret in INSECURE_DEV_JWT_SECRETS or len(secret) < 32:
                raise RuntimeError(
                    "MEDRELAY_JWT_SECRET must be set to a strong secret (>=32 characters) in production."
                )
            return secret
        if secret in INSECURE_DEV_JWT_SECRETS or len(secret) < 16:
            return _EPHEMERAL_DEV_JWT_SECRET
        return secret

    @property
    def effective_rate_limit_enabled(self) -> bool:
        if self.rate_limit_enabled is not None:
            return self.rate_limit_enabled
        return self.is_production

    @property
    def effective_admin_maintenance_enabled(self) -> bool:
        if self.admin_maintenance_enabled is not None:
            return self.admin_maintenance_enabled
        return not self.is_production

    def validate_runtime_security(self) -> None:
        """Fail fast if production mode is started without a strong runtime JWT secret."""
        if not self.is_production:
            return
        _ = self.effective_jwt_secret

    @property
    def sim_date(self) -> dt.date:
        return dt.date.fromisoformat(self.simulation_date)

    @property
    def seed_path(self) -> Path:
        p = Path(self.seed_dir)
        return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()

    @property
    def artifacts_path(self) -> Path:
        p = Path(self.artifacts_dir)
        return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
