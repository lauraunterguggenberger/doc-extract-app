# RFC-009: Observability Stack

- **Status:** Accepted
- **Date:** 2026-05-05
- **Phase target:** Phase 1 (basic), Phase 3 (full)
- **Related:** RFC-005 (rate-limit alerts), RFC-007 (PII rules), RFC-008 (autoscale signals), RFC-010 (failure metrics)

## Context

Without observability we cannot:
- detect a worker stuck on a single job,
- see queue depth as the autoscale signal (RFC-008),
- track per-strategy margin (RFC-006),
- meet enterprise audit requirements (RFC-012).

We need metrics, logs, and traces — without becoming a Datadog customer at MVP.

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| Self-hostable in Compose | High | Stay in single-host Phase-1 envelope |
| Cost at scale | High | Solo founder — paid SaaS observability eats margin |
| PII-safe by default | High | Customer data must not leak into logs |
| Trace propagation queue → worker | Medium | Async paths are hardest to debug without it |
| Migrate to managed later | Medium | Don't paint into a corner |

## Stack

### Metrics: Prometheus + Grafana

Both run as Compose services in Phase 1. Cheap, well-known, every Python lib has a Prom exporter.

Alternatives considered:
- **Grafana Cloud / Datadog** — better UX, paid. Defer until revenue covers the bill.
- **VictoriaMetrics** — Prom-compat, more efficient at scale. Switch if Prom storage becomes a bottleneck (>30 days of metrics).

### Logs: Loki + Promtail (or Vector)

Loki is the cost-leader for logs at our volume. Pairs with Grafana (single dashboard pane). Vector is the agent of choice over Promtail in 2026 — better routing and PII-redaction filters built in.

### Traces: OpenTelemetry SDK + Tempo

OTel SDK in api and worker. Tempo as the backend (Grafana-native). Trace IDs propagated across api → Redis → worker via a `trace_context` field in the queue payload.

## Golden signals

Per Google SRE: latency, traffic, errors, saturation. Exported per service:

| Signal | Metric | Source |
|---|---|---|
| Latency | `http_request_duration_seconds{endpoint, method, status}` | FastAPI middleware |
| Traffic | `http_requests_total{endpoint, method, status}` | FastAPI middleware |
| Errors | `http_errors_total{endpoint, code}` | FastAPI middleware |
| Saturation | `worker_active_jobs`, `redis_used_memory`, `pg_connections_used` | per-component exporters |

Standard p50/p95/p99 dashboards per endpoint; alert thresholds in the next section.

## Custom domain metrics

| Metric | Why |
|---|---|
| `queue_depth{queue}` (`LLEN`) | RFC-008 autoscale signal |
| `queue_oldest_age_seconds{queue}` | Stuck-worker detector |
| `extraction_cost_usd_total{strategy, tenant}` | Margin dashboard |
| `extraction_duration_seconds{strategy}` | Strategy SLO |
| `cache_hit_total{layer, result}` | Cache hit rate (RFC-004) |
| `tenant_usage_pages_total{tenant}` | Stripe meter cross-check |
| `stripe_meter_lag_seconds` | Meter freshness — bills mis-stated if this grows |

## Logging

### Format

Structured JSON. Required fields per log line:

```json
{
  "ts": "2026-05-05T12:00:00Z",
  "level": "INFO",
  "service": "worker",
  "request_id": "...",
  "trace_id": "...",
  "tenant_id": "...",
  "job_id": "...",
  "msg": "..."
}
```

### What NEVER to log

This is enforceable via Vector filter rules + reviewed in PR:

- File contents (PDF bytes, image data).
- Extracted output (invoice line items, customer names, addresses, amounts).
- API key values (raw or hashed in non-audit contexts).
- Email addresses except in audit logs.
- Stack traces containing user input.

The structured logger has a `safe_log()` wrapper that strips known-PII fields before emission. Direct `logger.info(...)` of dicts is banned by ruff rule.

### Audit log (separate)

`audit_log` table in Postgres for compliance-relevant events:

- Tenant creation / deletion
- API key issuance / revocation
- Plan change
- Login (Phase 2 dashboard)
- Data export

Append-only; retention 7 years for enterprise plans (RFC-012).

## Traces

OTel auto-instrumentation for FastAPI, SQLAlchemy, Redis, boto3. Manual instrumentation for:

- The strategy router (each branch becomes a span).
- Cache lookup (L1 / L2 / miss).
- Stripe meter reporting.

Trace propagation via `trace_context` payload field across the queue boundary.

## Alerts (Prometheus Alertmanager → Slack/PagerDuty)

| Alert | Threshold | Severity |
|---|---|---|
| `queue_depth > 500` for 5 min | warn | Slack |
| `queue_oldest_age_seconds > 600` | critical | PagerDuty |
| `http_5xx_rate > 1%` over 5 min | critical | PagerDuty |
| `p95_latency > 10s` over 5 min | warn | Slack |
| `worker_replicas == 0` for 1 min | critical | PagerDuty |
| `stripe_meter_lag_seconds > 600` | critical | PagerDuty |
| `daily_spend > 80% of budget` | warn | Slack |

Phase 1: Slack only (no on-call rotation). Phase 3: PagerDuty for critical.

## Cost dashboard

Single Grafana panel with:

- Stripe revenue (last 24h, last 30d) — from Stripe webhook stream.
- VLM API spend — from per-call cost tracked in `extraction_cost_usd_total`.
- Infra spend (manual entry per month, or pulled from Hetzner/AWS API at Phase 3).
- Margin = revenue − costs.

Critical for unit-economics reasoning.

## Decision

- Prometheus + Grafana + Loki + Tempo, all in Compose.
- Vector for log shipping (PII-redaction filters at the agent).
- OTel SDK with Redis-payload trace propagation for queue → worker.
- Alertmanager → Slack at Phase 1; PagerDuty at Phase 3.
- Audit log as a separate append-only Postgres table.

## Consequences

**Positive**
- Self-hosted, dev=prod parity.
- One pane of glass (Grafana) for metrics + logs + traces.
- PII-safe by default — Vector strips at the agent before logs leave the host.

**Negative**
- Operator must learn Prometheus + Grafana + Loki — non-trivial. Mitigation: import community dashboards.
- Self-hosted observability is itself a service to keep up — every minute spent on Prometheus is a minute not on extraction quality. Plan migration to managed at $20k MRR.

**Neutral**
- All chosen tools are OTel-compatible — migrating to managed is a config change.

## Open questions

1. SLOs (e.g. 99% of jobs complete within 60s)? Define after 60 days of traffic to ground in reality.
2. Synthetic monitoring (external uptime check)? Yes — add Better Stack or UptimeRobot at Phase 1, free tier.
3. Tracing sampling rate? Start at 100% (volume is low); drop to 10% at >1k jobs/min.

## References

- Google SRE golden signals — https://sre.google/sre-book/monitoring-distributed-systems/
- KEDA + Prometheus — https://keda.sh/docs/scalers/prometheus/
- OpenTelemetry — https://opentelemetry.io/
- Vector — https://vector.dev/
- RFC-005, RFC-007, RFC-008, RFC-010
