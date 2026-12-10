"""Pure business formulas. No I/O."""
from __future__ import annotations

import math
from dataclasses import dataclass


def rhu(x: float) -> int:
    """Round half up."""
    return int(math.floor(x + 0.5))


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


@dataclass(frozen=True)
class SkuForecast:
    sku_id: str
    run_rate_per_day: float
    on_hand_est: float
    cover_days: float
    sku_cycle_days: float
    horizon_days: float
    need: float
    rec_qty: int  # before stock capping


def sku_forecast(sku_id: str, last_qty: int, avg_monthly_qty: int, days_since: int, purchase_freq_days: int,
                 lead_days: int = 2, moq: int = 1, on_hand_override: float | None = None) -> SkuForecast:
    rr = avg_monthly_qty / 30.0
    on_hand = max(0.0, last_qty - rr * days_since) if on_hand_override is None else max(0.0, float(on_hand_override))
    cover = on_hand / rr if rr > 0 else float("inf")
    sku_cycle = clamp(30.0 * last_qty / avg_monthly_qty, 7, 45) if avg_monthly_qty > 0 else 30.0
    horizon = max(purchase_freq_days, sku_cycle) + lead_days
    need = rr * horizon - on_hand
    rec = 0 if need < 0.5 else max(moq, rhu(need))
    guard = math.ceil(1.5 * max(last_qty, avg_monthly_qty))
    rec = min(rec, guard)
    return SkuForecast(sku_id, rr, on_hand, cover, sku_cycle, horizon, need, rec)


def priority_score(overdue_ratio: float, value_pct: float, avail_share: float, has_opportunity: bool,
                   open_complaint: bool = False) -> float:
    s_due = min(overdue_ratio, 2.0) / 2.0
    score = 0.45 * s_due + 0.30 * value_pct + 0.20 * avail_share + 0.05 * (1.0 if has_opportunity else 0.0)
    if open_complaint:
        score += 0.10
    return score


def line_is_anomalous(qty: int, last_qty: int | None, avg_monthly_qty: int | None, starter_qty: int | None) -> bool:
    """Plan §7.2.6 - catches STT slips like fifteen/fifty.

    Floor of 20 units: for small-volume SKUs (e.g. last order 1-2), 3x alone would flag ordinary
    orders like 8 or 12; the gate exists for order-of-magnitude slips, not normal variation.
    """
    floor = 20
    if last_qty is not None and avg_monthly_qty is not None:
        return qty > max(3 * max(last_qty, avg_monthly_qty), floor)
    if starter_qty is not None:
        return qty > max(3 * max(starter_qty, 1), floor)
    return qty > 50
