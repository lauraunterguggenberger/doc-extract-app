# Architecture

Single-host Compose stack for development; horizontal-scaled workers for production.

## Components

- **nginx** — TLS termination (prod), request size limits, reverse proxy to `api`.
- **api** (FastAPI) — accepts uploads, validates API keys, enforces rate limits, enqueues jobs to Redis, serves job status from Postgres.
- **worker** (Python) — consumes jobs from Redis, runs extraction strategy, writes JSON result + status to Postgres.
- **postgres** — durable store for `Job`, `ApiKey`, future `Usage` rows.
- **redis** — job queue (Phase 0), rate-limit token buckets, future result cache.
- **minio** — S3-compatible object storage for source files (Phase 1+ moves payloads off Redis).

## Scaling path

1. Single host: `docker compose up --scale worker=N`
2. Multi-host: Docker Swarm or single-node K3s
3. K3s with HPA on queue depth + p95 latency

## Phase-0 simplifications (revisit before launch)

- Job payload is base64-encoded through Redis. OK for files <~1MB; Phase 1 moves to S3-pre-upload then queue passes only the object key.
- `init_db` uses `create_all` instead of Alembic migrations.
- No Stripe wiring yet — env slot only.

## Design decisions

See [`rfcs/`](rfcs/). Key ones:
- RFC-001 — job queue choice (Redis+RQ vs Celery vs NATS vs Postgres-as-queue)
- RFC-003 — extraction pipeline strategies
- RFC-008 — worker autoscaling
