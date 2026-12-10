"""Scripted fake LLM with the same interface as the real LLM chain (no network)."""
from __future__ import annotations

import itertools

from app.agent.llm import LLMResult

_ids = itertools.count(1)


def text(t: str) -> dict:
    return {"type": "text", "text": t}


def tool(name: str, **inp) -> dict:
    return {"type": "tool_use", "id": f"toolu_{next(_ids):04d}", "name": name, "input": inp}


class ScriptedLLM:
    """Each call to stream() pops the next list of content blocks. Records the messages it was sent."""

    def __init__(self, responses: list[list[dict]]):
        self.responses = list(responses)
        self.calls: list[list[dict]] = []

    async def stream(self, system, tools, messages, on_text):
        self.calls.append([m for m in messages])
        blocks = self.responses.pop(0)
        for b in blocks:
            if b["type"] == "text":
                await on_text(b["text"])
        stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"
        return LLMResult(blocks, stop, {"input_tokens": 100, "output_tokens": 20,
                                        "cache_read_input_tokens": 900, "cache_creation_input_tokens": 0}, 300)
