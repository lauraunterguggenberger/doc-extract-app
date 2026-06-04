# RFC-014: GCP + Kubernetes Deployment

- **Status:** Draft
- **Date:** 2026-06-03
- **Phase target:** Phase 3 (GKE); Phase 1–2 see "Do we need GKE yet?" below
- **Related:** RFC-002 (storage layer), RFC-007 (multi-tenancy), RFC-008 (worker autoscaling), RFC-009 (observability), RFC-012 (self-host), RFC-015 (infra repo design), RFC-016 (app/infra image boundary)

> **Superseded in part (2026-06-03):** two decisions below have been revised by later RFCs.
> *Repo structure* → **RFC-015** (repo boundaries) and **RFC-016** (app/infra image contract; two
> repos, not the `doc-extract-deploy` split drawn here). *Registry* → **RFC-016**: GHCR for Phase-1
> local + CI, re-homing to **Artifact Registry** (this RFC's choice) at the GKE layer for Binary
> Authorization. Everything else here — Cloud Run vs GKE phasing, service mapping, the GCS
> tenant-isolation landmine, the security plan, sequencing — remains current.

## Context

We want to run doc-extract-api on GCP, on Kubernetes. The stack today (Compose) is:
FastAPI `api` + Python `worker` (CPU pools now, GPU/VLM later), Redis queue,
Postgres with RLS-based multi-tenancy (RFC-007), an S3-compatible object store,
and nginx for TLS/reverse-proxy. Stripe-billed.

RFC-008 already stages scaling: manual Compose (P0–1) → Swarm/K3s (P2) → KEDA on
GKE/K3s (P3). This RFC plans the GCP target for that Phase 3 step, plus the repo
and security model around it.

## Decision driver: do we need GKE yet?

RFC-008 puts real K8s at Phase 3. Before committing to a cluster:

- **Cloud Run** (+ Cloud Tasks, or pull-from-Redis workers) serves `api` and the
  CPU `worker` through meaningful revenue with near-zero ops, scale-to-zero, and
  no cluster-management fee. Lower-toil path for Phase 1–2.
- **GKE** earns its cost when we have GPU/VLM pools to bin-pack, KEDA queue-depth
  scaling across heterogeneous pools, network policies for tenant isolation, and
  the appetite to operate a cluster.

**Recommendation: Cloud Run for Phase 1, GKE when GPU workers + KEDA land (Phase 3).**
The rest of this RFC plans GKE properly, but it is ahead of current phase.

## Service mapping

| Today (Compose) | GCP | Notes |
|---|---|---|
| nginx + TLS | GKE Gateway API + Google-managed cert + Cloud Armor | Cloud Armor replaces nginx rate-limit/size + adds WAF. Drop nginx. |
| api (FastAPI) | GKE Deployment | |
| worker | GKE Deployment(s), separate node pools | `worker-cpu` on spot; `worker-gpu` on GPU pool, no spot (RFC-008). |
| postgres | Cloud SQL for PostgreSQL | Do **not** run in-cluster. RLS works. Auth Proxy sidecar or private IP. |
| redis | Memorystore for Redis | KEDA `redis` scaler reads `LLEN` against it — works. |
| minio / S3 | Google Cloud Storage | See S3-compat caveat below. |
| Stripe | external | Egress only. |
| registry | Artifact Registry | with vulnerability scanning on. |
| secrets | Secret Manager + External Secrets Operator | No secret env files. |
| KMS (RFC-007 BYOK) | Cloud KMS / CMEK | Maps cleanly to Phase 3 BYOK. |

### Two mapping landmines

1. **GCS is not S3.** Our client uses the S3 API and RFC-002 uses S3 prefix IAM.
   GCS has an S3-compatible XML API with HMAC keys, so the client mostly works —
   **but RFC-007's per-tenant isolation relies on `s3:*` scoped to
   `tenants/${aws:PrincipalTag/tenant_id}/*`, and GCS IAM has no per-request
   principal-tag equivalent.** That storage-layer defense-in-depth cannot be
   ported as-is. Options: enforce tenant isolation in app code + per-object signed
   URLs, or per-tenant buckets (hits quota fast). **This needs a redesign decision,
   not a config tweak.**
2. **RLS + connection pooling** (RFC-007 open question #1) sharpens on GCP:
   Cloud SQL connection limits are low on small tiers, so pgbouncer is likely.
   Transaction-pooling mode breaks `SET app.current_tenant` outside a tx — must use
   `SET LOCAL` inside the request transaction. Settle before launch.

## Cluster design

- **Autopilot vs Standard:** Autopilot = less ops, per-pod billing, good for solo
  founder; supports spot + GPUs but constrains DaemonSets/privileged workloads and
  node control. Standard gives explicit GPU/spot node pools and KEDA/node-tuning
  freedom wanted by Phase 3. **Start Autopilot; revisit Standard when GPU pools arrive.**
- **Private cluster**: nodes on private IPs, no public node endpoints. Control-plane
  access via authorized networks or IAP.
- **Node pools (Standard)**: `default` (system); `worker-cpu` (spot, 2→50 per RFC-008);
  `worker-gpu` (on-demand, 0→5, taint `nvidia.com/gpu`).
- **Namespaces**: `api`, `workers`, `keda`, `monitoring`. Default-deny NetworkPolicy,
  then allowlist.
- **Autoscaling**: KEDA `ScaledObject` on `LLEN docx:jobs:cpu` / `:gpu` per RFC-008;
  cluster autoscaler scales nodes under the pods. `terminationGracePeriodSeconds: 600`
  for VLM drain.
- **Regional vs zonal**: regional control plane for HA (costs more, removes single-zone
  risk); zonal fine to start.

### Cost watch-items (RFC-008 "no surprise bill")

- Each external L7 forwarding rule ~$18/mo + egress. Consolidate to one Gateway.
- Cloud SQL + Memorystore each have a non-trivial monthly floor even idle — the main
  reason Cloud Run doesn't save money once the data tier exists.
- GPU nodes: keep `minReplicaCount` honest; idle GPU hours are the budget-killer.
  RFC-008's hosted-VLM burst buffer is the right hedge.
- Budget alert + RFC-008 "panic" auto-throttle: Cloud Billing budget → Pub/Sub → function.

## Repo structure: split app and config (GitOps)

> **Superseded by RFC-015 + RFC-016.** This section proposed an app repo + a separate
> `doc-extract-deploy` (k8s manifests). The realized split is `doc-extract-app` (application +
> published images) and `doc-extract-infra` (Terraform), with the app/infra boundary defined as a
> published image artifact (RFC-016). A GitOps deploy repo may still appear later for the
> pull-trust reason (RFC-015's carve-out), but it is not `doc-extract-deploy` as drawn here.

```
doc-extract-api      (exists)  — app code, Dockerfiles, CI builds+pushes images
doc-extract-deploy   (new)     — k8s manifests / Helm / Kustomize; ArgoCD/Config Sync reconciles
```

Flow:
1. App-repo CI (extend `.github/workflows/ci.yml`): merge to main → build → push to
   Artifact Registry tagged with git SHA → PR/commit to deploy repo bumping image tag.
2. ArgoCD / Flux / Config Sync watches the deploy repo and reconciles. **Cluster pulls;
   CI never holds cluster credentials.**

Why split:
- **Security**: GitHub Actions never needs `kubectl`/cluster admin. Pull model means a
  compromised CI token can't touch the cluster directly.
- **Auditability**: deploy-repo git history = cluster state over time; rollback = `git revert`.
- **Separation of rate**: HPA/resource tuning doesn't churn app PRs.

For a solo founder now, a **single repo with a `/deploy` dir** that ArgoCD watches gets
80% of the benefit. Start there; split when a second person or environment appears.

## Security plan

**Identity / access**
- **Workload Identity Federation** for CI → GCP: GitHub Actions authenticates via OIDC,
  no long-lived SA JSON keys. Highest-value single move.
- **Workload Identity** for pods → GCP APIs: each Deployment's KSA → minimal GSA
  (api reads its secrets + writes its GCS prefix; workers read queue + write results).
- Least-privilege IAM; no `Editor`/`Owner` on automation.

**Network**
- Private GKE cluster; private IP to Cloud SQL and Memorystore (no public DB).
- Cloud Armor in front of the Gateway: WAF, IP/geo, rate-limiting (replaces nginx
  edge ratelimit; keep app-level one too, defense in depth).
- Default-deny NetworkPolicy; allowlist api→redis, worker→redis/pg/gcs only.

**Secrets**
- Secret Manager as source of truth; External Secrets Operator syncs into cluster or
  mount via CSI. `.env` (`API_KEY_SALT`, `STRIPE_*`, DB creds) never in a manifest/repo.
  Rotate via Secret Manager versions.
- The committed `.env` must never reach the deploy repo; GCP equivalents live in Secret
  Manager only.

**Supply chain**
- Artifact Registry vulnerability scanning on.
- **Binary Authorization**: cluster only runs CI-signed images.
- Pin base images by digest in Dockerfiles.

**Data**
- Cloud SQL + GCS encrypted at rest by default; RFC-007 Phase 3 BYOK via **CMEK / Cloud KMS**
  — revoking the key locks the tenant out, matching the design intent.
- Keep Postgres **RLS** as the enforcement floor (RFC-007); GCP doesn't replace it.
- Maintain the RFC-007 cross-tenant regression test in CI.

**Compliance / ops**
- VPC Service Controls if enterprise (RFC-012).
- Cloud Logging + Monitoring, or keep Prom+Grafana (RFC-009) via Google Managed Prometheus.
  Audit logs on for admin actions.

## Sequencing

1. **Foundations**: project, VPC, Artifact Registry, Workload Identity Federation for CI,
   Secret Manager populated, Cloud SQL + Memorystore (private IP), GCS bucket + the
   tenant-isolation redesign decision.
2. **Cluster**: Autopilot private cluster, Gateway + managed cert + Cloud Armor,
   namespaces + network policies, Workload Identity bindings.
3. **App pipeline**: extend CI to build+push by SHA → bump deploy repo; install
   ArgoCD/Config Sync; deploy `api` + `worker-cpu`. Migrate off nginx.
4. **Scaling (Phase 3)**: KEDA `ScaledObject`s on queue depth, GPU node pool +
   `worker-gpu`, graceful-shutdown tuning, budget panic-throttle.
5. **Hardening**: Binary Authorization, BYOK/CMEK, VPC-SC if enterprise.

## Open questions

1. **GCS tenant isolation** — how to replace RFC-007's per-tenant S3 prefix IAM, which
   has no GCS equivalent. App-enforced + signed URLs vs per-tenant buckets. **Blocking.**
2. **Cloud Run vs GKE for Phase 1–2** — GKE is ahead of RFC-008's phasing. Confirm we
   want cluster ops now, or run Cloud Run until GPU/KEDA land.
3. Autopilot vs Standard at the point GPU pools arrive.
4. Single deploy dir vs separate deploy repo — when to split.
5. pgbouncer pooling mode vs RLS `SET LOCAL` (inherited from RFC-007 #1).

## References

- GKE Autopilot — https://cloud.google.com/kubernetes-engine/docs/concepts/autopilot-overview
- Workload Identity Federation — https://cloud.google.com/iam/docs/workload-identity-federation
- Cloud Armor — https://cloud.google.com/armor/docs
- GCS S3-compatible XML API — https://cloud.google.com/storage/docs/interoperability
- Binary Authorization — https://cloud.google.com/binary-authorization/docs
- KEDA Redis scaler — https://keda.sh/docs/scalers/redis-lists/
- RFC-002, RFC-007, RFC-008, RFC-009, RFC-012
