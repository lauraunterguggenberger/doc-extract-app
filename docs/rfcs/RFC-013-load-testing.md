# RFC-013: Load Testing Strategy

- **Status:** Accepted
- **Date:** 2026-05-14
- **Phase target:** Phase 1 (smoke + baseline), Phase 2 (full scenario set, CI-gated)
- **Related:** RFC-005 (rate limiting), RFC-008 (autoscaling), RFC-009 (observability), RFC-010 (failure semantics)

## Context

doc-extract-api has an async architecture (RFC-001) with autoscaling worker pools (RFC-008) and a queue-driven scale signal. None of that is proven until something exercises it under load.

Two distinct goals drive this work:

1. **Operational confidence** — when a customer ships their batch on day one we must already know how many requests/second we can handle, where the system breaks, and how cold-start mitigation behaves.
2. **Portfolio artifact** — synthetic load is the most credible way to demonstrate infra-scaling skill without depending on real-user volume that may never materialize. Each scenario produces a writeable result.

Real user volume at solo-founder scale (10–100 docs/hour peak in year one, per `vertical-comparison.md`) does **not** exercise scaling primitives. Synthetic load is therefore the primary path to validating the design decisions in RFC-005/008/009/010, not a nice-to-have.

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| Multi-step workflow support | High | `POST /extract` → poll `GET /jobs/{id}` is the realistic loop; single-endpoint blast misses backpressure |
| Grafana / Prom integration | High | The autoscaling story lives in the same dashboard as the test |
| CI-gateable thresholds | High | Load tests become regression tests for p95 |
| Operator learnability | High | Solo founder — one tool, not a zoo |
| Scriptable inputs | Medium | Multiple PDF fixtures, multiple schemas, randomized selection |
| Distributed runs | Low | Single-host k6 covers our load range; defer distributed |
| Cost | High | Tool itself must be free / OSS |

## Options considered

### Option 1 — k6 (Grafana)

**Pros**
- JS-scripted scenarios with stages (ramp-up, plateau, ramp-down).
- Built-in thresholds — test fails if `p(95)<X` is violated. Natural CI gate.
- First-class Prometheus remote-write exporter — k6 metrics land in the same Prom we already run.
- Multi-step VU (virtual user) flows: a single VU can upload, poll, assert, repeat. Necessary for our async loop.
- Active project; default in 2026.

**Cons**
- JS as scenario language — fine, but one more language in the repo.
- Setup overhead for the Prom exporter (env var + Prom remote-write enabled).

### Option 2 — vegeta

**Pros**
- Single Go binary, trivial CLI.
- Best-in-class for "blast one endpoint at N rps for T seconds, give me a histogram."
- Pipes cleanly: `vegeta attack | vegeta report`.

**Cons**
- No multi-step workflows. Cannot model `POST /extract` + poll.
- No live dashboard during the test; analysis is post-hoc.
- No native scenarios or ramps — has to be shell-scripted.

### Option 3 — Locust

**Pros**
- Python-native — same stack as the API and worker.
- Web UI showing live request stats.
- Good for complex scenarios.

**Cons**
- GIL-bound; achieving high rps requires multi-process orchestration we'd otherwise avoid.
- Reporting story weaker than k6 in 2026; Prom integration is community-maintained, not first-class.
- Heavier process footprint per VU compared to k6 (Go-native goroutines).

### Option 4 — Apache JMeter

**Pros**
- Mature, broad protocol support.
- GUI for non-programmers.

**Cons**
- XML config; CI integration is painful.
- Heavyweight; resource footprint on the test runner is significant.
- Out of step with the 2026 Grafana-centric observability story.

### Option 5 — Roll-your-own (Python + httpx + asyncio)

**Pros**
- Zero new tooling.
- Maximum flexibility.

**Cons**
- Every scaling tool we'd want (ramps, thresholds, Prom export, distributed runs) becomes our problem.
- Time sink. We already have one product to build.

## Decision

- **k6 as the primary load tool.** Multi-step scenarios, threshold-based CI gating, Prom-native.
- **vegeta as a complementary tool for narrow checks.** One-liner sanity checks (e.g. confirming rate-limit 429s appear at the right threshold) where a multi-step scenario is overkill.
- All other options rejected.

## Harness layout

```
doc-extract-api/
  load/
    README.md
    compose.load.yml                  # adds k6 service to the dev stack
    scripts/
      lib/
        http.js                       # auth header + base URL helpers
        fixtures.js                   # PDF + schema loaders
        poll.js                       # POST /extract + poll /jobs/{id} helper
      smoke.js
      baseline.js
      ramp.js
      burst.js
      sustain.js
      ratelimit.sh                    # vegeta one-liner
    fixtures/
      pdfs/                           # FinTabNet + DocLayNet samples + generated
      schemas/                        # invoice.json, receipt.json
    grafana/
      dashboards/load-test.json
```

## Scenario set

| Script | Profile | Proves |
|---|---|---|
| `smoke` | 1 VU, 1 iteration | Stack up, one end-to-end extraction succeeds. Pre-flight gate. |
| `baseline` | 10 rps × 5 min | p50/p95 reference under no contention |
| `ramp` | 1 → 100 rps over 10 min | KEDA reacts to queue depth (RFC-008); workers scale; p95 stays bounded |
| `burst` | 0 → 500 rps in 30s, hold 5 min | Cold-start mitigation works; pre-warmed pool absorbs initial spike |
| `sustain` | 200 rps × 30 min | No memory leak, no DB pool exhaustion, no slow degradation |
| `ratelimit` | vegeta, single key, 200 rps for 30s | 429s appear, `Retry-After` headers correct (RFC-005) |

Each scenario has fixed input distribution (e.g. 80% small native-text PDFs, 15% scanned, 5% large mixed) so runs are comparable over time.

## Thresholds (CI-gated)

Initial targets — tighten after baseline data:

| Scenario | Threshold |
|---|---|
| baseline | `http_req_duration{endpoint:extract}` p95 < 500ms |
| baseline | `job_end_to_end_seconds` p95 < 30s |
| baseline | `http_req_failed` rate < 0.1% |
| ramp | `job_end_to_end_seconds` p95 < 60s (allow degradation under ramp) |
| ramp | `http_req_failed` rate < 1% |
| burst | `http_req_failed` rate < 5% (cold-start window allows higher errors) |
| sustain | `http_req_duration` p95 must not grow > 20% from minute 5 to minute 30 |

Threshold violation → `k6 run` exits non-zero → CI fails. Load tests become regression tests for performance.

## Instrumentation

k6 exports via `K6_PROMETHEUS_RW_SERVER_URL` to the existing Prometheus. Grafana dashboard (`load-test.json`) layout:

- **Row 1 — Request latency**: `http_req_duration` p50/p95/p99 by endpoint
- **Row 2 — Autoscale signal**: `queue_depth{queue}` and `worker_replica_count` overlaid (visualizes KEDA reaction)
- **Row 3 — Business**: `extraction_cost_usd_total` rate, 4xx + 5xx rate, `job_end_to_end_seconds` p95

This dashboard, screenshotted mid-`ramp`, is the single most-valuable portfolio artifact this RFC produces.

## Fixtures

PDF inputs deliberately span the strategy router's branches (RFC-003):

| Fixture | Source | Triggers |
|---|---|---|
| `small-text.pdf` | FinTabNet sample, 50KB, 1 page native-text | text-fast strategy |
| `medium-scan.pdf` | DocLayNet sample, 500KB, 2-page scanned | OCR strategy |
| `large-mixed.pdf` | reportlab-generated, 5MB, 50 pages mixed | OCR + VLM escalation |
| `corrupt.pdf` | Truncated PDF | RFC-010 `corrupt_input` path |
| `oversized.pdf` | 60MB synthetic | RFC-005 size-cap rejection |

Schemas live under `fixtures/schemas/`. Scripts pick a `(pdf, schema)` pair according to the scenario's distribution config.

## Run modes

| Mode | Trigger | Frequency |
|---|---|---|
| `smoke` | Every CI run | Per-PR |
| `baseline` | Manual + nightly CI on `main` | Daily |
| `ramp` / `burst` | Manual, pre-release | Per-release |
| `sustain` | Manual, pre-Phase-2 launch | Once per major change |
| `ratelimit` | Every CI run | Per-PR (fast — 30s) |

CI-gated load tests run against a Compose stack started by the CI job — not against production. Phase 3 may introduce a separate "staging" environment for full-fidelity load.

## Consequences

**Positive**
- We validate every RFC-008 autoscaling decision before paying customers see it.
- Performance regressions surface in CI, not in customer dashboards.
- Three writeup-ready artifacts (ramp, burst, sustain) per major iteration — direct portfolio output.
- Same Grafana stack as production — no parallel observability tooling to maintain.

**Negative**
- CI runtime grows by ~5 min for `smoke` + `ratelimit` + a short `baseline`. Acceptable.
- Threshold tuning is iterative — initial values will produce false failures until calibrated against real baseline data.
- Fixtures (sample PDFs) must be checked in or fetched at test time. Checking in keeps tests hermetic but adds ~10MB to the repo. Recommend: check in.

**Neutral**
- k6 scripts are JS, not Python — one more language. Negligible.
- Reversible: scenario set is just a folder of scripts; tool swap is a regeneration, not a rewrite.

## Open questions

1. Should `sustain` run in CI at all, or only manually? Lean manual — 30 min is too long for per-PR. Add a weekly scheduled CI workflow.
2. How to surface load-test results historically? Push k6 results to Grafana's annotations API on every CI run so the dashboard shows performance over time.
3. Should we publish the load-test dashboard publicly as a transparency signal? Lean yes for Phase 2 launch — "here's our actual p95 under 100 rps" is a strong differentiation message vs opaque competitors.
4. Distributed runs (k6-operator on K8s)? Defer to Phase 3+; single-host k6 saturates a $20 VM at hundreds of rps, well past our MVP load.

## References

- k6 — https://k6.io/
- k6 Prometheus remote-write — https://k6.io/docs/results-output/real-time/prometheus-remote-write/
- vegeta — https://github.com/tsenart/vegeta
- FinTabNet dataset — https://developer.ibm.com/exchanges/data/all/fintabnet/
- DocLayNet dataset — https://github.com/DS4SD/DocLayNet
- RFC-005 (rate limiting), RFC-008 (autoscaling), RFC-009 (observability), RFC-010 (failure semantics)
