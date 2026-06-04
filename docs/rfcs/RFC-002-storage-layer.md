# RFC-002: Storage Layer

**Status:** Accepted
**Date:** 2026-05-04
**Authors:** lmrshall
**Supersedes:** N/A
**Related:** RFC-001 (Queue: Redis + Arq)

## Context

doc-extract-api converts uploaded PDFs and images into structured JSON via async workers. The system needs durable storage for two distinct artifact classes:

1. **Source files** — user-uploaded PDFs/images, typically 100KB–50MB, occasionally up to 200MB. Written once by uploader, read 1–2 times by workers, rarely re-read.
2. **Extracted JSON outputs** — worker-produced results, typically 1KB–500KB. Read repeatedly by the customer's dashboard and API consumers; cached by content-hash (P1).

Streaming MB-sized uploads through FastAPI is unacceptable: it ties up async workers, inflates egress on the API tier, and bottlenecks horizontal scale-out at P3. We need a dedicated object store with direct browser→storage uploads via signed URLs.

The store must work identically in dev (Compose, single-node MinIO) and in P3 (Swarm/K3s, multi-node MinIO or AWS S3) with zero application code change. Multi-tenancy isolation, retention/lifecycle, and a forward path to BYOK at P3 are required.

## Decision Drivers

| Driver | Weight | Notes |
|---|---|---|
| S3 API compatibility (dev=prod parity) | High | MinIO now, S3 later, no rewrite |
| Async-native worker integration | High | Workers are asyncio + Arq; blocking I/O wastes event loop |
| Direct browser→storage upload | High | API must not proxy file bodies |
| Multi-tenant key isolation | High | Hard prefix boundary; foundation for IAM scoping |
| Cost at scale (storage + egress) | Medium | Cold-tier lifecycle, retention caps |
| Encryption + BYOK readiness | Medium | SSE-S3 now, SSE-KMS-ready by P3 |
| Operational simplicity (solo founder) | High | One library, one bucket layout, minimal config drift |
| Library maturity / maintenance | Medium | Avoid dead deps |

## Options Considered

### Bucket Layout

#### Option A: Single bucket, prefix-per-tenant

```
s3://docx-prod/
  tenants/{tenant_id}/sources/{yyyy}/{mm}/{dd}/{job_id}.{ext}
  tenants/{tenant_id}/outputs/{yyyy}/{mm}/{dd}/{job_id}.json
  tenants/{tenant_id}/cache/{content_sha256}.json
```

**Pros:**
- One bucket policy, one lifecycle config, one CORS config to maintain
- Cheap and trivial to add tenants (no bucket-creation permission needed)
- Cache prefix is tenant-scoped — content-hash cache cannot leak across tenants
- Date partitions make lifecycle rules and cost analysis straightforward

**Cons:**
- IAM scoping is by prefix, not bucket — slightly weaker isolation story for compliance audits
- Shared bucket-level metrics; per-tenant accounting requires tag inventory or prefix scans

#### Option B: Bucket-per-tenant

**Pros:**
- Hardest possible isolation; trivial per-tenant deletion (drop bucket)
- Per-bucket metrics and quotas free from the provider

**Cons:**
- AWS soft limit of 100 buckets/account (raisable, but operational friction)
- N tenants = N lifecycle/CORS/encryption configs to keep in sync — drift guaranteed
- Onboarding requires `s3:CreateBucket` privilege for the control plane

#### Option C: Two buckets (`-sources`, `-outputs`), prefix-per-tenant inside each

**Pros:**
- Cleaner lifecycle separation: aggressive expiry on sources, longer retention on outputs
- Different default storage classes per bucket

**Cons:**
- Two CORS configs, two policies; a job's source and output live in different buckets — backups and per-tenant export get fiddly
- Lifecycle separation is achievable in Option A via prefix-scoped rules

**Selected: Option A** with prefix-scoped lifecycle rules.

### Signed URL Upload Pattern

#### Option A: Presigned PUT (single-part)

**Pros:**
- One round-trip from API; one PUT from browser; minimal moving parts
- Works identically on MinIO and S3
- Signature includes `Content-Length`, `Content-Type`, and an `x-amz-meta-job-id` binding the upload to a server-issued job

**Cons:**
- 5GB hard cap on a single PUT (irrelevant — we cap uploads at 200MB)
- No resumability; failed upload = full retry (acceptable at our size profile)

#### Option B: Presigned POST (form policy)

**Pros:**
- Allows richer per-field constraints (size range, prefix conditions) in the policy doc
- Browser HTML form-native

**Cons:**
- More complex to sign and validate; SDK support thinner
- We control the client (JS uploader), so PUT is sufficient

#### Option C: Multipart presigned upload

**Pros:**
- Required above 5GB; resumable

**Cons:**
- Three API endpoints (initiate, sign-part, complete); not justified at our size cap

**Selected: Option A (Presigned PUT).** Revisit multipart if the 200MB cap is lifted at P3.

### Worker S3 Library

#### Option A: boto3 (sync)

**Pros:**
- Reference implementation; every S3 feature lands here first
- Battle-tested, exhaustive docs

**Cons:**
- Synchronous — blocks the asyncio event loop. Wrapping every call in `run_in_executor` is verbose, doubles thread-pool pressure under fan-out, and defeats the point of choosing Arq + asyncio in RFC-001

#### Option B: aioboto3

**Pros:**
- Thin async wrapper over aiobotocore; same API surface and feature parity as boto3
- Native `async with` for clients and streaming bodies — composes cleanly with Arq jobs
- Works against MinIO and S3 unchanged

**Cons:**
- One indirection layer behind boto3 releases; occasional lag on bleeding-edge features (none we need)
- Slightly heavier dep tree than minio-py

#### Option C: minio-py

**Pros:**
- Simpler, smaller API; first-class MinIO ergonomics
- Single dep

**Cons:**
- Synchronous (same event-loop problem as boto3)
- Smaller ecosystem; presigned-URL and SSE-KMS coverage is a step behind boto3 idioms
- Locks mental model to MinIO even though the wire protocol is S3 — pointless lock-in when we'll run on real S3 by P3

**Selected: Option B (aioboto3).** Async-native, S3-API-portable, no event-loop blocking. FastAPI uses the same client for issuing presigned URLs.

### Encryption at Rest

#### Option A: SSE-S3 (AES-256, provider-managed key)

**Pros:**
- Zero-config; enabled bucket-wide by default policy
- No KMS API costs, no key-rotation work
- Sufficient for SOC2-lite posture at P0–P2

**Cons:**
- No per-tenant key separation; no customer-visible key control

#### Option B: SSE-KMS with a single CMK

**Pros:**
- Auditable key usage via CloudTrail (S3) / MinIO audit logs
- Path to per-tenant CMKs without re-encrypting the world

**Cons:**
- ~$0.03 per 10K KMS requests; non-trivial at high object counts
- KMS throttling under burst (5.5K req/s/region default) requires request-level caching of data keys

#### Option C: SSE-KMS with per-tenant CMK (BYOK)

**Pros:**
- True customer-held keys; revocation = instant data lockout
- Differentiator for enterprise tier at P3

**Cons:**
- Operationally heavy; only justified for paying enterprise tenants
- Requires key-alias indirection in the upload/download path

**Selected:** SSE-S3 at P0–P2. Bucket policy written so that a future migration to SSE-KMS is a config change, not a code change. Per-tenant CMK (Option C) becomes opt-in at P3 BYOK; the key alias is resolved from the tenant record at presign time.

## Decision

1. **Single bucket per environment** (`docx-dev`, `docx-staging`, `docx-prod`) using the prefix scheme:
   - `tenants/{tenant_id}/sources/{yyyy}/{mm}/{dd}/{job_id}.{ext}`
   - `tenants/{tenant_id}/outputs/{job_id}.json`
   - `tenants/{tenant_id}/cache/{content_sha256}.json` (P1 content-hash cache)
2. **Direct browser→storage uploads via presigned PUT.** API issues the URL after creating a `jobs` row in `pending_upload` state; worker only picks up jobs flipped to `queued` by an S3 event (MinIO bucket notification → Redis; AWS S3 event → SQS bridge at P3).
3. **aioboto3** as the sole S3 client in both API and workers. One shared session factory; `endpoint_url` driven by env var so MinIO and S3 are interchangeable.
4. **Retention:**
   - Source files: **30 days** default, then deleted. Configurable per-plan up to 90 days.
   - JSON outputs: **365 days** default. Free tier capped at 30 days. Enterprise: indefinite (billed for storage).
   - Cache prefix: **90 days** TTL, sliding via lifecycle rule on `LastAccessTime` (S3) or periodic worker sweep (MinIO).
5. **Lifecycle rules** (prefix-scoped, in bucket lifecycle config):
   - `tenants/*/sources/` → STANDARD_IA after 7 days, expire at 30 days (default).
   - `tenants/*/outputs/` → STANDARD_IA after 30 days, GLACIER_IR after 180 days, expire at 365 days (default).
   - `tenants/*/cache/` → expire at 90 days.
   - All prefixes: abort incomplete multipart uploads after 1 day.
6. **Encryption:** SSE-S3 bucket default at P0–P2. Tenant record carries an optional `kms_key_alias`; when set, presign and PUT requests inject `x-amz-server-side-encryption: aws:kms` and `x-amz-server-side-encryption-aws-kms-key-id`. Wire enforced from day one; activated at P3.
7. **Explicitly rejected:**
   - Streaming uploads through FastAPI — bandwidth cost, worker starvation, doesn't scale horizontally.
   - Postgres `bytea` for files — wrong tool; bloats WAL, kills replication, no lifecycle.
   - Local Docker volume — single-host only; incompatible with Swarm/K3s in P3.

## Consequences

### Positive
- Single S3-compatible code path runs unchanged from laptop MinIO to multi-region S3.
- API tier never touches file bytes — horizontally scalable from P0.
- Prefix scheme makes per-tenant export, deletion, and cost attribution a single `aws s3 rm --recursive` or inventory query.
- Async worker stays non-blocking; no thread-pool tuning needed for I/O.
- BYOK is a flag flip plus a key-alias lookup, not a re-architecture.

### Negative
- aioboto3 lags boto3 by 1–2 minor versions on average; we accept this for the asyncio win.
- MinIO event notifications differ from S3's SQS/EventBridge model — the upload-completion bridge needs two implementations (one for dev/MinIO via webhook→Redis, one for AWS via SQS consumer). Abstracted behind a single internal interface.
- Presigned-PUT failures are not resumable; users with flaky connections re-upload from zero. Acceptable up to the 200MB cap.

### Neutral
- Lifecycle costs (STANDARD_IA/GLACIER_IR transitions) are negligible until ~10TB stored.
- SSE-S3 vs SSE-KMS is invisible to application code given the abstraction.

## Open Questions

1. **Upload completion signal:** webhook from MinIO/S3 → API, or API polls `HeadObject` after the client reports success? Webhook preferred; polling as fallback. Decide before P1.
2. **Per-tenant storage quotas:** enforced at presign time (DB-tracked counter) or lazily via inventory? Probably presign-time soft check + nightly inventory reconciliation.
3. **Output download URLs:** presigned GET (short TTL, e.g., 5 min) vs. proxy through API for audit logging? Leaning presigned GET with audit log written at presign time.
4. **Cache prefix collisions across tenants:** content-hash cache is currently tenant-scoped (safe but lower hit rate). Should we offer an opt-in shared cache for non-sensitive workloads? Defer to P2.
5. **GDPR deletion SLA:** lifecycle rules give eventual deletion; explicit-delete API needs a synchronous `DeleteObjects` path. Build at P1.
6. **Region strategy:** single region (us-east-1) at P0–P2; multi-region replication at P3 for enterprise. RFC-TBD.

## References

- RFC-001: Queue Layer (Redis + Arq) — establishes async worker model that drives the aioboto3 choice.
- AWS S3 Presigned URLs documentation.
- MinIO S3 API compatibility matrix.
- aioboto3 project (github.com/terricain/aioboto3).
- AWS S3 Lifecycle Configuration reference.
- AWS SSE-S3 vs SSE-KMS pricing and operational comparison.
- MinIO Bucket Notification Guide (webhook + Redis targets).
