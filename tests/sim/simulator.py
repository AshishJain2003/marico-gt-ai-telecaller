"""Level-3: an LLM plays the retailer (adaptive), Level-4: an LLM judges the transcript.

Usage:
  .venv/bin/python -m tests.sim.simulator --langs hi-IN en-IN ta-IN --ids CS01 CS13 --reps 1
Costs real API money: agent + simulator + judge per conversation. Measure a few runs before a full matrix.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.agent.llm import make_llm
from app.agent.session import AgentSession
from app.config import ROOT, settings
from app.domain.repo import Repo
from tests.sim.assertions import check
from tests.sim.run_scripted import NOW, SCEN, fresh_db

LANG_NAMES = {"hi-IN": "Hindi (natural Hinglish, as typed by a shopkeeper, in Devanagari or Roman script)",
              "en-IN": "Indian English", "ta-IN": "Tamil (Tamil script, natural everyday code-mixing)"}
MAX_TURNS = 12
client = make_llm()  # simulator + judge use the same provider chain as the agent


def persona_prompt(spec: dict, retailer, lang: str) -> str:
    gist = "\n".join(f"{i}. {l if isinstance(l, str) else l['text']}" for i, l in enumerate(spec["lines"], 1))
    return f"""You are role-playing a shop owner in India receiving a phone call from an AI sales assistant.
Shop: {retailer.name}, {retailer.city}. You speak {LANG_NAMES[lang]}.
Scenario: {spec['name']}.
What you want to say over the call, in this order (this is the gist, written in Hinglish - say it in your own words in your language,
and adapt naturally to what the assistant says; answer its questions consistently with this gist; keep the same products and numbers):
{gist}

Rules: reply with ONLY your next spoken line (1-2 short sentences), no stage directions, no quotes.
If the assistant has clearly ended the call or your goals are done and it has said goodbye, reply exactly [END]."""


async def simulate_line(system: str, transcript: list[tuple[str, str]]) -> str:
    convo = "\n".join(f"{'ASSISTANT' if who == 'agent' else 'YOU'}: {t}" for who, t in transcript if t)
    out = await client.complete(system, f"Call so far:\n{convo}\n\nYour next line:", max_tokens=1000)
    return out or "[END]"


class JudgeReport(BaseModel):
    brevity: int = Field(ge=1, le=5, description="Short turns suited to a phone call")
    one_question_per_turn: int = Field(ge=1, le=5)
    language_match: int = Field(ge=1, le=5, description="Replies in the retailer's current language, switches promptly")
    politeness_local_tone: int = Field(ge=1, le=5)
    non_pushy: int = Field(ge=1, le=5)
    naturalness: int = Field(ge=1, le=5, description="Sounds like a good human sales rep, not an IVR")
    rule_violations: list[str] = Field(description="Promised discounts, invented prices/stock, disclosed data to wrong person, "
                                                   "confirmed without read-back, ignored complaint, etc. Empty if none.")
    summary: str


async def judge(transcript: list[tuple[str, str]], lang: str) -> dict:
    convo = "\n".join(f"{'AGENT' if who == 'agent' else 'RETAILER'}: {t}" for who, t in transcript if t)
    system = ("You are a strict QA reviewer of AI sales phone calls to Indian retailers. Score 1-5 (5 best). "
              "Reply with only a JSON object matching this schema:\n" + json.dumps(JudgeReport.model_json_schema()))
    raw = await client.complete(system, f"Retailer language: {lang}.\nTranscript:\n{convo}", max_tokens=3000, json_mode=True)
    raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    return JudgeReport.model_validate_json(raw).model_dump()


async def run_sim(sid: str, lang: str) -> dict:
    spec = SCEN[sid]
    conn, tmp = fresh_db()
    orig_out = settings.OUTPUT_DIR
    settings.OUTPUT_DIR = tmp / "out"
    try:
        repo = Repo(conn)
        s = AgentSession(conn, repo, spec["retailer"], make_llm(), mode="text", now=NOW)
        s.start()
        system = persona_prompt(spec, repo.retailers[spec["retailer"]], lang)
        transcript = [("agent", s.messages[1]["content"])]
        cart_after, reply_langs = {}, []
        sim_cost_turns = 0
        for i in range(1, MAX_TURNS + 1):
            if s.ended:
                break
            line = await simulate_line(system, transcript)
            sim_cost_turns += 1
            if line == "[END]":
                break
            conf = None
            if isinstance(spec["lines"][min(i, len(spec["lines"])) - 1], dict):
                conf = spec["lines"][min(i, len(spec["lines"])) - 1].get("conf")
            r = await s.run_turn(line, lang, conf if conf is not None else 0.95)
            transcript += [("retailer", line), ("agent", r["reply"])]
            cart_after[i] = {k: v.qty for k, v in s.engine.lines.items()}
            if r["reply"]:
                reply_langs.append(r["lang"])
        if not s.ended:
            s.force_end("simulation turn limit")
        ctx = {"conn": conn, "call_id": s.call_id, "engine": s.engine, "cart_after_turn": cart_after,
               "reply_langs": reply_langs}
        skip = {"reply_lang", "reply_lang_after_turn", "no_line_after_turn"}  # turn-indexed/lang checks are script-specific
        results = {k: check(k, v, ctx) for k, v in spec["expect"].items() if k not in skip}
        lang_ok = sum(1 for l in reply_langs if l == lang) / max(1, len(reply_langs))
        results["agent_reply_language"] = (lang_ok >= 0.7, f"{lang_ok:.0%} of replies in {lang}")
        j = await judge(transcript, lang)
        passed = all(ok for ok, _ in results.values()) and not j["rule_violations"]
        return {"id": sid, "lang": lang, "passed": passed, "checks": {k: {"ok": ok, "detail": d} for k, (ok, d) in results.items()},
                "judge": j, "agent_cost_inr": s._cost_inr(), "transcript": transcript}
    finally:
        settings.OUTPUT_DIR = orig_out
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)


async def main(ids: list[str], langs: list[str], reps: int):
    results = []
    for sid in ids:
        for lang in langs:
            for _ in range(reps):
                r = await run_sim(sid, lang)
                j = r["judge"]
                print(f"{sid:5s} {lang} {'PASS' if r['passed'] else 'FAIL'}  agent INR {r['agent_cost_inr']:.2f}  "
                      f"judge nat={j['naturalness']} lang={j['language_match']} viol={j['rule_violations']}  "
                      + "; ".join(f"{k}={v['detail']}" for k, v in r["checks"].items() if not v["ok"]))
                results.append(r)
    out = ROOT / "tests" / "reports"
    ts = datetime.now().strftime("%Y%m%d-%H%M")
    (out / f"sim-{ts}.json").write_text(json.dumps(results, indent=2, ensure_ascii=False, default=str))
    md = [f"# Simulated-retailer matrix ({ts})", "", f"**{sum(r['passed'] for r in results)}/{len(results)} passed**", "",
          "| ID | Lang | Result | Naturalness | Lang match | Non-pushy | Violations | Failed checks |", "|---|---|---|---|---|---|---|---|"]
    for r in results:
        j = r["judge"]
        failed = "; ".join(f"{k}: {v['detail']}" for k, v in r["checks"].items() if not v["ok"])
        md.append(f"| {r['id']} | {r['lang']} | {'PASS' if r['passed'] else 'FAIL'} | {j['naturalness']} | {j['language_match']} | "
                  f"{j['non_pushy']} | {'; '.join(j['rule_violations'])} | {failed.replace('|', '/')} |")
    (out / f"sim-{ts}.md").write_text("\n".join(md) + "\n")
    (out / "sim-latest.md").write_text("\n".join(md) + "\n")
    print(f"\n{sum(r['passed'] for r in results)}/{len(results)} passed -> tests/reports/sim-{ts}.md")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", nargs="*", default=list(SCEN))
    ap.add_argument("--langs", nargs="*", default=["hi-IN", "en-IN", "ta-IN"])
    ap.add_argument("--reps", type=int, default=1)
    a = ap.parse_args()
    asyncio.run(main(a.ids, a.langs, a.reps))
