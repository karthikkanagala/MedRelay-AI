from __future__ import annotations

import datetime as dt

IST_TZ = dt.timezone(dt.timedelta(hours=5, minutes=30), name="IST")


def format_inr(amount: float) -> str:
    """Format number in Indian Rupee grouping (e.g., ₹1,50,000.00)."""
    neg = amount < 0
    val = abs(amount)
    whole = int(val)
    frac = f"{val - whole:.2f}"[1:]  # .XX
    s = str(whole)
    if len(s) <= 3:
        grouped = s
    else:
        last3 = s[-3:]
        rest = s[:-3]
        parts = []
        while len(rest) > 2:
            parts.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            parts.append(rest)
        grouped = ",".join(reversed(parts)) + "," + last3
    return f"{'-' if neg else ''}₹{grouped}{frac}"


def format_date_ddmmyyyy(d: dt.date | str | None) -> str:
    if d is None:
        return "—"
    if isinstance(d, str):
        d = dt.date.fromisoformat(d[:10])
    return d.strftime("%d/%m/%Y")


def now_ist_iso() -> str:
    return dt.datetime.now(IST_TZ).strftime("%d/%m/%Y %H:%M IST")
