# RFC-005: Rate Limiting and Abuse Prevention

- **Status:** Accepted
- **Date:** 2026-05-05
- **Phase target:** Phase 1
- **Related:** RFC-001 (Redis), RFC-006 (billing tiers), RFC-009 (alerts), RFC-010 (failure semantics)

## Context

A naive `POST /extract` endpoint can be abused to:
- exhaust our Stripe-passthrough VLM budget,
- saturate the worker pool and block paying customers,
- mine our cache for duplicate-content fingerprinting,
- DoS via large-file or page-count spam.

A Redis token-bucket stub already exists; this RFC formalizes the design and abuse-prevention policy.

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| Defense in depth | High | nginx + API + worker each enforce something |
| Per-tier flexibility | High | Free tier limits ≠ paid tier limits |
| Predictability for customer | Medium | Surfaced via response headers |
| Operational simplicity | High | Redis-backed; no third-party WAF needed at MVP |
| 4xx-not-5xx for limit hits | High | 429 with `Retry-After`, not connection-reset |

## Algorithms considered

| Algorithm | Burst-friendly | Memory | Notes |
|---|---|---|---|
| Fixed window | No | tiny | Surge at window boundaries |
| Sliding window log | Yes | high | Log every request — too expensive at scale |
| Sliding window counter | Yes | small | Approximation; fine for our scale |
| **Token bucket** | **Yes** | **small** | Matches "burst then sustain" usage; trivial in Redis |
| Leaky bucket | No (queue-style) | small | Wrong shape for API rate limiting |

**Selected: token bucket.** Two Redis fields per key: `tokens` (float), `last` (epoch). Refill at `refill_per_sec` per second up to `capacity`. The existing `app/middleware/ratelimit.py` stub implements this — it stays.

## Limits

### Request-rate limits (per API key)

| Tier | Capacity | Refill | Burst behavior |
|---|---|---|---|
| Free | 10 | 1/sec → 60 rpm | Hard 429 on overflow |
| Pro | 60 | 1/sec → 60 rpm | 429 with `Retry-After` |
| Pro+burst | 120 | 2/sec → 120 rpm | For batch workflows |
| Enterprise | configurable | configurable | Negotiated |

### Concurrency limits (per tenant)

Separate Redis counter `concurrency:{tenant_id}` incremented on `/extract` accept, decremented on terminal job state. Cap by tier:

| Tier | Max in-flight |
|---|---|
| Free | 2 |
| Pro | 20 |
| Enterprise | configurable |

### Resource caps (per request)

| Cap | Limit | Enforced where |
|---|---|---|
| File size | 50 MB (Phase 1 default) | nginx `client_max_body_size`, API `Content-Length` check, worker hard cutoff |
| Page count | 500 | Worker after S3 download (cheaper than rejecting at upload) |
| Schema depth | 10 levels | API on `/extract` |
| Schema field count | 200 | API on `/extract` |

Defense in depth: every limit is enforced in at least two places.

### Daily VLM budget cap (per tenant)

VLM is the expensive strategy (RFC-003). To prevent a low-confidence-doc flood from blowing margin:

- Free tier: 0 VLM extractions/day (text-fast + OCR only).
- Pro: 100 VLM extractions/day soft cap; over-cap returns 402 `quota_exhausted` with upgrade link.
- Enterprise: configurable.

## Abuse signals (Phase 2)

Surface in RFC-009 dashboard; alert on:

- Sudden 10× volume spike for a key (legit batch or stolen key).
- Identical-content flood (same `sha256(file_bytes)` >100x in an hour from one tenant) — likely cache poisoning attempt or buggy retry loop.
- Abnormal failure rate (> 50% over 100 reqs) — credential test, malformed-PDF probe, malware fuzzing.
- Geographic anomaly — key used from N countries in 1 hour.
- File-magic-byte anomaly — uploads marked PDF that aren't PDF.

### Reaction tiers

| Severity | Action |
|---|---|
| Soft anomaly | Auto-throttle (downgrade to free-tier limits for 1h) + email |
| Hard anomaly | Revoke key, preserve key holder for forensics, alert operator |
| Confirmed abuse | Disable tenant, preserve evidence, manual review |

Phase 1 ships the throttle/revoke primitives. Detection rules are in Phase 2.

## 429 response

```http
HTTP/1.1 429 Too Many Requests
Retry-After: 5
X-RateLimit-Limit: 60
X-RateLimit-Remaining: 0
X-RateLimit-Reset: 1715000000

{"error": {"code": "rate_limited", "message": "..."}}
```

These headers also accompany 200 responses (Stripe-style) so clients can self-throttle.

## Decision

- Token bucket in Redis, per API key, per-tier capacity/refill.
- Per-tenant concurrency cap.
- File-size + page-count + schema-depth caps in nginx + API + worker (defense in depth).
- Per-tenant daily VLM budget cap (RFC-006 hook).
- Abuse-detection primitives (throttle/revoke) ship Phase 1; signal rules ship Phase 2.

## Consequences

**Positive**
- Predictable cost ceiling per tenant before Phase 2's full anomaly detection.
- Standard 429 + Retry-After lets SDKs (RFC-011) implement automatic backoff.
- Defense in depth survives a forgotten check in any single layer.

**Negative**
- Limits are static — power users may need lots of negotiation. Acceptable for MVP.
- Concurrency cap means a Pro user can't run >20 parallel — slightly painful for batch workflows; mitigate with batch endpoint (Phase 2) that returns immediately and processes async without occupying a slot.

**Neutral**
- Reversible: limits are config rows in `tenants` table.

## Open questions

1. IP-based shadow limits in addition to key-based? Useful against credential stuffing, but creates friction for legit corporate NAT users. Defer to Phase 2 unless attack is observed.
2. Should we publish a `GET /quota` endpoint? Yes — bake into Phase 1, lets SDKs check before submitting batch jobs.
3. Daily VLM cap reset clock — UTC midnight (simple) vs rolling 24h (smoother, more code). Start UTC; revisit on customer complaint.

## References

- Stripe rate-limit headers — https://stripe.com/docs/rate-limits
- Token-bucket reference — https://en.wikipedia.org/wiki/Token_bucket
- RFC-001, RFC-006, RFC-009, RFC-010
