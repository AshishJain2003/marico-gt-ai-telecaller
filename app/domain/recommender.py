"""Replenishment, cross-sell, trade-up and substitution."""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, asdict
from functools import cached_property

from app.config import settings
from app.domain.features import rhu, sku_forecast
from app.domain.inventory import Inventory
from app.domain.repo import Repo

HINT_MAP = {
    "Saffola Gold replenishment": {"P006", "P007"},
    "Parachute 200 ml to 500 ml trade-up": {"P001"},
    "Saffola Oats cross-sell": {"P009", "P010", "P011"},
    "Livon / Set Wet personal care cross-sell": {"P012", "P013", "P014", "P015"},
}
TRADE_UP_PAIRS = [("P002", "P001"), ("P017", "P018"), ("P006", "P007"), ("P013", "P012"), ("P009", "P010")]
CROSS_SELL_MIN_SCORE = 0.40


@dataclass
class ReplenishmentItem:
    sku_id: str
    name: str
    last_qty: int
    avg_monthly_qty: int
    days_since_last_order: int
    on_hand_est: float
    cover_days: float
    horizon_days: float
    rec_qty: int
    available: int
    rec_final: int
    unit_price_inr: int
    rec_value_inr: int
    stock_status: str


@dataclass
class CrossSellCandidate:
    sku_id: str
    name: str
    score: float
    affinity: float
    peer_share: float
    brand_match: bool
    label_hint: bool
    starter_qty: int
    available: int
    reason: str


@dataclass
class TradeUp:
    from_sku: str
    to_sku: str
    name: str
    available: int
    starter_qty: int
    margin_from_inr: int
    margin_to_inr: int
    pitch: str


class Recommender:
    def __init__(self, repo: Repo, inventory: Inventory):
        self.repo = repo
        self.inv = inventory

    # ---------- replenishment ----------
    def replenishment(self, retailer_id: str, call_id: str | None = None,
                      on_hand_overrides: dict[str, float] | None = None) -> list[ReplenishmentItem]:
        r = self.repo.retailers[retailer_id]
        items = []
        for h in self.repo.history.get(retailer_id, []):
            p = self.repo.products[h.sku_id]
            f = sku_forecast(h.sku_id, h.last_qty, h.avg_monthly_qty, h.days_since_last_order, r.purchase_freq_days,
                             settings.LEAD_TIME_DAYS, p.moq_units, (on_hand_overrides or {}).get(h.sku_id))
            avail = self.inv.live_available(r.distributor_id, h.sku_id, exclude_call=call_id)
            final = min(f.rec_qty, avail)
            items.append(ReplenishmentItem(
                h.sku_id, p.display, h.last_qty, h.avg_monthly_qty, h.days_since_last_order, round(f.on_hand_est, 2),
                round(f.cover_days, 2), round(f.horizon_days, 2), f.rec_qty, avail, final, p.billing_price_inr,
                final * p.billing_price_inr, self.inv.status_label(avail)))
        items.sort(key=lambda i: (i.cover_days, -i.rec_value_inr))
        return items

    # ---------- cross-sell ----------
    @cached_property
    def _baskets(self) -> dict[str, set[str]]:
        return {rid: {h.sku_id for h in hs} for rid, hs in self.repo.history.items()}

    @cached_property
    def _lift(self) -> dict[tuple[str, str], float]:
        b = self._baskets
        n = len(b)
        skus = list(self.repo.products)
        p = {c: sum(c in s for s in b.values()) / n for c in skus}
        lift = {}
        for a in skus:
            with_a = [s for s in b.values() if a in s]
            for c in skus:
                if a == c or not with_a or p[c] == 0:
                    continue
                lift[(a, c)] = (sum(c in s for s in with_a) / len(with_a)) / p[c]
        return lift

    def starter_qty(self, retailer_id: str, sku_id: str) -> int:
        seg = self.repo.retailers[retailer_id].segment
        vals = [h.avg_monthly_qty for rid, hs in self.repo.history.items()
                if self.repo.retailers[rid].segment == seg for h in hs if h.sku_id == sku_id]
        med = statistics.median(vals) if vals else 2
        return max(1, rhu(0.5 * med))

    def cross_sell(self, retailer_id: str, call_id: str | None = None, limit: int = 3) -> list[CrossSellCandidate]:
        r = self.repo.retailers[retailer_id]
        own = self._baskets.get(retailer_id, set())
        cands = [c for c in self.repo.products if c not in own]
        if not cands or not own:
            return []
        aff = {c: max(self._lift.get((a, c), 0.0) for a in own) for c in cands}
        max_aff = max(aff.values()) or 1.0
        peers = [rid for rid, rr in self.repo.retailers.items() if rid != retailer_id and rr.outlet_type == r.outlet_type]
        hint = HINT_MAP.get(r.cross_sell_label, set())
        out = []
        for c in cands:
            p = self.repo.products[c]
            starter = self.starter_qty(retailer_id, c)
            avail = self.inv.live_available(r.distributor_id, c, exclude_call=call_id)
            if avail < starter:
                continue
            peer = sum(c in self._baskets.get(i, set()) for i in peers) / len(peers) if peers else 0.0
            brand = p.brand in r.preferred_brands
            score = 0.35 * aff[c] / max_aff + 0.30 * peer + 0.20 * brand + 0.15 * (c in hint)
            reason = (f"{peer:.0%} of similar {r.outlet_type.lower()}s stock it" if peer >= 0.4
                      else "often bought with products you already stock")
            out.append(CrossSellCandidate(c, p.display, round(score, 3), round(aff[c] / max_aff, 3), round(peer, 3),
                                          brand, c in hint, starter, avail, reason))
        out.sort(key=lambda x: -x.score)
        return [o for o in out if o.score >= CROSS_SELL_MIN_SCORE][:limit]

    # ---------- trade-up ----------
    def trade_ups(self, retailer_id: str, call_id: str | None = None) -> list[TradeUp]:
        r = self.repo.retailers[retailer_id]
        own = self._baskets.get(retailer_id, set())
        out = []
        for a, b in TRADE_UP_PAIRS:
            if a not in own or b in own:
                continue
            if (a, b) == ("P006", "P007"):
                h = self.repo.history_line(retailer_id, "P006")
                if not h or h.avg_monthly_qty < 5:
                    continue
            avail = self.inv.live_available(r.distributor_id, b, exclude_call=call_id)
            starter = max(1, min(self.starter_qty(retailer_id, b), 3))
            if avail < starter:
                continue
            pa, pb = self.repo.products[a], self.repo.products[b]
            out.append(TradeUp(a, b, pb.display, avail, starter, pa.margin_inr, pb.margin_inr,
                               f"{pb.display} earns you INR {pb.margin_inr} per unit vs INR {pa.margin_inr} on {pa.display}"))
        return out

    # ---------- substitution ----------
    def substitutes(self, distributor_id: str, sku_id: str, call_id: str | None = None, limit: int = 2) -> list[dict]:
        s = self.repo.products[sku_id]
        out = []
        for c, p in self.repo.products.items():
            if c == sku_id or p.category != s.category or p.pack_unit != s.pack_unit:
                continue
            avail = self.inv.live_available(distributor_id, c, exclude_call=call_id)
            if avail <= 0:
                continue
            if p.product_name == s.product_name:
                tier = 0
            elif p.brand == s.brand and p.pack_value == s.pack_value:
                tier = 1
            elif p.brand == s.brand:
                tier = 2
            else:
                tier = 3
            dist = abs(math.log(p.pack_value / s.pack_value))
            out.append((tier, dist, c, {"sku_id": c, "name": p.display, "available": avail,
                                        "unit_price_inr": p.billing_price_inr,
                                        "relation": ["same product, different pack", "same brand, same size",
                                                     "same brand", "other Marico brand"][tier]}))
        out.sort(key=lambda t: (t[0], t[1], t[2]))
        return [t[3] for t in out[:limit]]


def as_dict(obj) -> dict:
    return asdict(obj)
