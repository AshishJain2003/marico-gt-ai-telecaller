"""Per-call order engine: cart, validation, state machine, confirmation gate.

The LLM can only change the order through these methods. Every rule that matters commercially
(stock, units, prices, read-back, explicit confirmation, offer limits) is enforced here.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field, asdict
from datetime import datetime

from app.config import settings
from app.db import tx
from app.domain.features import line_is_anomalous
from app.domain.inventory import Inventory
from app.domain.quantity import normalize
from app.domain.recommender import Recommender
from app.domain.records import Records
from app.domain.repo import Repo

NEGATION_MARKERS = [
    "nahi", "nahin", "nai", "mat", "ruko", "ruk", "rukiye", "rukie", "wait", "no", "not", "dont", "don't",
    "change", "badlo", "badal", "cancel", "galat", "hold", "stop",
    "नहीं", "नही", "मत", "रुको", "रुकिए", "बदलो", "कैंसल", "गलत",
    "வேண்டாம்", "இல்லை", "நில்லுங்கள்", "వద్దు", "కాదు", "ఆగండి", "ಬೇಡ", "ಇಲ್ಲ", "വേണ്ട", "ഇല്ല",
    "नको", "नाही", "না", "ନା", "નહીં", "ના",
]
NEGATION_SAFE_PHRASES = ["koi baat nahi", "koi problem nahi", "problem nahi", "dikkat nahi", "no problem",
                         "no issue", "koi dikkat nahi", "कोई बात नहीं", "कोई दिक्कत नहीं", "why not"]


class EngineError(Exception):
    def __init__(self, code: str, hint: str, **data):
        super().__init__(code)
        self.code, self.hint, self.data = code, hint, data


@dataclass
class Line:
    sku_id: str
    qty: int
    source: str
    requested_text: str
    unit_conversion: str | None = None
    capped_from: int | None = None


@dataclass
class CallFlags:
    verified: bool = False
    speaker_role: str | None = None
    wrong_person: bool = False
    complaint_logged: bool = False
    escalated: bool = False
    callback_created: bool = False
    dnc_set: bool = False
    declined_order: bool = False


def _norm_text(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\[[^\]]*\]", " ", s)  # strip [stt ...] tags
    s = re.sub(r"[^\w\sऀ-෿]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


class OrderEngine:
    def __init__(self, conn: sqlite3.Connection, repo: Repo, inv: Inventory, rec: Recommender, records: Records,
                 call_id: str, retailer_id: str, now: datetime):
        self.conn, self.repo, self.inv, self.rec, self.records = conn, repo, inv, rec, records
        self.call_id, self.retailer_id, self.now = call_id, retailer_id, now
        self.retailer = repo.retailers[retailer_id]
        self.distributor_id = self.retailer.distributor_id
        self.lines: dict[str, Line] = {}
        self.status = "DRAFT"
        self.readback_version = 0
        self.readback_turn_idx: int | None = None
        self.user_turn_idx = 0
        self.last_user_text = ""
        self.last_user_conf: float | None = None
        self.flags = CallFlags()
        self.pending_shortfall: dict[str, int] = {}
        self.offers: dict[str, str] = {}  # sku -> kind
        self.oos_logged: set[str] = set()
        self.order_id: str | None = None
        self.ended = False

    # ---------------- turn tracking ----------------
    def on_user_turn(self, text: str, stt_conf: float | None) -> None:
        self.user_turn_idx += 1
        self.last_user_text = text
        self.last_user_conf = stt_conf
        self.inv.refresh(self.call_id)

    # ---------------- helpers ----------------
    def _require_verified(self):
        if not self.flags.verified:
            raise EngineError("NOT_VERIFIED", "Confirm you are speaking with the shop owner or authorised staff first "
                                              "(verify_identity). Do not share any order history before that.")

    def _require_confidence(self):
        if self.last_user_conf is not None and self.last_user_conf < settings.LOW_CONF_THRESHOLD:
            raise EngineError("LOW_CONFIDENCE_CONFIRM_FIRST",
                              "The last utterance was unclear. Politely ask the retailer to repeat the product and "
                              "quantity before changing the order.")

    def _product(self, sku_id: str):
        p = self.repo.products.get(sku_id)
        if not p:
            raise EngineError("UNKNOWN_SKU", "Use search_products to find the correct sku_id.")
        return p

    def _reopen_if_needed(self):
        if self.status == "CONFIRMED":
            # Undo the committed stock and return to holds; a fresh read-back + confirmation is required.
            with tx(self.conn):
                self.conn.execute("UPDATE inventory_holds SET status='released' WHERE call_id=? AND status='committed'",
                                  (self.call_id,))
                self.conn.execute("UPDATE orders SET status='REOPENED' WHERE order_id=?", (self.order_id,))
            for l in self.lines.values():
                self.inv.set_hold(self.call_id, self.distributor_id, l.sku_id, l.qty)
        if self.status in ("READ_BACK", "CONFIRMED"):
            self.status = "DRAFT"
            self.readback_turn_idx = None

    def cart_view(self) -> dict:
        lines = []
        for i, l in enumerate(self.lines.values(), 1):
            p = self.repo.products[l.sku_id]
            lines.append({"line_no": i, "sku_id": l.sku_id, "product": p.display, "qty": l.qty,
                          "unit": p.selling_unit, "unit_price_inr": p.billing_price_inr,
                          "line_value_inr": l.qty * p.billing_price_inr, "source": l.source})
        return {"status": self.status, "readback_version": self.readback_version if self.status != "DRAFT" else None,
                "lines": lines, "total_inr": sum(x["line_value_inr"] for x in lines)}

    def _check_stock(self, p, units: int, requested_text: str) -> None:
        avail = self.inv.live_available(self.distributor_id, p.sku_id, exclude_call=self.call_id)
        if avail <= 0:
            if p.sku_id not in self.oos_logged:
                self.oos_logged.add(p.sku_id)
                self.records.lost_demand(self.call_id, self.retailer_id, self.distributor_id, p.sku_id, units, 0, "oos")
            subs = self.rec.substitutes(self.distributor_id, p.sku_id, call_id=self.call_id)
            raise EngineError("OUT_OF_STOCK", f"{p.display} is out of stock at the distributor. Say so and offer at most "
                                              "one in-stock alternative without pressure (record_offer kind=substitute).",
                              substitutes=subs)
        if units > avail:
            self.pending_shortfall[p.sku_id] = max(units, self.pending_shortfall.get(p.sku_id, 0))
            raise EngineError("STOCK_LIMIT", f"Only {avail} units of {p.display} are available. Tell the retailer and "
                                             f"ask if {avail} is OK (do not accept more).", requested=units, available=avail)

    def _validate_qty(self, p, quantity, unit, pieces_per_box, pack_confirmed, large_qty_confirmed, source):
        q = normalize(p, quantity, unit, pieces_per_box)
        if not q.ok:
            raise EngineError(q.error_code, q.hint)
        if unit in ("litre", "ml", "kg", "g") and not pack_confirmed:
            siblings = [s for s in self.repo.products.values()
                        if s.product_name == p.product_name and s.sku_id != p.sku_id and s.pack_unit == p.pack_unit]
            options = []
            for s in [p] + siblings:
                qs = normalize(s, quantity, unit, 0)
                if qs.ok:
                    options.append({"sku_id": s.sku_id, "pack": s.pack_size, "units": qs.units,
                                    "value_inr": qs.units * s.billing_price_inr})
            if len(options) > 1:
                raise EngineError("NEEDS_PACK_CLARIFICATION",
                                  f"{quantity:g} {unit} can be supplied in different packs. Ask which pack the retailer wants "
                                  "(mention the values), then call again with pack_confirmed=true.", options=options)
        h = self.repo.history_line(self.retailer_id, p.sku_id)
        starter = None if h else self.rec.starter_qty(self.retailer_id, p.sku_id)
        if not large_qty_confirmed and line_is_anomalous(q.units, h.last_qty if h else None,
                                                         h.avg_monthly_qty if h else None, starter):
            raise EngineError("CONFIRM_LARGE_QTY", f"{q.units} units is unusually high for this shop. Repeat the number "
                                                   "back to confirm, then call again with large_qty_confirmed=true.",
                              units=q.units, last_qty=h.last_qty if h else None)
        return q

    # ---------------- cart operations ----------------
    def add_item(self, sku_id: str, quantity: float, unit: str, pieces_per_box: int, requested_text: str,
                 source: str, pack_confirmed: bool, large_qty_confirmed: bool) -> dict:
        self._require_verified()
        self._require_confidence()
        p = self._product(sku_id)
        if sku_id in self.lines:
            raise EngineError("LINE_EXISTS", f"{p.display} is already in the order with qty {self.lines[sku_id].qty}. "
                                             "Use update_item with the new TOTAL quantity, or ask if they meant extra.",
                              current_qty=self.lines[sku_id].qty)
        q = self._validate_qty(p, quantity, unit, pieces_per_box, pack_confirmed, large_qty_confirmed, source)
        self._check_stock(p, q.units, requested_text)
        self._reopen_if_needed()
        self.inv.set_hold(self.call_id, self.distributor_id, sku_id, q.units)
        capped_from = self.pending_shortfall.pop(sku_id, None)
        if capped_from and capped_from > q.units:
            self.records.lost_demand(self.call_id, self.retailer_id, self.distributor_id, sku_id, capped_from, q.units,
                                     "stock_limit")
        else:
            capped_from = None
        self.lines[sku_id] = Line(sku_id, q.units, source, requested_text, q.conversion, capped_from)
        if sku_id in self.offers:
            self.conn.execute("UPDATE offers SET accepted=1 WHERE call_id=? AND sku_id=?", (self.call_id, sku_id))
        return self.cart_view()

    def update_item(self, sku_id: str, quantity: float, unit: str, pieces_per_box: int, requested_text: str,
                    pack_confirmed: bool, large_qty_confirmed: bool) -> dict:
        self._require_verified()
        self._require_confidence()
        p = self._product(sku_id)
        if quantity == 0:
            return self.remove_item(sku_id)
        if sku_id not in self.lines:
            return self.add_item(sku_id, quantity, unit, pieces_per_box, requested_text, "requested",
                                 pack_confirmed, large_qty_confirmed)
        q = self._validate_qty(p, quantity, unit, pieces_per_box, pack_confirmed, large_qty_confirmed, "requested")
        self._check_stock(p, q.units, requested_text)
        self._reopen_if_needed()
        self.inv.set_hold(self.call_id, self.distributor_id, sku_id, q.units)
        old = self.lines[sku_id]
        capped_from = self.pending_shortfall.pop(sku_id, None)
        if capped_from and capped_from > q.units:
            self.records.lost_demand(self.call_id, self.retailer_id, self.distributor_id, sku_id, capped_from, q.units,
                                     "stock_limit")
        else:
            capped_from = old.capped_from
        self.lines[sku_id] = Line(sku_id, q.units, old.source, requested_text, q.conversion, capped_from)
        return self.cart_view()

    def remove_item(self, sku_id: str) -> dict:
        self._require_verified()
        if sku_id not in self.lines:
            raise EngineError("UNKNOWN_SKU", "That product is not in the order.")
        self._reopen_if_needed()
        self.inv.set_hold(self.call_id, self.distributor_id, sku_id, 0)
        del self.lines[sku_id]
        return self.cart_view()

    # ---------------- offers ----------------
    def record_offer(self, sku_id: str, kind: str) -> dict:
        self._require_verified()
        p = self._product(sku_id)
        if sku_id in self.offers or sku_id in self.lines:
            raise EngineError("OFFER_NOT_ALLOWED", "Already offered or already in the order. Do not repeat.")
        if kind in ("cross_sell", "trade_up"):
            if not any(l.source in ("requested", "recommended") for l in self.lines.values()):
                raise EngineError("OFFER_NOT_ALLOWED", "Capture the retailer's main replenishment items first.")
            if self.flags.complaint_logged or self.flags.escalated or self.flags.declined_order:
                raise EngineError("OFFER_NOT_ALLOWED", "Not appropriate in this call (complaint/escalation/decline). Skip it.")
            if kind in self.offers.values():
                raise EngineError("OFFER_NOT_ALLOWED", f"Only one {kind.replace('_', '-')} offer per call. Do not pitch more.")
            if kind == "cross_sell" and sku_id in self.repo.owned_skus(self.retailer_id):
                raise EngineError("OFFER_NOT_ALLOWED", "Retailer already buys this; it is not a cross-sell.")
        starter = self.rec.starter_qty(self.retailer_id, sku_id)
        avail = self.inv.live_available(self.distributor_id, sku_id, exclude_call=self.call_id)
        if avail < (1 if kind == "substitute" else starter):
            raise EngineError("OFFER_NOT_ALLOWED", "Not enough stock to offer this product.")
        self.offers[sku_id] = kind
        self.conn.execute("INSERT INTO offers (call_id, sku_id, kind, accepted, ts) VALUES (?,?,?,NULL,?)",
                          (self.call_id, sku_id, kind, datetime.now().isoformat()))
        return {"allowed": True, "sku_id": sku_id, "product": p.display, "unit_price_inr": p.billing_price_inr,
                "mrp_inr": p.mrp_inr, "retailer_margin_inr_per_unit": p.margin_inr,
                "suggested_starter_qty": min(starter, avail), "available": avail,
                "guidance": "Make ONE short, relevant suggestion. If they say no, accept it and move on."}

    # ---------------- read-back & confirm ----------------
    def read_back(self) -> dict:
        self._require_verified()
        if not self.lines:
            raise EngineError("EMPTY_CART", "There is nothing in the order to read back.")
        self.readback_version += 1
        self.status = "READ_BACK"
        self.readback_turn_idx = self.user_turn_idx
        view = self.cart_view()
        view["instruction"] = ("Speak EVERY line (quantity + product + pack) and the total exactly as given, then ask "
                               "for explicit confirmation. Pass the retailer's exact reply to confirm_order.")
        return view

    def _is_negative(self, text: str) -> bool:
        t = _norm_text(text)
        for safe in NEGATION_SAFE_PHRASES:
            t = t.replace(safe, " ")
        tokens = set(t.split())
        return any((m in tokens) if " " not in m else (m in t) for m in NEGATION_MARKERS)

    def confirm_order(self, readback_version: int, retailer_utterance: str) -> dict:
        self._require_verified()
        if self.status == "CONFIRMED":
            return {"order_id": self.order_id, "total_inr": self.cart_view()["total_inr"], "already_confirmed": True}
        if self.status != "READ_BACK":
            raise EngineError("READBACK_REQUIRED", "The order changed or was never read back. Call read_back and read "
                                                   "the full order to the retailer first.")
        if readback_version != self.readback_version:
            raise EngineError("STALE_READBACK", f"Use the latest read-back version ({self.readback_version}).")
        if self.readback_turn_idx is None or self.user_turn_idx <= self.readback_turn_idx:
            raise EngineError("NO_USER_REPLY_AFTER_READBACK", "Wait for the retailer to reply to the read-back.")
        u, last = _norm_text(retailer_utterance), _norm_text(self.last_user_text)
        if not u or u not in last:
            raise EngineError("UTTERANCE_MISMATCH", "Pass the retailer's latest words exactly as heard.")
        if self._is_negative(self.last_user_text):
            raise EngineError("UTTERANCE_NOT_AFFIRMATIVE", "The reply is not a clear yes. Ask what they would like to "
                                                           "change, or ask again for a clear confirmation.")
        bad = self.inv.holds_valid(self.call_id, {s: l.qty for s, l in self.lines.items()}, self.distributor_id)
        if bad:
            self.status = "DRAFT"
            raise EngineError("STOCK_LIMIT", "Stock changed during the call for: " + ", ".join(bad) +
                              ". Re-check with search_products and read back again.")
        view = self.cart_view()
        self.order_id = self.order_id or f"ORD-{settings.AS_OF_DATE.strftime('%Y%m%d')}-{self.retailer_id}-{self.call_id[-6:]}"
        ts = datetime.now().isoformat()
        with tx(self.conn):
            self.conn.execute("DELETE FROM order_lines WHERE order_id=?", (self.order_id,))
            self.conn.execute(
                "INSERT INTO orders (order_id, call_id, retailer_id, distributor_id, status, total_value_inr,"
                " readback_version, confirmed_at, confirmation_utterance, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(order_id) DO UPDATE SET status=excluded.status, total_value_inr=excluded.total_value_inr,"
                " readback_version=excluded.readback_version, confirmed_at=excluded.confirmed_at,"
                " confirmation_utterance=excluded.confirmation_utterance",
                (self.order_id, self.call_id, self.retailer_id, self.distributor_id, "CONFIRMED", view["total_inr"],
                 self.readback_version, ts, self.last_user_text, ts))
            for i, l in enumerate(self.lines.values(), 1):
                p = self.repo.products[l.sku_id]
                self.conn.execute("INSERT INTO order_lines VALUES (?,?,?,?,?,?,?,?,?,?)",
                                  (self.order_id, i, l.sku_id, l.qty, p.billing_price_inr, l.qty * p.billing_price_inr,
                                   l.source, l.requested_text, l.unit_conversion, l.capped_from))
            self.inv.commit(self.call_id, self.distributor_id, {s: l.qty for s, l in self.lines.items()})
        self.status = "CONFIRMED"
        return {"order_id": self.order_id, "total_inr": view["total_inr"], "lines": view["lines"],
                "next": "Thank the retailer, mention delivery by the distributor, then end_call(ORDER_CONFIRMED)."}

    # ---------------- end ----------------
    OUTCOME_REQUIREMENTS = {
        "ORDER_CONFIRMED": lambda s: s.status == "CONFIRMED",
        "CALLBACK_SCHEDULED": lambda s: s.flags.callback_created,
        "ESCALATED": lambda s: s.flags.escalated,
        "COMPLAINT_LOGGED": lambda s: s.flags.complaint_logged,
        "DNC_REQUESTED": lambda s: s.flags.dnc_set or s.flags.wrong_person,
        "WRONG_PERSON": lambda s: s.flags.wrong_person or not s.flags.verified,
    }

    def end_call(self, outcome: str, summary: str) -> dict:
        if self.ended:
            return {"ok": True, "already_ended": True}
        if self.status == "CONFIRMED" and outcome != "ORDER_CONFIRMED":
            raise EngineError("OUTCOME_INCONSISTENT", "An order was confirmed; use outcome ORDER_CONFIRMED "
                                                      "(complaints/callbacks are already recorded separately).")
        req = self.OUTCOME_REQUIREMENTS.get(outcome)
        if req and not req(self):
            raise EngineError("OUTCOME_INCONSISTENT", f"Outcome {outcome} does not match what happened in the call "
                                                      "(e.g. no order confirmed / no callback created).")
        result = {"ok": True, "outcome": outcome}
        if self.status == "CONFIRMED":
            self.status = "SUBMITTED"
            payload = self.order_record()
            self.conn.execute("UPDATE orders SET status='SUBMITTED' WHERE order_id=?", (self.order_id,))
            self.conn.execute("INSERT OR REPLACE INTO dms_outbox VALUES (?,?, 'pending', 0, NULL, NULL, ?)",
                              (self.order_id, json.dumps(payload), datetime.now().isoformat()))
            out = settings.OUTPUT_DIR / "orders"
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{self.order_id}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False))
            result["order_id"] = self.order_id
        elif self.lines:
            self.status = "ABANDONED"
            self.records.flag(self.call_id, self.retailer_id, "UNCONFIRMED_CART",
                              json.dumps({s: l.qty for s, l in self.lines.items()}))
        for sku, req_qty in self.pending_shortfall.items():
            if sku not in self.lines:
                self.records.lost_demand(self.call_id, self.retailer_id, self.distributor_id, sku, req_qty, 0,
                                         "stock_limit")
        self.inv.release_all(self.call_id)
        self.conn.execute("UPDATE offers SET accepted=0 WHERE call_id=? AND accepted IS NULL", (self.call_id,))
        self.ended = True
        return result

    # ---------------- structured record ----------------
    def order_record(self) -> dict:
        r = self.retailer
        lines = []
        for i, l in enumerate(self.lines.values(), 1):
            p = self.repo.products[l.sku_id]
            lines.append({"line_no": i, "sku_id": p.sku_id, "product_name": p.product_name, "pack_size": p.pack_size,
                          "qty_units": l.qty, "selling_unit": p.selling_unit, "unit_price_inr": p.billing_price_inr,
                          "line_value_inr": l.qty * p.billing_price_inr, "source": l.source,
                          "requested_text": l.requested_text, "capped_from": l.capped_from,
                          "unit_conversion": l.unit_conversion})
        related = {
            "lost_demand": [dict(x) for x in self.conn.execute(
                "SELECT sku_id, qty_requested, qty_fulfilled, reason FROM lost_demand WHERE call_id=?", (self.call_id,))],
            "callbacks": [dict(x) for x in self.conn.execute(
                "SELECT scheduled_for, reason FROM callbacks WHERE call_id=?", (self.call_id,))],
            "complaints": [dict(x) for x in self.conn.execute(
                "SELECT ticket_no, category, description FROM complaints WHERE call_id=?", (self.call_id,))],
            "insights": [dict(x) for x in self.conn.execute(
                "SELECT type, brand, detail FROM market_insights WHERE call_id=?", (self.call_id,))],
        }
        o = self.conn.execute("SELECT confirmed_at, confirmation_utterance, readback_version FROM orders WHERE order_id=?",
                              (self.order_id,)).fetchone()
        return {
            "schema_version": "1.0", "order_id": self.order_id, "call_id": self.call_id, "idempotency_key": self.call_id,
            "retailer_id": r.retailer_id, "retailer_name": r.name, "distributor_id": self.distributor_id,
            "created_at": datetime.now().isoformat(), "channel": "ai_telecall", "language": r.preferred_language,
            "lines": lines, "order_value_inr": sum(x["line_value_inr"] for x in lines),
            "price_basis": "distributor_billing_price",
            "confirmation": {"status": "CONFIRMED", "readback_version": o["readback_version"] if o else None,
                             "confirmed_at": o["confirmed_at"] if o else None,
                             "utterance": o["confirmation_utterance"] if o else None},
            "related": related,
        }

    def snapshot(self) -> dict:
        return {"cart": self.cart_view(), "flags": asdict(self.flags), "offers": self.offers,
                "order_id": self.order_id, "ended": self.ended}
