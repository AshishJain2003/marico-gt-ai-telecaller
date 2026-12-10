# E. Future roadmap: from working prototype to production at Marico

## Where the prototype stands today
**Built and tested:**
- end-to-end voice and text calls in 10 Indian languages plus English;
- deterministic order engine with read-back and explicit confirmation;
- inventory holds;
- personalised recommendations;
- callbacks, complaints, escalation and do-not-call;
- structured order output to a mock distributor system;
- a web console;
- 82 unit tests and 24 scripted scenarios passing.

**Not yet production:**
- push-to-talk in a browser instead of a phone line;
- SQLite on a single machine;
- synthetic data;
- no real distributor integration;
- no security hardening or compliance sign-off.

## Phase 1: Production foundations (0–3 months)

| Workstream | What is needed |
|---|---|
| **Telephony** | Indian SIP provider with registered numbers for commercial calling; media gateway with streaming audio, voice-activity detection and **barge-in** (the retailer can interrupt); call recording with consent notice |
| **Streaming voice** | Streaming speech-to-text and text-to-speech so the agent starts replying within ~1 s; noise handling for busy shop counters; a phrase cache for fixed lines |
| **Real data** | Daily feeds from Marico's systems: retailer master, distributor-retailer mapping, secondary sales by SKU, distributor stock (ideally intraday), prices and schemes by region; data-quality checks on every load (as built today) |
| **Distributor integration** | APIs into each distributor management system for stock and order booking; idempotent order submission and status callbacks (as in the prototype's outbox); fallback to a CSV/e-mail drop where a distributor has no API |
| **Platform** | Postgres + Redis, stateless agent workers on Kubernetes in an Indian cloud region, secrets manager, single sign-on for the console |
| **Compliance** | TRAI commercial-communication rules (DND registry, calling hours, headers); DPDP Act 2023 (consent, purpose limitation, retention, retailer data rights); AI disclosure on every call (already built); legal review of call scripts |

## Phase 2: Pilot (months 3–5)
- **Scope:** one distributor, one city, two languages (e.g. Hindi + Marathi), 2,000 outlets a day.
- **Human in the loop:** a small desk takes escalations and callbacks in real time, listens to a daily sample of calls and corrects errors.
- **A/B measurement** against human telecallers and no-call control groups (see D §7).
- **Evaluation:**
  - Grow the simulated-retailer test bench with real anonymised call transcripts.
  - Every prompt or model change must pass the full scenario suite before release, as the prototype does today.
- **Exit criteria:**
  - order accuracy ≥ 99.5%;
  - conversion within 10% of human;
  - complaint and opt-out rates not higher than human calls;
  - cost per order below human.

## Phase 3: Make the agent smarter (months 4–9)

| Capability | What it adds |
|---|---|
| **Schemes and pricing engine** | Today the agent never offers discounts (it escalates instead). Next, it reads approved, region-specific schemes from a rules table and offers only those, with an audit trail |
| **Learned recommendations** | Replace fixed weights with models trained on pilot outcomes: propensity to order, cross-sell uptake by segment, quantity forecasts using seasonality and festivals (Diwali, monsoon, wedding season) |
| **Real stock of the retailer** | Capture "how much do you have left" on the call (already supported) and feed it back into forecasts; later, photo-based shelf checks via WhatsApp |
| **Credit awareness** | Read the retailer's outstanding balance and credit limit from the distributor system; avoid orders that will be blocked at billing |
| **WhatsApp follow-up** | Send the confirmed order, the complaint ticket number and the payment link on WhatsApp after the call; let retailers reorder by voice note |
| **Inbound calls** | Retailers call a number to place or change an order; the same agent and engine handle it |
| **Better voices** | Pick the voice and speaking style per region; native-speaker review of every language's greetings and phrasing |

## Phase 4: Scale (months 6–12): to 5 lakh outlets a day
- Roll out by region (see B §4.3): 25k → 1.5 lakh → 5 lakh outlets a day.
- **Cost:**
  - prompt caching and shorter context;
  - a smaller or fine-tuned model for routine turns;
  - reserved LLM capacity or self-hosting;
  - volume contracts for speech and telephony.
  - Target: **under ₹5 per connected call**.
- **Reliability:**
  - two providers each for LLM, speech and telephony, with automatic failover (the LLM chain already exists);
  - monthly fail-over drills;
  - 99.9% availability target during calling hours.
- **Operations:**
  - live dashboards for conversion, escalations, cost and latency by region and language;
  - automatic alerts;
  - weekly review of lost demand with supply planning.

## Phase 5: Beyond telecalling (12 months+)
- **Field force co-pilot.** The same brief and recommendations on the salesperson's phone before a store visit; the AI calls the outlets the salesperson won't visit this week.
- **Demand sensing.** Aggregated lost demand, competitor schemes and stock signals that retailers mention become an early-warning feed for marketing and supply.
- **New outlet onboarding.** The agent calls newly mapped outlets, introduces the range and books a first starter order.
- **Other markets.** The same platform for Marico's international General Trade, with new languages, catalogues and distributor connectors.

## Key risks and how we manage them

| Risk | Mitigation |
|---|---|
| Wrong order (mis-heard quantity or product) | Read-back + explicit yes (built); large-quantity check (built); low-confidence confirmation (built); audit sample of recordings; easy cancellation via WhatsApp |
| Retailer annoyance or opt-outs | Calls only when overdue and inside their window; one suggestion max; instant do-not-call; opt-out rate is a pilot guardrail |
| Model makes up prices or promises | Numbers only from tools (built); no discounts without the schemes engine; prompt and tool tests on every release |
| Provider outage or price change | Multi-provider chain (built for the LLM); contracts with two vendors per layer; self-hosting option |
| Regulation (TRAI, DPDP) | Compliance workstream in Phase 1; consent records; Indian data residency; retention limits |
| Distributor system variety | Adapter per DMS behind one order API; CSV fallback; outbox with retries and dead-letter queue (pattern built) |

## Team for Phase 1–2 (indicative)
- **Engineering:**
  - 1 product owner, from sales operations;
  - 1 tech lead;
  - 3 engineers (backend, voice and telephony, data);
  - 1 ML / conversation engineer.
- **Operations:** 1 QA and annotation lead; 3–4 call-desk agents for escalations and call review.
- **Part-time:** legal and compliance; one distributor partner as the pilot site.
