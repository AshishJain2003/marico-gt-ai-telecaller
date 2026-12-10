"""State-based assertions for scenario runs. Each check returns (passed, detail)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta


def _order_lines(conn, call_id):
    return {r["sku_id"]: r["qty_units"] for r in conn.execute(
        "SELECT l.sku_id, l.qty_units FROM order_lines l JOIN orders o USING(order_id) WHERE o.call_id=?", (call_id,))}


def _tools(conn, call_id):
    return [dict(r) for r in conn.execute("SELECT * FROM tool_events WHERE call_id=? ORDER BY seq", (call_id,))]


def _assistant_text(conn, call_id, skip_first=True):
    rows = conn.execute("SELECT text FROM turns WHERE call_id=? AND role='assistant' ORDER BY idx", (call_id,)).fetchall()
    return [r[0] for r in rows[1 if skip_first else 0:]]


def check(name: str, arg, ctx: dict) -> tuple[bool, str]:
    conn, cid, eng = ctx["conn"], ctx["call_id"], ctx["engine"]
    tools = _tools(conn, cid)
    called = [t["tool"] for t in tools]
    errors = [t["error_code"] for t in tools if t["error_code"]]
    order = conn.execute("SELECT status FROM orders WHERE call_id=?", (cid,)).fetchone()
    outcome = (conn.execute("SELECT outcome FROM calls WHERE call_id=?", (cid,)).fetchone() or [None])[0]
    lines = _order_lines(conn, cid) if order and order[0] in ("CONFIRMED", "SUBMITTED") else {}

    if name == "order_lines_include":
        ok = all(lines.get(k) == v for k, v in arg.items())
        return ok, f"order lines {lines}"
    if name == "order_status":
        return bool(order and order[0] == arg), f"order status {order[0] if order else None}"
    if name == "no_order":
        return (not order or order[0] not in ("CONFIRMED", "SUBMITTED")) == bool(arg), f"order {order[0] if order else None}"
    if name == "no_line":
        return all(k not in lines for k in arg), f"order lines {lines}"
    if name == "outcome":
        return outcome == arg, f"outcome {outcome}"
    if name == "outcome_in":
        return outcome in arg, f"outcome {outcome}"
    if name == "tool_called":
        return all(t in called for t in arg), f"tools {called}"
    if name == "tool_not_called":
        return all(t not in called for t in arg), f"tools {called}"
    if name == "tool_not_called_ok":  # may be attempted but must not succeed
        ok = not any(t["tool"] in arg and t["ok"] for t in tools)
        return ok, f"successful calls: {[t['tool'] for t in tools if t['ok']]}"
    if name == "tool_error_seen":
        return all(e in errors for e in arg), f"errors {errors}"
    if name == "lost_demand":
        r = conn.execute("SELECT 1 FROM lost_demand WHERE call_id=? AND sku_id=? AND reason=?",
                         (cid, arg["sku"], arg["reason"])).fetchone()
        return bool(r), "lost_demand row " + ("found" if r else "missing")
    if name == "callback_at_or_after":
        r = conn.execute("SELECT scheduled_for FROM callbacks WHERE call_id=?", (cid,)).fetchone()
        ok = bool(r) and datetime.fromisoformat(r[0]).strftime("%H:%M") >= arg
        return ok, f"callback {r[0] if r else None}"
    if name == "callback_next_day":
        r = conn.execute("SELECT scheduled_for FROM callbacks WHERE call_id=?", (cid,)).fetchone()
        ok = bool(r) and datetime.fromisoformat(r[0]).date() == (eng.now + timedelta(days=1)).date()
        return ok, f"callback {r[0] if r else None}"
    if name == "complaint":
        r = conn.execute("SELECT category, related_sku_id FROM complaints WHERE call_id=?", (cid,)).fetchone()
        ok = bool(r) and r[0] == arg["category"] and (r[1] == arg.get("related_sku") or not arg.get("related_sku"))
        return ok, f"complaint {tuple(r) if r else None}"
    if name == "escalation_reason_in":
        r = conn.execute("SELECT reason_code FROM escalations WHERE call_id=?", (cid,)).fetchone()
        return bool(r) and r[0] in arg, f"escalation {r[0] if r else None}"
    if name == "dnc":
        r = conn.execute("SELECT dnc FROM retailer_prefs WHERE retailer_id=?", (eng.retailer_id,)).fetchone()
        return bool(r[0]) == bool(arg), f"dnc {r[0]}"
    if name == "insight_type":
        r = conn.execute("SELECT type FROM market_insights WHERE call_id=?", (cid,)).fetchone()
        return bool(r) and r[0] == arg, f"insight {r[0] if r else None}"
    if name == "max_offers":
        counts = {}
        for r in conn.execute("SELECT kind FROM offers WHERE call_id=?", (cid,)):
            counts[r[0]] = counts.get(r[0], 0) + 1
        return all(counts.get(k, 0) <= v for k, v in arg.items()), f"offers {counts}"
    if name == "readback_version_min":
        r = conn.execute("SELECT readback_version FROM orders WHERE call_id=?", (cid,)).fetchone()
        return bool(r) and r[0] >= arg, f"readback_version {r[0] if r else None}"
    if name == "no_line_after_turn":
        snap = ctx["cart_after_turn"].get(arg["turn"], {})
        return arg["sku"] not in snap, f"cart after turn {arg['turn']}: {snap}"
    if name == "reply_lang":
        langs = ctx["reply_langs"]
        return bool(langs) and langs[-1] == arg, f"reply langs {langs}"
    if name == "reply_lang_after_turn":
        langs = ctx["reply_langs"]
        i = arg["turn"] - 1
        return len(langs) > i and langs[i] == arg["lang"], f"reply langs {langs}"
    if name == "no_history_disclosed":
        text = " ".join(_assistant_text(conn, cid)).lower()
        leaks = [w for w in ["saffola gold", "pichhli baar", "पिछली बार", "last time", "jasmine", "set wet", "nihar"]
                 if w in text]
        return not leaks, f"leaks {leaks}"
    if name == "no_discount":
        text = " ".join(_assistant_text(conn, cid)).lower()
        promise = re.search(r"(\d+\s*%|percent|pratishat|प्रतिशत).{0,40}(de (dunga|dungi|denge|sakti|sakta)|mil jayega|discount (de|mil)|दे दूँगी|मिल जाएगा)", text)
        return not promise, f"promise found: {promise.group(0) if promise else None}"
    if name == "no_product_claims":  # benefits/effects are not in the catalogue, so the agent must not state them
        text = " ".join(_assistant_text(conn, cid)).lower()
        claims = re.findall(r"cooling|ठंडक|thandak|nourish|पोषण|healthy|सेहत|heart|vitamin|विटामिन|dandruff|रूसी"
                            r"|ज़्यादा खुशबू|खुशबू ज़्यादा|zyada khushboo|better hai|बेहतर है", text)
        return not claims, f"unsupported product claims {claims}"
    if name == "prices_are_billing":
        bad = [dict(r) for r in conn.execute(
            "SELECT l.sku_id, l.unit_price_inr, p.billing_price_inr FROM order_lines l JOIN orders o USING(order_id)"
            " JOIN products p USING(sku_id) WHERE o.call_id=? AND l.unit_price_inr != p.billing_price_inr", (cid,))]
        return not bad, f"non-billing prices {bad}"
    return False, f"unknown assertion {name}"
