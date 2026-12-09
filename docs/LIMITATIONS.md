# MedRelay AI — Known Limitations & Scope Boundaries

1. **Synthetic Data Snapshot**: All 15 facilities (Andhra Pradesh / Godavari region names), 30 medicines, 5 suppliers, consumption histories, and batches are synthetic simulations anchored to `2026-12-08`. They do not represent actual Indian hospital shortages.
2. **Single-Year Seasonality Constraint**: With 365 days (`2025-12-08` to `2026-12-07`) of history, multi-year annual seasonal reliability cannot be statistically validated (`F006` reports this limitation explicitly).
3. **Image Register OCR**: Register photo extraction (`.png`/`.jpg`) attempts local `tesseract` OCR or optional Gemini multimodal extraction if configured; when neither is present in the environment, it falls back cleanly to QR/Manual Entry or CSV/XLSX/PDF SmartImport without fabricating extracted rows.
4. **Estimated Transport Emissions**: CO2 calculations (`F096`) use a configurable engineering factor (`0.21 kg CO2/km`) and are estimates rather than measured vehicle telemetry.
5. **No Clinical or Regulatory Certification**: Independent safety reports verify internal simulation constraints only; they do not constitute regulatory approval, clinical advice, or lives-saved claims.
6. **Non-Automated Execution**: Recommendations, procurement plans, and the 12-stage orchestrator never automatically approve transfers or place real purchase orders.
