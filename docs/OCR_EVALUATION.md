# MedRelay AI — Multimodal Register OCR Evaluation (`F063`)

> **Synthetic Test Pack Disclosure**: All 10 evaluated images under `artifacts/ocr-fixtures/` (`01_clean_typed.jpg` through `10_duplicate_batch.jpg`, `13` total expected rows) are computer-generated register graphics with font-rendered handwriting-style text and simulated rotation/lighting/blur/occlusion effects. Multimodal inventory extraction has been evaluated using synthetic register fixtures. Additional validation on genuine handwritten field photographs remains necessary before generalizing performance to real-world registers. Accordingly, `F063` retains **`PARTIAL`** status: synthetic pipeline + structured validation + Gemini fallback are verified, while genuine handwritten field photos remain unverified.

---

## 1. Preprocessing & Validation Pipeline (`backend/app/services/inventory_quality.py`)
- **Image Preprocessing (Pillow)**: EXIF transpose (`ImageOps.exif_transpose`), bounded resizing (`<= 1600 px` / `<= 2 MB` for Gemini, `2x` upscale at `300 DPI` for small Tesseract scans), grayscale + `autocontrast`, C-accelerated adaptive background subtraction (`ImageChops.subtract` against Gaussian blur to normalize shadowed photos), Laplacian blur variance warning (`blur_detected`), and bounded rotation deskew sweep (`0, ±6°, ±90°, 180°`).
- **Extraction Modes (`ocr_mode`)**:
  - `tesseract`: Local Tesseract CLI with dictionary biasing disabled (`load_system_dawg=0`, `load_freq_dawg=0`) and date-anchored CSV/table parsing (never silently auto-fixing facility/medicine IDs).
  - `gemini`: Calls `gemini-3.5-flash-lite` via `client.interactions.create(..., api_version="v1beta", response_format=OCR_GEMINI_RESPONSE_SCHEMA, response_mime_type="application/json")`.
  - `auto` (default): Runs local Tesseract first; if Tesseract extracts `0` rows, detects blur, flags unreadable fields, or fails validation (`error_count > 0` or `review_count > 0`), falls back automatically to Gemini when `MEDRELAY_GEMINI_API_KEY` is configured — and **always re-runs Gemini's output through `_validate_structured_rows()`** before previewing.
- **Anti-Fabrication & Safety Rules**:
  - Unreadable/null `quantity` or `expiry_date` -> flagged in `review_rows` with `manual_review_required=True` (never guessed or fabricated).
  - Negative quantities (`-5`) -> preserved as negative and rejected (`Quantity must be > 0`), never flipped to positive.
  - Expired or `recalled`/`quarantined`/`damaged` batches -> `transferable_safe=False` (never classified as transferable usable stock).
  - Demo Sandbox (`demo_reviewer`) -> allowed to inspect SmartImport preview only; `POST /api/inventory/upload/confirm` returns `403`.

---

## 2. Reproducible Benchmark Results (`scripts/evaluate_ocr.py`)

Command: `.\.venv\Scripts\python.exe scripts/evaluate_ocr.py --modes tesseract,auto --max-auto-cases 5 --auto-indices 0,1,2,3,6`

| Engine / Mode | Cases (Expected Rows) | Field Exact-Match | Complete-Row Exact-Match | Missed Rows | Invented Rows | Invalid Accepted | Manual-Review Rate | Avg Latency |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Baseline Tesseract (pre-tuning, initial parser) | `10` (`13`) | `8.97%` | `7.69%` | `11` | `0` | `1` *(scoring fixed)* | `90.0%` | `1905.72 ms` |
| **Improved Local Tesseract** (`adapt` + `300 DPI` + date-row parser) | **`10` (`13`)** | **`69.23%`** | **`7.69%`** | **`0`** | **`0`** | **`0`** | **`20.0%`** | **`3857.21 ms`** |
| **Auto Fallback (`auto`: Tesseract -> Gemini `gemini-3.5-flash-lite`)** | **`5` (`7`)** *(budget-capped subset: `01, 02, 03, 04, 07`)* | **`90.48%`** | **`71.43%`** | **`0`** | **`0`** | **`0`** | **`0.0%`** | **`7481.57 ms`** |
| **Gemini `v1beta` Multimodal (Completed 5-Fixture Subset Only)** | **`5` synthetic fixtures (`6` expected rows)** *(`01, 03, 04, 07` in `auto` + `09` probe)* | **`100.0%` (`36/36`)** *(subset only)* | **`100.0%` (`6/6`)** *(subset only)* | **`0`** | **`0`** | **`0`** | **`20.0%` (`09_obscured_quantity` flagged)** | **`7481.57 ms` (`auto`) / `11166.49 ms` (`09`)** |

> **Accuracy Scope Note**: The `100.0%` (`36/36` fields, `6/6` rows) Gemini OCR score applies **strictly to the 5 completed synthetic fixtures (`01, 03, 04, 07, 09`) containing 6 expected rows**; fixtures `05, 06, 08, 10`, `02` (which stayed local in that run), and genuine photographed human handwriting remain outside this live Gemini accuracy subset.

### Per-Category Breakdown (`artifacts/ocr_evaluation_report.json`)
| Category | Tesseract (`10` cases) Field Acc / Complete Row | Auto Fallback (`5`-case subset) Field Acc / Complete Row | Safety & Validation Outcome |
| :--- | :---: | :---: | :--- |
| **Typed** (`01, 06, 07, 10` in Tess; `01, 07` in Auto) | `63.89%` / `0.0%` | `100.0%` / `100.0%` | `0` invalid accepted; `-5` rejected (`Quantity must be > 0`); `OCR-T12` duplicate caught; `OCR-T08` marked `transferable_safe=False` under Tesseract fallback checks |
| **Handwriting-style (font-rendered)** (`02, 08` in Tess; `02` in Auto) | `77.78%` / `33.33%` | `66.67%` / `0.0%` *(before `error_count > 0` trigger fix)* | `F999` rejected (`Unknown facility_id`); updated `auto` trigger (`error_count > 0`) covers partial-row misreads (`MOO3`->`M003`) |
| **Rotated** (`03_rotated_register.jpg`) | `66.67%` / `0.0%` | **`100.0%` / `100.0%`** | Recovered cleanly via Gemini fallback |
| **Shadowed photo** (`04_shadowed_photo.jpg`) | `83.33%` / `0.0%` | **`100.0%` / `100.0%`** | `adapt` lighting normalization recovered row text locally; Gemini fallback resolved `MOO1` -> `M001` |
| **Blurred photo** (`05_blurred_photo.jpg`) | `66.67%` / `0.0%` | Mock-verified (`0` invalid accepted) | `MOO2` rejected safely; `blur_variance=152.71` tracked |
| **Occluded quantity** (`09_obscured_quantity.jpg`) | `66.67%` / `0.0%` (`manual_review_required=True`) | **`100.0%` (`6/6`)** in `gemini` `v1beta` probe | Returned `quantity: null`, `valid_count=0`, `review_count=1`, `manual_review_required=True` |

> **Per-Field Tesseract Accuracies (10 cases / 13 rows)**: `quantity` `100.0%`, `quality_status` `100.0%`, `expiry_date` `92.31%`, `facility_id` `46.15%`, `medicine_id` `38.46%`, `batch_id` `38.46%`. Tesseract's dominant error is `0` -> `O` confusion inside IDs (`FOO1`/`MOO1`/`OCR-TO1`), which MedRelay intentionally refuses to auto-correct silently, routing those failures cleanly to human review or Gemini fallback.

## 3. Remaining Scope Before Full Verification
1. Evaluate physical **genuine human handwritten mock register photographs** under normal and angled/low-lighting conditions (directory `artifacts/ocr-fixtures/handwritten/` was absent from the test pack).
2. Re-run `evaluate_ocr.py --modes gemini` across remaining fixtures (`05, 06, 08, 10`) on a fresh daily quota window if 10/10 direct Gemini scores are desired outside the experimental budget (`24` generation attempts + `1` model metadata lookup = `25` cumulative HTTP calls).
