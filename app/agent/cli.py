"""Typed conversation in the terminal (real LLM). Usage: .venv/bin/python -m app.agent.cli R023 [--lang hi-IN]"""
from __future__ import annotations

import argparse
import asyncio
import json

from app.agent.language import guess_typed_language
from app.agent.llm import make_llm
from app.agent.session import AgentSession
from app.db import connect
from app.domain.repo import Repo


async def main(rid: str, lang: str | None):
    conn = connect()
    repo = Repo(conn)

    def on_event(kind, data):
        if kind == "tool":
            mark = "✓" if data["ok"] else f"✗ {data['error_code']}"
            print(f"    [tool] {data['tool']} {json.dumps(data['input'], ensure_ascii=False)} {mark}")

    s = AgentSession(conn, repo, rid, make_llm(), on_event=on_event)
    print(f"AGENT: {s.start()['greeting']}")
    while not s.ended:
        try:
            text = input("RETAILER> ").strip()
        except (EOFError, KeyboardInterrupt):
            s.force_end("cli exit")
            break
        if not text:
            continue
        r = await s.run_turn(text, lang or guess_typed_language(text, s.pref_lang), 0.95)
        print(f"AGENT ({r['lang']}, {r['latency_ms']} ms): {r['reply']}")
    print("Cart:", json.dumps(s.engine.cart_view(), ensure_ascii=False, indent=2))
    print(f"Est. LLM cost INR {s._cost_inr()}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("retailer_id")
    ap.add_argument("--lang", default=None)
    a = ap.parse_args()
    asyncio.run(main(a.retailer_id, a.lang))
