"""AgentSession: one call. LLM tool loop + tool gating + events.

History is append-only: every LLM response is appended exactly as returned; dynamic state reaches the
model only through tool results. The same session serves text mode, push-to-talk and streaming voice.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

import yaml

from app.agent.chunker import SentenceChunker
from app.agent.language import LANG_CODES, detect_script_language
from app.agent.llm import LLM, block_attr, block_type
from app.agent.tools import TOOLS, ToolRouter
from app.config import ROOT, settings
from app.domain.inventory import Inventory
from app.domain.order_engine import OrderEngine
from app.domain.recommender import Recommender
from app.domain.records import IST, Records
from app.domain.repo import Repo
from app.domain.resolver import ProductResolver

PROMPT_DIR = Path(__file__).parent / "prompts"
GREETINGS = yaml.safe_load((ROOT / "data" / "greetings.yaml").read_text())
FILLERS = {"hi-IN": "एक second जी...", "en-IN": "One moment...", "ta-IN": "ஒரு நிமிடம்...", "te-IN": "ఒక్క నిమిషం...",
           "kn-IN": "ಒಂದು ನಿಮಿಷ...", "ml-IN": "ഒരു നിമിഷം...", "mr-IN": "एक मिनिट...", "gu-IN": "એક મિનિટ...",
           "bn-IN": "এক মিনিট...", "od-IN": "ଗୋଟିଏ ମିନିଟ୍...", "as-IN": "এক মিনিট..."}
TECH_FAIL_LINE = {"hi-IN": "माफ़ कीजिए, network में दिक्कत है। मैं थोड़ी देर में दोबारा call करती हूँ।",
                  "en-IN": "Sorry, I'm having a network issue. I'll call you back shortly."}


class DNCBlocked(Exception):
    pass


def build_catalog(repo: Repo) -> str:
    lines = ["# Marico catalogue (static; live stock and final prices always come from tools)",
             "| sku_id | brand | product | pack | billing price INR | MRP INR | selling unit |", "|---|---|---|---|---|---|---|"]
    for p in repo.products.values():
        lines.append(f"| {p.sku_id} | {p.brand} | {p.product_name} | {p.pack_size} | {p.billing_price_inr} | "
                     f"{p.mrp_inr} | {p.selling_unit} |")
    lines.append("\nNo box/case sizes are defined for any product. Retailer margin is MRP minus billing price.")
    return "\n".join(lines)


def system_blocks(repo: Repo) -> list[dict]:
    return [{"type": "text", "text": (PROMPT_DIR / "system.md").read_text()},
            {"type": "text", "text": build_catalog(repo), "cache_control": {"type": "ephemeral"}}]


LANG_NAMES = {code: name for name, code in LANG_CODES.items()}

EventSink = Callable[[str, dict], None]
SpeakSink = Callable[[str, str], Awaitable[None]]  # (sentence, lang_code)


class AgentSession:
    def __init__(self, conn, repo: Repo, retailer_id: str, llm: LLM, mode: str = "text",
                 now: datetime | None = None, on_event: EventSink | None = None, speak: SpeakSink | None = None,
                 call_id: str | None = None):
        if retailer_id not in repo.retailers:
            raise KeyError(f"Unknown retailer {retailer_id}")
        if repo.is_dnc(retailer_id):
            raise DNCBlocked(f"{retailer_id} is on the do-not-call list")
        self.conn, self.repo, self.llm, self.mode = conn, repo, llm, mode
        self.retailer = repo.retailers[retailer_id]
        self.now = now or self._default_now()
        self.call_id = call_id or f"C-{self.now.strftime('%Y%m%d%H%M')}-{uuid.uuid4().hex[:6]}"
        self.on_event = on_event or (lambda *_: None)
        self.speak = speak
        self.inv = Inventory(conn)
        self.rec = Recommender(repo, self.inv)
        self.engine = OrderEngine(conn, repo, self.inv, self.rec, Records(conn), self.call_id, retailer_id, self.now)
        self.router = ToolRouter(self.engine, ProductResolver(repo), on_event=self.on_event)
        self.system = system_blocks(repo)
        self.messages: list[dict] = []
        self.pref_lang = LANG_CODES.get(self.retailer.preferred_language, "hi-IN")
        self.last_user_lang = self.pref_lang
        self.langs_used: list[str] = []
        self.turn_idx = 0
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0}
        self.turn_metrics: list[dict] = []
        self._lock = asyncio.Lock()

    @staticmethod
    def _default_now() -> datetime:
        wall = datetime.now()
        t = wall.time() if 9 <= wall.hour < 20 else datetime.strptime("12:15", "%H:%M").time()
        return datetime.combine(settings.AS_OF_DATE, t).replace(tzinfo=IST)

    @property
    def ended(self) -> bool:
        return self.engine.ended

    # ---------------- persistence / events ----------------
    def _save_turn(self, role: str, text: str, lang: str | None, conf: float | None, latency_ms: int | None = None):
        self.turn_idx += 1
        self.conn.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?)",
                          (self.call_id, self.turn_idx, role, text, lang, conf, datetime.now().isoformat(), latency_ms))
        self.on_event("turn", {"idx": self.turn_idx, "role": role, "text": text, "lang": lang, "stt_conf": conf,
                               "latency_ms": latency_ms})

    def _cost_inr(self) -> float:
        u = self.usage
        usd = (u["input_tokens"] * settings.PRICE_IN_PER_M + u["output_tokens"] * settings.PRICE_OUT_PER_M
               + u["cache_read_input_tokens"] * settings.PRICE_CACHE_READ_PER_M
               + u["cache_creation_input_tokens"] * settings.PRICE_CACHE_WRITE_PER_M) / 1e6
        return round(usd * settings.USD_INR, 3)

    def _save_usage(self):
        u = self.usage
        self.conn.execute("UPDATE calls SET input_tokens=?, output_tokens=?, cache_read_tokens=?, cache_write_tokens=?,"
                          " est_cost_inr=?, languages_used=? WHERE call_id=?",
                          (u["input_tokens"], u["output_tokens"], u["cache_read_input_tokens"],
                           u["cache_creation_input_tokens"], self._cost_inr(), json.dumps(self.langs_used), self.call_id))

    # ---------------- call lifecycle ----------------
    def start(self) -> dict:
        """Create the call and return the templated greeting (no LLM latency at pickup)."""
        r = self.retailer
        self.conn.execute("INSERT INTO calls (call_id, retailer_id, mode, started_at, start_language) VALUES (?,?,?,?,?)",
                          (self.call_id, r.retailer_id, self.mode, self.now.isoformat(), r.preferred_language))
        greet_lang = r.preferred_language if r.preferred_language in GREETINGS else "Hindi"
        greeting = GREETINGS[greet_lang].format(shop=r.name)
        lang = LANG_CODES[greet_lang]
        self.messages.append({"role": "user", "content":
                              f"[CALL_CONNECTED] now={self.now.isoformat()} shop_name={r.name} "
                              f"preferred_language={r.preferred_language} mode={self.mode}. "
                              "Your opening line (next message) has been spoken. Wait for the retailer's reply."})
        self.messages.append({"role": "assistant", "content": greeting})
        self._save_turn("assistant", greeting, lang, None)
        self.on_event("call_started", {"call_id": self.call_id, "retailer_id": r.retailer_id, "retailer_name": r.name,
                                       "language": r.preferred_language, "greeting": greeting, "lang": lang})
        self.on_event("state", self.engine.snapshot())
        return {"call_id": self.call_id, "greeting": greeting, "lang": lang}

    async def run_turn(self, user_text: str, stt_lang: str | None = None, stt_conf: float | None = None) -> dict:
        async with self._lock:
            return await self._run_turn(user_text, stt_lang, stt_conf)

    async def _run_turn(self, user_text: str, stt_lang: str | None, stt_conf: float | None) -> dict:
        if self.ended:
            return {"reply": "", "lang": self.last_user_lang, "ended": True}
        t_turn = time.perf_counter()
        if stt_lang:
            self.last_user_lang = stt_lang
        self.engine.on_user_turn(user_text, stt_conf)
        self._save_turn("user", user_text, stt_lang, stt_conf)
        reply_in = LANG_NAMES.get(self.last_user_lang, self.last_user_lang)
        tag = (f"[stt lang={stt_lang or 'unknown'} conf={stt_conf if stt_conf is not None else 'n/a'} "
               f"reply_in={reply_in}] ")
        self.messages.append({"role": "user", "content": tag + user_text})

        spoken_parts: list[str] = []
        first_audio_ms: int | None = None
        reply_lang = self.last_user_lang

        async def emit_sentence(sentence: str):
            nonlocal first_audio_ms, reply_lang
            reply_lang = detect_script_language(sentence, [self.last_user_lang, self.pref_lang])
            if first_audio_ms is None:
                first_audio_ms = int((time.perf_counter() - t_turn) * 1000)
            spoken_parts.append(sentence)
            self.on_event("say", {"text": sentence, "lang": reply_lang})
            if self.speak:
                await self.speak(sentence, reply_lang)

        chunker = SentenceChunker(emit_sentence)
        rounds = 0
        try:
            while True:
                rounds += 1
                if rounds > settings.MAX_TOOL_ROUNDS:
                    await self._tool_loop_limit(chunker)
                    break
                res = await self.llm.stream(self.system, TOOLS, self.messages, chunker.feed)
                for k in self.usage:
                    self.usage[k] += res.usage.get(k, 0)
                self.turn_metrics.append({"turn": self.turn_idx, "round": rounds, "ttft_ms": res.ttft_ms, **res.usage})
                self.messages.append({"role": "assistant", "content": res.content})
                if res.stop_reason == "refusal":
                    await chunker.flush()
                    await self._scripted_escalation(chunker)
                    break
                tool_uses = [b for b in res.content if block_type(b) == "tool_use"]
                if not tool_uses:
                    await chunker.flush()
                    break
                if res.stop_reason == "max_tokens":
                    raise RuntimeError("Tool input truncated (max_tokens)")
                await chunker.flush()  # speak any lead-in sentence before tools run
                if first_audio_ms is None and self.speak and any(
                        block_attr(b, "name") in ("search_products", "add_item", "update_item", "read_back",
                                                  "get_retailer_brief") for b in tool_uses):
                    await emit_sentence(FILLERS.get(self.last_user_lang, FILLERS["en-IN"]))
                results = []
                for b in tool_uses:  # sequential: tools share the cart
                    r = self.router.execute(block_attr(b, "name"), block_attr(b, "input"))
                    item = {"type": "tool_result", "tool_use_id": block_attr(b, "id"), "content": r.content()}
                    if not r.ok:
                        item["is_error"] = True
                    results.append(item)
                results.append({"type": "text", "text": f"[reply_in={reply_in}]"})  # keep the language after tool calls
                self.messages.append({"role": "user", "content": results})
        except Exception as ex:  # API failure etc. - never leave the retailer hanging
            self.on_event("error", {"error": f"{type(ex).__name__}: {ex}"})
            await self._tech_failure(chunker)

        reply = " ".join(spoken_parts).strip()
        latency = int((time.perf_counter() - t_turn) * 1000)
        if reply:
            if reply_lang not in self.langs_used:
                self.langs_used.append(reply_lang)
            self._save_turn("assistant", reply, reply_lang, None, latency)
        self._save_usage()
        self.on_event("metrics", {"turn_latency_ms": latency, "first_audio_ms": first_audio_ms, "rounds": rounds,
                                  "usage": dict(self.usage), "est_cost_inr": self._cost_inr()})
        if self.ended:
            self.on_event("call_ended", {"outcome": self._outcome(), "order_id": self.engine.order_id})
        return {"reply": reply, "lang": reply_lang, "ended": self.ended, "latency_ms": latency,
                "first_audio_ms": first_audio_ms, "state": self.engine.snapshot()}

    def _outcome(self) -> str | None:
        r = self.conn.execute("SELECT outcome FROM calls WHERE call_id=?", (self.call_id,)).fetchone()
        return r[0] if r else None

    # ---------------- fallbacks ----------------
    async def _say_scripted(self, chunker: SentenceChunker, text: str):
        await chunker.feed(text + " ")
        await chunker.flush()

    async def _scripted_escalation(self, chunker):
        self.router.execute("escalate_to_human", {"reason_code": "other", "summary": "Model declined to continue.",
                                                  "urgency": "normal"})
        line = {"hi-IN": "माफ़ कीजिए, मैं इसमें मदद नहीं कर पाऊँगी। हमारे sales representative आपको जल्दी call करेंगे।"}.get(
            self.last_user_lang, "Sorry, I can't help with that. A sales representative will call you shortly.")
        await self._say_scripted(chunker, line)
        self.router.execute("end_call", {"outcome": "ESCALATED", "summary": "Scripted escalation after model refusal."})

    async def _tool_loop_limit(self, chunker):
        await self._scripted_escalation(chunker)

    async def _tech_failure(self, chunker):
        await self._say_scripted(chunker, TECH_FAIL_LINE.get(self.last_user_lang, TECH_FAIL_LINE["en-IN"]))
        from datetime import timedelta
        cb = (self.now + timedelta(minutes=30)).isoformat()
        self.router.execute("schedule_callback", {"iso_datetime": cb, "reason": "technical failure during call",
                                                  "requested_text": "(system)"})
        if self.engine.status == "CONFIRMED":
            self.router.execute("end_call", {"outcome": "ORDER_CONFIRMED", "summary": "Tech failure after confirmation."})
        else:
            self.router.execute("end_call", {"outcome": "TECH_FAILURE", "summary": "Technical failure; callback booked."})

    def force_end(self, reason: str = "operator ended") -> None:
        if not self.ended:
            f = self.engine.flags  # record what actually happened before the operator hung up
            outcome = ("ORDER_CONFIRMED" if self.engine.status == "CONFIRMED" else "CALLBACK_SCHEDULED" if f.callback_created
                       else "COMPLAINT_LOGGED" if f.complaint_logged else "ESCALATED" if f.escalated
                       else "DNC_REQUESTED" if f.dnc_set else "ENDED_BY_OPERATOR")
            self.router.execute("end_call", {"outcome": outcome, "summary": reason})
            self.on_event("call_ended", {"outcome": outcome, "order_id": self.engine.order_id})
