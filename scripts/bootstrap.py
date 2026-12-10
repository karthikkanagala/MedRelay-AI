"""Local setup, initialization, and demo reset script for MedRelay AI."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.database import Base, SessionLocal, engine
from backend.app.services.forecasting import (
    generate_forecasts_and_stockout_alerts,
    train_and_evaluate_forecaster,
)
from backend.app.services.procurement import generate_procurement_recommendations
from backend.app.services.seed_loader import load_seed_dataset


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize or reset the local MedRelay AI database and models.")
    parser.add_argument("--reset", action="store_true", help="Reset and reload the database from seed CSVs.")
    parser.add_argument("--confirm", action="store_true", help="Explicit confirmation required when using --reset.")
    args = parser.parse_args()

    if args.reset and not args.confirm:
        raise SystemExit("Refusing to reset database without --confirm flag.")

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_res = load_seed_dataset(db, force_reload=args.reset, confirm_reset=args.confirm)
        eval_res = train_and_evaluate_forecaster(db)
        fc_res = generate_forecasts_and_stockout_alerts(db)
        proc_res = generate_procurement_recommendations(db, persist=True)
        print(
            json.dumps(
                {
                    "seed": seed_res,
                    "model_evaluation": eval_res,
                    "forecasts_and_alerts": fc_res,
                    "procurement_recommendations": proc_res["total_recommendations"],
                },
                indent=2,
            )
        )
    finally:
        db.close()
        if engine.dialect.name == "sqlite":
            with engine.begin() as conn:
                conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        engine.dispose()


if __name__ == "__main__":
    main()
