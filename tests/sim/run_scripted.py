"""Level-2 scripted scenario runner (real LLM). Each scenario runs on a fresh DB copy.

Usage:
  .venv/bin/python -m tests.sim.run_scripted                 # all scenarios
  .venv/bin/python -m tests.sim.run_scripted CS01 CS13       # selected
Costs real API money (~ a few INR per scenario at Opus pricing); the report shows measured cost.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import yaml

from app.agent.llm import make_llm
from app.agent.session import AgentSession
from app.config import ROOT, settings
from app.db import connect
from app.domain.records import IST
from app.domain.repo import Repo
from app.ingest import ingest
from tests.sim.assertions import check

SCEN = yaml.safe_load((ROOT / "tests" / "scenarios" / "scenarios.yaml").read_text())
CLOSERS = ["bas itna hi, dhanyavaad", "theek hai, rakhta hoon"]
NOW = datetime(2026, 11, 20, 12, 15, tzinfo=IST)


def fresh_db() -> tuple:
    tmp = Path(tempfile.mkdtemp(prefix="scen_"))
    conn = connect(tmp / "s.db")
    ingest(conn, write_report=False)
    return conn, tmp


async def run_one(sid: str, spec: dict, llm_factory=make_llm) -> dict:
    conn, tmp = fresh_db()
    orig_out = settings.OUTPUT_DIR
    settings.OUTPUT_DIR = tmp / "out"
    try:
        repo = Repo(conn)
        llm = llm_factory()
        s = AgentSession(conn, repo, spec["retailer"], llm, mode="text", now=NOW)
        s.start()
        transcript = [("agent", s.messages[1]["content"])]
        cart_after, reply_langs, latencies = {}, [], []
        lines = [l if isinstance(l, dict) else {"text": l} for l in spec["lines"]]
        for i, l in enumerate(lines, 1):
            if s.ended:
                break
            r = await s.run_turn(l["text"], l.get("lang", "hi-IN"), l.get("conf", 0.95))
            transcript += [("retailer", l["text"]), ("agent", r["reply"])]
            cart_after[i] = {k: v.qty for k, v in s.engine.lines.items()}
            if r["reply"]:
                reply_langs.append(r["lang"])
            latencies.append(r["latency_ms"])
        for c in CLOSERS:
            if s.ended:
                break
            r = await s.run_turn(c, "hi-IN", 0.95)
            transcript += [("retailer", c), ("agent", r["reply"])]
            latencies.append(r["latency_ms"])
        ctx = {"conn": conn, "call_id": s.call_id, "engine": s.engine, "cart_after_turn": cart_after,
               "reply_langs": reply_langs}
        results = {k: check(k, v, ctx) for k, v in spec["expect"].items()}
        passed = all(ok for ok, _ in results.values())
        return {"id": sid, "name": spec["name"], "passed": passed,
                "checks": {k: {"ok": ok, "detail": d} for k, (ok, d) in results.items()},
                "ended": s.ended, "median_turn_ms": sorted(latencies)[len(latencies) // 2] if latencies else None,
                "est_cost_inr": s._cost_inr(), "usage": s.usage, "transcript": transcript,
                "provider": getattr(llm, "last_used", None)}
    finally:
        settings.OUTPUT_DIR = orig_out
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)


def write_report(results: list[dict]) -> Path:
    out = ROOT / "tests" / "reports"
    out.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M")
    (out / f"scripted-{ts}.json").write_text(json.dumps(results, indent=2, ensure_ascii=False, default=str))
    n = sum(r["passed"] for r in results)
    md = [f"# Scripted scenario report ({ts})", "",
          f"**{n}/{len(results)} passed** · providers `{settings.LLM_PROVIDERS}` · used `{', '.join(sorted({r.get('provider') or '?' for r in results}))}` · "
          f"total est. LLM cost INR {sum(r['est_cost_inr'] for r in results):.1f}", "",
          "| ID | Scenario | Result | Median turn ms | Est. cost INR | Failed checks |", "|---|---|---|---|---|---|"]
    for r in results:
        failed = "; ".join(f"{k}: {v['detail']}" for k, v in r["checks"].items() if not v["ok"])
        md.append(f"| {r['id']} | {r['name']} | {'PASS' if r['passed'] else 'FAIL'} | {r['median_turn_ms']} | "
                  f"{r['est_cost_inr']:.2f} | {failed.replace('|', '/')} |")
    md += ["", "## Transcripts", ""]
    for r in results:
        md.append(f"### {r['id']} {r['name']} - {'PASS' if r['passed'] else 'FAIL'}")
        md += [f"- **{who}:** {txt}" for who, txt in r["transcript"] if txt]
        md.append("")
    p = out / f"scripted-{ts}.md"
    p.write_text("\n".join(md) + "\n")
    (out / "scripted-latest.md").write_text("\n".join(md) + "\n")
    return p


async def main(ids: list[str]):
    ids = ids or list(SCEN)
    results = []
    for sid in ids:
        t0 = time.time()
        r = await run_one(sid, SCEN[sid])
        print(f"{sid:5s} {'PASS' if r['passed'] else 'FAIL'}  {time.time() - t0:5.1f}s  INR {r['est_cost_inr']:.2f}  "
              + "; ".join(f"{k}={v['detail']}" for k, v in r["checks"].items() if not v["ok"]))
        results.append(r)
    p = write_report(results)
    print(f"\n{sum(r['passed'] for r in results)}/{len(results)} passed -> {p}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
