# RFC-007: Multi-Tenancy and Data Isolation

- **Status:** Accepted
- **Date:** 2026-05-05
- **Phase target:** Phase 1 (logical isolation), Phase 3 (per-tenant KMS)
- **Related:** RFC-002 (storage prefix scheme), RFC-004 (cache scoping), RFC-012 (self-host)

## Context

Today the schema has `api_keys` and `jobs` tables. We need a tenant model before any paid customer ships:

- Multiple keys per tenant (admin + CI + per-developer).
- Tenant-level billing (RFC-006), not key-level.
- Tenant-level GDPR deletion guarantees.
- Tenant-level export, support, and audit.

Phase 1 must lock isolation so we never write a query that forgets the filter.

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| Blast radius if a query forgets the filter | High | A single missing `WHERE tenant_id =` is a P0 incident |
| GDPR-deletion difficulty | High | 90-day SLA in privacy policy |
| Performance | Medium | RLS adds planning overhead; measurable but acceptable |
| Ops complexity | High | Solo founder — no schema-per-tenant nightmares |
| Path to BYOK / on-prem | Medium | Phase 3 enterprise |

## Options considered

### Option A — `tenant_id` everywhere (logical, single schema)

**Pros:** simple ops, one schema migration, fast queries.
**Cons:** safety relies on every dev remembering to filter. One missed `WHERE` is a leak.
**Verdict:** the foundation, but insufficient on its own.

### Option B — Schema-per-tenant

**Pros:** strong isolation; schema-level GRANT.
**Cons:** N migrations per change; tooling pain (Alembic per schema); pool/connection juggling. Operationally heavy for solo founder.
**Reject.**

### Option C — Postgres Row-Level Security (RLS)

**Pros:** DB enforces the filter — code can't forget. SQL injection in app can't escape tenant.
**Cons:** 5–15% query-plan overhead in our profile; slightly trickier debugging; requires session-variable plumbing.
**Verdict:** add **on top of** Option A as defense-in-depth.

### Option D — Cluster-per-tenant

**Pros:** ultimate isolation.
**Cons:** only viable for enterprise self-hosted (RFC-012).
**Reject for SaaS.**

## Decision

**Option A + Option C: `tenant_id` columns everywhere, plus Postgres RLS as the enforcement floor.**

### Schema

```sql
CREATE TABLE tenants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    plan TEXT NOT NULL DEFAULT 'free',
    kms_key_alias TEXT,        -- Phase 3 BYOK
    created_at TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE api_keys ADD COLUMN tenant_id UUID NOT NULL REFERENCES tenants(id);
ALTER TABLE jobs ADD COLUMN tenant_id UUID NOT NULL REFERENCES tenants(id);
-- ... (every domain table)

ALTER TABLE jobs ENABLE ROW LEVEL SECURITY;
CREATE POLICY jobs_tenant_isolation ON jobs
    USING (tenant_id = current_setting('app.current_tenant')::uuid);
```

Every connection sets `app.current_tenant` immediately after auth (FastAPI dependency) and unsets on response. SQLAlchemy session middleware handles this.

### API key → tenant resolution

`api_keys.tenant_id` joins on auth. The auth dependency (`require_api_key`) returns `(tenant_id, api_key_id)`. Every downstream operation uses `tenant_id` for scoping; `api_key_id` only for billing attribution and audit.

### Storage isolation (RFC-002)

S3 prefix scheme already tenant-scoped: `tenants/{tenant_id}/...`. IAM policy on the API role permits `s3:*` only on `tenants/${aws:PrincipalTag/tenant_id}/*` — defense in depth at the storage layer.

### Cache isolation (RFC-004)

Cache keys prefixed with `tenant_id`. Cross-tenant cache hits are impossible by construction.

### Encryption at rest

- Phase 1: SSE-S3 bucket-default. Postgres at-rest encryption via cloud provider's volume encryption.
- Phase 3 BYOK: `tenants.kms_key_alias` activates per-tenant KMS for S3 SSE-KMS and pgcrypto-wrapped sensitive columns. Revoking the key locks the tenant out instantly.

### GDPR deletion

`DELETE FROM tenants WHERE id = ?` cascades through all FK constraints. Deletion job:

1. Mark `tenants.status = 'deleting'` (blocks new requests).
2. Delete S3 prefix (`s3:DeleteObjects` paginated).
3. Delete Redis cache + rate-limit keys (`SCAN MATCH cache:{tenant}:*`).
4. Cascade DB delete.
5. Audit log entry (kept indefinitely, no PII).

Target: complete within 7 days. Privacy policy commits to 90.

### Tenant export

`GET /tenants/me/export` triggers an Arq job that:

1. Streams `jobs` rows + JSON outputs (S3 GETs) to a single tarball.
2. Uploads to `tenants/{tenant_id}/exports/{ts}.tar.gz`.
3. Returns presigned URL with 7-day TTL.

### Cross-tenant access test

CI must include a regression test: with tenant A's session, attempt a `SELECT * FROM jobs WHERE id = '<tenant_b_job_id>'` and assert zero rows. Run on every PR.

## Consequences

**Positive**
- Two layers of isolation: app-level `WHERE tenant_id` + DB-level RLS. A bug in one is caught by the other.
- GDPR deletion is a single transactional path.
- BYOK is a flag flip + key resolution — no architectural change.

**Negative**
- 5–15% query overhead from RLS planning. Measure on launch; mitigate with covering indexes on `(tenant_id, ...)` for hot tables.
- Setting `app.current_tenant` per request is one more middleware layer that must execute before any DB query — if it fails open, RLS still blocks (good); if it fails closed, all queries fail (loud, fixable).
- Migration of existing scaffold rows: backfill `tenant_id` before enabling RLS.

**Neutral**
- Reversible: RLS policies can be dropped; tenant_id columns stay.

## Open questions

1. Connection pooling and `SET LOCAL` — pgbouncer in transaction-pooling mode breaks `SET` outside a transaction. Use `SET LOCAL` inside a tx or pin sessions. Decide at Phase 1.
2. Per-tenant CMK rotation cadence (annual?). Defer to Phase 3.
3. Should tenant export include cache entries? Probably no — cache is derivable. Confirm with first enterprise customer.
4. Audit log retention for deleted tenants — 1 year for compliance? Defer to legal review.

## References

- Postgres RLS — https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- pgbouncer + RLS pitfalls — https://www.cybertec-postgresql.com/en/row-level-security-pgbouncer/
- RFC-002 (S3 prefix), RFC-004 (cache scoping), RFC-012 (enterprise self-host)
