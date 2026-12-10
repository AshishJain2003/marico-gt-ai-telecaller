"""LLM adapters: OpenAI-format providers (Sarvam, Gemini) behind a fallback chain.
Tests inject a scripted fake with the same interface."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Protocol

from app.config import settings


@dataclass
class LLMResult:
    content: list[Any]          # content blocks, appended to history unchanged (thinking blocks included)
    stop_reason: str
    usage: dict = field(default_factory=dict)
    ttft_ms: int | None = None


class LLM(Protocol):
    async def stream(self, system: list[dict], tools: list[dict], messages: list[dict],
                     on_text: Callable[[str], Awaitable[None]]) -> LLMResult: ...


def block_type(b: Any) -> str:
    return b.get("type") if isinstance(b, dict) else getattr(b, "type", "")


def block_attr(b: Any, name: str, default=None):
    return b.get(name, default) if isinstance(b, dict) else getattr(b, name, default)


# ---------------------------------------------------------------------------------------------
# OpenAI-format providers (Sarvam chat, Gemini) + a fallback chain.
# The session keeps its history as content blocks (text / tool_use); this adapter converts that
# history to chat-completions messages on the way out and converts the reply back into blocks
# ({"type": "text"} / {"type": "tool_use"}), so the session loop is provider-agnostic.
# ---------------------------------------------------------------------------------------------
import json
import time

import httpx

PROVIDERS = {
    "sarvam": {"url": "https://api.sarvam.ai/v1/chat/completions", "key": "SARVAM_API_KEY",
               "auth": lambda k: {"api-subscription-key": k}},
    "gemini": {"url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "key": "GEMINI_API_KEY",
               "auth": lambda k: {"Authorization": f"Bearer {k}"}},
}
FATAL_STATUS = {401, 402, 403}           # bad key / no credits: skip this provider for the rest of the process
RETRYABLE_STATUS = {404, 408, 409, 429, 500, 502, 503, 504}  # try the next provider for this request
GEMINI_SKIP_SIGNATURE = {"google": {"thought_signature": "skip_thought_signature_validator"}}


class ProviderError(RuntimeError):
    def __init__(self, provider: str, status: int | None, message: str):
        super().__init__(f"{provider} {status or ''}: {message}".strip())
        self.provider, self.status = provider, status


def _tools_to_openai(tools: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                              "parameters": t["input_schema"]}} for t in tools]


def _messages_to_openai(system: list[dict] | str, messages: list[dict], provider: str) -> list[dict]:
    sys_text = system if isinstance(system, str) else "\n\n".join(b["text"] for b in system if block_type(b) == "text")
    out: list[dict] = [{"role": "system", "content": sys_text}]
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": m["role"], "content": c})
            continue
        if m["role"] == "user":
            texts = []
            for b in c:
                if block_type(b) == "tool_result":
                    out.append({"role": "tool", "tool_call_id": block_attr(b, "tool_use_id"), "content": block_attr(b, "content")})
                elif block_type(b) == "text":
                    texts.append(block_attr(b, "text"))
            if texts:
                out.append({"role": "user", "content": "\n".join(texts)})
            continue
        text = "".join(block_attr(b, "text", "") for b in c if block_type(b) == "text")
        calls = []
        for b in c:
            if block_type(b) != "tool_use":
                continue
            call = {"id": block_attr(b, "id"), "type": "function",
                    "function": {"name": block_attr(b, "name"), "arguments": json.dumps(block_attr(b, "input") or {}, ensure_ascii=False)}}
            extra = block_attr(b, "extra_content")
            if provider == "gemini":
                call["extra_content"] = extra or GEMINI_SKIP_SIGNATURE  # Gemini 3 needs a signature on replayed tool calls
            calls.append(call)
        msg: dict = {"role": "assistant", "content": text or None}
        if calls:
            msg["tool_calls"] = calls
        out.append(msg)
    return out


class OpenAICompatLLM:
    """Streams one chat-completions request to Sarvam or Gemini and returns content blocks."""

    def __init__(self, provider: str, model: str, effort: str | None = None, timeout: float | None = None):
        import os
        self.provider, self.model = provider, model
        self.effort = effort or settings.LLM_REASONING_EFFORT
        cfg = PROVIDERS[provider]
        self.url, self.key = cfg["url"], (os.getenv(cfg["key"]) or "").strip()
        self.headers = {**cfg["auth"](self.key), "Content-Type": "application/json"}
        # A hung model must not stall a phone call: fail fast and let the chain try the next one.
        self.timeout = httpx.Timeout(connect=5.0, read=timeout or settings.LLM_READ_TIMEOUT_S, write=10.0, pool=5.0)
        self.name = f"{provider}:{model}"

    def _body(self, system, messages, tools, stream: bool, max_tokens: int, json_mode: bool = False) -> dict:
        body = {"model": self.model, "messages": _messages_to_openai(system, messages, self.provider),
                "max_tokens": max_tokens, "stream": stream}
        if self.effort:
            body["reasoning_effort"] = self.effort
        if tools:
            body["tools"] = _tools_to_openai(tools)
        if stream and self.provider == "gemini":
            body["stream_options"] = {"include_usage": True}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        return body

    @staticmethod
    def _usage(u: dict | None) -> dict:
        u = u or {}
        cached = ((u.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
        return {"input_tokens": max(0, (u.get("prompt_tokens") or 0) - cached), "output_tokens": u.get("completion_tokens") or 0,
                "cache_read_input_tokens": cached, "cache_creation_input_tokens": 0}

    def _raise_for(self, status: int, body: str):
        try:
            j = json.loads(body)
            j = j[0] if isinstance(j, list) else j
            msg = (j.get("error") or {}).get("message") or body
        except Exception:  # noqa: BLE001
            msg = body
        raise ProviderError(self.provider, status, str(msg)[:300])

    async def stream(self, system, tools, messages, on_text) -> LLMResult:
        if not self.key:
            raise ProviderError(self.provider, 401, "API key not set")
        t0, ttft = time.perf_counter(), None
        text_parts: list[str] = []
        calls: dict[int, dict] = {}
        finish, usage = None, {}
        body = self._body(system, messages, tools, stream=True, max_tokens=4000)
        async with httpx.AsyncClient(timeout=self.timeout) as c:
            async with c.stream("POST", self.url, headers=self.headers, json=body) as r:
                if r.status_code != 200:
                    self._raise_for(r.status_code, (await r.aread()).decode(errors="replace"))
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for ch in chunk.get("choices") or []:
                        d = ch.get("delta") or {}
                        if d.get("content"):
                            if ttft is None:
                                ttft = int((time.perf_counter() - t0) * 1000)
                            text_parts.append(d["content"])
                            await on_text(d["content"])
                        for tc in d.get("tool_calls") or []:
                            slot = calls.setdefault(tc.get("index", len(calls)), {"id": None, "name": "", "args": "", "extra": None})
                            slot["id"] = tc.get("id") or slot["id"]
                            fn = tc.get("function") or {}
                            slot["name"] += fn.get("name") or ""
                            slot["args"] += fn.get("arguments") or ""
                            slot["extra"] = tc.get("extra_content") or slot["extra"]
                        finish = ch.get("finish_reason") or finish
        blocks: list[dict] = []
        if text_parts:
            blocks.append({"type": "text", "text": "".join(text_parts)})
        for i, s in sorted(calls.items()):
            try:
                args = json.loads(s["args"] or "{}")
            except json.JSONDecodeError:
                args = {"_invalid_json": s["args"]}  # router re-validation turns this into an error the model can fix
            b = {"type": "tool_use", "id": s["id"] or f"call_{int(t0 * 1000)}_{i}", "name": s["name"], "input": args}
            if s["extra"]:
                b["extra_content"] = s["extra"]
            blocks.append(b)
        stop = {"tool_calls": "tool_use", "length": "max_tokens", "content_filter": "refusal"}.get(finish or "", "end_turn")
        if calls and stop == "end_turn":
            stop = "tool_use"
        return LLMResult(blocks, stop, self._usage(usage), ttft)

    async def complete(self, system: str, user: str, max_tokens: int = 2000, json_mode: bool = False) -> str:
        if not self.key:
            raise ProviderError(self.provider, 401, "API key not set")
        body = self._body(system, [{"role": "user", "content": user}], None, stream=False, max_tokens=max_tokens, json_mode=json_mode)
        async with httpx.AsyncClient(timeout=self.timeout) as c:
            r = await c.post(self.url, headers=self.headers, json=body)
        if r.status_code != 200:
            self._raise_for(r.status_code, r.text)
        return (r.json()["choices"][0]["message"].get("content") or "").strip()


_DEAD: dict[str, str] = {}  # provider name -> reason (bad key / no credits); shared across sessions in this process
_COOLDOWN: dict[str, float] = {}  # model name -> monotonic time until which it is skipped (overloaded / timing out)


class ChainLLM:
    """Tries each provider in order. Falls through on errors that happen before any text was spoken;
    providers with a bad key or no credits are skipped for the rest of the process."""

    def __init__(self, llms: list):
        self.llms = llms
        self.last_used: str | None = None
        self.empty_replies = 0

    def _alive(self):
        now = time.monotonic()
        alive = [l for l in self.llms if l.name not in _DEAD and getattr(l, "provider", None) not in _DEAD]
        cool = [l for l in alive if _COOLDOWN.get(l.name, 0) <= now]
        alive = cool or alive  # if everything is cooling down, try anyway rather than fail
        if not alive:
            raise RuntimeError("No LLM provider available: " + "; ".join(f"{k}: {v}" for k, v in _DEAD.items()))
        return alive

    @staticmethod
    def _mark(llm, ex: Exception):
        status = getattr(ex, "status", None)
        if status in FATAL_STATUS:
            _DEAD[llm.provider] = str(ex)[:200]
        elif status == 404:
            _DEAD[llm.name] = str(ex)[:200]  # model gone; other models of the provider may still work
        elif status in {429, 500, 502, 503, 504} or isinstance(ex, (httpx.TimeoutException, httpx.TransportError)):
            _COOLDOWN[llm.name] = time.monotonic() + settings.LLM_COOLDOWN_S

    async def stream(self, system, tools, messages, on_text) -> LLMResult:
        errors = []
        for llm in self._alive():
            spoke = False

            async def track(t, _cb=on_text):
                nonlocal spoke
                spoke = True
                await _cb(t)
            try:
                for _attempt in range(2):  # an empty reply (no text, no tool call) would be dead air: ask once more
                    res = await llm.stream(system, tools, messages, track)
                    if res.content:
                        self.last_used = llm.name
                        return res
                self.empty_replies += 1
                errors.append(f"{llm.name}: empty reply twice")
                continue
            except (ProviderError, httpx.TransportError, httpx.TimeoutException) as ex:
                self._mark(llm, ex)
                errors.append(f"{llm.name}: {ex}")
                if spoke:  # half a sentence already went to the retailer; let the session's failure path handle it
                    raise
        raise RuntimeError("All LLM providers failed: " + " | ".join(errors))

    async def complete(self, system: str, user: str, max_tokens: int = 2000, json_mode: bool = False) -> str:
        errors = []
        for llm in self._alive():
            try:
                out = await llm.complete(system, user, max_tokens, json_mode)
                self.last_used = llm.name
                return out
            except (ProviderError, httpx.TransportError, httpx.TimeoutException) as ex:
                self._mark(llm, ex)
                errors.append(f"{llm.name}: {ex}")
        raise RuntimeError("All LLM providers failed: " + " | ".join(errors))


def make_llm() -> "ChainLLM":
    """Build the configured provider chain, e.g. LLM_PROVIDERS=sarvam,gemini."""
    llms: list = []
    for p in [x.strip() for x in settings.LLM_PROVIDERS.split(",") if x.strip()]:
        if p == "sarvam":
            llms.append(OpenAICompatLLM("sarvam", settings.SARVAM_CHAT_MODEL))
        elif p == "gemini":
            llms += [OpenAICompatLLM("gemini", m.strip()) for m in settings.GEMINI_MODELS.split(",") if m.strip()]
        else:
            raise ValueError(f"Unknown LLM provider {p!r}")
    return ChainLLM(llms)


def provider_status() -> dict:
    now = time.monotonic()
    return {"chain": settings.LLM_PROVIDERS, "dead": dict(_DEAD),
            "cooling_down": {k: round(v - now) for k, v in _COOLDOWN.items() if v > now}}
