# RFC-016: The App/Infra Boundary — Published Images vs Build-from-Source

- **Status:** Accepted as target — **local implementation deferred**
- **Date:** 2026-06-03
- **Phase target:** Phase 1 (now) — foundational; carries forward into Phase 3 (GCP)
- **Related:** RFC-014 (GCP + K8s deployment), RFC-015 (infra repo design)

> **Implementation note (2026-06-03):** the decisions below stand as the **target** architecture
> for the GCP move. We deliberately deferred applying them to the local stack — `doc-extract-infra`
> currently **builds the `api`/`worker` images from source** (and mounts `nginx.conf` from the app
> repo) so the code matches the running local stack and stays simple while we ramp up on Terraform.
> The registry-pull model here lands together with the GCP/Artifact Registry work (RFC-014).

## Context

We want a clean split of responsibilities: `doc-extract-app` owns **the application**,
`doc-extract-infra` owns **Terraform**. Today that line is blurred. `doc-extract-infra`'s
`modules/docker-stack/main.tf` reaches into the app checkout in exactly three places:

- the `api` image is **built from app source** (`${app_repo_path}/services/api`),
- the `worker` image is **built from app source** (`${app_repo_path}/services/worker`),
- nginx's config is **host-mounted** from the app repo (`${app_repo_path}/services/nginx/nginx.conf`).

Everything else that couples the repos — the `app_repo_path` variable, the app checkout in
infra CI, the `triggers` filesha hashing of app source — exists only to support those three
lines. Remove the coupling there and `doc-extract-infra` becomes pure Terraform.

The local stack currently runs "build-from-source," which is convenient locally but means
infra cannot stand up without the app's source tree mounted next to it. RFC-014's target
(Cloud Run, then GKE) consumes **registry images**, not source — so the build-from-source path
is a local-only special case that production will not use.

## The reframe: the image is the contract

The boundary between the two repos is not a file path — it's an **artifact**. The app's
deployable output is a container image; infra's input is a container image reference. Once you
name that contract explicitly, ownership falls out cleanly:

- **App owns the artifact:** Dockerfile, build, test, and **publish** of `api`/`worker` images.
- **Infra owns orchestration:** it *references* a published image by tag/digest and wires up
  networking, volumes, and topology. It never needs to know *how* the image is built.

"Build once, deploy many." The same image hash that CI tested is what runs locally and in the
cloud. That is also the strongest possible form of the repeatability we've been chasing across
this work: a digest-pinned image is bit-identical everywhere.

## Decision 0 — repo count: two repos (reconciles RFC-015)

This RFC assumes **two repositories** (`doc-extract-app`, `doc-extract-infra`), which **revises
RFC-015's standing recommendation** of a monorepo. RFC-015's analysis was sound *for its inputs*:
its strongest pro-monorepo argument was "single AI context + atomic cross-cutting changes." The
image-is-the-contract reframe above removes exactly that argument — when the boundary between app
and infra is a **published, digest-addressable artifact**, there is no atomic cross-cutting change
to want: the image hash *is* the cross-cutting contract, versioned independently. With the seam made
clean by the artifact, the monorepo's main benefit evaporates and the four boundaries RFC-015 cared
about (state, lifecycle, credentials, env) are enforced *structurally* by the repo split rather than
by in-repo discipline.

**Decision:** two repos, durably — `doc-extract-app` owns the application and its delivery artifact;
`doc-extract-infra` owns Terraform. RFC-015 stands as the analysis of the boundaries; its monorepo
*recommendation* is superseded here. The split remains reversible in principle (per RFC-015), but we
are not planning to revisit it.

## Decision A — how infra obtains the api/worker images

| | **A1: Registry-published** (app builds+pushes, infra pulls) | **A2: Build-from-source** (current) | **A3: Hybrid toggle** (var picks source vs registry) |
|---|---|---|---|
| Boundary | Clean — infra never reads app source; `app_repo_path` gone | Coupled — infra reads app FS; CI checks out app | Half-clean — coupling still present, just optional |
| Repeatability | Best — digest-pinned image identical local/CI/cloud | Rebuilds can drift (base image, deps) | Two paths can diverge |
| Matches prod (RFC-014) | Yes — Cloud Run/GKE consume registry images | No — local-only special case | Prod path exists but is the less-exercised one |
| Local inner loop | Lost in infra; lives in app's `docker compose` instead | Edit → `apply` → rebuild, offline | Keeps source path for local |
| Prereqs | Registry + (if private) `docker login` | None — fully offline | Registry for the cloud half |
| Infra CI | Simpler — no app checkout, just pull | Checks out app, builds | Most complex — matrix over both paths |
| Maintenance | One path, clear ownership | One path but leaky | Two code paths; unused path rots |
| Bootstrap | Needs app published once before first `make up` | Self-contained | Self-contained via source path |

The only real cost of **A1** is losing the fast edit-code-see-change loop *inside the infra
repo*. But that loop is not deleted — it **relocates** to `doc-extract-app`, which already ships
a build-from-source `docker-compose.yml`. So A1 takes nothing away; it moves the inner loop to
the repo that owns the code.

**A3 is a trap here.** Its sole benefit (local source iteration) is already provided by the
app's compose, so A3 keeps the coupling alive to buy something we already have for free — while
doubling infra's surface (two image code paths, conditional `count` gymnastics, a CI matrix over
both). The less-used path silently rots.

## Decision B — where nginx config lives (follows from A1)

Under A1, host-mounting the app's `nginx.conf` is no longer viable (infra would still reach into
the app FS). Two clean options remain:

| | **B1: Infra renders it** (`templatefile` + `upload`) | **B2: App publishes an nginx image** |
|---|---|---|
| Conceptual fit | nginx upstream is `api:8000` — pure container topology, which infra owns | App owns its full edge; routing lives with the routes |
| Consistency | Identical to the admin-hub pattern infra already uses | New pattern; a 3rd image to build/version/publish |
| App-flavored knobs (body size, timeouts) | Live in infra — a new proxy rule = an infra PR | Live with the app |
| Cross-repo contract | None — infra owns the whole file | Implicit: the nginx image still hardcodes `api:8000` |
| Net new artifacts | Zero | One more published image, forever |

B2's one real advantage is keeping app-flavored knobs (`client_max_body_size 100M`,
`proxy_read_timeout 120s`) next to the app. But those are ~3 stable lines, and B2 *still*
hardcodes the `api:8000` topology, so it does not actually escape the coupling — it inverts who
owns the convention while adding a published artifact.

## Decision / recommendation

**A1 (registry images) + B1 (infra renders nginx)**, with the app's `docker-compose.yml`
documented as the app-developer inner loop.

Rationale, in priority order:

1. **It is the only option that delivers the requested separation** — the three coupling lines
   vanish and infra becomes pure Terraform.
2. **It is the production model anyway** (RFC-014). The local layer becomes a faithful rehearsal
   of prod instead of a throwaway local-only path; the registry pipeline is built once.
3. **It maximizes repeatability** — a digest-pinned image is bit-identical local/CI/cloud.
4. **Its only cost is neutralized** — local code iteration moves to the app's compose, where it
   belongs.

Choose **B2 over B1 only if** the proxy config is expected to churn with app features. For a
doc-extract API it will not, so B1 wins on consistency and zero new artifacts.

Implement B1 with the **app-flavored knobs exposed as module variables** — `max_body_size` (today
`100M`) and `proxy_read_timeout` (today `120s`), with those values as defaults. nginx *topology*
(upstream `api:8000`, `listen 80`) stays owned by infra where it belongs, but an app-driven change
(e.g. allowing larger uploads) becomes a one-line tfvar bump instead of an edit to proxy internals.
That captures B2's "app knobs travel with the app" benefit without B2's extra published image.

### Registry mechanics

- **Registry:** GHCR (`ghcr.io`) — free, GitHub-native, supports private + fine-grained tokens.
- **Images:** `ghcr.io/<owner>/doc-extract-api`, `ghcr.io/<owner>/doc-extract-worker`.
- **Tags:** push both `:sha-<gitsha>` (immutable → repeatability) and `:main` (moving →
  convenience). Infra defaults to `:main` for local ease; cloud layers pin a SHA/digest.
- **Visibility:** **public packages recommended** if the code is not sensitive — keeps the
  "clone and `make up`" experience login-free. Private works but adds `docker login ghcr.io`
  locally and a token in infra CI.
- **Cloud re-homing (reconciles RFC-014):** GHCR is the **Phase-1** registry (local + CI). The GCP
  layers **re-home images to Artifact Registry**, because RFC-014's supply-chain posture —
  vulnerability scanning and **Binary Authorization** (the cluster runs only CI-signed images) — is
  an AR/GCP capability GHCR does not provide. So "registry" is phase-layered (GHCR now → AR at the
  GKE layer), not a contradiction with RFC-014's Artifact Registry choice.

## The one caveat: bootstrap ordering

A1 introduces an ordering dependency: **infra cannot stand up until the app has published images
at least once**, and an infra change cannot be tested against an *unpublished* app branch via
Terraform (use the app's compose for that). In steady state (`main` always has fresh images)
this is a non-issue; it only touches the very first run and branch-vs-branch testing. Accepted.

## Migration / scope

**App repo (`doc-extract-app`)**
- CI: the existing `docker-build` job (currently `push: false`) becomes build-and-**push** to
  GHCR for `api` and `worker`, via `docker/login-action` + `build-push-action`, tagged by git
  SHA and `main`.
- Keep `docker-compose.yml` build-from-source; document it as the app-developer inner loop.

**Infra repo (`doc-extract-infra`)**
- `api`/`worker` `docker_image` resources lose their `build {}` + `triggers`, becoming plain
  registry references via new `api_image` / `worker_image` (+ shared `image_tag`) variables.
- `nginx.conf` moves *into* infra as a `.tftpl`, rendered via `templatefile` + `upload` (drop the
  host-path mount). Expose its app-flavored knobs (`max_body_size`, `proxy_read_timeout`) as module
  variables so app-driven proxy changes are tfvar bumps, not edits to proxy internals.
- Remove `app_repo_path` from the module, the live layer, and `terraform.tfvars.example`.
- CI (`ci.yml`) drops the `doc-extract-app` checkout; pulls images instead (login only if private).
- README: replace the "builds api/worker from the sibling app repo" framing with the
  artifact-contract model.

**Cleanup**
- Delete the stray empty `services/nginx/` scaffold sitting outside both repos.

## Consequences

**Positive**
- `doc-extract-infra` becomes pure Terraform; `doc-extract-app` owns its full delivery artifact.
- Same image hash runs local/CI/cloud — strongest repeatability; faithful prod rehearsal locally.
- Infra CI simplifies (no cross-repo checkout); the registry pipeline is reused by RFC-014.

**Negative**
- Local app-code iteration leaves the infra repo (moves to the app's compose) — a workflow change.
- Bootstrap ordering dependency (above).
- A published-image supply chain to own: tagging discipline, GHCR auth, image retention.

**Neutral**
- nginx config ownership moves to infra; defensible (it is topology) but a judgment call that B2
  would decide differently.
- Reversible: the hybrid (A3) remains available later if a need for in-infra source builds appears.

## Open questions

1. Public vs private GHCR packages (login-free local vs locked-down). Leaning public.
2. Default tag infra pins (`:main` for convenience vs a pinned digest for strict repeatability) —
   likely `:main` locally, digest in cloud layers; settle per-layer with RFC-014.
3. Image retention / cleanup policy on GHCR (untagged SHA images accumulate).

## References

- RFC-014 (GCP + K8s deployment)
- RFC-015 (infra repo design)
- GHCR — https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry
- Terraform `docker_image` / `docker_container` (kreuzwerker) — https://registry.terraform.io/providers/kreuzwerker/docker/latest/docs
