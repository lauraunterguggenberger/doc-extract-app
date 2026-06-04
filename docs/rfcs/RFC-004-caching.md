# RFC-004: Caching Strategy

- **Status:** Accepted
- **Date:** 2026-05-05
- **Phase target:** Phase 1
- **Related:** RFC-002 (storage), RFC-003 (extraction pipeline), RFC-007 (multi-tenancy)

## Context

Extraction is expensive — a VLM-routed page costs $0.01–0.05 and 5–30s. Customer batches frequently re-upload the same documents (legitimate workflows: "re-process my Q3 invoices"; or accidental: SDK retry storms). Cached results turn a paid extraction into a ~ms lookup.

Cache must be **safe** (no cross-tenant leakage), **invalidatable** (when strategy or schema changes), and **predictable** (no stampede on cold misses).

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| Tenant isolation | High | Leaking tenant A's extraction to tenant B is a P0 incident |
| Hit rate target | High | Want >30% hit rate within 90 days; primary cost lever |
| Invalidation safety | High | Must purge on strategy or schema bump |
| Stampede protection | Medium | 100 workers hitting a cold key shouldn't all VLM |
| Operational simplicity | High | Solo founder |
| Storage cost | Low | Cached JSON is small (KB) |

## Cache key design

```
key = sha256(file_bytes) + sha256(canonicalized_schema_json) + strategy_version
```

- `file_bytes` hash dedupes identical uploads regardless of filename.
- `schema_json` is canonicalized (sorted keys, no whitespace) before hashing so logically-identical schemas hit the same key.
- `strategy_version` from RFC-003 — bumping a strategy invalidates all entries that used it.

### Tenant scoping

Cache keys are **tenant-prefixed**: `cache:{tenant_id}:{combined_key}`.

**Why not global:** if customer A uploads a PII-bearing PDF and customer B uploads byte-identical content, serving A's extraction to B is a data breach. Even byte-identical-content cases (e.g. shared template invoices) are not safe to cross because A's schema may have included PII fields and B's schema differs trivially.

**Cost:** lower hit rate (each tenant warms their own cache).
**Mitigation:** Phase 2 may offer an opt-in *cross-tenant* cache for explicitly-public schemas (e.g. SEC filings); deferred.

## Layers

### L1 — Redis (hot cache)

- Key: `cache:{tenant_id}:{combined_key}`
- Value: gzip(JSON serialization)
- TTL: 24 hours sliding (refresh on hit)
- Capacity: ~1GB Redis budget; LRU eviction past that.
- Latency: <1ms.

### L2 — Postgres (long-term)

```sql
CREATE TABLE extraction_cache (
    tenant_id UUID NOT NULL,
    combined_key TEXT NOT NULL,
    data JSONB NOT NULL,
    strategy_version TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    last_hit_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (tenant_id, combined_key)
);
CREATE INDEX ON extraction_cache (last_hit_at);
```

- TTL: 90 days from `last_hit_at` (cleanup job sweeps daily).
- Latency: 5–10ms.
- On L1 miss, check L2; on L2 hit, hydrate L1.

## Stampede protection (singleflight)

When N simultaneous requests miss for the same key:

1. First worker `SETNX cache-lock:{key} <worker_id>` with 5min TTL.
2. If `SETNX` fails, that worker subscribes to `cache-ready:{key}` pub/sub channel and waits up to 4 minutes.
3. Lock-holder runs extraction, writes L1+L2, publishes `cache-ready:{key}`, deletes lock.
4. Subscribers receive the result and return.

This caps concurrent extractions for any single content-hash at one regardless of incoming concurrency.

## Invalidation triggers

| Trigger | Mechanism |
|---|---|
| Strategy version bump (RFC-003) | Strategy version is in the key → new key, old entries become stale and TTL out |
| Schema change | Schema hash is in the key → new key |
| Customer requests fresh extraction | `?cache=miss` query param skips lookup, still writes |
| GDPR deletion (RFC-007) | Tenant prefix scan + delete |
| Bug-driven manual purge | Operator script: scan + delete by tenant + strategy version |

## What we do NOT cache

- **Failures.** A `status=failed` job is retried; caching the failure would mask transient errors.
- **Per-page sub-results.** Premature optimization; whole-document is the granularity that matters.
- **Non-deterministic outputs.** VLM with `temperature > 0` is configured to use `temperature=0.0` for cacheable extractions; if a customer requests sampling (Phase 3 advanced option), bypass cache.

## Decision

- Tenant-scoped, two-layer (Redis L1 hot, Postgres L2 long-term) cache, keyed by `sha256(file_bytes) + sha256(schema) + strategy_version`.
- Singleflight via Redis SETNX + pub/sub for stampede control.
- Hit-rate target: 30% by day 90 of customer onboarding (measure per-tenant; surface in dashboard for transparency).

## Consequences

**Positive**
- Cheapest possible repeat extractions (~ms, free).
- Strategy upgrades roll forward safely — old cache entries simply age out.
- Tenant-scoped from day one — no future migration to add isolation.

**Negative**
- Lower hit rate than a global cache. Acceptable for safety.
- Singleflight adds Redis pub/sub dependency — already running, but adds operational surface.
- L2 grows unbounded without the cleanup sweep — must ship the daily sweep job in Phase 1, not defer.

**Neutral**
- Reversible: cache lookup is wrapped in a `with cached_or_compute(...)` context — disabling is a config flip.

## Open questions

1. Should we expose cache hit/miss in the API response (`X-Cache: HIT`)? Lean yes — transparency builds trust and helps customers reason about latency.
2. Does the customer pay for cache hits? Recommend: no for L1 hits (free), yes for L2 hits (1/10th the page price). Defer to RFC-006.
3. Cross-tenant opt-in cache for public-data schemas — design in Phase 2 if hit-rate < target.

## References

- Singleflight pattern — https://pkg.go.dev/golang.org/x/sync/singleflight
- Redis SETNX + pub/sub stampede pattern — well-documented community pattern
- RFC-002 (S3 cache prefix), RFC-003 (strategy versions), RFC-007 (tenant isolation)
