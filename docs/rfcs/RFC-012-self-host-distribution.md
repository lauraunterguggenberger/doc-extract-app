# RFC-012: Self-Host Distribution

- **Status:** Accepted
- **Date:** 2026-05-05
- **Phase target:** Phase 3+
- **Related:** RFC-002 (BYOK hooks), RFC-007 (per-tenant isolation), RFC-009 (audit log)

## Context

Some enterprise buyers (legal, finance, healthcare, government) cannot send PDFs to a third-party SaaS. They will pay materially more for an on-prem deployment that keeps documents inside their network. This RFC sets the open-core/self-host strategy.

This is a Phase 3+ deliverable; deciding the licensing now prevents painting into a corner.

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| Source-available without giving away the moat | High | Open core that protects commercial path |
| 2026 license-trend alignment | Medium | FSL momentum is real |
| Developer trust / ecosystem-friendliness | High | Devs reject SSPL, distrust opaque licenses |
| Operational simplicity for installer | High | Compose first, K8s second |
| Path to enterprise BYOK | Medium | RFC-002 hooks already in place |

## License options

### Apache 2.0

**Pros:** maximum trust; OSI-approved; zero friction.
**Cons:** any competitor can fork into a managed service. No protection.
**Reject** for the core; consider for SDKs and ancillary tools.

### Business Source License (BSL)

**Pros:** time-delayed Apache (typically 4 years). HashiCorp, Couchbase, MariaDB precedent. Source-available.
**Cons:** "non-production" restriction in additional-use grant is the friction point — customers must read the grant.
**Strong contender.**

### Functional Source License (FSL)

**Pros:** Sentry's 2024 license; gaining traction in 2026. Two years to Apache 2.0 / MIT (FSL-1.1-Apache-2.0). Cleaner developer optics than BSL.
**Cons:** newer, smaller precedent set.
**Verdict:** **Selected for the core.**

### SSPL

**Pros:** strongest copyleft against managed-service competitors.
**Cons:** not OSI-approved; widely disliked; would harm community goodwill.
**Reject.**

### Fully proprietary

**Pros:** maximum control.
**Cons:** no community, no contributions, no trust signal.
**Reject** for the core; use for closed enterprise modules.

## Decision

### Open core under FSL-1.1-Apache-2.0

- **Open core repo (FSL):** API + worker + Compose stack + text-fast strategy + OCR strategy.
- **Closed enterprise modules (commercial license):**
  - SSO/SAML/SCIM
  - Audit log retention/export
  - Custom retention policies
  - On-prem KMS / BYOK
  - Multi-region active-active
  - Support SLA
  - VLM strategy with bring-your-own-model integration

VLM strategy in the OSS repo can call hosted APIs (customer brings their own OpenAI/Anthropic key). On-prem GPU model serving is enterprise.

### Distribution

| Channel | Tier | Notes |
|---|---|---|
| GitHub (public) | OSS / FSL | Issues + discussions for community support |
| GHCR (public) | OSS Docker images | Pin to git tag |
| Private registry | Enterprise images | Auth-gated; license-key-bound |
| Helm chart | OSS + values for enterprise modules | Single chart, optional features |
| Terraform module | OSS + enterprise | AWS / GCP one-shot installer at Phase 3 |

### Update flow

- Pinned image tags, not `latest`. Customers update on their cadence.
- In-app version notifier (opt-out): the running instance fetches `https://updates.docextract.io/latest.json` daily and shows a banner if newer is available. Includes changelog link. Phone-home contains only major.minor.patch — no telemetry leakage.
- Out-of-version-window (>12 months stale): warning banner; security patches still publish.

### Telemetry

**Opt-in by default in 2026.** This aligns with current developer expectations; the Cal.com/Plausible/Linear pattern of opt-in earned trust over the 2024 telemetry-pushback period.

What we collect (when opted in):
- Anonymous instance ID (random UUID, regenerable).
- Version.
- Tenant count bucket (1, 2-10, 11-100, 100+).
- Daily request volume bucket.
- Error rates by class.

What we never collect:
- Document contents (ever).
- Schemas (could be PII).
- API keys, customer names, IPs.

Kill switch: `DOCEXTRACT_TELEMETRY=disabled` env var; also a UI toggle.

### License-key validation

- **Offline JWT** — license key is a signed JWT containing tenant entitlements + expiry.
- Verified locally on startup using a public key baked into the binary.
- **No phone-home** for validation — privacy-respecting, also no failure mode if our infra is down.
- Expiration: 30-day grace period during which features still work but a banner shows. After grace: enterprise modules degrade to OSS equivalents (no hard cutoff — never lock customers out of their own data).

### Support model

| Tier | Channel | SLA |
|---|---|---|
| OSS | GitHub Discussions, public Slack | Best-effort |
| Pro self-host | Email, private Slack channel | 1 business day |
| Enterprise | Dedicated Slack/Linear channel, video calls | 4 hours business |

## Pricing

Phase 3+ launch pricing (revisit annually):

| Plan | Price | Includes |
|---|---|---|
| OSS | Free | FSL-licensed core, community support |
| Pro self-host | $1,500/mo flat | Up to 10 tenants, all enterprise modules, email support |
| Enterprise | $50k+/yr | Unlimited tenants, SLA, custom retention, on-prem KMS, custom contract |
| Per-page metered (managed) | See RFC-006 | The hosted SaaS path |

Anchored on competitor data — managed IDP enterprise tier in 2026 ranges $30k–$200k/yr depending on volume.

## Consequences

**Positive**
- FSL preserves commercial moat without being toxic to developers.
- Offline license validation respects customer privacy and doesn't depend on our uptime.
- Open core lets community contribute strategies (RFC-003) — could meaningfully extend supported document types.
- Clear enterprise upsell path for buyers who've outgrown OSS.

**Negative**
- FSL is newer than BSL; some legal teams will need education.
- Maintaining two repos (OSS + closed-enterprise) is overhead — keep the closed surface as small as possible (auth provider, KMS adapter, audit module).
- Opt-in telemetry means we have *less* data than competitors. Acceptable trade for the trust win.

**Neutral**
- Reversible: relicense to Apache 2.0 anytime (one-way trapdoor — fine).

## Open questions

1. Contributor License Agreement (CLA) requirement for OSS contributions? Yes — protects future relicense option. Use Apache ICLA template.
2. Should we open-source the docs site? Yes — Mintlify content lives in a public repo.
3. Discount for non-profit / academic use? Yes — 80% off Pro self-host on application.
4. Bug bounty / security disclosure policy? Phase 3 — set up via huntr.dev or hand-roll.

## References

- Functional Source License — https://fsl.software/
- BSL — https://mariadb.com/bsl11/
- Open Source Initiative on SSPL — https://opensource.org/license/sspl
- Sentry on FSL — https://blog.sentry.io/introducing-functional-source-license-freedom-without-free-riding/
- RFC-002 (BYOK hooks), RFC-007 (multi-tenancy), RFC-009 (audit log)
