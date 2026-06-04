# RFC-008: Worker Autoscaling

- **Status:** Accepted (Phase 1 manual; Phase 3 KEDA)
- **Date:** 2026-05-05
- **Phase target:** Phase 1 (manual), Phase 3 (automated)
- **Related:** RFC-001 (queue), RFC-003 (strategy pools), RFC-009 (signals)

## Context

Workload is bursty — invoice batches at end-of-month, RPA syncs at hour 0, demo-driven spikes at launch. Steady-state replica count is wrong both ways: too few = backlog and angry customers; too many = idle cost.

Workers also have very different cost profiles (RFC-003):
- text-fast: CPU, ms-latency, cheap, can over-provision freely.
- OCR: CPU, seconds-latency, moderate cost.
- VLM: GPU or hosted-API-bound, slow cold-start (model load), expensive idle.

We need a path from "manual `--scale`" to "auto-scaled across hosts."

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| Predictability of scale events | High | Avoid thrash and oscillation |
| Cost ceiling | High | Solo founder — no surprise GPU bill |
| Cold-start latency | High | VLM model load = 30s; pre-warm vs scale-to-zero tradeoff |
| Operational simplicity | High | Don't run K8s before P3 |
| Spot/preemptible compatibility | Medium | Cost play; needs job idempotency (RFC-010) |

## Stages

### Stage 1 (Phase 0–1) — Manual scale on Compose

`docker compose up --scale worker=N`. Operator picks N based on observed queue depth. Single host (Hetzner/Fly/Railway). Sufficient through the first ~$5k MRR.

### Stage 2 (Phase 2) — Docker Swarm or single-node K3s

Choose one based on operator preference; both can do `kubectl scale deployment worker --replicas=N` or `docker service scale`. Still manual scaling but now multi-host.

### Stage 3 (Phase 3) — KEDA-driven HPA on K3s

KEDA's `redis-list` scaler reads `LLEN docx:jobs:cpu` and `LLEN docx:jobs:gpu` directly, drives HPA per-pool. Native fit — Arq queues are Redis lists.

## Decision: signals and policy

### Primary signal — queue depth

`LLEN` on each queue key. KEDA `ScaledObject`:

```yaml
spec:
  pollingInterval: 10
  cooldownPeriod: 300       # 5min hysteresis
  minReplicaCount: 2        # always-on for cold-start
  maxReplicaCount: 50       # cost ceiling
  triggers:
    - type: redis
      metadata:
        listName: docx:jobs:cpu
        listLength: "10"    # one replica per 10 queued items
```

### Secondary signal — p95 latency over last 5 minutes

If queue depth is low but latency is high, individual jobs are slow (large doc, rare path). Latency-driven scaling has a separate `ScaledObject` with longer cooldown (avoid scaling on a single outlier).

### Tertiary signal — error rate

If `error_rate > 5%` over last 5 min, *don't* scale up — adding workers compounds the failure mode. Alert instead. (This is enforced by an Alertmanager rule that emits a "scaling paused" notification, not a KEDA primitive.)

### Hysteresis

- Scale-up: aggressive (10s polling).
- Scale-down: 5 min below threshold required. Avoids thrash on bursty traffic.
- Min-replicas: 2 per pool (so a single crash doesn't take down the pool).

### Pool separation

Two HPAs on two Deployments:

- `worker-cpu` — text-fast + OCR. Cheap nodes, max 50, scales fast.
- `worker-gpu` — VLM (when self-hosted). GPU nodes, max 5, scales slowly (cold start). Phase 1 doesn't have this — the "GPU pool" is logical and bound to a hosted VLM API, with a `worker-vlm-hosted` deployment that doesn't need GPU but has different concurrency limits.

### Cold-start mitigation

VLM workers preload model weights at startup (~30s for Qwen2-VL-2B; 60–90s for 7B). Strategies:

1. **Pre-warmed minimum** — `minReplicaCount: 2` (cost: always-on; benefit: zero cold start for first 2 concurrent VLM jobs).
2. **Burst buffer** — when queue depth jumps, temporarily route VLM-bound jobs to hosted API while local pods boot. Hosted API costs more per call but no cold start.
3. **Snapshot pre-loading** — Phase 3+: container image with model weights baked in (faster startup vs runtime download).

Recommend (1) + (2) for Phase 3.

### Graceful shutdown

Worker traps `SIGTERM`:

1. Stop pulling new jobs from queue.
2. Finish in-flight jobs (up to `terminationGracePeriodSeconds: 600`).
3. Flush Stripe meter events.
4. Exit.

K8s default `terminationGracePeriodSeconds` is 30s — too short for VLM jobs. Set to 600 (10 min).

### Spot / preemptible nodes

- text-fast pool: spot-friendly. Idempotency (RFC-010) means an interrupted job retries once.
- VLM pool: avoid spot in Phase 3 — cold start cost > savings.
- AWS spot interruption notices (2 min): set `lifecycleHooks.preStop` to drain cleanly.

### Cost ceiling

`maxReplicaCount` per pool is the hard cap. Soft alerts at 80% of cap. Operator gets paged at 100%.

A separate "panic" alert: if total daily spend (calculated from replica-hours + Stripe meter outflows) exceeds budget, alert + auto-throttle (drop max replicas to 50%).

## Consequences

**Positive**
- Queue-depth-driven scaling matches workload exactly.
- Pool separation isolates expensive (GPU/VLM) replicas from the cheap pool.
- Cost ceiling protects against runaway scaling on a billing-attack scenario.

**Negative**
- KEDA is a Phase 3 dep — three migration steps until then (manual → Swarm/K3s → KEDA).
- Cold-start floor of 2 replicas on VLM pool means non-zero idle cost (~$50/mo at hosted-API floor).
- Latency-based scaling can mis-fire on a single slow doc; mitigated by 5-min window but not zero.

**Neutral**
- Reversible at every stage. Each stage is a deployment change, not a code change.

## Open questions

1. Predictive scaling (cron-based pre-scale before known traffic patterns)? Phase 3+ — once we have telemetry showing the pattern.
2. Multi-region active-active worker pools? Defer to Phase 3+ enterprise SLA.
3. Spot for OCR pool? Probably yes — OCR is cheap to retry. Validate after Phase 2 traffic data.

## References

- KEDA — https://keda.sh/
- KEDA Redis scaler — https://keda.sh/docs/scalers/redis-lists/
- AWS spot interruption handling — https://docs.aws.amazon.com/eks/latest/userguide/spot-interruptions.html
- RFC-001, RFC-003, RFC-009, RFC-010
