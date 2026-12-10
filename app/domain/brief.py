"""Pre-call 'Next Best Order' brief."""
from __future__ import annotations

from dataclasses import asdict

from app.config import settings
from app.db import rows
from app.domain.recommender import Recommender
from app.domain.repo import Repo


def _stock_text(status: str, avail: int) -> str:
    return {"out_of_stock": "out of stock", "low": f"low ({avail} left)"}.get(status, "available")


def build_brief(repo: Repo, rec: Recommender, retailer_id: str, call_id: str | None = None,
                talk_track_size: int = 3) -> dict:
    r = repo.retailers[retailer_id]
    items = rec.replenishment(retailer_id, call_id=call_id)
    hist = repo.history.get(retailer_id, [])
    min_days = min(h.days_since_last_order for h in hist)

    def item_view(i):
        why = ("likely out of stock now" if i.on_hand_est == 0 else f"about {i.cover_days:.0f} days of stock left")
        why += f"; last ordered {i.days_since_last_order} days ago"
        d = {"sku_id": i.sku_id, "name": i.name, "last_qty": i.last_qty, "suggested_qty": i.rec_final,
             "stock": _stock_text(i.stock_status, i.available), "unit_price_inr": i.unit_price_inr, "why": why}
        if i.available == 0:
            d["substitutes"] = rec.substitutes(r.distributor_id, i.sku_id, call_id=call_id)
        elif i.rec_final < i.rec_qty:
            d["note"] = f"suggestion capped by distributor stock ({i.available})"
        return d

    talk = [item_view(i) for i in items if i.rec_final > 0][:talk_track_size]
    talk_ids = {t["sku_id"] for t in talk}
    others = [item_view(i) for i in items if i.sku_id not in talk_ids]
    xs = rec.cross_sell(retailer_id, call_id=call_id, limit=1)
    tu = rec.trade_ups(retailer_id, call_id=call_id)
    complaints = rows(repo.conn, "SELECT ticket_no, category, description FROM complaints"
                                 " WHERE retailer_id=? AND status='open'", (retailer_id,))
    cb = rows(repo.conn, "SELECT scheduled_for, reason FROM callbacks WHERE retailer_id=? AND status='open'"
                         " ORDER BY scheduled_for LIMIT 1", (retailer_id,))
    return {
        "retailer": {"id": r.retailer_id, "name": r.name, "city": r.city, "language": r.preferred_language,
                     "outlet_type": r.outlet_type, "segment": r.segment, "distributor_id": r.distributor_id},
        "as_of": settings.AS_OF_DATE.isoformat(),
        "days_since_last_order": min_days,
        "purchase_freq_days": r.purchase_freq_days,
        "talk_track": talk,
        "other_regular_items": others,
        "cross_sell": ({"sku_id": xs[0].sku_id, "name": xs[0].name, "starter_qty": xs[0].starter_qty,
                        "reason": xs[0].reason, "unit_price_inr": repo.products[xs[0].sku_id].billing_price_inr}
                       if xs else None),
        "trade_up": ({"from_sku": tu[0].from_sku, "to_sku": tu[0].to_sku, "name": tu[0].name,
                      "starter_qty": tu[0].starter_qty, "pitch": tu[0].pitch} if tu else None),
        "open_complaints": complaints,
        "pending_callback": cb[0] if cb else None,
        "notes": ["Mention at most the talk_track items proactively; others only if the retailer asks.",
                  "Never mention internal scores. Prices, stock and totals only from tool results."],
    }
