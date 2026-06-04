# RFC-001: Job Queue Choice

- **Status:** Accepted
- **Date:** 2026-05-04
- **Phase target:** Phase 0–1

## Context

`doc-extract-api` converts PDFs/images to structured JSON via async workers behind a paid HTTP API. We need a queue between the API process and the extraction workers.

Job durations vary widely:
- ~10ms for text-only PDF parsing
- 30–60s for OCR pages
- minutes for 500-page scanned documents

Operating context: solo founder, no infra team, single Hetzner/Fly host at MVP, multi-host (Swarm or K3s) at Phase 3.

## Decision drivers

| Driver | Weight | Why |
|---|---|---|
| Durability of in-flight work | High | Paid jobs — losing one is a refund |
| Horizontal worker scaling | High | Phase 2 must support `--scale worker=N` |
| Queue-depth observability | High | Will drive autoscaling (RFC-008) |
| Solo-operator ops burden | High | No infra team |
| Existing stack fit | Medium | Postgres + Redis already running |
| Throughput | Medium | <100 jobs/sec at MVP |
| Retry / DLQ semantics | Medium | Failed extractions must not vanish |

## Options considered

### Option 1 — Redis + Arq (or RQ)

**Pros**
- No new dependency — Redis is already in the stack
- Arq is async-native; fits FastAPI's loop without thread-pool gymnastics
- ~30 lines to wire up
- `LLEN doc-extract:jobs` is a one-line Prom metric → autoscale signal
- Built-in retries, scheduled jobs, result storage

**Cons**
- Redis durability requires `appendonly yes` + fsync tuning (compose has it; prod needs replica)
- Arq has a smaller community than Celery; fewer plugins
- Job payloads through Redis are awkward for large blobs (mitigation: pre-upload to S3, queue passes only the object key — planned for Phase 1)

**Operational footprint:** smallest of the four.

### Option 2 — Celery (Redis or RabbitMQ broker)

**Pros**
- De-facto standard; huge ecosystem (Flower, Beat, plugins)
- Battle-tested retry, DLQ, routing patterns
- Works fine with Redis broker (no RabbitMQ required)

**Cons**
- Sync-first; async support is bolted on and has rough edges with FastAPI lifecycle
- Heavy configuration surface — many ways to get it wrong
- Over-equipped for current scale; the surface area itself is the cost
- RabbitMQ broker adds an ops dimension we don't have today

**Operational footprint:** medium-high. Reach for it when we have orchestration needs Arq can't meet (Beat, complex routing, canary lanes).

### Option 3 — NATS JetStream

**Pros**
- Persistent log-based queue, designed for multi-host
- Single binary, low memory
- Stream replay, dedup-based exactly-once
- Cluster-friendly horizontal scaling built-in

**Cons**
- New dependency (new image, new admin tooling)
- Python client ecosystem smaller than Redis/Celery
- More to learn, more to monitor
- Overkill for a single-host MVP

**Operational footprint:** medium now, low once you've learned it. Right answer at multi-host stage.

### Option 4 — Postgres as queue (`SELECT FOR UPDATE SKIP LOCKED`)

**Pros**
- Zero new infrastructure — Postgres already in stack
- Transactional: enqueue + insert `Job` row in one transaction
- Same durability guarantees as the rest of the app data
- `LISTEN/NOTIFY` gives sub-100ms wake-up without polling
- Trivial introspection (`SELECT count(*) ... WHERE status='queued'`)
- Mature libraries: procrastinate, river-python

**Cons**
- Postgres connections are precious; many polling workers can starve the pool (mitigate with PgBouncer + `LISTEN/NOTIFY` over polling)
- Throughput ceiling lower than Redis — still well above our <100 jobs/sec target
- Long-running jobs need explicit visibility-timeout handling

**Operational footprint:** lowest if you already operate Postgres seriously. Compelling for "one fewer moving part."

## Decision

**Adopt Redis + Arq for Phase 0 and Phase 1.** Re-evaluate at the Phase 2 → Phase 3 boundary, triggered by either:
- multi-host worker deployment, or
- scheduling / orchestration needs Arq cannot meet

The strongest re-evaluation contenders will be **NATS JetStream** (if multi-host is the trigger) and **Postgres-as-queue** (if simplification is the trigger).

### Why Arq over RQ

- Async-native — same loop as FastAPI; cancellation and timeouts compose cleanly
- Same Redis broker — RQ is a drop-in fallback if Arq ever blocks us

## Consequences

**Positive**
- No new infra beyond what `docker compose up` already brings
- Queue-depth metric is one line of Prom export → directly drives RFC-008 autoscaling
- Single broker for jobs, rate-limit buckets, future caches — operationally simple

**Negative**
- Phase-0 payload-through-Redis is a known shortcut. Phase 1 must move to S3-pre-upload + key-passing (~50MB MinIO is fine; multi-MB blobs through Redis are not).
- Redis crash without replication loses in-flight jobs. AOF-only is insufficient for paid workloads — Phase 1 must add a replica + RDB snapshots.
- Arq's default retry is "forever" — set `max_tries=3` and a DLQ table to avoid silent corruption.

**Neutral**
- Reversible: API only depends on `enqueue_job(job_id, payload, filename)`. Swapping queues is a worker-side change.

## Open questions

1. **Priority lanes** (free vs paid tier)? Arq supports this via per-tier queue keys. Decide before Phase 1 launch.
2. **DLQ shape** — separate Redis list or `failed_jobs` Postgres table after `max_tries`? Recommend Postgres for SQL-able post-mortems.
3. **Visibility timeout** for 5-minute extractions — Arq default is too short. Set per-job `timeout` once strategy router (RFC-003) lands.

## References

- Arq docs — https://arq-docs.helpmanual.io/
- "Postgres as queue" — https://leontrolski.github.io/postgres-as-queue.html
- RQ vs Celery comparison — https://python-rq.org/
- NATS JetStream — https://docs.nats.io/nats-concepts/jetstream
