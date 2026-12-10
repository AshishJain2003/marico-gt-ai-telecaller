"""Sentence chunker: turns streamed text deltas into speakable sentences for TTS."""
from __future__ import annotations

import re
from typing import Awaitable, Callable

BOUNDARY = re.compile(r"[.!?।॥]+[\"')\]]*(?:\s+|$)|\n+")


class SentenceChunker:
    """Emits a sentence at each boundary, merging fragments shorter than min_chars with the next one."""

    def __init__(self, emit: Callable[[str], Awaitable[None]], min_chars: int = 12):
        self.emit = emit
        self.buf = ""
        self.min_chars = min_chars
        self.spoken: list[str] = []

    async def feed(self, delta: str) -> None:
        self.buf += delta
        cut = 0
        for m in BOUNDARY.finditer(self.buf):
            if m.end() == len(self.buf) and not m.group(0).endswith(("\n", " ")):
                break  # boundary at the very end may be a decimal point / mid-token; wait for more text
            if m.end() - cut >= self.min_chars:
                s = self.buf[cut:m.end()].strip()
                if s:
                    self.spoken.append(s)
                    await self.emit(s)
                cut = m.end()
        self.buf = self.buf[cut:]

    async def flush(self) -> None:
        s = self.buf.strip()
        self.buf = ""
        if s:
            self.spoken.append(s)
            await self.emit(s)
