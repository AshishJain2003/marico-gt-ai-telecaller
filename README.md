# Marico GT AI Telecaller (prototype)

An AI sales agent that phones General Trade retailers. It verifies identity, recalls their history, recommends what they're running low on, captures the order in their language, reads it back, gets an explicit yes, and sends a structured order to a (mock) distributor system.

## Submission documents (brief §5)
| Deliverable | Where |
|---|---|
| A. Working prototype | this repository (run it with the steps below) |
| B. Architecture + roadmap to 5 lakh outlets/day | [docs/B_architecture_and_scale.md](docs/B_architecture_and_scale.md) |
| C. Business logic (when to call, what, how much, cross-sell, escalation) | [docs/C_business_logic.md](docs/C_business_logic.md) |
| D. Business impact assessment | [docs/D_business_impact.md](docs/D_business_impact.md) |
| E. Future roadmap | [docs/E_roadmap.md](docs/E_roadmap.md) |
| Live demo script (incl. all six surprise scenarios) | [docs/demo_script.md](docs/demo_script.md) |
| Data-quality report | [docs/data_quality_report.md](docs/data_quality_report.md) |

**Core idea: the AI model does the talking; code enforces the commerce rules.** The model can only change an order through tools backed by a deterministic order engine. That engine enforces stock limits, unit clarification, billing prices (no discounts), read-back before confirmation, explicit-yes checks and offer limits.

## Setup
```bash
cd marico-telecaller
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env          # then set SARVAM_API_KEY (AI + voice) and GEMINI_API_KEY (backup AI)
.venv/bin/python -m app.ingest   # builds data/marico.db + docs/data_quality_report.md
```

## AI and voice providers
| Part | Provider | Setting |
|---|---|---|
| Conversation AI (main) | Sarvam `sarvam-105b` | `SARVAM_API_KEY` |
| Conversation AI (backup) | Gemini `gemini-3.5-flash`, then `gemini-3.5-flash-lite` | `GEMINI_API_KEY` |
| Speech-to-text / text-to-speech | Sarvam `saaras:v4` / `bulbul:v3` (voice `priya`) | `SARVAM_API_KEY` |

The AI providers are tried in order (`LLM_PROVIDERS=sarvam,gemini`). A provider with a bad key or no credits is skipped
for the rest of the run; an overloaded or slow model is skipped for 2 minutes.

## Run
| What | Command |
|---|---|
| Web console (today's plan, call studio, records; ⌘K to jump anywhere) | `.venv/bin/uvicorn app.api.main:app --port 8000` → http://localhost:8000 |
| Terminal conversation | `.venv/bin/python -m app.agent.cli R023` |
| Unit tests (no API key needed, 82 tests) | `.venv/bin/python -m pytest` |
| Scripted scenarios (real AI; uses Sarvam credits) | `.venv/bin/python -m tests.sim.run_scripted` (or e.g. `... run_scripted CS01 CS13`) |
| Simulated-retailer matrix (real AI; uses more credits) | `.venv/bin/python -m tests.sim.simulator --ids CS01 CS05 --langs hi-IN en-IN ta-IN` |
| First Sarvam call (TTS → WAV → STT) | `.venv/bin/python -m app.voice.first_call` |
| Voice vendor check, all languages (Sarvam) | `.venv/bin/python -m app.voice.spike` |

Reports are written to `tests/reports/` (`scripted-latest.md`, `sim-latest.md`).

## Demo retailers
- **R023 Patel Agency, Delhi (Hindi):**
  - Distributor D003 has only 11 Parachute 500 ml, which tests the stock cap.
  - Buys the 200 ml normal, jasmine and aloe vera packs ("chhoti bottle" is ambiguous).
  - Buys Saffola Gold in 1 L and 5 L ("10 litre" needs a pack choice).
  - Cross-sell candidate: Saffola Oats.
- **R070 Om Provisions, Chennai (Tamil):** Parachute 200 ml is out of stock at D007; the 500 ml pack is offered instead.
- **R001 Sharma Traders** (the brief's own example): blocked as do-not-call.

## Layout
```
app/ingest.py            Excel → SQLite + data-quality report
app/domain/              business logic (no LLM): features, recommender, planner, brief,
                         resolver, quantity, inventory (holds), order_engine, records
app/agent/               system prompt, 16 strict tools + router, session loop, language detection,
                         llm.py: Sarvam/Gemini adapter + fallback chain
app/voice/               Sarvam STT/TTS adapters (official sarvamai SDK), first_call + spike scripts
app/api/main.py          FastAPI: plan, calls (text/voice), SSE events, records, CSV, mock DMS
web/                     console: plain HTML/CSS/JS, no build step; GSAP (animation), Lucide (icons) and the
                         Inter font are vendored in web/vendor/ so the demo works offline; push-to-talk WAV capture
tests/unit/              82 tests (engine rules, plan expected values, fake-LLM agent loop, API)
tests/scenarios/         24 scripted scenarios with database-state assertions
tests/sim/               scripted runner, simulated retailer + judge
```

## Status
| Phase | State |
|---|---|
| 1 Data + DQ report | ✅ tested |
| 2 Business logic (expected values from the plan) | ✅ tested |
| 3 Order engine, tools, holds | ✅ tested |
| 4 Agent loop | ✅ live on Sarvam `sarvam-105b`, Gemini as backup |
| 5 API + console | ✅ tested; redesigned console |
| 6 Scenario harness | ✅ 24/24 scripted scenarios passed live in one full run on 10 Dec, including automatic failover to Gemini mid-run (see `tests/reports/scripted-20261210-1655.md`) |
| 7 Push-to-talk voice | ✅ live: Sarvam STT/TTS round trip verified through the API |
| 12 Written deliverables B–E, demo script, deck | ✅ done (`docs/`) |
| 8 Streaming voice (barge-in), 10 telephony | ⏳ optional, not built (production roadmap, see docs/E) |
