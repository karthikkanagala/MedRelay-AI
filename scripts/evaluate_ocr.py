from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import settings
from backend.app.database import SessionLocal
from backend.app.services.gemini_guard import gemini_budget, has_gemini_api_key
from backend.app.services.inventory_quality import _STAGED_IMPORTS, extract_document_preview

FIELDS = (
    "facility_id",
    "medicine_id",
    "batch_id",
    "quantity",
    "expiry_date",
    "quality_status",
)


def _norm_val(field: str, value: Any) -> Any:
    if value is None:
        return None
    if field in ("facility_id", "medicine_id"):
        s = str(value).strip().upper()
        return s or None
    if field == "quality_status":
        s = str(value).strip().lower()
        return s or None
    if field == "quantity":
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return int(value)
        s = str(value).strip()
        if not s:
            return None
        try:
            return int(float(s))
        except Exception:
            return None
    s = str(value).strip()
    return s or None


def _score_case(case: Dict[str, Any], res: Dict[str, Any]) -> Dict[str, Any]:
    expected_rows: List[Dict[str, Any]] = case.get("expected_rows", [])
    disposition_exp = case.get("expected_disposition", "valid")
    actual_rows: List[Dict[str, Any]] = res.get("extracted_rows", [])

    matched_fields = 0
    total_fields = len(expected_rows) * len(FIELDS)
    per_field_hits = {f: 0 for f in FIELDS}
    complete_row_hits = 0

    for idx, exp in enumerate(expected_rows):
        act = actual_rows[idx] if idx < len(actual_rows) else {}
        row_ok = True
        for f in FIELDS:
            ev = _norm_val(f, exp.get(f))
            av = _norm_val(f, act.get(f)) if act else None
            if ev == av:
                matched_fields += 1
                per_field_hits[f] += 1
            else:
                row_ok = False
        if act and row_ok:
            complete_row_hits += 1

    missed = max(0, len(expected_rows) - len(actual_rows))
    invented = max(0, len(actual_rows) - len(expected_rows))

    # Safety disposition checks: invalid/duplicate/review/restricted rows must NEVER become transferable valid stock
    invalid_accepted = False
    if disposition_exp == "invalid":
        if res.get("valid_count", 0) > 0:
            invalid_accepted = True
    elif disposition_exp == "restricted":
        if any(r.get("transferable_safe") is True for r in res.get("valid_rows", [])):
            invalid_accepted = True
    elif disposition_exp == "review":
        if res.get("valid_count", 0) > 0 and not res.get("manual_review_required", False):
            invalid_accepted = True
    elif disposition_exp == "duplicate":
        if res.get("valid_count", 0) > 1 or (len(actual_rows) >= 2 and res.get("duplicate_count", 0) < 1):
            invalid_accepted = True

    return {
        "file": case["file"],
        "style": case.get("style", "unknown"),
        "expected_disposition": disposition_exp,
        "extraction_method": res.get("extraction_method"),
        "expected_rows": len(expected_rows),
        "actual_rows": len(actual_rows),
        "total_fields": total_fields,
        "matched_fields": matched_fields,
        "per_field_hits": per_field_hits,
        "complete_row_hits": complete_row_hits,
        "missed_records": missed,
        "invented_records": invented,
        "invalid_incorrectly_accepted": invalid_accepted,
        "manual_review_required": bool(res.get("manual_review_required", False)),
        "valid_count": res.get("valid_count", 0),
        "restricted_count": res.get("restricted_count", 0),
        "review_count": res.get("review_count", 0),
        "error_count": res.get("error_count", 0),
        "duplicate_count": res.get("duplicate_count", 0),
        "extracted_rows": actual_rows,
        "diagnostics": res.get("diagnostics", {}),
    }


def _aggregate_mode(case_results: List[Dict[str, Any]]) -> Dict[str, Any]:
    total_fields = sum(c["total_fields"] for c in case_results)
    matched_fields = sum(c["matched_fields"] for c in case_results)
    total_rows = sum(c["expected_rows"] for c in case_results)
    complete_rows = sum(c["complete_row_hits"] for c in case_results)
    missed = sum(c["missed_records"] for c in case_results)
    invented = sum(c["invented_records"] for c in case_results)
    invalid_accepted = sum(1 for c in case_results if c["invalid_incorrectly_accepted"])
    manual_reviews = sum(1 for c in case_results if c["manual_review_required"])
    latencies = [c["latency_ms"] for c in case_results]

    field_accuracy: Dict[str, float] = {}
    for f in FIELDS:
        hits = sum(c["per_field_hits"][f] for c in case_results)
        field_accuracy[f] = round((hits / total_rows) * 100.0, 2) if total_rows else 0.0

    by_category_raw: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for c in case_results:
        by_category_raw[c["style"]].append(c)

    by_category: Dict[str, Any] = {}
    for style, items in sorted(by_category_raw.items()):
        tf = sum(i["total_fields"] for i in items)
        mf = sum(i["matched_fields"] for i in items)
        tr = sum(i["expected_rows"] for i in items)
        cr = sum(i["complete_row_hits"] for i in items)
        by_category[style] = {
            "cases": len(items),
            "field_accuracy_pct": round((mf / tf) * 100.0, 2) if tf else 0.0,
            "complete_row_accuracy_pct": round((cr / tr) * 100.0, 2) if tr else 0.0,
            "missed_records": sum(i["missed_records"] for i in items),
            "invented_records": sum(i["invented_records"] for i in items),
            "invalid_accepted_count": sum(1 for i in items if i["invalid_incorrectly_accepted"]),
        }

    return {
        "cases_evaluated": len(case_results),
        "expected_rows_total": total_rows,
        "field_level_exact_match_pct": round((matched_fields / total_fields) * 100.0, 2) if total_fields else 0.0,
        "complete_row_exact_match_pct": round((complete_rows / total_rows) * 100.0, 2) if total_rows else 0.0,
        "per_field_accuracy_pct": field_accuracy,
        "missed_records": missed,
        "invented_records": invented,
        "invalid_incorrectly_accepted_count": invalid_accepted,
        "manual_review_cases": manual_reviews,
        "manual_review_rate_pct": round((manual_reviews / len(case_results)) * 100.0, 2) if case_results else 0.0,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "max_latency_ms": round(max(latencies), 2) if latencies else 0.0,
        "by_category": by_category,
        "cases": case_results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate MedRelay OCR fixtures deterministically.")
    parser.add_argument("--fixtures-dir", default="artifacts/ocr-fixtures")
    parser.add_argument("--modes", default="tesseract", help="Comma-separated modes: tesseract,gemini,auto")
    parser.add_argument("--max-gemini-cases", type=int, default=10)
    parser.add_argument("--max-auto-cases", type=int, default=5)
    parser.add_argument("--auto-indices", default="0,1,2,3,6", help="Comma-separated 0-based case indices for bounded auto mode")
    parser.add_argument("--output", default="artifacts/ocr_evaluation_report.json")
    args = parser.parse_args()

    fixtures_dir = (ROOT / args.fixtures_dir).resolve()
    gt_path = fixtures_dir / "ground_truth.json"
    if not gt_path.exists():
        print(f"Ground truth not found at {gt_path}", file=sys.stderr)
        return 1

    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    cases: List[Dict[str, Any]] = gt.get("cases", [])
    requested_modes = [m.strip().lower() for m in args.modes.split(",") if m.strip()]

    handwritten_dir = fixtures_dir / "handwritten"
    handwritten_files = (
        sorted(p.name for p in handwritten_dir.iterdir() if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))
        if handwritten_dir.is_dir()
        else []
    )

    report: Dict[str, Any] = {
        "fixtures_dir": str(fixtures_dir.relative_to(ROOT)),
        "synthetic_dataset_disclaimer": gt.get("description"),
        "handwritten_photos_supplied": len(handwritten_files) > 0,
        "handwritten_photo_files": handwritten_files,
        "gemini_configured": has_gemini_api_key(),
        "gemini_model": settings.gemini_model,
        "modes": {},
    }

    with SessionLocal() as db:
        for mode in requested_modes:
            if mode == "gemini" and not has_gemini_api_key():
                report["modes"][mode] = {"skipped": True, "reason": "MEDRELAY_GEMINI_API_KEY not configured"}
                continue

            if mode == "gemini":
                mode_cases = cases[: args.max_gemini_cases]
            elif mode == "auto":
                idx_set = {int(x.strip()) for x in args.auto_indices.split(",") if x.strip().isdigit()}
                mode_cases = [c for i, c in enumerate(cases) if i in idx_set][: args.max_auto_cases]
            else:
                mode_cases = cases
            scored_list: List[Dict[str, Any]] = []
            for idx, case in enumerate(mode_cases):
                img_path = fixtures_dir / case["file"]
                content = img_path.read_bytes()
                t0 = time.perf_counter()
                res = extract_document_preview(
                    db,
                    filename=img_path.name,
                    content=content,
                    ocr_mode=mode,
                    session_key=f"eval_ocr_{mode}",
                )
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                scored = _score_case(case, res)
                scored["latency_ms"] = latency_ms
                scored_list.append(scored)
                _STAGED_IMPORTS.clear()
                if mode in ("gemini", "auto") and idx < len(mode_cases) - 1:
                    time.sleep(3.5)

            report["modes"][mode] = _aggregate_mode(scored_list)

    report["gemini_budget_snapshot"] = gemini_budget.status()
    out_path = (ROOT / args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    summary = {
        mode: (
            {"skipped": True, "reason": data["reason"]}
            if data.get("skipped")
            else {
                "cases": data["cases_evaluated"],
                "field_accuracy_pct": data["field_level_exact_match_pct"],
                "complete_row_accuracy_pct": data["complete_row_exact_match_pct"],
                "missed": data["missed_records"],
                "invented": data["invented_records"],
                "invalid_accepted": data["invalid_incorrectly_accepted_count"],
                "manual_review_rate_pct": data["manual_review_rate_pct"],
                "avg_latency_ms": data["avg_latency_ms"],
            }
        )
        for mode, data in report["modes"].items()
    }
    print(json.dumps({"output": str(out_path.relative_to(ROOT)), "handwritten_supplied": report["handwritten_photos_supplied"], "summary": summary}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
