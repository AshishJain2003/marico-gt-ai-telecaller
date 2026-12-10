# D. Business impact assessment

The aim isn't only cheaper telecalling. It is a **sales channel that reaches every outlet on the right day, in its own language, with a personalised basket**: something a human team can't do economically for the long tail of small shops.

Figures come from three sources, and every assumption is listed so it can be swapped for Marico's real numbers:
- **Measured:** the prototype's own test calls.
- **Data:** the synthetic workbook (100 retailers, 20 SKUs, 1,000 history rows).
- **Assumption:** clearly labelled.

---

## 1. Calling productivity

| | Human telecaller | AI agent |
|---|---|---|
| Calls handled at the same time | 1 | Thousands (limited only by telephony and model capacity) |
| Connected calls per day | ~70 (assumption: ~120 dials, 8-hour shift) | No practical limit; sized for 5 lakh outlets a day (see B) |
| Hours | Office shift | The retailer's own preferred window, 9:00–21:00, every day |
| Languages | 1–2 per person | 10 Indian languages + English, switching mid-call |
| Preparation per call | Looks up history manually, if at all | Brief computed in milliseconds: last order, stock cover, suggested quantities, stock at distributor |
| After-call work | Manual order entry, notes | Structured order sent to the distributor system automatically; callbacks, complaints and lost sales recorded |

**Implication:** human telecallers move from routine replenishment calls to high-value work, such as new outlet activation, escalations, schemes and disputes. The agent hands those over with full context.

## 2. Retailer engagement
- **Right time:** calls land inside the shop's preferred window; callbacks happen at the time the retailer asked for ("5 baje ke baad").
- **Right language:** starts in the preferred language and follows a switch instantly (measured: Hindi → English mid-call keeps the order intact).
- **Relevant, not pushy:** recalls their last order, suggests quantities from their own run rate, and makes at most one cross-sell. A "no" is accepted immediately.
- **Problems get fixed:** complaints get a ticket number on the call, and serious ones go to a human with high priority. A follow-up call is boosted in the next day's priority.
- **Respect:** do-not-call honoured instantly; AI disclosure at the start of every call.

## 3. Order conversion
Conversion improves because calls happen **when the retailer is actually running low**:
- **When to call:** priority is driven 45% by how overdue the shop is. In the data, 21 of 96 eligible retailers are already past their usual cycle today.
- **What to offer:** we don't call to sell what isn't there. The brief only pushes products the distributor can supply. In the data, **160 of 997 recommended lines (16%) are limited by distributor stock**, so a human working from history alone would promise items that can't be delivered.
- **Fewer drop-offs:** ambiguity ("10 litre", "2 box", "thoda zyada") is resolved on the call instead of becoming a wrong order and a complaint later.

**Target for the pilot (assumption):** conversion of connected calls within 10% of the best human telecallers in month 1, and equal or better by month 3, as conversation quality is tuned on real calls.

## 4. Average order value
Three levers, all from data:
1. **Complete replenishment.** The agent walks through the top 3 items running out, not just what the retailer remembers. The average recommended basket (stock-capped) is **₹12,628**, while the "typical order value" field averages **₹6,336**. That field is unreliable (see the data-quality report), so treat this only as a sign of headroom.
2. **Cross-sell.** Every retailer has at least one qualified cross-sell candidate. The average starter quantity is worth **₹1,089**. At 20% acceptance (assumption) that adds about **₹220 per order**.
3. **Trade-up.** 77 of 100 retailers buy a small pack but not the bigger one, e.g. Parachute 200 ml → 500 ml. The pitch is the retailer's own extra margin per unit.

## 5. Assortment penetration
- Retailers buy on average **10 of the 20 SKUs**. Each call can introduce one new SKU at a low-risk starter quantity, chosen by what similar shops stock and what sells together.
- Every offer and its result is recorded (`offers` table), so we can measure **new SKUs per outlet per month** and learn which pitches work in which segment and language.
- **Lost demand is captured.** When stock limits an order, the shortfall is logged by SKU and distributor. This tells supply planning what to replenish; today that demand is simply invisible.

## 6. Cost per order

### 6.1 AI cost per call (using Sarvam's published pay-as-you-go prices; check the live pricing page before quoting)

| Item | Basis | Per connected order call (~3 min) |
|---|---|---|
| Language model | Measured ~69k input + ~3.4k output tokens per call; Sarvam-105B ₹10 / ₹25 per million tokens (introductory list price) | ₹0.78 |
| Speech-to-text | ~1.2 min of retailer speech (only speech is sent); ₹30 per audio hour | ₹0.60 |
| Text-to-speech | ~1,200 characters spoken; ₹30 per 10,000 characters (Bulbul v3) | ₹3.60 |
| Telephony | Assumption: ₹0.50 per minute outbound | ₹1.50 |
| Hosting, storage, monitoring | Assumption | ₹0.30 |
| **Total** | | **≈ ₹6.80** |

A call that ends without an order (callback, decline) is about 1 minute: **≈ ₹2.50**. An unanswered attempt: **≈ ₹0.20**.

**With the optimisations in B §4.2** (prompt caching, shorter context, cached fixed phrases for TTS, negotiated volume rates) the order call falls to roughly **₹4–5**. Text-to-speech and telephony then dominate, not the AI model.

### 6.2 Cost per order: AI vs. human

| | Human telecaller | AI agent |
|---|---|---|
| Monthly cost | ₹32,000 fully loaded: salary, seat, telephony, supervision (assumption) | — |
| Orders per month | ~70 connected × 40% conversion × 24 days ≈ 670 (assumption) | — |
| **Cost per order** | **≈ ₹48** | **≈ ₹8.40** at 60% conversion: (0.6 × ₹6.80 + 0.4 × ₹2.50) ÷ 0.6 |

**About 80% lower cost per order** at today's list prices, before optimisation. Even at half the assumed conversion (30%), the AI cost per order is about ₹13: (0.3 × ₹6.80 + 0.7 × ₹2.50) ÷ 0.3, still about a quarter of the human cost.

### 6.3 At national scale (5 lakh outlets a day)
Assumptions: ~80% of targeted outlets connect after retries (4 lakh calls); 60% of connected calls convert (2.4 lakh orders a day).

| | Per day |
|---|---|
| AI cost: 2.4 lakh order calls × ₹6.80 + 1.6 lakh short calls × ₹2.50 + ~3.5 lakh unanswered attempts × ₹0.20 | **≈ ₹21 lakh** (≈ ₹14 lakh after optimisation, at ₹4.50 per order call and ₹1.50 per short call) |
| The same connected calls with human telecallers: 4 lakh ÷ 70 per person ≈ 5,700 telecallers × ₹1,330 a day | **≈ ₹76 lakh** |

The bigger prize is reach, not savings. Most small outlets are never called today because a human call costs more than the order earns; at ₹4–8 per call they become profitable to serve weekly.

## 7. How we would prove it (pilot measurement)
Run a 6-week A/B pilot with one distributor in one city:
- **Groups:** matched groups of outlets get AI calls, human calls or no calls (the current visit-only route).
- **Primary KPIs:**
  - order conversion per connected call;
  - average order value;
  - new SKUs per outlet;
  - cost per order;
  - order accuracy, from an audit of AI orders against call recordings, target ≥ 99.5%.
- **Guardrail KPIs:**
  - complaint rate;
  - do-not-call opt-out rate;
  - escalation rate;
  - retailer satisfaction (a one-question SMS after the call).
- **Instrumentation already in the prototype:**
  - per-call outcome;
  - tokens, speech seconds, characters spoken and estimated cost;
  - offers made and accepted;
  - lost demand;
  - every tool call with what the rules engine allowed or blocked.

## Sources for prices
- Sarvam pricing (official): https://docs.sarvam.ai/api/getting-started/pricing. LLM ₹10 input / ₹25 output per million tokens, marked introductory; STT about ₹0.49 per minute. Third-party summaries list different LLM rates (e.g. ₹15 / ₹60), so check the live page and your dashboard before quoting.
- TTS ₹30 per 10,000 characters for Bulbul v3, from a September 2026 price summary (convo360.ai). Not confirmed on the official page.
- Telephony and human-telecaller costs are planning assumptions, to be replaced with Marico's actual contracts and payroll figures.
