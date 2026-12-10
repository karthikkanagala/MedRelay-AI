from __future__ import annotations

import csv
import io
from typing import Any, Dict

from fpdf import FPDF

from backend.app.services.localization import format_date_ddmmyyyy, now_ist_iso


def _ascii_safe(text: str) -> str:
    return text.replace("₹", "INR ").replace("→", "->").replace("—", "-").encode("latin-1", "replace").decode("latin-1")


def build_impact_pdf_bytes(impact_payload: Dict[str, Any]) -> bytes:
    """F050 / F057: Generate a downloadable verified PDF report using fpdf2."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "MedRelay AI - Verified Supply Impact Report", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(
        0,
        6,
        _ascii_safe(
            f"Simulation Date: {format_date_ddmmyyyy(impact_payload.get('as_of_date'))} | Generated: {now_ist_iso()}"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.cell(
        0,
        6,
        _ascii_safe(
            f"Scope: {impact_payload.get('scope_medicine_id', 'M001')} | Horizon: {impact_payload.get('horizon_days', 30)} days"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(4)

    summary = impact_payload.get("impact_summary", {})
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Executive Impact Summary (Simulated)", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    rows = [
        ("Availability Index (Before -> After)", f"{summary.get('availability_index_before_pct')}% -> {summary.get('availability_index_after_pct')}%"),
        ("Unmet Medicine Units Reduced", str(summary.get("unmet_units_reduced"))),
        ("Stockout Facility-Medicine Days Prevented", str(summary.get("stockout_days_prevented"))),
        ("Medicine Units Rescued Before Expiry", str(summary.get("medicine_units_rescued"))),
        ("Cost of Inaction (Expiry Loss)", f"INR {summary.get('cost_of_inaction_expiry_inr')}"),
        ("Combined Strategy Total Cost", f"INR {summary.get('combined_total_cost_inr')}"),
        ("Network Resilience Score", str(summary.get("network_resilience_score", "N/A"))),
        ("Donor Safety Violations", str(summary.get("donor_safety_violations", 0))),
    ]
    for label, val in rows:
        pdf.cell(95, 7, _ascii_safe(label), border=1)
        pdf.cell(0, 7, _ascii_safe(val), border=1, new_x="LMARGIN", new_y="NEXT")

    pdf.ln(5)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Baseline & Policy Comparison", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 9)
    headers = ["Strategy", "Fulfilment %", "Unmet u", "Stockout d", "Expired u", "Total Cost (INR)"]
    widths = [42, 26, 24, 24, 24, 45]
    for h, w in zip(headers, widths, strict=True):
        pdf.cell(w, 7, h, border=1)
    pdf.ln()

    pdf.set_font("Helvetica", "", 9)
    for name, st in (impact_payload.get("strategies") or {}).items():
        vals = [
            name,
            f"{st.get('demand_fulfilment_rate_pct')}%",
            str(st.get("unmet_medicine_units")),
            str(st.get("stockout_facility_medicine_days")),
            str(st.get("expired_medicine_units")),
            str(st.get("total_cost_inr")),
        ]
        for v, w in zip(vals, widths, strict=True):
            pdf.cell(w, 6, _ascii_safe(v), border=1)
        pdf.ln()

    pdf.ln(5)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(0, 5, _ascii_safe(summary.get("disclaimer", "Simulated metrics only.")))
    return bytes(pdf.output())


def _csv_safe_cell(val: Any) -> Any:
    """Neutralize spreadsheet formula-injection prefixes on untrusted string cells."""
    if val is None or isinstance(val, (int, float, bool)):
        return val
    s = str(val)
    if s and s[0] in ("=", "+", "@", "\t", "\r"):
        return "'" + s
    if s.startswith("-"):
        try:
            float(s)
        except ValueError:
            return "'" + s
    return s


def build_impact_csv_bytes(impact_payload: Dict[str, Any]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["strategy", "demand_fulfilment_rate_pct", "unmet_medicine_units", "stockout_facility_medicine_days", "expired_medicine_units", "medicine_units_rescued", "procurement_cost_inr", "transportation_cost_inr", "expiry_loss_inr", "total_cost_inr", "donor_safety_violations"])
    for name, st in (impact_payload.get("strategies") or {}).items():
        w.writerow([
            _csv_safe_cell(name),
            _csv_safe_cell(st.get("demand_fulfilment_rate_pct")),
            _csv_safe_cell(st.get("unmet_medicine_units")),
            _csv_safe_cell(st.get("stockout_facility_medicine_days")),
            _csv_safe_cell(st.get("expired_medicine_units")),
            _csv_safe_cell(st.get("medicine_units_rescued")),
            _csv_safe_cell(st.get("procurement_cost_inr")),
            _csv_safe_cell(st.get("transportation_cost_inr")),
            _csv_safe_cell(st.get("expiry_loss_inr")),
            _csv_safe_cell(st.get("total_cost_inr")),
            _csv_safe_cell(st.get("donor_safety_violations")),
        ])
    return buf.getvalue().encode("utf-8")
