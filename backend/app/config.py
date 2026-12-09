from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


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
    jwt_secret: str = "medrelay-local-dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 480
    stale_inventory_days: int = 3
    stale_policy: str = "flag"  # "flag" or "block"
    donor_protection_days: int = 7
    procurement_budget_inr: float = 150000.0
    co2_kg_per_km: float = 0.21
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    monte_carlo_runs: int = 500
    monte_carlo_seed: int = 20261208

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
