# RFC-006: Billing Model

- **Status:** Accepted
- **Date:** 2026-05-05
- **Phase target:** Phase 1
- **Related:** RFC-003 (cost tracking), RFC-005 (limits), RFC-010 (refund on failure)

## Context

doc-extract-api is metered per use. We need a pricing model that is:
- predictable for customers (avoid Stripe-bill-shock),
- captures revenue proportional to our cost,
- hard to game,
- compatible with Stripe Billing (single-founder operations).

Comparables (verified 2026):
- Reducto — ~$0.015/page
- LlamaParse — $0.001 (text fast) → $0.09 (premium VLM)
- Unstructured.io — tiered + enterprise

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| Customer predictability | High | Surprise bills churn |
| Revenue alignment with cost | High | We pay VLM per token; we pass it through |
| Gaming resistance | Medium | Customers shouldn't beat the meter via PDF tricks |
| Stripe operational fit | High | Solo founder; default to Stripe primitives |
| Free-tier viability | High | Hook for sign-ups; capped to limit cost |

## Metering bases considered

### Option 1 — Per-document

**Pros:** simplest UX; one extraction = one charge.
**Cons:** trivially gamed (concatenate 100 invoices into one PDF for one charge); doesn't match cost (a 500-page doc costs us 500x a 1-page doc).
**Reject.**

### Option 2 — Per-page

**Pros:** matches cost roughly; Reducto/LlamaParse-comparable; intuitive for customers.
**Cons:** "page" definition wobbles for image inputs (count as 1?). Need a clear rule.
**Strong contender.**

### Option 3 — Per-output-token

**Pros:** matches LLM-style models; closely tracks our hosted-VLM cost.
**Cons:** confusing for non-AI buyers (accountants don't think in tokens); penalizes verbose schemas; gameable by minimal-schema requests.
**Reject as primary.**

### Option 4 — Hybrid (per-page floor + per-token premium for VLM)

**Pros:** captures both axes of cost.
**Cons:** confusing pricing page; harder to explain.
**Reject for Phase 1; revisit if margins compress.**

## Decision

**Per-page metering.** Image input = 1 page. PDF input = page count from `pdfplumber.open(...).pages`.

### Tiers (Phase 1 launch pricing)

| Tier | Price | Free pages/mo | Notes |
|---|---|---|---|
| Free | $0 | 100 | No CC required; text-fast + OCR only; no VLM |
| Pro | $29/mo | 5,000 included | $0.005/page over; VLM enabled with daily cap (RFC-005) |
| Pro+ | $99/mo | 25,000 included | $0.0035/page over |
| Enterprise | custom | custom | Volume pricing; SSO; custom retention |

Per-page price is intentionally below Reducto's $0.015. We can raise after we have eval data showing competitive accuracy on our verticals.

### Stripe wiring

- **Stripe Billing Meters API** (2026 GA) — one meter named `pages_extracted`.
- Worker reports a `meter_event` per successful extraction with `value=pages_processed` immediately on `status=succeeded`.
- Subscription products configured with included page allotments and overage pricing.
- Free tier is a `Subscription` to a $0 product with a meter cap; over-cap returns 402.

### Reporting cadence

**Real-time** (`meter_events` per job) over hourly batch. Real-time cost ~10x more Stripe API calls but:

- gives customers live usage in their dashboard (UX win),
- means failed extractions don't need a separate "credit" path — we never reported them in the first place.

If Stripe API spend becomes meaningful (>$50/mo), batch hourly via Stripe's bulk endpoint.

### Failure handling

- **Customer error** (corrupt PDF, schema validation): no charge, no meter event.
- **Our error** (worker OOM, upstream VLM 5xx, transient infra): no charge. Auto-credit if charged before failure was detected (use `meter_event_adjustment`).
- **Cache hit** (RFC-004): meter at 1/10th the page price. Surfaces "you saved $X via cache" in the dashboard.

### Prepaid credits (alternative path)

Phase 2 may add a prepaid credits product for customers who don't want subscriptions:
- $50 = 10,000 pages, no expiry.
- Useful for one-shot users (legal teams running a single discovery batch).
- Stripe Customer Balance, drawn down per extraction.

## Consequences

**Positive**
- Predictable: customers see "$0.005/page" and can math their own bills.
- Aligned: we pay VLM per call; we charge per page; cache hits reduce both proportionally.
- Stripe-native: no custom billing engine.

**Negative**
- Per-page is gameable by uploading huge-page-count synthetic PDFs to test our limits. Mitigate via the page-count cap (RFC-005) + abuse detection.
- Meter-event-per-job adds Stripe API latency to the worker loop (~50–100ms) — fire-and-forget via Arq follow-up job to avoid blocking.

**Neutral**
- Reversible: pricing changes are config; the meter shape (`pages_extracted`) is stable.

## Open questions

1. Should included pages roll over month-to-month? Industry default: no. Recommend: no for Pro, yes (90 days) for Enterprise.
2. Annual discounts? Recommend 2 months free on annual at Pro+ and up.
3. Charge for cache hits at all? L1 hits (Redis) are nearly free for us — could be free. L2 hits (Postgres) cost real DB I/O. Currently set both at 1/10 page price for simplicity. Revisit after 90 days of data.
4. Refund SLA — credit appears on next invoice (default) vs immediate refund-to-card. Default first; offer immediate for Enterprise.

## References

- Stripe Billing Meters — https://stripe.com/docs/billing/subscriptions/usage-based
- Reducto pricing — https://reducto.ai/pricing
- LlamaParse pricing — https://www.llamaindex.ai/pricing
- RFC-003, RFC-005, RFC-010
