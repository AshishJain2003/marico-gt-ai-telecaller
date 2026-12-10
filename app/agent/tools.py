"""Tool schemas (strict) and router.

Schemas avoid optional fields (strict mode): "not stated" is expressed as 0 / "" / false.
The list order and contents are static so the prompt-cache prefix stays byte-stable.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain.brief import build_brief
from app.domain.order_engine import EngineError, OrderEngine
from app.domain.quantity import UNIT_ENUM
from app.domain.resolver import ProductResolver

OUTCOMES = ["ORDER_CONFIRMED", "NO_ORDER_STOCKED_UP", "NO_ORDER_DECLINED", "CALLBACK_SCHEDULED", "ESCALATED",
            "COMPLAINT_LOGGED", "DNC_REQUESTED", "WRONG_PERSON", "TECH_FAILURE"]
ESC_REASONS = ["customer_request", "complaint_serious", "discount_or_scheme", "credit_terms",
               "repeated_misunderstanding", "unsupported_language", "abusive_or_angry", "legal_or_safety", "other"]
COMPLAINT_CATS = ["wrong_qty", "wrong_sku", "damaged", "delivery_delay", "quality", "billing", "other"]
SOURCES = ["requested", "recommended", "cross_sell", "trade_up", "substitute"]


def _schema(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required if required is not None else list(props),
            "additionalProperties": False}


S = {"type": "string"}
I = {"type": "integer"}
N = {"type": "number"}
B = {"type": "boolean"}


def _enum(vals):
    return {"type": "string", "enum": vals}


QTY_PROPS = {
    "sku_id": {**S, "description": "SKU id from search_products, e.g. P001"},
    "quantity": {**N, "description": "Number exactly as the retailer said it, converted to digits (pandrah -> 15). Never a guess."},
    "unit": {**_enum(UNIT_ENUM), "description": "Unit the retailer used. Use 'piece' if they gave a plain count."},
    "pieces_per_box": {**I, "description": "Only if the retailer explicitly stated how many pieces are in a box/carton; else 0."},
    "requested_text": {**S, "description": "The retailer's words for this item, verbatim."},
    "pack_confirmed": {**B, "description": "True only after the retailer chose the pack when ordering by litre/kg."},
    "large_qty_confirmed": {**B, "description": "True only after you repeated an unusually large quantity and the retailer confirmed it."},
}

TOOLS: list[dict] = [
    {"name": "verify_identity",
     "description": "Record who answered. Call as soon as the person confirms (or denies) they are the shop owner/authorised staff. Until verified, never mention order history or shop data.",
     "input_schema": _schema({"speaker_role": _enum(["owner", "authorised_staff", "wrong_person", "unknown"]), "note": S})},
    {"name": "get_retailer_brief",
     "description": "After verification: the retailer's context - recent orders, top items likely running low (talk_track) with suggested quantities already capped by distributor stock, one cross-sell and trade-up candidate, open complaints.",
     "input_schema": _schema({})},
    {"name": "search_products",
     "description": "Find Marico products from a phrase. Pass an English/Hinglish phrase of brand + variant + pack only (e.g. 'Parachute small bottle', 'Saffola Gold 5 litre'), never the order quantity. Returns RESOLVED / AMBIGUOUS (ask the clarify_hint question) / NOT_FOUND, with price and live stock per candidate.",
     "input_schema": _schema({"query": S})},
    {"name": "get_product_info",
     "description": "Price (distributor billing price), MRP, retailer margin, pack and live stock for one SKU, plus substitutes if low/out of stock. Use for price/pack/stock questions.",
     "input_schema": _schema({"sku_id": S})},
    {"name": "add_item",
     "description": "Add a NEW product line to the order. The engine converts units, checks stock and returns the cart or an error with a 'hint' you must follow.",
     "input_schema": _schema({**QTY_PROPS, "source": _enum(SOURCES)})},
    {"name": "update_item",
     "description": "Set the TOTAL quantity of a product already in the order (absolute, not incremental). quantity 0 removes it.",
     "input_schema": _schema(QTY_PROPS)},
    {"name": "remove_item", "description": "Remove a product line from the order.",
     "input_schema": _schema({"sku_id": S})},
    {"name": "record_offer",
     "description": "Call BEFORE suggesting a cross-sell, trade-up or substitute product. Returns allowed=true with pitch facts, or an error meaning do NOT make the suggestion.",
     "input_schema": _schema({"sku_id": S, "kind": _enum(["cross_sell", "trade_up", "substitute"])})},
    {"name": "read_back",
     "description": "Freeze the current order for confirmation. Returns every line and the total; speak all of it, then ask for explicit confirmation.",
     "input_schema": _schema({})},
    {"name": "confirm_order",
     "description": "Finalise after the retailer clearly agreed to the latest read-back. retailer_utterance = their exact latest words.",
     "input_schema": _schema({"readback_version": I, "retailer_utterance": S})},
    {"name": "schedule_callback",
     "description": "Book a callback at the time the retailer asked for. iso_datetime in IST with offset, e.g. 2026-11-20T17:30:00+05:30.",
     "input_schema": _schema({"iso_datetime": S, "reason": S, "requested_text": S})},
    {"name": "log_complaint",
     "description": "Record a complaint about a previous order/delivery/product. Returns a ticket number to read out.",
     "input_schema": _schema({"category": _enum(COMPLAINT_CATS), "description": S,
                              "related_sku_id": {**S, "description": "SKU id if known, else empty string"},
                              "severity": _enum(["low", "normal", "high"])})},
    {"name": "escalate_to_human",
     "description": "Hand over to a human sales representative (callback). Use immediately when the retailer asks for a person, for discount/scheme/credit requests, serious complaints, anger, or repeated misunderstanding.",
     "input_schema": _schema({"reason_code": _enum(ESC_REASONS), "summary": S, "urgency": _enum(["low", "normal", "high"])})},
    {"name": "set_dnc", "description": "The retailer asked not to be called again. Record it, apologise and end the call.",
     "input_schema": _schema({"requested_text": S})},
    {"name": "log_market_insight",
     "description": "Record useful market information the retailer mentioned (competitor promotion/price, demand signal).",
     "input_schema": _schema({"type": _enum(["competitor_promo", "competitor_price", "demand_signal", "other"]),
                              "brand": S, "detail": S})},
    {"name": "end_call",
     "description": "Close the call with the outcome that matches what happened. Say your closing line in the same turn.",
     "input_schema": _schema({"outcome": _enum(OUTCOMES), "summary": S})},
]
for t in TOOLS:
    t["strict"] = True
TOOL_NAMES = [t["name"] for t in TOOLS]


@dataclass
class ToolResult:
    ok: bool
    data: dict = field(default_factory=dict)
    error_code: str | None = None
    hint: str = ""
    latency_ms: int = 0

    def content(self) -> str:
        if self.ok:
            return json.dumps(self.data, ensure_ascii=False, default=str)
        return json.dumps({"error_code": self.error_code, "hint": self.hint, **self.data}, ensure_ascii=False, default=str)


# ---- Pydantic re-validation (defence in depth even with strict schemas) ----
class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VerifyIn(_M):
    speaker_role: Literal["owner", "authorised_staff", "wrong_person", "unknown"]
    note: str


class QtyIn(_M):
    sku_id: str
    quantity: float = Field(ge=0)
    unit: str
    pieces_per_box: int = Field(ge=0)
    requested_text: str
    pack_confirmed: bool
    large_qty_confirmed: bool


class AddIn(QtyIn):
    source: Literal["requested", "recommended", "cross_sell", "trade_up", "substitute"]


INPUT_MODELS: dict[str, type[BaseModel]] = {"verify_identity": VerifyIn, "add_item": AddIn, "update_item": QtyIn}


class ToolRouter:
    def __init__(self, engine: OrderEngine, resolver: ProductResolver, on_event: Callable[[str, dict], None] | None = None):
        self.e = engine
        self.resolver = resolver
        self.on_event = on_event or (lambda *_: None)
        self.seq = 0

    def execute(self, name: str, args: Any) -> ToolResult:
        t0 = time.perf_counter()
        try:
            if not isinstance(args, dict):
                raise EngineError("INVALID_INPUT", "Tool input must be an object.")
            if name in INPUT_MODELS:
                args = INPUT_MODELS[name](**args).model_dump()
            fn = getattr(self, f"_t_{name}", None)
            if fn is None:
                raise EngineError("UNKNOWN_TOOL", f"No tool named {name}.")
            res = ToolResult(True, fn(**args))
        except EngineError as ex:
            res = ToolResult(False, ex.data, ex.code, ex.hint)
        except ValidationError as ex:
            res = ToolResult(False, {}, "INVALID_INPUT", f"Invalid arguments: {ex.errors()[:2]}")
        except TypeError as ex:
            res = ToolResult(False, {}, "INVALID_INPUT", f"Invalid arguments: {ex}")
        res.latency_ms = int((time.perf_counter() - t0) * 1000)
        self._log(name, args, res)
        return res

    def _log(self, name: str, args: Any, res: ToolResult) -> None:
        self.seq += 1
        e = self.e
        e.conn.execute("INSERT INTO tool_events VALUES (?,?,?,?,?,?,?,?,?)",
                       (e.call_id, self.seq, e.user_turn_idx, name, json.dumps(args, ensure_ascii=False, default=str),
                        res.content(), int(res.ok), res.error_code, res.latency_ms))
        self.on_event("tool", {"seq": self.seq, "tool": name, "input": args, "ok": res.ok,
                               "error_code": res.error_code, "result": json.loads(res.content()),
                               "latency_ms": res.latency_ms})
        self.on_event("state", e.snapshot())

    # ---------------- handlers ----------------
    def _t_verify_identity(self, speaker_role: str, note: str) -> dict:
        f = self.e.flags
        f.speaker_role = speaker_role
        f.verified = speaker_role in ("owner", "authorised_staff")
        f.wrong_person = speaker_role == "wrong_person"
        self.e.conn.execute("UPDATE calls SET verified=?, speaker_role=? WHERE call_id=?",
                            (int(f.verified), speaker_role, self.e.call_id))
        if f.wrong_person:
            return {"verified": False, "instruction": "Do NOT share any shop or order details. Apologise; you may ask "
                                                      "when the owner is available (schedule_callback) or end_call(WRONG_PERSON)."}
        if not f.verified:
            return {"verified": False, "instruction": "Politely ask if you are speaking with the shop owner or staff who places orders."}
        return {"verified": True, "next": "Call get_retailer_brief."}

    def _t_get_retailer_brief(self) -> dict:
        self.e._require_verified()
        return build_brief(self.e.repo, self.e.rec, self.e.retailer_id, call_id=self.e.call_id)

    def _product_view(self, p) -> dict:
        avail = self.e.inv.live_available(self.e.distributor_id, p.sku_id, exclude_call=self.e.call_id)
        h = self.e.repo.history_line(self.e.retailer_id, p.sku_id)
        return {"sku_id": p.sku_id, "product": p.display, "unit_price_inr": p.billing_price_inr, "mrp_inr": p.mrp_inr,
                "selling_unit": p.selling_unit, "stock": self.e.inv.status_label(avail), "available": avail,
                "bought_before": bool(h), "last_qty": h.last_qty if h else None}

    def _t_search_products(self, query: str) -> dict:
        self.e._require_verified()
        r = self.resolver.resolve(query, self.e.retailer_id)
        out = {"status": r.status, "candidates": [self._product_view(p) for p in r.candidates]}
        if r.clarify_hint:
            out["clarify_hint"] = r.clarify_hint
        if r.assumption:
            out["assumption"] = r.assumption
        if r.status == "NOT_FOUND":
            out["instruction"] = "Say it is not in the Marico range you can supply; optionally log_market_insight."
        if r.status == "RESOLVED" and out["candidates"] and out["candidates"][0].get("available", 1) <= 0:
            p = r.candidates[0]
            if p.sku_id not in self.e.oos_logged:  # record lost demand even if the model never tries add_item
                self.e.oos_logged.add(p.sku_id)
                self.e.records.lost_demand(self.e.call_id, self.e.retailer_id, self.e.distributor_id, p.sku_id, 0, 0, "oos")
            out["instruction"] = ("Out of stock at the distributor. Say so honestly and offer at most one in-stock "
                                  "alternative (record_offer kind=substitute) without pressure.")
        return out

    def _t_get_product_info(self, sku_id: str) -> dict:
        self.e._require_verified()
        p = self.e._product(sku_id)
        v = self._product_view(p)
        v.update({"pack_size": p.pack_size, "category": p.category, "retailer_margin_inr_per_unit": p.margin_inr,
                  "price_note": "unit_price_inr is the distributor billing price; MRP is the consumer price."})
        if v["available"] <= 15:
            v["substitutes"] = self.e.rec.substitutes(self.e.distributor_id, sku_id, call_id=self.e.call_id)
        return v

    def _t_add_item(self, **kw) -> dict:
        return self.e.add_item(**kw)

    def _t_update_item(self, **kw) -> dict:
        return self.e.update_item(**kw)

    def _t_remove_item(self, sku_id: str) -> dict:
        return self.e.remove_item(sku_id)

    def _t_record_offer(self, sku_id: str, kind: str) -> dict:
        return self.e.record_offer(sku_id, kind)

    def _t_read_back(self) -> dict:
        return self.e.read_back()

    def _t_confirm_order(self, readback_version: int, retailer_utterance: str) -> dict:
        return self.e.confirm_order(readback_version, retailer_utterance)

    def _t_schedule_callback(self, iso_datetime: str, reason: str, requested_text: str) -> dict:
        ok, data = self.e.records.callback(self.e.call_id, self.e.retailer_id, iso_datetime, reason, requested_text,
                                           self.e.now)
        if not ok:
            raise EngineError(data["error_code"], data["hint"])
        self.e.flags.callback_created = True
        return data

    def _t_log_complaint(self, category: str, description: str, related_sku_id: str, severity: str) -> dict:
        self.e._require_verified()
        txn = None
        if related_sku_id:
            h = self.e.repo.history_line(self.e.retailer_id, related_sku_id)
            txn = h.txn_id if h else None
        self.e.flags.complaint_logged = True
        out = self.e.records.complaint(self.e.call_id, self.e.retailer_id, category, description, related_sku_id, txn,
                                       severity)
        if txn:
            h = self.e.repo.history_line(self.e.retailer_id, related_sku_id)
            out["related_order"] = {"txn_id": txn, "order_date": h.order_date, "qty_ordered": h.last_qty}
        out["next"] = "Read the ticket number, then ask if they still want to place today's order."
        return out

    def _t_escalate_to_human(self, reason_code: str, summary: str, urgency: str) -> dict:
        self.e.flags.escalated = True
        return self.e.records.escalation(self.e.call_id, self.e.retailer_id, reason_code, summary, urgency)

    def _t_set_dnc(self, requested_text: str) -> dict:
        if not self.e.flags.verified:
            self.e.records.flag(self.e.call_id, self.e.retailer_id, "WRONG_NUMBER_DNC", requested_text)
            self.e.flags.dnc_set = True
            return {"done": True, "note": "Recorded for review (speaker not verified)."}
        self.e.records.set_dnc(self.e.retailer_id, self.e.call_id)
        self.e.flags.dnc_set = True
        self.e.flags.declined_order = True
        return {"done": True, "next": "Apologise briefly, confirm they will not be called again, end_call(DNC_REQUESTED)."}

    def _t_log_market_insight(self, type: str, brand: str, detail: str) -> dict:
        return self.e.records.insight(self.e.call_id, self.e.retailer_id, type, brand, detail)

    def _t_end_call(self, outcome: str, summary: str) -> dict:
        if outcome in ("NO_ORDER_DECLINED", "NO_ORDER_STOCKED_UP"):
            self.e.flags.declined_order = True
        res = self.e.end_call(outcome, summary)
        self.e.conn.execute("UPDATE calls SET outcome=?, summary=?, ended_at=datetime('now') WHERE call_id=?",
                            (outcome, summary, self.e.call_id))
        return res
