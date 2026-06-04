# RFC-015: Repo Design for Terraform / GCP Infra (mono vs poly)

- **Status:** Draft
- **Date:** 2026-06-03
- **Phase target:** Phase 3 (alongside GCP/IaC adoption)
- **Related:** RFC-014 (GCP + K8s deployment)

## Context

Where should the Terraform/IaC config live — its own repo, or in the existing
monorepo with multiple CI/CD workflows? The generic polyrepo arguments (isolation,
"everything in one place," atomic cross-cutting changes, single AI context) are weak
for a solo/small team, and a monorepo wins on ergonomics. The real question is what
Terraform and GCP change about that calculus.

## The reframe: repo boundaries ≠ the boundaries Terraform cares about

For app code, "one repo per service" is the unit of isolation. For Terraform, the unit
that matters is the **state file**, not the repo. One monorepo can hold ten isolated
state files; ten repos can share one giant state. So the design question isn't "how many
repos" — it's **how you segment state, pipelines, and credentials**, all independent of
repo count. That reframe dissolves most of the mono-vs-poly debate for Terraform.

## The four boundaries that actually matter

### 1. State blast radius

A single `terraform apply` operates on one state file and can destroy everything in it.
A monorepo *tempts* you toward one big root module ("apply the whole thing") — that's the
real danger, not the layout. Mitigation: many small root modules / states (network, data,
cluster, platform), each applied independently. Discipline imposed inside the repo.

### 2. Lifecycle / cadence — why "atomic one-step deploy" is an anti-goal for infra

The strongest monorepo argument partly inverts here:

- **App code:** deploy 20×/day, rollback = redeploy previous image in seconds, fully reversible.
- **Infra:** changes rarely; some changes are **destroy-and-recreate** (certain Cloud SQL /
  VPC attribute changes replace the resource — for a DB that's data loss).

You do **not** want a frontend feature merge to be able to trigger a Cloud SQL replacement
through one "deploy everything" pipeline. Terraform also isn't atomic: an `apply` can fail
at resource 7 of 20 and leave you half-applied. The "one step deploys the whole feature"
appeal that's great for app code is a footgun for the infra layer specifically.

### 3. Credential blast radius (strongest GCP-specific argument for *some* separation)

The principal that runs `terraform apply` needs near-`Owner` IAM (creates networks, service
accounts, IAM bindings). The principal that ships app code needs almost nothing (push to
Artifact Registry, maybe ping ArgoCD). Same repo + same CI identity = every app PR pipeline
sits next to god-mode infra credentials. **Fix: separate CI workflows with separate Workload
Identity Federation identities scoped per path** — doable in a monorepo (`paths:` filters +
distinct WIF binding per workflow). Argues for pipeline/identity separation, not necessarily
repo separation.

### 4. Environment isolation (dev vs prod) — the coupling that actually bites

GCP best practice is usually **project-per-environment**. The dangerous coupling is never
"app vs infra" — it's "a dev change accidentally applying to the prod project." Terraform
handles this with separate root modules / tfvars / workspaces per env. Orthogonal to repo count.

## What a monorepo makes genuinely harder for Terraform

Both are non-issues at solo scale but worth knowing:

- **Module versioning / staged rollout.** Modules referenced by relative path can't be
  version-pinned, so you can't run "dev on `modules/gke` v2, prod on v1 until validated."
  A separate/tagged module source enables staged rollout. Overkill for solo, real at scale.
- **Apply contention.** Terraform locks state during `apply`; two PRs on the same state
  serialize/conflict. More people + shared state = more contention. Solo: irrelevant.

## AI-architecture angle

One repo is great for AI context — but Terraform also benefits from legible layer/state
boundaries, or the AI will propose changes that span a destructive state migration. A monorepo
with a clear `live/<layer>/` + `modules/` layout gives the AI the whole picture **and** keeps
blast radius readable. No tradeoff required; the internal structure just has to encode the
boundaries that repo splits would otherwise have encoded.

## Decision / recommendation

> **Superseded by RFC-016 (2026-06-03):** we adopted **two repos**, not a monorepo. The analysis of
> boundaries below stands; the monorepo *recommendation* does not. RFC-016's image-as-contract
> boundary removes this RFC's main pro-monorepo argument (single AI context / atomic cross-cutting
> changes), making the polyrepo seam clean.

**Monorepo — keep the ergonomics — but encode the four boundaries internally:**

- Multiple **isolated state files**, one per layer (`bootstrap`, `network`, `data`, `cluster`,
  `platform`) and per env. Never one mega-state.
- **Path-scoped CI workflows** with a **separate WIF identity** for the Terraform workflow vs
  the app-build workflow. Same repo, different credentials.
- Infra `apply` is **manual/gated** (plan on PR, apply on approval), not coupled to app deploys.
- App deploys go through their own path/pipeline (GitOps per RFC-014).

**The one carve-out worth considering later:** the GitOps deploy manifests (ArgoCD app-of-apps).
Not for ergonomics — for the **pull-based trust model**: the cluster reads that repo, so you may
not want app-CI's write access and the cluster-reconciliation source to be the same thing. This
is the only place where "separate repo" buys something a path filter can't cleanly replicate.

## Consequences

**Positive**
- Keeps monorepo developer ergonomics + single AI context.
- Encodes blast-radius, lifecycle, credential, and env boundaries without repo sprawl.
- Reversible: layers can be extracted to their own repos later if the team grows.

**Negative**
- Requires discipline (state segmentation, gated applies) that repo splits would enforce structurally.
- No module version-pinning across envs without tagged module sources.
- Shared-state apply contention if the team grows.

**Neutral**
- The mono/poly choice is mostly orthogonal to the boundaries that matter; this can be
  revisited without rework as long as states stay segmented.

## Open questions

1. When (if ever) to extract the GitOps deploy-manifests repo for the pull-trust reason.
2. Project-per-environment vs folder/workspace layout for dev/prod isolation (settle with RFC-014 step 1).
3. Tagged module sources vs relative-path modules — defer until a second environment exists.

## References

- RFC-014 (GCP + K8s deployment)
- Terraform state & backends — https://developer.hashicorp.com/terraform/language/state
- GCP resource hierarchy / project-per-env — https://cloud.google.com/architecture/best-practices-vpc-design
- Workload Identity Federation — https://cloud.google.com/iam/docs/workload-identity-federation
