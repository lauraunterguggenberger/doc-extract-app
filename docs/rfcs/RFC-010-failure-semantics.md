# RFC-010: Failure Semantics

- **Status:** Accepted
- **Date:** 2026-05-05
- **Phase target:** Phase 1
- **Related:** RFC-001 (Arq), RFC-003 (strategy router), RFC-006 (refunds), RFC-009 (alerts)

## Context

Failures cost us money (refunds), trust (customers), and time (debugging). A failure-handling model that is too aggressive masks bugs; too passive piles up errors. We need:

- a per-class retry policy (transient vs permanent),
- idempotency on `POST /extract` so retries are safe,
- a DLQ that surfaces persistent failures,
- partial-success semantics for batch endpoints,
- a stable error taxonomy for SDKs and dashboards.

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| No silent failures | High | Lost paid jobs are unacceptable |
| Customer-actionable error messages | High | "Please contact support" without context = churn |
| Retry safety | High | Don't multiply VLM spend on a buggy retry loop |
| Refund correctness | Medium | Auto-credit for our-fault failures |
| SDK ergonomics | Medium | RFC-011 SDKs build on this taxonomy |

## Failure taxonomy

Each failure is classified into one of these classes. Classification drives retry, billing, and customer messaging.

| Class | Examples | Retry? | Billable? |
|---|---|---|---|
| `transient_network` | S3 GET timeout, OpenAI 5xx, Postgres connection blip | Yes (exp backoff + jitter, max 3) | No (only on success) |
| `upstream_rate_limited` | Anthropic / OpenAI 429 | Yes (longer backoff, max 5) | No |
| `worker_oom_or_crash` | Container OOM-killed mid-job | Requeue once (different worker) | No |
| `corrupt_input` | Password-protected PDF, malformed image | No | No (customer error) |
| `quota_exceeded` | Page-count cap, file-size cap, daily VLM cap | No | No (402 response) |
| `schema_validation` | Model output doesn't match user schema after 2 retries | No | No (our error — bumps strategy version) |
| `timeout` | Total job duration > 5 min | No | No (refund) |
| `internal` | Unhandled exception | No (alert immediately) | No |

The `error.code` returned to customers maps directly: `PDF_CORRUPT`, `PAGE_LIMIT_EXCEEDED`, `RATE_LIMITED`, `INTERNAL`, etc. Stable codes — never break SDK consumers.

## Idempotency

### `POST /extract` — `Idempotency-Key` header (Stripe-style)

- Key is a customer-supplied UUID or arbitrary string ≤256 chars.
- Stored in Redis: `idempotency:{tenant}:{key}` → `(status_code, response_body, locked_at)`.
- TTL: 24 hours.
- On replay within TTL: return the original response (same status, same body, same `job_id`). Idempotent retries are free.
- Differing-payload check: SHA256 of request body is stored; mismatch → 422 `idempotency_payload_changed`.

### Worker-side idempotency

Arq jobs are idempotent on the worker side via `job_id`-based update (`UPDATE jobs SET status=...`). Re-running the same job_id does not re-charge.

## Retry policy

### API → worker (queue write)

`enqueue_job()` is idempotent in Redis (RPUSH with duplicate detection via `job_id`).

### Worker job execution

Per-class retry per the taxonomy table above. Implementation in Arq:

```python
@arq.task(max_tries=3, retry_jitter=True)
async def extract_job(ctx, job_id):
    try:
        ...
    except TransientError as e:
        raise arq.Retry(defer=2 ** ctx.job_try)  # 2, 4, 8 seconds
    except PermanentError as e:
        await mark_failed(job_id, e.code)
        raise  # let Arq end the job
```

`arq.Retry(defer=...)` triggers exponential backoff with jitter.

## Dead-letter queue

After `max_tries` exhausted on a `transient_network`-class failure (i.e. the upstream is *consistently* failing), write to:

```sql
CREATE TABLE failed_jobs (
    job_id UUID PRIMARY KEY REFERENCES jobs(id),
    failed_at TIMESTAMPTZ DEFAULT NOW(),
    error_class TEXT NOT NULL,
    error_code TEXT NOT NULL,
    error_message TEXT,
    last_error_traceback TEXT,
    retry_count INT NOT NULL,
    payload_excerpt JSONB     -- last 1KB of payload for debugging, NO PII
);
```

Surfaced in:

- Customer dashboard (filter: my failed jobs)
- Operator dashboard (all failed jobs by error_class)
- Daily digest email if count > threshold

## Batch endpoint semantics (Phase 2)

`POST /batch/extract` accepts an array of documents. Returns `200 OK` even if some failed:

```json
{
  "batch_id": "...",
  "results": [
    {"index": 0, "status": "succeeded", "job_id": "...", "result": {...}},
    {"index": 1, "status": "failed", "error": {"code": "PDF_CORRUPT", "message": "..."}},
    ...
  ]
}
```

Per-item billing — failures are not billed (per the taxonomy).

## Customer-facing error contract

```json
{
  "error": {
    "code": "PDF_CORRUPT",
    "message": "Could not parse PDF on page 3: header malformed",
    "doc": "https://docs.docextract.io/errors/PDF_CORRUPT",
    "retry_after": null
  }
}
```

Rules:

- Codes are stable identifiers (never break SDK).
- `message` is human-readable, includes specifics (page number).
- `doc` link to per-error documentation page (must exist before launch — RFC-011).
- `retry_after` populated only on `RATE_LIMITED` and `upstream_rate_limited`.
- **Never** include stack traces, model names, internal hostnames, or upstream provider identifiers.

## Refund / credit policy

| Failure class | Action |
|---|---|
| Customer error (`corrupt_input`, `quota_exceeded`, `schema_validation`) | No charge — never billed |
| Our error (`internal`, `worker_oom_or_crash`, `timeout`) | Auto-credit equivalent pages on next invoice via Stripe `meter_event_adjustment` |
| `transient_network` succeeded after retry | Single charge — no extra |
| `transient_network` exhausted retries | No charge — write to `failed_jobs`, alert |

## Decision

- Eight-class failure taxonomy with stable error codes.
- `Idempotency-Key` header on `POST /extract`, 24h Redis-backed.
- Per-class Arq retry policy with exponential backoff + jitter.
- DLQ in `failed_jobs` Postgres table with rich diagnostics (no PII).
- Batch-endpoint partial success.
- Auto-credit on our-fault failures via Stripe meter adjustments.

## Consequences

**Positive**
- Customers never get billed for our bugs.
- SDKs (RFC-011) can implement automatic retry safely via `Idempotency-Key`.
- Operator gets a single dashboard for "what's broken right now."

**Negative**
- The taxonomy needs to evolve as we discover new failure modes — versioned via the docs site, not the API (codes are append-only).
- Auto-credit logic is one more thing to test; a buggy classifier could miscredit.
- DLQ has zero retention policy by default — must add a sweep job (90-day retention).

**Neutral**
- Reversible: error codes are append-only by contract; the underlying classification logic can be rewritten without breaking SDK consumers.

## Open questions

1. Should `idempotency-payload-changed` (422) be a hard error or allow override via `Force-Idempotency: true`? Default hard.
2. Customer-visible retry button on failed jobs? Phase 2 dashboard.
3. Should `quota_exceeded` distinguish "monthly quota" vs "concurrency cap" vs "VLM daily cap"? Yes — separate codes (`MONTHLY_QUOTA_EXHAUSTED`, `CONCURRENCY_LIMIT`, `VLM_DAILY_LIMIT`).

## References

- Stripe idempotency keys — https://stripe.com/docs/api/idempotent_requests
- Arq retries — https://arq-docs.helpmanual.io/#retrying-jobs
- Google AIP-193 (errors) — https://google.aip.dev/193
- RFC-001, RFC-003, RFC-006, RFC-009
