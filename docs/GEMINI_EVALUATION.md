# MedRelay AI — Live Gemini API & Supply Copilot Evaluation (`F051`)

> **Zero-Cost Free-Tier Scope**: Evaluated on an unbilled Google AI Studio free-tier project with strict runtime safeguards in `backend/app/services/gemini_guard.py`. All healthcare supply figures queried by the Copilot are synthetic simulations anchored to `2026-12-08`.

---

## 1. Selected Model & SDK Configuration
- **SDK**: `google-genai==3.8.0` (`client.interactions.create(..., automatic_continuation=False)`).
- **Configured Active Model**: `gemini-3.5-flash-lite` (replaces shut-down/deprecated `gemini-2.0-flash` and `gemini-2.5-*` defaults).
  - *Verified via `client.models.get(model="gemini-3.5-flash-lite")`*: `models/gemini-3.5-flash-lite`, supporting `generateContent`, `countTokens`, `createCachedContent`, and `batchGenerateContent`, plus multimodal vision inputs and Interactions API multi-turn function calling.
- **API Version Routing**:
  - `copilot.py` uses Interactions API (`v1` default) with `store=True` and `previous_interaction_id` for multi-turn `function_call` -> `function_result` grounding (capped at `max_tool_rounds=2`).
  - `inventory_quality.py` uses Interactions API with `api_version="v1beta"`, `store=False`, and strict JSON Schema (`response_format` + `response_mime_type="application/json"`).

## 2. Free-Tier Usage Protection (`gemini_guard.py`)
- **Application Request Budget**: `MEDRELAY_GEMINI_MAX_TOTAL_REQUESTS=25` (tracks every actual `interactions.create` request attempt across Copilot turns, multimodal OCR, and retries; **counters are stored in process memory and reset on server/container restart**).
- **Per-Session Request Cap**: `MEDRELAY_GEMINI_MAX_SESSION_REQUESTS=10` (keyed by authenticated user or isolated `demo_session_id`).
- **Rate Limit**: `MEDRELAY_GEMINI_RPM_LIMIT=10` sliding 60-second window.
- **Timeouts & Retries**: `15.0s` per request timeout; SDK auto-retries disabled (`HttpRetryOptions(attempts=1)`); at most `1` bounded retry, **0 retries on HTTP `429` / `RESOURCE_EXHAUSTED` / `400` / `401` / `403`**.
- **HTTP 429 Handling**: Activates an immediate `60.0s` cooldown and falls back cleanly to `_deterministic_local_copilot`.
- **Disabled Features**: No paid Google Search grounding, no URL context, and no image/video generation.
- **Secret Handling**: `MEDRELAY_GEMINI_API_KEY` stays strictly server-side in gitignored `.env` (or runtime environment variables); any error string is scrubbed by `redact_gemini_secrets()` before surfacing.

---

## 3. Cumulative Free-Tier Request Ledger (Hard Cap: 25)
| Verification Phase | API Calls Sent | Outcome | Notes |
| :--- | :---: | :--- | :--- |
| Model metadata lookup (`client.models.get`) | `1` | `1` succeeded | Verified `models/gemini-3.5-flash-lite` actions & availability |
| Model & key health probe (`probe_1`) | `1` | `1` succeeded | Returned `completed`, text `'OK'` (`4332.26 ms`) |
| Live Copilot F051 (3 multi-turn tool questions) | `6` | `6` succeeded | 2 Interactions calls per question (tool request + grounded answer), `0` failed, `0` 429s |
| Initial OCR schema probe (`v1` before `v1beta` fix) | `12` | `12` HTTP `400` | Caught SDK `v1` rejection on `response_mime_type`; fixed to `api_version="v1beta"` |
| Post-fix OCR probe (`09_obscured_quantity.jpg`) | `1` | `1` succeeded | `11166.49 ms`; preserved `quantity: null` for manual review |
| Post-fix `evaluate_ocr.py --modes tesseract,auto` (5 bounded cases) | `4` | `4` succeeded | `01`, `03`, `04`, `07` triggered Gemini fallback cleanly; `02` resolved locally by Tesseract prior to `error_count > 0` refinement |
| **Total Cumulative Live Requests Used** | **`25` HTTP calls (`24` generation + `1` metadata)** | **13 succeeded / 12 pre-fix 400 / 0 HTTP 429** | Strictly within the `25`-request generation test cap; metadata lookup counted explicitly |

---

## 4. Live Function-Calling Verification (`F051`)
Executed with live `gemini-3.5-flash-lite` (`artifacts/gemini_copilot_live.json`, `6` API calls, `0` rejected tool calls):

| User Query | Gemini Tool Call & Arguments | Verified Result Summary | End-to-End Latency |
| :--- | :--- | :--- | :---: |
| *"Which healthcare facilities are at risk of medicine shortages?"* | `forecast_shortages({})` | Accurately reported `155` CRITICAL/HIGH risks as of `2026-12-08`, citing `F005` (`M018`: 3 u / ~1.42d, `M029`: 15 u / ~1.91d) and `F014`. | `11,840.17 ms` |
| *"Why cannot West Godavari District Hospital (F002) donate all available M001 stock?"* | `explain_rejected_options({"medicine_id": "M001"})` | Accurately explained `100` usable units vs `14`-day buffered demand (`~181.4` u at `~12.96`/day) + `20`-unit reserve = `0` safe surplus. | `14,719.76 ms` |
| *"What happens if a cyclone blocks transportation route R-F003-F001 for M001?"* | `simulate_emergency({"closed_route_id": "R-F003-F001", "medicine_id": "M001"})` | Accurately contrasted `no_action` (`76.94%` fulfilment, `691` unmet, `98` stockout days, `₹2,488.00` expiry loss) vs `combined` (`95.16%`, `546` unmet reduced). | `11,115.18 ms` |

## 5. Security Guardrails & Fallback Verification (`test_final_features.py` — Mocked + Deterministic)
- **Unknown/Unauthorized Tool Rejection**: Mocked model requesting `drop_all_tables` rejected cleanly without execution and recorded in `rejected_tool_calls`.
- **Invalid Tool Argument Rejection**: Mocked model passing `{"facility_id": "INVALID"}` to `explain_forecast` rejected by Pydantic validation (`ToolExplainArgs`).
- **HTTP 429 & Timeout Fallback**: Verified automatic fallback to `local_deterministic` with cooldown activation and redacted `fallback_reason` (API key strings stripped).
- **Gemini-Disabled Operation**: Verified separately in `evaluate_project.py`, `pytest`, and Playwright with `MEDRELAY_GEMINI_API_KEY` blank (`active_mode == "local_deterministic"`).
