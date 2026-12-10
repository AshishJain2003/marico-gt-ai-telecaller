"""Agent loop mechanics with a scripted fake LLM (no API key needed)."""
import json

import pytest

from app.agent.chunker import SentenceChunker
from app.agent.language import detect_script_language, guess_typed_language
from app.agent.session import AgentSession, DNCBlocked
from tests.fakes import ScriptedLLM, text, tool


def test_dnc_blocked(conn, repo):
    with pytest.raises(DNCBlocked):
        AgentSession(conn, repo, "R001", ScriptedLLM([]))


@pytest.mark.asyncio
async def test_full_order_flow_with_fake_llm(conn, repo):
    llm = ScriptedLLM([
        [tool("verify_identity", speaker_role="owner", note="")],
        [tool("get_retailer_brief")],
        [text("धन्यवाद जी! पिछली बार Saffola Gold 5 litre के 5 jar लिए थे। क्या भेज दूँ?")],
        [tool("search_products", query="Parachute 500 ml")],
        [tool("add_item", sku_id="P001", quantity=15, unit="piece", pieces_per_box=0, requested_text="500 ml ke 15",
              source="requested", pack_confirmed=False, large_qty_confirmed=False)],
        [text("जी, Parachute 500 ml के सिर्फ़ 11 pieces available हैं। 11 भेज दूँ?")],
        [tool("add_item", sku_id="P001", quantity=11, unit="piece", pieces_per_box=0, requested_text="11 de do",
              source="requested", pack_confirmed=False, large_qty_confirmed=False), tool("read_back")],
        [text("आपका order: Parachute 500 ml के 11 pieces, total 1,936 रुपये। Order place कर दूँ?")],
        [tool("confirm_order", readback_version=1, retailer_utterance="haan confirm kar dijiye")],
        [text("धन्यवाद जी, order हो गया!"), tool("end_call", outcome="ORDER_CONFIRMED", summary="Ordered P001 x11")],
        [text("नमस्ते!")],
    ])
    events = []
    s = AgentSession(conn, repo, "R023", llm, on_event=lambda k, d: events.append((k, d)))
    g = s.start()
    assert "Patel Agency" in g["greeting"]
    r1 = await s.run_turn("haan main hi maalik hoon", "hi-IN", 0.95)
    assert r1["lang"] == "hi-IN" and "Saffola" in r1["reply"]
    r2 = await s.run_turn("Parachute 500 ml ke 15 bhej do", "hi-IN", 0.93)
    assert "11" in r2["reply"]
    r3 = await s.run_turn("theek hai 11 de do", "hi-IN", 0.92)
    assert s.engine.status == "READ_BACK"
    r4 = await s.run_turn("haan confirm kar dijiye", "hi-IN", 0.95)
    assert r4["ended"] and s.engine.status == "SUBMITTED"
    order = conn.execute("SELECT * FROM order_lines").fetchall()
    assert [(o["sku_id"], o["qty_units"], o["capped_from"]) for o in order] == [("P001", 11, 15)]
    # history append-only: tool results are a single user message after the assistant tool_use message
    last_tool_msg = [m for m in s.messages if m["role"] == "user" and isinstance(m["content"], list)][-1]
    assert last_tool_msg["content"][0]["type"] == "tool_result"
    # error result surfaced to the model
    err = [json.loads(m["content"][0]["content"]) for m in s.messages
           if m["role"] == "user" and isinstance(m["content"], list) and m["content"][0].get("is_error")]
    assert err[0]["error_code"] == "STOCK_LIMIT"
    assert any(k == "call_ended" for k, _ in events)
    assert conn.execute("SELECT outcome FROM calls").fetchone()[0] == "ORDER_CONFIRMED"


@pytest.mark.asyncio
async def test_tech_failure_books_callback(conn, repo):
    class Boom:
        async def stream(self, *a, **k):
            raise ConnectionError("network down")
    s = AgentSession(conn, repo, "R023", Boom())
    s.start()
    r = await s.run_turn("haan bolo", "hi-IN", 0.9)
    assert r["ended"] and "network" in r["reply"]
    assert conn.execute("SELECT COUNT(*) FROM callbacks").fetchone()[0] == 1
    assert conn.execute("SELECT outcome FROM calls").fetchone()[0] == "TECH_FAILURE"


@pytest.mark.asyncio
async def test_chunker():
    out = []

    async def emit(s):
        out.append(s)
    c = SentenceChunker(emit)
    for piece in ["जी, Parachute 500 ml ", "के 11 pieces हैं। ", "Total 1,936 rupaye. Order ", "kar doon?"]:
        await c.feed(piece)
    await c.flush()
    assert out == ["जी, Parachute 500 ml के 11 pieces हैं।", "Total 1,936 rupaye.", "Order kar doon?"]


def test_language_detection():
    assert detect_script_language("ठीक है जी, Parachute 500 ml भेज देती हूँ।", ["hi-IN"]) == "hi-IN"
    assert detect_script_language("ठीक आहे, Parachute पाठवते.", ["mr-IN", "hi-IN"]) == "mr-IN"
    assert detect_script_language("Sure, I'll add Parachute 1 litre.", ["hi-IN"]) == "en-IN"
    assert detect_script_language("சரி, Parachute 500 ml அனுப்புகிறேன்.", ["hi-IN"]) == "ta-IN"
    assert detect_script_language("ঠিক আছে, অৰ্ডাৰ", ["bn-IN"]) == "as-IN"
    assert guess_typed_language("haan bhej do", "hi-IN") == "hi-IN"
    assert guess_typed_language("Okay let's continue in English please", "hi-IN") == "en-IN"
