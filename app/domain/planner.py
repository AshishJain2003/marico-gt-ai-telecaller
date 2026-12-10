"""When to call: eligibility, priority, slot assignment, retries."""
from __future__ import annotations

from dataclasses import dataclass, asdict, field
from datetime import datetime, time, timedelta

from app.config import settings
from app.db import rows
from app.domain.features import priority_score
from app.domain.recommender import Recommender
from app.domain.repo import Repo


@dataclass
class PlanEntry:
    retailer_id: str
    name: str
    city: str
    language: str
    window: str
    eligible: bool
    blocked_reason: str | None
    priority: float | None = None
    overdue_ratio: float | None = None
    value_pct: float | None = None
    avail_share: float | None = None
    has_opportunity: bool | None = None
    reasons: list[str] = field(default_factory=list)
    slot: str | None = None
    callback_at: str | None = None


def _pct_rank(values: dict[str, float]) -> dict[str, float]:
    """Average-rank percentile (matches pandas rank(pct=True))."""
    vs = sorted(values.values())
    n = len(vs)
    out = {}
    for k, v in values.items():
        less = sum(1 for x in vs if x < v)
        eq = sum(1 for x in vs if x == v)
        out[k] = (less + (eq + 1) / 2) / n
    return out


class Planner:
    def __init__(self, repo: Repo, rec: Recommender):
        self.repo = repo
        self.rec = rec

    def monthly_value(self, retailer_id: str) -> float:
        return sum(h.avg_monthly_qty * self.repo.products[h.sku_id].billing_price_inr
                   for h in self.repo.history.get(retailer_id, []))

    def score_all(self) -> list[PlanEntry]:
        values = _pct_rank({rid: self.monthly_value(rid) for rid in self.repo.retailers})
        open_complaints = {r["retailer_id"] for r in rows(self.repo.conn,
                           "SELECT DISTINCT retailer_id FROM complaints WHERE status='open'")}
        today = settings.AS_OF_DATE.isoformat()
        final_today = {r["retailer_id"] for r in rows(self.repo.conn,
                       "SELECT retailer_id FROM calls WHERE substr(started_at,1,10)=? AND outcome IS NOT NULL"
                       " AND outcome NOT IN ('NO_ANSWER','TECH_FAILURE')", (today,))}
        callbacks = {r["retailer_id"]: r["scheduled_for"] for r in rows(self.repo.conn,
                     "SELECT retailer_id, MIN(scheduled_for) scheduled_for FROM callbacks WHERE status='open'"
                     " GROUP BY retailer_id")}
        out = []
        for rid, r in self.repo.retailers.items():
            e = PlanEntry(rid, r.name, r.city, r.preferred_language, f"{r.window_start}-{r.window_end}", True, None)
            if self.repo.is_dnc(rid):
                e.eligible, e.blocked_reason = False, "Do-not-call flag"
            elif rid in final_today:
                e.eligible, e.blocked_reason = False, "Already called today"
            hist = self.repo.history.get(rid, [])
            min_days = min(h.days_since_last_order for h in hist)
            e.overdue_ratio = round(min_days / r.purchase_freq_days, 3)
            items = self.rec.replenishment(rid)
            unc = sum(i.rec_qty * i.unit_price_inr for i in items)
            fin = sum(i.rec_value_inr for i in items)
            e.avail_share = round(fin / unc, 3) if unc else 0.0
            e.value_pct = round(values[rid], 3)
            e.has_opportunity = bool(self.rec.cross_sell(rid, limit=1))
            e.priority = round(priority_score(e.overdue_ratio, values[rid], e.avail_share, e.has_opportunity,
                                              rid in open_complaints), 3)
            e.reasons = [f"last order {min_days}d ago vs {r.purchase_freq_days}d cycle"
                         + (" (overdue)" if e.overdue_ratio >= 1 else "")]
            oos = [i.name for i in items if i.available == 0]
            if oos:
                e.reasons.append("OOS at distributor: " + ", ".join(oos[:2]))
            if rid in open_complaints:
                e.reasons.append("open complaint follow-up")
            if rid in callbacks:
                e.callback_at = callbacks[rid]
                e.reasons.insert(0, f"callback requested for {callbacks[rid]}")
            if not e.eligible:
                e.priority = None
            out.append(e)
        out.sort(key=lambda e: (not e.eligible, -(e.priority or 0), e.retailer_id))
        return out

    def assign_slots(self, entries: list[PlanEntry], capacity_per_slot: int = 4, slot_minutes: int = 30) -> list[PlanEntry]:
        """Greedy: callbacks pinned first, then by priority into earliest in-window slot with capacity."""
        start = datetime.combine(settings.AS_OF_DATE, time.fromisoformat(settings.CALLING_HOURS_START))
        end = datetime.combine(settings.AS_OF_DATE, time.fromisoformat(settings.CALLING_HOURS_END))
        slots: dict[datetime, int] = {}
        t = start
        while t < end:
            slots[t] = 0
            t += timedelta(minutes=slot_minutes)

        def slot_of(dt: datetime) -> datetime:
            return max(s for s in slots if s <= dt) if dt >= start else start

        for e in entries:
            if e.eligible and e.callback_at:
                try:
                    dt = datetime.fromisoformat(e.callback_at).replace(tzinfo=None)
                except ValueError:
                    continue
                if dt.date() == settings.AS_OF_DATE and start <= dt < end:
                    s = slot_of(dt)
                    slots[s] += 1
                    e.slot = s.strftime("%H:%M") + " (callback)"
        for e in entries:
            if not e.eligible or e.slot:
                continue
            ws, we = e.window.split("-")
            w0 = datetime.combine(settings.AS_OF_DATE, time.fromisoformat(ws))
            w1 = datetime.combine(settings.AS_OF_DATE, time.fromisoformat(we))
            for s in sorted(slots):
                if w0 <= s < w1 and slots[s] < capacity_per_slot:
                    slots[s] += 1
                    e.slot = s.strftime("%H:%M")
                    break
            else:
                e.slot = "next day (window full)"
        return entries

    def plan(self, capacity_per_slot: int = 4) -> list[dict]:
        return [asdict(e) for e in self.assign_slots(self.score_all(), capacity_per_slot)]


def retry_time(last_attempt: datetime, attempts_today: int, window_end: time) -> datetime | None:
    """No-answer retry: +60 min inside window, max 3 attempts/day."""
    if attempts_today >= 3:
        return None
    nxt = last_attempt + timedelta(minutes=60)
    return nxt if nxt.time() < window_end else None
