# C. Business logic: how the agent decides

All decisions below are made by plain, tested code (`app/domain/`), not by the language model. Same data in, same answer out, so every recommendation can be explained to a sales manager or a retailer. The model only chooses *how to say it*.

Examples use the real synthetic data (reference date 20 Nov 2026).

---

## 1. When to call a retailer

### 1.1 Who is eligible today
A retailer is **not called** if:
- they are on the **do-not-call** list (R001, R025 and R082 in the data; checked again at dial time, and set instantly if a retailer says "don't call me" during a call);
- they have **already had a completed call today** (no-answer and technical failures don't count);
- the current time is outside **9:00–21:00** or outside **their own preferred calling window**.

### 1.2 Priority score (who first)
Each eligible retailer gets a score from 0 to about 1.1:

```
priority = 0.45 × how overdue        (days since last order ÷ usual cycle, capped at 2×, scaled to 0–1)
         + 0.30 × value percentile   (monthly value of their usual basket vs. other retailers)
         + 0.20 × stock availability (share of their recommended basket the distributor can supply today)
         + 0.05 × cross-sell chance  (a relevant product they don't buy yet, in stock)
         + 0.10 if they have an open complaint (we owe them a follow-up)
```

Why these weights: being overdue is the strongest signal that the shop is running low and an order is likely. Value decides where calling time pays back most. Availability stops us calling for orders we can't fulfil: a call that ends in "sorry, out of stock" costs goodwill.

The console shows the reasons next to every score, e.g. *"last order 14d ago vs 7d cycle (overdue)"* (Ganesh Provision Store, today's top priority at 0.97).

### 1.3 Scheduling and retries
- Retailers are slotted greedily, highest priority first, into the earliest 30-minute slot **inside their preferred window** that still has capacity.
- **Callbacks the retailer asked for are pinned first** at the exact time they gave ("5 baje ke baad").
- **No answer:** retry after 60 minutes, still inside their window, up to 3 attempts a day.

---

## 2. What products to recommend

The agent's talk track is built from the retailer's **own purchase history first**. For each product they buy:

1. **Run rate** = average monthly quantity ÷ 30.
2. **Estimated stock on hand now** = last order quantity − run rate × days since that order (never below zero). If the retailer tells us their actual stock, that replaces the estimate.
3. **Cover days** = stock on hand ÷ run rate.

Products are ranked by **lowest cover days first** (about to run out), then by value. The agent mentions at most the top 3 the retailer hasn't already asked for, each with its suggested and last quantity.

Every product is checked against **live distributor stock** (snapshot − confirmed orders − items held by other live calls). Out-of-stock products are flagged in the brief and never pushed.

---

## 3. How much to recommend

```
order horizon    = max(retailer's purchase cycle, this product's own cycle) + 2 days delivery lead time
                   (product cycle = 30 × last qty ÷ monthly qty, kept between 7 and 45 days)
need             = run rate × horizon − stock on hand
suggested qty    = 0 if need < 0.5, else round(need) (at least the minimum order)
safety cap       = never more than 1.5 × the larger of last order and monthly average
final suggestion = min(suggested qty, available stock)
```

**Example: Patel Agency (R023), Saffola Gold 5 L.** Last order 5 jars, 38 days ago; average 7 a month; shop's cycle 25 days.
Run rate = 7 ÷ 30 = 0.23 a day. Stock on hand = 5 − 0.23 × 38 → 0 (they have run out). Horizon = 25 + 2 = 27 days. Need = 0.23 × 27 ≈ 6.3 → **suggest 6 jars** (₹4,920), within the cap (1.5 × 7 = 11) and within stock (15 left, shown as "low").
For the same shop the top cross-sell is Saffola Oats 500 g (score 0.74, starter 3 packs).

Guards on what the *retailer* asks for (not just what we suggest):
- **Never above available stock.** The agent states the real available quantity and offers at most one in-stock alternative. The shortfall is logged as **lost demand** for the distributor.
- **Unusually large quantities** (more than 3× their normal, minimum 20 units) must be repeated back and confirmed. This catches speech slips like "fifteen" heard as "fifty".
- **Units are never guessed:** "box", "peti" or "carton" → the agent asks how many pieces are in one, because the data has no case sizes. "10 litre" of Saffola → the agent asks which pack (1 L or 5 L), then converts (10 L of 5 L jars = 2 jars). "Dozen" = 12.
- **Low speech-recognition confidence** (below 0.6) → the agent confirms what it heard before changing the order.

---

## 4. When to cross-sell (and when not to)

### 4.1 Which product
A product the retailer **doesn't buy yet** is scored:

```
cross-sell score = 0.35 × affinity     (bought together with what they already stock, across all 100 shops: lift)
                 + 0.30 × peer share   (share of shops of the same outlet type that stock it)
                 + 0.20 × brand match  (brand is in their preferred brands)
                 + 0.15 × label hint   (the data's cross-sell label, used only as a weak hint,
                                        because for some labels most retailers already buy the product)
```

Only products scoring **≥ 0.40** and with enough stock for a starter quantity qualify. **Starter quantity** = half the median monthly quantity of shops in the same segment (at least 1): a low-risk trial, not a big push.

**Trade-up** (bigger pack, higher margin per unit for the retailer) is offered where they buy the small pack but not the large one, e.g. Parachute 200 ml → 500 ml. The pitch is the retailer's own margin in rupees.

### 4.2 When it is allowed (enforced by the order engine)
- **Only after** the retailer's own replenishment items are in the order. Their needs come first.
- **At most one cross-sell and one trade-up per call**, never the same product twice.
- **Never** after a complaint, an escalation or a refusal in the same call.
- If the retailer says no, the agent accepts it immediately and moves to the read-back.

**Substitutes** for out-of-stock items: same product in another pack first, then same brand and size, then same brand, then another Marico brand in the same category. Only one is offered.

---

## 5. When to escalate to a human

| Trigger | Reason code | What the agent does |
|---|---|---|
| Retailer asks for a person | `customer_request` | Escalates immediately; tells them when they'll be called |
| Asks for a discount, scheme or special price | `discount_or_scheme` | Says a sales representative will call; carries on with the order if they want. **The agent never promises any price or scheme** |
| Asks for credit or payment terms | `credit_terms` | Same as above |
| Serious quality or safety complaint, or an angry retailer | `complaint_serious`, `abusive_or_angry` | Logs a complaint with a ticket number, escalates with high urgency, no selling |
| Agent keeps misunderstanding | `repeated_misunderstanding` | Hands over rather than frustrate the retailer |
| Language the voice can't speak (e.g. Assamese TTS) | `unsupported_language` | Offers Hindi or English, or a human callback |
| Legal or safety issue | `legal_or_safety` | Escalates, high urgency |
| Model fails or refuses repeatedly | scripted fallback | Code escalates and ends the call politely, without the model |

**Not escalated, handled by the agent:**
- **Busy:** schedules a callback at the time they give, then ends the call without pitching.
- **Not interested:** accepts gracefully, asks at most one gentle question, then ends the call.
- **Ordinary complaint** about a wrong, short or damaged delivery: empathises, logs it with a ticket number read out to the retailer, then asks whether they still want today's order.
- **"Don't call me again":** sets do-not-call on the spot.

---

## 6. Order confirmation rules (what makes the order trustworthy)
1. Identity must be verified (owner or authorised staff) before anything goes into the order.
2. `read_back` returns the exact lines and total; the agent reads them out from that result, never from memory.
3. `confirm_order` succeeds only if:
   - the read-back is the **latest version** (any change after it forces a fresh read-back);
   - the retailer **spoke after** the read-back;
   - their words contain **no "no", "wait" or "change"** in 10 languages ("koi baat nahi" is correctly treated as positive).
4. Stock is **held for 10 minutes** while the call is live and **committed** on confirmation, so two calls can't sell the same units.
5. The confirmed order is sent to the distributor system with an **idempotency key**, so retries never create a duplicate order.

## 7. Working with imperfect data
The data loader runs 15 automatic checks (`docs/data_quality_report.md`). Each finding is either fixed or worked around in the logic:
- **The "typical order value" field doesn't match purchase history** (correlation 0.17), so it isn't used as a guardrail; per-SKU history is used instead.
- **Some cross-sell labels point at products the retailer already buys** (13 of 13 for Saffola Oats), so labels are only a weak 15% hint.
- **There are no case or box sizes and every minimum order is 1**, so "box" orders always need clarification.
- **Orders look monthly even though the stated frequency is about 18 days**, so the order horizon uses the longer of the two cycles.
- **R001 Sharma Traders, the shop in the brief's sample call, is on the do-not-call list**, so it is never dialled. That is deliberate and shown in the console.
