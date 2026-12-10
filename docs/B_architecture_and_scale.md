# B. Product and technology architecture, and the path to 5 lakh outlets a day

## 1. The idea in one line

**The language model handles the conversation; plain code handles the commerce.** The model listens, understands and speaks in the retailer's language. Every number that matters (price, stock, quantity, total, confirmation) comes from deterministic code that the model can only reach through strict, typed tools. The model cannot invent a price, accept more than the stock, or place an order without a read-back and a clear "yes".

## 2. Prototype architecture (what is built and running)

```mermaid
flowchart LR
  subgraph Retailer side
    R[Retailer<br/>browser mic / speaker<br/>phone line in production]
  end
  subgraph Voice
    STT[Speech-to-text<br/>Sarvam saaras:v4<br/>auto language detect]
    TTS[Text-to-speech<br/>Sarvam bulbul:v3<br/>11 Indian languages]
  end
  subgraph Agent
    SES[Call session<br/>turn loop, language tag,<br/>sentence streaming]
    LLM[LLM chain<br/>Sarvam-105B → Gemini 3.5 Flash<br/>→ Flash-Lite, auto failover]
    TOOLS[16 strict tools]
  end
  subgraph Commerce core - deterministic
    OE[Order engine<br/>state machine, guards]
    REC[Recommender<br/>replenishment, cross-sell,<br/>trade-up, substitutes]
    INV[Inventory<br/>live stock minus holds]
    PLAN[Planner<br/>who to call, when]
  end
  DB[(SQLite<br/>retailers, products, history,<br/>stock, orders, records)]
  DMS[Distributor order system<br/>webhook, idempotent outbox]
  UI[Web console<br/>plan, call studio, records,<br/>data quality]

  R -- audio --> STT --> SES
  SES <--> LLM
  LLM -- tool calls --> TOOLS --> OE
  OE --> REC & INV
  SES -- sentences --> TTS -- audio --> R
  OE --> DB
  PLAN --> DB
  OE -- confirmed order JSON --> DMS
  UI <-- REST + live events --> SES
```

| Layer | Prototype choice | Why |
|---|---|---|
| **Voice interface** | Browser push-to-talk (16 kHz WAV), played back sentence by sentence | Lets anyone test without a phone line; the same session code sits behind telephony later |
| **Speech-to-text** | Sarvam `saaras:v4`, language auto-detect | Built for Indian languages and code-mixed speech (Hinglish, Tanglish); returns the language it heard, which drives language switching |
| **Text-to-speech** | Sarvam `bulbul:v3`, voice "priya" | Natural Indian voices in 11 languages; first audio plays after the first sentence, not the whole reply |
| **Language model** | Sarvam-105B first, Gemini 3.5 Flash and Flash-Lite as fallbacks | Indian-language fluency first; an automatic chain so one provider's outage or rate limit does not drop a call (bad key → skipped; overload or timeout → 2-minute cool-down) |
| **Conversation logic** | Call session + system prompt + 16 strict tools | Model decides *what to say*; tools decide *what is true* |
| **Order engine** | State machine DRAFT → READ_BACK → CONFIRMED → SUBMITTED | Confirmation only after a read-back of the exact current version and an explicit yes; any later change reopens it |
| **Recommendation engine** | Pure Python formulas over purchase history, peers and stock | Explainable, testable, same answer every time (details in C) |
| **Inventory** | Live stock = snapshot − committed orders − active 10-minute holds by other calls | Two parallel calls can never sell the same last units |
| **Data integration** | Excel workbook ingested to SQLite with 15 automatic data-quality checks; confirmed orders go through an outbox to a distributor webhook with an idempotency key and retries | Same order is never booked twice, even on network retries |
| **Console** | FastAPI + plain JS (GSAP, Lucide), live event stream | Shows the day's plan, the live call, what the rules engine allowed or blocked, and all records |

### The 16 tools the model can call
`verify_identity`, `get_retailer_brief`, `search_products`, `get_product_info`, `add_item`, `update_item`, `remove_item`, `record_offer`, `read_back`, `confirm_order`, `schedule_callback`, `log_complaint`, `escalate_to_human`, `set_dnc`, `log_market_insight`, `end_call`.

Every tool has a strict JSON schema (enums for units, outcomes, reasons). Errors come back as a code plus a plain-language hint the model follows, for example `STOCK_LIMIT` ("only 15 left; tell them honestly"), `NEEDS_UNIT_CLARIFICATION` ("ask how many pieces are in a box"), `LOW_CONFIDENCE_CONFIRM_FIRST`, `CONFIRM_LARGE_QTY`, `STALE_READBACK`, `UTTERANCE_NOT_AFFIRMATIVE`.

### One call, step by step
1. The planner picks the retailer and slot; the do-not-call flag is checked again at dial time.
2. The greeting is spoken in the retailer's preferred language, with an AI disclosure.
3. The retailer's speech → STT → text tagged with the detected language and confidence, plus which language to reply in.
4. The model calls tools (identity, brief, product search, add items) and speaks short replies; each sentence is sent to TTS as soon as it is complete.
5. `read_back` returns the exact lines and total; the model reads them out; `confirm_order` only accepts a clear yes against the current read-back version.
6. The order JSON (retailer, distributor, SKU, quantity, price, value, confirmation text and time) is written to the outbox and delivered to the distributor system.
7. Callbacks, complaints, escalations, lost sales and market insights are stored as records for follow-up.

### Measured in the prototype
| Metric | Value | Source |
|---|---|---|
| Scripted scenarios (workbook scenarios, the six surprise scenarios, extra edge cases) | 24 of 24 passing in one full live run (10 Dec) | `tests/reports/` |
| Automated unit tests | 82 passing | `pytest` |
| Median agent reply time (text in → full reply) | 3–5 s across runs (3.1 s on 9 Dec, 4.9 s on 10 Dec); occasional spikes above 20 s when Sarvam-105B is under load. Speech-to-text ~1 s; first audio ~1.4 s after the reply text starts | scenario reports, call metrics |
| LLM tokens per full order call | ~69k input, ~3.4k output (about 8 turns; whole history re-sent every turn, no caching yet) | Sarvam runs in `tests/reports/` |

## 3. Production architecture

```mermaid
flowchart TB
  subgraph Planning - nightly and intraday
    DW[(Marico data lake<br/>DMS secondary sales,<br/>distributor stock, retailer master)] --> FEAT[Feature jobs<br/>run-rate, cover days, priority]
    FEAT --> Q[Call queue per city / language / slot<br/>Kafka or SQS]
  end
  subgraph Dialler
    Q --> DIAL[Predictive dialler<br/>pacing, retries, DND/consent check]
    DIAL <--> TEL[Telephony provider<br/>SIP trunks, Indian numbers]
  end
  subgraph Voice workers - stateless, autoscaled
    TEL <--> MEDIA[Media gateway<br/>WebSocket audio, barge-in, VAD]
    MEDIA <--> W[Agent workers<br/>session logic as today]
    W <--> ASR[Streaming STT]
    W <--> SYN[Streaming TTS + phrase cache]
    W <--> LLMG[LLM gateway<br/>dedicated Sarvam-105B capacity,<br/>fallback models, prompt cache]
  end
  subgraph Commerce services
    W --> OMS[Order service<br/>same engine and rules]
    OMS --> STOCK[Stock service<br/>Redis holds + Postgres]
    OMS --> OUT[Outbox → distributor DMS APIs]
  end
  W --> REC2[(Postgres: calls, orders,<br/>callbacks, complaints)]
  REC2 --> BI[Dashboards, QA sampling,<br/>human callback desk]
```

What changes from the prototype:
- **Telephony instead of the browser.** SIP trunks from an Indian provider, a media gateway streaming audio both ways, voice-activity detection and barge-in (the retailer can interrupt).
- **Streaming STT and TTS**, so the agent starts speaking within about 1 second.
- **Postgres + Redis instead of SQLite.** Stock holds move to Redis with expiry; orders and records to Postgres.
- **Same session code, run as stateless workers.** Conversation state lives in Redis, so any worker can pick up any turn and a crashed worker loses one turn, not the call.
- **Real distributor integrations** behind the same outbox: each distributor's DMS API, with idempotency keys and a dead-letter queue for failures.

## 4. Scaling to 5 lakh outlets called in a day

### 4.1 Sizing

| Assumption | Value |
|---|---|
| Outlets to reach per day | 500,000 |
| Calling window | 9:00 to 21:00, but most shops prefer late morning and evening; plan for 10 effective hours |
| Answer rate on first attempt | ~65%; up to 3 attempts, 60 minutes apart, inside the shop's window |
| Dial attempts per day | ~750,000 |
| Average connected call | ~3 minutes (order call); ~1 minute (callback/decline) |
| Connected minutes per day | ~12 lakh minutes |

**Concurrency:** 12 lakh minutes over 600 minutes is about **2,000 simultaneous calls on average**. Calling windows cluster (10–12 and 17–20), so plan for **about 5,000 concurrent calls at peak**, plus 20% headroom.

| Component | Load at peak | How it scales |
|---|---|---|
| Telephony | ~6,000 concurrent channels | Two providers, SIP trunks spread by state; numbers registered for commercial calling |
| Agent workers | ~6,000 sessions; one 4-vCPU worker handles about 100 (I/O-bound) | ~60–80 containers on Kubernetes, autoscaled on active calls |
| STT | ~6,000 streams, but only ~40% are speaking at once | Enterprise streaming contract or self-hosted Sarvam/IndicConformer models on GPUs |
| TTS | ~1.2 billion characters per day before caching | Cache fixed phrases (greetings, read-back templates, closings) per language and voice; stream the rest |
| LLM | ~35 billion input tokens per day at the prototype's token use | **Biggest cost and capacity driver**; see 4.2 |
| Stock service | ~40k hold/release operations per minute at peak | Redis cluster, keyed by distributor + SKU |
| Order outbox | ~3 lakh orders per day (assumes ~60% conversion of connected calls) | Queue per distributor; their DMS rate limits respected |

### 4.2 The LLM is the bottleneck: four ways to cut its load 10×
1. **Prompt caching.** The system prompt and tool schemas (~8k tokens) are identical for every call; cached input is billed at ~2.5% of the normal rate on Sarvam's price list.
2. **Shorter context.** Send a compact cart state plus the last 3 turns instead of the full history each turn; target ~25k input tokens per call instead of ~69k.
3. **Right-size the model.** Use a smaller model for routine turns (greeting, identity, simple adds) and the large model only when needed; or fine-tune a 7–30B model on recorded, consented calls.
4. **Dedicated capacity.** At this volume, reserved throughput or self-hosting on GPUs in an Indian region is cheaper and gives predictable latency and data residency.

### 4.3 Rollout plan
| Phase | Scale | Gate to move on |
|---|---|---|
| Pilot | 1 distributor, 1 city, 2 languages, ~2,000 outlets/day | Order accuracy ≥ 99.5% vs. human audit; conversion within 10% of human telecallers; complaint rate not higher |
| City expansion | 10 distributors, 5 languages, ~25,000/day | Cost per order below human; less than 1% escalations caused by the agent misunderstanding |
| Regional | 4 regions, all 10 languages, ~1.5 lakh/day | Telephony and LLM capacity contracts in place; 24×7 on-call |
| National | ~5 lakh/day | Unit economics proven per region; fail-over to a second LLM and telephony provider tested monthly |

### 4.4 Reliability and safety at scale
- **Do-not-call and consent** checked at plan time and again at dial time; national DND registry respected.
- **Calling hours** enforced per state; no calls outside the shop's window.
- **Provider failover:** LLM chain (already built), two telephony providers, two TTS voices.
- **Graceful degradation:** if voice fails mid-call after an order was confirmed, the order stands and a human callback is created; if before confirmation, nothing is booked.
- **Observability:** per-call trace (turns, tool calls, latency, cost), automatic QA scoring on a sample, alerts on conversion or escalation spikes per language or region.
- **Data protection:** retailer data and recordings stay in an Indian cloud region; access by role; recordings kept only as long as the policy allows.
