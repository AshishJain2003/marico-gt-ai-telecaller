"""Phase 3 acceptance: resolver, quantity rules, order engine gates, inventory holds, tools."""
from datetime import datetime

import pytest

from app.agent.tools import TOOLS, ToolRouter
from app.domain.order_engine import EngineError, OrderEngine
from app.domain.quantity import normalize
from app.domain.records import Records
from app.domain.resolver import ProductResolver

NOW = datetime(2026, 11, 20, 12, 15)


def make_engine(conn, repo, inv, rec, rid="R023", call_id="C-TEST-000001"):
    conn.execute("INSERT OR IGNORE INTO calls (call_id, retailer_id, mode, started_at) VALUES (?,?, 'text', ?)",
                 (call_id, rid, NOW.isoformat()))
    return OrderEngine(conn, repo, inv, rec, Records(conn), call_id, rid, NOW)


@pytest.fixture()
def eng(conn, repo, inv, rec):
    e = make_engine(conn, repo, inv, rec)
    e.flags.verified = True
    e.on_user_turn("hello", 0.95)
    return e


def add(e, sku, qty, unit="piece", ppb=0, source="requested", pack=False, large=False, text="x"):
    return e.add_item(sku, qty, unit, ppb, text, source, pack, large)


# ---------- resolver ----------
@pytest.mark.parametrize("query,status,skus", [
    ("Parachute small bottle", "AMBIGUOUS", {"P002", "P004", "P005"}),
    ("Saffola Gold", "AMBIGUOUS", {"P006", "P007"}),
    ("Saffola Gold 5 litre", "RESOLVED", {"P007"}),
    ("masala oats", "RESOLVED", {"P011"}),
    ("Set Wet deo", "RESOLVED", {"P015"}),
    ("Nihar 500", "RESOLVED", {"P018"}),
    ("Parachute 200 ml", "RESOLVED", {"P002"}),       # explicit size, regular variant assumed
    ("Parachute Advansed Jasmine", "RESOLVED", {"P004"}),
    ("parashoot 500 ml", "RESOLVED", {"P001"}),        # misspelling
    ("Dabur Amla", "NOT_FOUND", set()),
])
def test_resolver(repo, query, status, skus):
    r = ProductResolver(repo).resolve(query, "R023")
    assert r.status == status
    assert {p.sku_id for p in r.candidates} == skus


def test_resolver_total_quantity_not_pack(repo):
    r = ProductResolver(repo).resolve("Saffola Gold 10 litre", "R023")
    assert r.status == "AMBIGUOUS" and "No 10 litre pack" in r.clarify_hint


# ---------- quantity ----------
def test_quantity_rules(repo):
    P = repo.products
    assert normalize(P["P001"], 15, "piece").units == 15
    assert normalize(P["P001"], 2, "dozen").units == 24
    assert normalize(P["P007"], 10, "litre").units == 2
    assert normalize(P["P006"], 10, "litre").units == 10
    assert normalize(P["P009"], 2, "kg").units == 4
    assert normalize(P["P007"], 7, "litre").error_code == "NEEDS_UNIT_CLARIFICATION"
    assert normalize(P["P003"], 2, "box").error_code == "NEEDS_UNIT_CLARIFICATION"
    r = normalize(P["P003"], 2, "box", 12)
    assert r.units == 24 and r.conversion == "retailer_stated:pieces_per_box=12"
    assert normalize(P["P001"], 0, "piece").error_code == "INVALID_QTY"
    assert normalize(P["P001"], 1, "kg").error_code == "NEEDS_UNIT_CLARIFICATION"


# ---------- engine ----------
def test_not_verified_blocks(conn, repo, inv, rec):
    e = make_engine(conn, repo, inv, rec, call_id="C-TEST-NV0001")
    with pytest.raises(EngineError) as ex:
        add(e, "P001", 5)
    assert ex.value.code == "NOT_VERIFIED"


def test_stock_limit_and_lost_demand(eng, conn):
    with pytest.raises(EngineError) as ex:
        add(eng, "P001", 15)
    assert ex.value.code == "STOCK_LIMIT" and ex.value.data["available"] == 11
    add(eng, "P001", 11)
    assert eng.lines["P001"].capped_from == 15
    row = conn.execute("SELECT qty_requested, qty_fulfilled, reason FROM lost_demand").fetchone()
    assert tuple(row) == (15, 11, "stock_limit")


def test_out_of_stock_gives_substitutes(conn, repo, inv, rec):
    e = make_engine(conn, repo, inv, rec, rid="R070", call_id="C-TEST-OOS001")
    e.flags.verified = True
    e.on_user_turn("Parachute 200 ml", 0.9)
    with pytest.raises(EngineError) as ex:
        add(e, "P002", 5)
    assert ex.value.code == "OUT_OF_STOCK"
    assert ex.value.data["substitutes"][0]["sku_id"] == "P001"
    with pytest.raises(EngineError):
        add(e, "P002", 5)
    assert conn.execute("SELECT COUNT(*) FROM lost_demand WHERE sku_id='P002'").fetchone()[0] == 1


def test_pack_clarification_for_litres(eng):
    with pytest.raises(EngineError) as ex:
        add(eng, "P006", 10, "litre")
    assert ex.value.code == "NEEDS_PACK_CLARIFICATION"
    vals = {o["sku_id"]: o["value_inr"] for o in ex.value.data["options"]}
    assert vals == {"P006": 1680, "P007": 1640}
    add(eng, "P006", 10, "litre", pack=True)
    assert eng.lines["P006"].qty == 10


def test_box_needs_clarification(eng):
    with pytest.raises(EngineError) as ex:
        add(eng, "P003", 2, "box")
    assert ex.value.code == "NEEDS_UNIT_CLARIFICATION"
    assert "P003" not in eng.lines


def test_large_qty_gate(eng):
    with pytest.raises(EngineError) as ex:
        add(eng, "P016", 50)            # history last=2, avg=2
    assert ex.value.code == "CONFIRM_LARGE_QTY"
    add(eng, "P016", 50, large=True)
    assert eng.lines["P016"].qty == 50


def test_low_confidence_gate(eng):
    eng.on_user_turn("Parachute ... pachaas?", 0.4)
    with pytest.raises(EngineError) as ex:
        add(eng, "P001", 5)
    assert ex.value.code == "LOW_CONFIDENCE_CONFIRM_FIRST"


def test_line_exists_and_update_absolute(eng):
    add(eng, "P006", 10, pack=True)
    with pytest.raises(EngineError) as ex:
        add(eng, "P006", 5)
    assert ex.value.code == "LINE_EXISTS"
    eng.update_item("P006", 15, "piece", 0, "15 kar do", False, False)
    assert eng.lines["P006"].qty == 15


def test_readback_confirm_flow(eng, conn):
    add(eng, "P001", 8)
    with pytest.raises(EngineError) as ex:
        eng.confirm_order(1, "haan")
    assert ex.value.code == "READBACK_REQUIRED"
    rb = eng.read_back()
    assert rb["readback_version"] == 1 and rb["total_inr"] == 8 * 176
    with pytest.raises(EngineError) as ex:
        eng.confirm_order(1, "haan")                 # no user reply yet
    assert ex.value.code == "NO_USER_REPLY_AFTER_READBACK"
    eng.on_user_turn("haan confirm kar dijiye", 0.95)
    with pytest.raises(EngineError) as ex:
        eng.confirm_order(1, "yes go ahead")         # not what they said
    assert ex.value.code == "UTTERANCE_MISMATCH"
    res = eng.confirm_order(1, "haan confirm kar dijiye")
    assert res["total_inr"] == 1408 and eng.status == "CONFIRMED"
    assert conn.execute("SELECT status FROM orders").fetchone()[0] == "CONFIRMED"


def test_negative_reply_rejected(eng):
    add(eng, "P001", 8)
    eng.read_back()
    eng.on_user_turn("nahi ruko, ek change hai", 0.95)
    with pytest.raises(EngineError) as ex:
        eng.confirm_order(1, "nahi ruko, ek change hai")
    assert ex.value.code == "UTTERANCE_NOT_AFFIRMATIVE"


def test_safe_phrase_not_negative(eng):
    add(eng, "P001", 8)
    eng.read_back()
    eng.on_user_turn("haan koi baat nahi, kar do", 0.95)
    assert eng.confirm_order(1, "haan koi baat nahi, kar do")["order_id"]


def test_change_after_readback_requires_new_readback(eng):
    add(eng, "P006", 10, pack=True)
    eng.read_back()
    eng.on_user_turn("Saffola 10 nahi, 12", 0.95)
    eng.update_item("P006", 12, "piece", 0, "12", False, False)
    assert eng.status == "DRAFT"
    eng.on_user_turn("haan", 0.95)
    with pytest.raises(EngineError) as ex:
        eng.confirm_order(1, "haan")
    assert ex.value.code == "READBACK_REQUIRED"
    rb = eng.read_back()
    assert rb["readback_version"] == 2
    eng.on_user_turn("haan theek hai", 0.95)
    with pytest.raises(EngineError) as ex:
        eng.confirm_order(1, "haan theek hai")
    assert ex.value.code == "STALE_READBACK"
    eng.confirm_order(2, "haan theek hai")
    assert eng.lines["P006"].qty == 12


def test_change_after_confirm_reopens_and_restores_stock(eng, inv):
    add(eng, "P001", 8)
    eng.read_back(); eng.on_user_turn("haan", 0.95); eng.confirm_order(1, "haan")
    assert inv.live_available("D003", "P001") == 3
    eng.on_user_turn("ek aur cheez, 500 ml 5 hi karo", 0.95)
    eng.update_item("P001", 5, "piece", 0, "5", False, False)
    assert eng.status == "DRAFT"
    assert inv.live_available("D003", "P001", exclude_call="other") == 6
    with pytest.raises(EngineError):
        eng.end_call("ORDER_CONFIRMED", "x")         # not confirmed any more


def test_concurrent_calls_cannot_oversell(conn, repo, inv, rec):
    a = make_engine(conn, repo, inv, rec, call_id="C-TEST-AAAAAA"); a.flags.verified = True; a.on_user_turn("x", 0.9)
    b = make_engine(conn, repo, inv, rec, rid="R021", call_id="C-TEST-BBBBBB"); b.flags.verified = True; b.on_user_turn("x", 0.9)
    add(a, "P001", 8)
    with pytest.raises(EngineError) as ex:
        add(b, "P001", 5, large=True)
    assert ex.value.code == "STOCK_LIMIT" and ex.value.data["available"] == 3
    add(b, "P001", 3, large=True)


def test_hold_expiry(conn, repo, rec):
    from app.domain.inventory import Inventory
    inv0 = Inventory(conn, ttl_minutes=0)
    e = make_engine(conn, repo, inv0, rec, call_id="C-TEST-EXP001"); e.flags.verified = True; e.on_user_turn("x", 0.9)
    e.add_item("P001", 8, "piece", 0, "x", "requested", False, False)
    assert inv0.live_available("D003", "P001", exclude_call="someone-else") == 11


def test_offer_policy(eng):
    with pytest.raises(EngineError) as ex:
        eng.record_offer("P009", "cross_sell")        # no main line yet
    assert ex.value.code == "OFFER_NOT_ALLOWED"
    add(eng, "P001", 5)
    assert eng.record_offer("P009", "cross_sell")["allowed"]
    with pytest.raises(EngineError):
        eng.record_offer("P011", "cross_sell")        # second cross-sell
    with pytest.raises(EngineError):
        eng.record_offer("P009", "cross_sell")        # repeat


def test_end_call_outcome_consistency_and_outbox(eng, conn, tmp_path):
    with pytest.raises(EngineError):
        eng.end_call("ORDER_CONFIRMED", "x")
    add(eng, "P001", 8)
    eng.read_back(); eng.on_user_turn("haan", 0.95); eng.confirm_order(1, "haan")
    with pytest.raises(EngineError):
        eng.end_call("CALLBACK_SCHEDULED", "x")
    res = eng.end_call("ORDER_CONFIRMED", "ordered")
    assert res["order_id"]
    row = conn.execute("SELECT status FROM dms_outbox").fetchone()
    assert row[0] == "pending"
    rec_ = eng.order_record()
    assert rec_["order_value_inr"] == 1408 and rec_["lines"][0]["sku_id"] == "P001"


def test_abandoned_cart_flagged(eng, conn):
    add(eng, "P001", 3)
    eng.end_call("NO_ORDER_DECLINED", "left")
    assert conn.execute("SELECT type FROM review_flags").fetchone()[0] == "UNCONFIRMED_CART"
    assert eng.status == "ABANDONED"


# ---------- tools ----------
def test_tool_schemas_are_strict():
    for t in TOOLS:
        assert t["strict"] is True
        s = t["input_schema"]
        assert s["additionalProperties"] is False and set(s["required"]) == set(s["properties"])


def test_router_privacy_and_flow(conn, repo, inv, rec):
    e = make_engine(conn, repo, inv, rec, call_id="C-TEST-ROUTER1")
    r = ToolRouter(e, ProductResolver(repo))
    e.on_user_turn("haan bolo", 0.95)
    assert r.execute("get_retailer_brief", {}).error_code == "NOT_VERIFIED"
    assert r.execute("verify_identity", {"speaker_role": "wrong_person", "note": ""}).data["verified"] is False
    assert r.execute("get_retailer_brief", {}).error_code == "NOT_VERIFIED"
    assert r.execute("end_call", {"outcome": "WRONG_PERSON", "summary": "wrong person"}).ok


def test_router_callback_and_dnc(conn, repo, inv, rec):
    e = make_engine(conn, repo, inv, rec, call_id="C-TEST-ROUTER2")
    r = ToolRouter(e, ProductResolver(repo))
    e.on_user_turn("busy, 5 baje ke baad", 0.95)
    assert r.execute("verify_identity", {"speaker_role": "owner", "note": ""}).ok
    bad = r.execute("schedule_callback", {"iso_datetime": "2026-11-20T22:30:00+05:30", "reason": "busy", "requested_text": "x"})
    assert bad.error_code == "CALLBACK_TIME_INVALID"
    ok = r.execute("schedule_callback", {"iso_datetime": "2026-11-20T17:30:00+05:30", "reason": "busy", "requested_text": "x"})
    assert ok.ok
    assert r.execute("end_call", {"outcome": "CALLBACK_SCHEDULED", "summary": "busy"}).ok
    e2 = make_engine(conn, repo, inv, rec, call_id="C-TEST-ROUTER3")
    r2 = ToolRouter(e2, ProductResolver(repo))
    r2.execute("verify_identity", {"speaker_role": "owner", "note": ""})
    r2.execute("set_dnc", {"requested_text": "dobara call mat karna"})
    assert repo.is_dnc("R023")


def test_router_invalid_input(conn, repo, inv, rec):
    e = make_engine(conn, repo, inv, rec, call_id="C-TEST-ROUTER4")
    r = ToolRouter(e, ProductResolver(repo))
    res = r.execute("add_item", {"sku_id": "P001"})
    assert res.error_code == "INVALID_INPUT"
