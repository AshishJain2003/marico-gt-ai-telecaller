"""FastAPI app: plan, calls (text + voice), live events (SSE), records, exports, mock DMS.

Run: .venv/bin/uvicorn app.api.main:app --reload --port 8000   then open http://localhost:8000
"""
from __future__ import annotations

import asyncio
import base64
import csv
import io
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.agent.language import guess_typed_language
from app.agent.llm import make_llm, provider_status
from app.agent.session import AgentSession, DNCBlocked
from app.config import ROOT, settings
from app.db import connect, rows
from app.domain.brief import build_brief
from app.domain.inventory import Inventory
from app.domain.planner import Planner
from app.domain.recommender import Recommender
from app.domain.repo import Repo
from app.ingest import ingest


@dataclass
class CallHandle:
    session: AgentSession
    history: list[dict] = field(default_factory=list)
    queues: list[asyncio.Queue] = field(default_factory=list)
    greet_task: asyncio.Task | None = None

    def publish(self, kind: str, data: dict) -> None:
        ev = {"kind": kind, "data": data, "ts": datetime.now().isoformat()}
        self.history.append(ev)
        for q in list(self.queues):
            q.put_nowait(ev)


class State:
    def __init__(self):
        self.conn = None
        self.repo: Repo | None = None
        self.calls: dict[str, CallHandle] = {}
        self.llm_factory = make_llm
        self.tts = None
        self.stt = None

    def load(self):
        settings.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        fresh = not settings.DB_PATH.exists()
        self.conn = connect()
        if fresh:
            ingest(self.conn)
        self.repo = Repo(self.conn)


S = State()


async def outbox_worker():
    """Deliver confirmed orders to the DMS webhook, idempotently, with backoff."""
    async with httpx.AsyncClient(timeout=5) as client:
        while True:
            await asyncio.sleep(2)
            if S.conn is None:
                continue
            for o in rows(S.conn, "SELECT * FROM dms_outbox WHERE status IN ('pending','retry')"):
                try:
                    r = await client.post(settings.DMS_WEBHOOK_URL, content=o["payload"],
                                          headers={"Idempotency-Key": json.loads(o["payload"])["idempotency_key"],
                                                   "Content-Type": "application/json"})
                    r.raise_for_status()
                    S.conn.execute("UPDATE dms_outbox SET status='sent', dms_ref=?, attempts=attempts+1, updated_at=?"
                                   " WHERE order_id=?", (r.json()["dms_ref"], datetime.now().isoformat(), o["order_id"]))
                except Exception as ex:  # noqa: BLE001
                    attempts = o["attempts"] + 1
                    S.conn.execute("UPDATE dms_outbox SET status=?, attempts=?, last_error=?, updated_at=? WHERE order_id=?",
                                   ("failed" if attempts >= 3 else "retry", attempts, str(ex)[:300],
                                    datetime.now().isoformat(), o["order_id"]))
                    await asyncio.sleep(4 ** min(attempts, 2))


@asynccontextmanager
async def lifespan(app: FastAPI):
    S.load()
    if settings.SARVAM_API_KEY:
        from app.voice.sarvam import SarvamSTT, SarvamTTS
        S.stt, S.tts = SarvamSTT(settings.SARVAM_API_KEY), SarvamTTS(settings.SARVAM_API_KEY)
    task = asyncio.create_task(outbox_worker())
    yield
    task.cancel()


app = FastAPI(title="Marico GT AI Telecaller", lifespan=lifespan)


def _rec() -> tuple[Inventory, Recommender]:
    inv = Inventory(S.conn)
    return inv, Recommender(S.repo, inv)


# ---------------- health / plan / brief ----------------
@app.get("/api/health")
async def health():
    out = {"db": S.conn is not None, "voice": bool(S.stt and S.tts), "model": settings.LLM_PROVIDERS,
           "as_of": settings.AS_OF_DATE.isoformat()}
    out["llm_chain"] = settings.LLM_PROVIDERS
    keys = {"sarvam": settings.SARVAM_API_KEY, "gemini": settings.GEMINI_API_KEY}
    have = [p for p in settings.LLM_PROVIDERS.split(",") if keys.get(p.strip())]
    dead = provider_status()["dead"]
    out["llm"] = "ok" if [p for p in have if p not in dead] else "no usable provider key (set GEMINI_API_KEY / SARVAM_API_KEY)"
    out["llm_detail"] = {"providers_with_keys": have, "skipped": dead}
    return out


@app.get("/api/plan")
async def plan(capacity_per_slot: int = 4):
    _, rec = _rec()
    return Planner(S.repo, rec).plan(capacity_per_slot)


@app.get("/api/retailers/{rid}/brief")
async def brief(rid: str):
    if rid not in S.repo.retailers:
        raise HTTPException(404, "Unknown retailer")
    _, rec = _rec()
    return build_brief(S.repo, rec, rid)


# ---------------- calls ----------------
class StartCall(BaseModel):
    retailer_id: str
    mode: str = "text"


class TextTurn(BaseModel):
    text: str
    stt_conf: float | None = None
    lang: str | None = None


def _handle(call_id: str) -> CallHandle:
    h = S.calls.get(call_id)
    if not h:
        raise HTTPException(404, "Unknown call")
    return h


async def _tts_payload(text: str, lang: str, call_id: str) -> str | None:
    if not S.tts:
        return None
    try:
        audio = await S.tts.synthesize(text, lang)
        S.conn.execute("UPDATE calls SET tts_chars = tts_chars + ? WHERE call_id=?", (len(text), call_id))
        return base64.b64encode(audio).decode()
    except Exception as ex:  # noqa: BLE001
        S.calls.get(call_id) and S.calls[call_id].publish("error", {"error": f"TTS failed: {ex}"})
        return None


@app.post("/api/calls")
async def start_call(body: StartCall):
    holder: dict = {}

    def on_event(kind, data):
        if "h" in holder:
            holder["h"].publish(kind, data)
        else:
            holder.setdefault("early", []).append((kind, data))

    async def speak(sentence: str, lang: str):
        audio = await _tts_payload(sentence, lang, holder["h"].session.call_id) if "h" in holder else None
        if audio and "h" in holder:
            holder["h"].publish("audio", {"text": sentence, "lang": lang, "wav_b64": audio})

    try:
        session = AgentSession(S.conn, S.repo, body.retailer_id, S.llm_factory(), mode=body.mode,
                               on_event=on_event, speak=speak if body.mode == "voice" else None)
    except DNCBlocked as ex:
        raise HTTPException(403, {"error_code": "DNC_BLOCKED", "detail": str(ex)})
    except KeyError as ex:
        raise HTTPException(404, str(ex))
    h = CallHandle(session)
    holder["h"] = h
    S.calls[session.call_id] = h
    for k, d in holder.pop("early", []):
        h.publish(k, d)
    start = session.start()
    if body.mode == "voice":  # synthesise the greeting in the background so the call connects instantly
        async def greet():
            audio = await _tts_payload(start["greeting"], start["lang"], session.call_id)
            if audio:
                h.publish("audio", {"text": start["greeting"], "lang": start["lang"], "wav_b64": audio})
        h.greet_task = asyncio.create_task(greet())
    return start


@app.post("/api/calls/{call_id}/text-turn")
async def text_turn(call_id: str, body: TextTurn):
    h = _handle(call_id)
    s = h.session
    lang = body.lang or guess_typed_language(body.text, s.last_user_lang)
    return await s.run_turn(body.text, lang, body.stt_conf)


@app.post("/api/calls/{call_id}/voice-turn")
async def voice_turn(call_id: str, audio: UploadFile = File(...), lang_hint: str = Form("")):
    h = _handle(call_id)
    if not S.stt:
        raise HTTPException(503, "Voice not configured: set SARVAM_API_KEY in .env")
    data = await audio.read()
    if len(data) < 44 + 16000 * 2 * 0.3:  # under ~0.3 s of 16 kHz audio
        raise HTTPException(400, "Recording too short: hold the mic while you speak.")
    try:
        stt = await S.stt.transcribe(data, lang_hint or None)
    except Exception as ex:  # noqa: BLE001
        msg = getattr(ex, "body", None) or str(ex)
        if isinstance(msg, dict):
            msg = (msg.get("error") or {}).get("message") or str(msg)
        raise HTTPException(502, f"Speech-to-text failed: {msg}")
    S.conn.execute("UPDATE calls SET stt_seconds = stt_seconds + ? WHERE call_id=?",
                   (stt.get("duration_s", 0), call_id))
    if not stt["text"].strip():
        return {"reply": "", "transcript": "", "empty": True}
    res = await h.session.run_turn(stt["text"], stt.get("lang"), stt.get("confidence"))
    res["transcript"] = stt["text"]
    res["stt"] = stt
    return res


@app.get("/api/calls/{call_id}/events")
async def events(call_id: str, request: Request):
    h = _handle(call_id)
    q: asyncio.Queue = asyncio.Queue()
    for ev in h.history:
        q.put_nowait(ev)
    h.queues.append(q)

    async def gen():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            h.queues.remove(q)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/api/calls/{call_id}/end")
async def end_call(call_id: str):
    h = _handle(call_id)
    h.session.force_end("operator ended the call")
    return {"ok": True}


@app.get("/api/calls")
async def list_calls():
    return rows(S.conn, "SELECT call_id, retailer_id, mode, started_at, outcome, summary, est_cost_inr,"
                        " input_tokens, output_tokens, cache_read_tokens FROM calls ORDER BY started_at DESC LIMIT 100")


@app.get("/api/calls/{call_id}/transcript")
async def transcript(call_id: str):
    return {"turns": rows(S.conn, "SELECT * FROM turns WHERE call_id=? ORDER BY idx", (call_id,)),
            "tools": rows(S.conn, "SELECT * FROM tool_events WHERE call_id=? ORDER BY seq", (call_id,))}


# ---------------- records / exports ----------------
RECORD_SQL = {
    "orders": "SELECT o.*, (SELECT dms_ref FROM dms_outbox d WHERE d.order_id=o.order_id) dms_ref,"
              " (SELECT status FROM dms_outbox d WHERE d.order_id=o.order_id) dms_status FROM orders o ORDER BY created_at DESC",
    "order_lines": "SELECT * FROM order_lines ORDER BY order_id, line_no",
    "callbacks": "SELECT * FROM callbacks ORDER BY id DESC",
    "complaints": "SELECT * FROM complaints ORDER BY id DESC",
    "escalations": "SELECT * FROM escalations ORDER BY id DESC",
    "insights": "SELECT * FROM market_insights ORDER BY id DESC",
    "lost_demand": "SELECT * FROM lost_demand ORDER BY id DESC",
    "dnc": "SELECT retailer_id, dnc_source, dnc_updated_at FROM retailer_prefs WHERE dnc=1",
    "review_flags": "SELECT * FROM review_flags ORDER BY id DESC",
    "offers": "SELECT * FROM offers ORDER BY ts DESC",
}


@app.get("/api/records/{kind}")
async def records(kind: str):
    if kind not in RECORD_SQL:
        raise HTTPException(404, "Unknown record type")
    return rows(S.conn, RECORD_SQL[kind])


@app.get("/api/orders/{order_id}")
async def order_json(order_id: str):
    p = settings.OUTPUT_DIR / "orders" / f"{order_id}.json"
    if not p.exists():
        raise HTTPException(404, "Order not found")
    return JSONResponse(json.loads(p.read_text()))


@app.get("/api/exports/orders.csv")
async def export_orders():
    data = rows(S.conn, "SELECT o.order_id, o.call_id, o.retailer_id, o.distributor_id, o.status, o.confirmed_at,"
                        " l.line_no, l.sku_id, l.qty_units, l.unit_price_inr, l.line_value_inr, l.source,"
                        " o.total_value_inr FROM orders o JOIN order_lines l USING(order_id) ORDER BY o.order_id, l.line_no")
    buf = io.StringIO()
    if data:
        w = csv.DictWriter(buf, fieldnames=list(data[0]))
        w.writeheader()
        w.writerows(data)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=orders.csv"})


# ---------------- mock DMS ----------------
@app.post("/mock-dms/orders")
async def mock_dms(request: Request):
    key = request.headers.get("Idempotency-Key")
    if not key:
        raise HTTPException(400, "Idempotency-Key header required")
    existing = S.conn.execute("SELECT dms_ref FROM mock_dms_received WHERE idempotency_key=?", (key,)).fetchone()
    if existing:
        return {"dms_ref": existing[0], "duplicate": True}
    payload = await request.body()
    n = S.conn.execute("SELECT COUNT(*) FROM mock_dms_received").fetchone()[0] + 1
    ref = f"DMS-{n:06d}"
    S.conn.execute("INSERT INTO mock_dms_received VALUES (?,?,?,?)",
                   (key, ref, payload.decode(), datetime.now().isoformat()))
    return {"dms_ref": ref, "duplicate": False}


# ---------------- admin ----------------
@app.post("/api/admin/reset")
async def reset():
    for h in S.calls.values():
        h.session.force_end("reset")
    S.calls.clear()
    ingest(S.conn)
    S.repo = Repo(S.conn)
    for f in (settings.OUTPUT_DIR / "orders").glob("*.json"):
        f.unlink()
    return {"ok": True}


@app.get("/api/data-quality")
async def data_quality():
    return rows(S.conn, "SELECT * FROM data_quality_issues")


app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")


@app.middleware("http")
async def no_stale_assets(request: Request, call_next):
    """Browsers must revalidate the UI files, so a code change is picked up on a normal reload."""
    resp = await call_next(request)
    if request.url.path == "/" or (request.url.path.startswith("/static/") and "/vendor/" not in request.url.path):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/")
async def index():
    """index.html with ?v=<mtime> on our own CSS/JS, so a changed file always gets a new URL."""
    web = ROOT / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    for name in ("styles.css", "app.js", "audio.js"):
        html = html.replace(f"/static/{name}\"", f"/static/{name}?v={int((web / name).stat().st_mtime)}\"")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})
