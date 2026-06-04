# RFC-011: SDK Design and Versioning

- **Status:** Accepted
- **Date:** 2026-05-05
- **Phase target:** Phase 2
- **Related:** RFC-005 (rate-limit headers), RFC-010 (idempotency, error contract)

## Context

A REST API without a good SDK is friction. Customers integrating doc-extract-api will:
- want native types in Python or TypeScript,
- want automatic retry/backoff (per RFC-005 headers and RFC-010 idempotency),
- want streaming for batch endpoints,
- not want to read OpenAPI YAML by hand.

We must ship at least one SDK at Phase 2 launch.

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| DX quality (autocomplete, types) | High | The reason SDKs exist |
| Maintenance burden | High | Solo founder; auto-gen >> hand-written |
| Cost | Medium | Paid SDK gen tools exist; budget matters |
| Retry/idempotency built-in | High | Customers expect Stripe-level robustness |
| Multi-language reach | Medium | Python + TS cover ~85% of buyers |
| Spec coupling | Medium | OpenAPI from FastAPI is the source of truth |

## Languages

### Priority

1. **Python** — buyer's stack. Accountants/ops use Jupyter and pandas. AI-infra teams default Python. Ship Day 1.
2. **TypeScript** — frontend integration, Vercel/Next.js apps, internal tools. Ship Day 1 if generation is automatic; else Phase 2 v2.
3. **Go, Java, Ruby** — defer until paying customer asks. Each is 1–2 weeks of generator-tuning + docs.

### Why not generate all 6 from day 1

Each generated SDK is a maintenance surface — issues, examples, docs, releases. 6 SDKs = 6× the support load. Stripe ships 8; we'll ship when we have customer demand for each.

## Generator options (verified 2026)

### Hand-written

**Pros:** full control, idiomatic per language.
**Cons:** can't keep up with API growth; solo founder cannot maintain N hand-written SDKs.
**Verdict:** Reject as primary; use for thin "hand-polish" wrapper layers if needed.

### OpenAPI Generator (open source)

**Pros:** free; covers many languages.
**Cons:** generated DX is mediocre; templates are dated; output requires significant post-processing.
**Verdict:** Reject — DX gap kills adoption.

### Stainless

**Pros:** highest-quality generated SDKs in 2026 (Anthropic, OpenAI, Cloudflare use it). Idiomatic per language. Built-in retry, idempotency, streaming, pagination.
**Cons:** paid (~$500–$2000/mo depending on languages and plan in 2026); enterprise sales cycle.
**Verdict:** First choice if budget permits and revenue trajectory supports it.

### Speakeasy

**Pros:** competitive quality; free tier exists; mid-priced commercial.
**Cons:** smaller ecosystem than Stainless; some language ports lag.
**Verdict:** Strong second choice. Likely starting point if Stainless is out of budget.

### Fern

**Pros:** open-core (free for OSS-style use), used by Cohere. Active in 2026.
**Cons:** quality slightly behind Stainless/Speakeasy.
**Verdict:** Backstop for pure cost-conscious approach.

## Decision

- **Phase 2 launch:** Speakeasy (Python + TypeScript) on the free/starter tier. Re-evaluate at $20k MRR.
- **Phase 3 enterprise:** migrate to Stainless when languages 3+ are needed and budget supports it.
- **Spec source of truth:** FastAPI's auto-generated OpenAPI 3.1, post-processed via a small build script (rename auto-generated names, add examples, set `x-fern-*` / Speakeasy hints).

## SDK behavior contract

Both languages must implement (these are the table-stakes that distinguish a good SDK):

### Auth

```python
client = DocExtract(api_key="...")
# or
client = DocExtract.from_env()  # reads DOCEXTRACT_API_KEY
```

### Automatic retry

- 429 / 5xx: exponential backoff with jitter (matches RFC-005 headers).
- Honor `Retry-After`.
- Max retries: 3 by default, configurable.

### Idempotency

- Each `client.extract(...)` call generates a UUID `Idempotency-Key` automatically.
- Customer can override: `client.extract(..., idempotency_key="my-key")`.

### Streaming for batch

```python
for result in client.batch.extract(files=[...]):
    print(result)  # yields per-doc result as workers finish
```

### Errors

- `DocExtractError` base class.
- Subclasses per `error.code` (e.g. `PDFCorruptError`, `RateLimitedError`).
- All carry `code`, `message`, `request_id`, `doc_url`.

### Telemetry

- Optional `client.with_logger(...)` for request/response logging (with PII-safe defaults).

## Versioning

- **Semver.** `1.0.0` ships with public launch. Breaking changes bump major.
- **Deprecation policy:** N-month deprecation warning via response header `X-API-Deprecated: <feature>; sunset=<date>` and SDK warning logs.
- **API/SDK version coupling:** SDK pinned to API minor version (`docextract-1.2.x` works with API 1.2.y). Explicit override available.

## Distribution

- **PyPI**: `docextract` (or fallback name if taken).
- **npm**: `@docextract/sdk`.
- **CI auto-publish** on git tag (`v1.2.0`). Manual approval gate for major versions.

## Docs site

- Mintlify (best DX, ~$150/mo) or Fumadocs (free, self-hosted, more setup) at Phase 2. Recommend Mintlify until $20k MRR — solo-founder time is more valuable than $150.
- Each error code (RFC-010) gets a docs page at `https://docs.docextract.io/errors/<CODE>`.
- Quickstart (5-min), Recipes (per vertical: invoices, receipts, bank statements), API reference (auto-generated).

## Consequences

**Positive**
- Customers ship integrations in hours, not days.
- Auto-gen means new endpoints land in SDKs same-day with zero manual work.
- Idempotency and retry built-in — Stripe-level robustness from launch.

**Negative**
- Speakeasy's free tier may not cover all languages we eventually need; budget pressure at growth stage.
- OpenAPI from FastAPI requires post-processing for generator-friendly output (~2 day setup).
- Two languages = two release pipelines = two ways things break.

**Neutral**
- Reversible: SDK generators emit code we own — switching tools is a regeneration, not a rewrite.

## Open questions

1. Should we hand-write a thin Python convenience layer on top of generated code (e.g. `DocExtract.invoices.extract(file)` shortcuts)? Lean yes for top-2 verticals; defer for others.
2. JSDoc / type-stub coverage for TS SDK — generator default vs custom? Default.
3. Async vs sync default in Python SDK? Both, with sync as default (Speakeasy generates both).

## References

- Stainless — https://www.stainlessapi.com/
- Speakeasy — https://www.speakeasy.com/
- Fern — https://www.buildwithfern.com/
- OpenAPI Generator — https://openapi-generator.tech/
- Stripe SDK design — https://stripe.com/blog/idiomatic-sdk-design
- RFC-005 (rate-limit headers), RFC-010 (idempotency, errors)
