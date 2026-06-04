# Vertical Comparison

- **Date:** 2026-05-04
- **Purpose:** Decision input — should we stay with document extraction or pivot?

## Candidates

1. **Document extraction** — PDF/image → structured JSON. Comparables: Reducto (~$0.015/page), Unstructured.io, LlamaParse ($0.001–$0.09/page).
2. **Audio/video transcription** — speaker labels + summaries. Comparables: AssemblyAI, Deepgram (Nova-3 ~$0.0043/min), OpenAI Whisper API (~$0.006/min), GPT-4o-mini-transcribe (~$0.003/min).
3. **Design → code** — screenshot/Figma → frontend code or Playwright tests. Comparables: v0, Anima, Locofy, Builder.io.
4. **Browser-automation-as-a-service** — headless browser pools, anti-bot, session reuse, file uploads, AI-agent-friendly APIs. Comparables: Browserbase, Browserless, Steel.

## Scoring (1–10 per criterion)

| Criterion | 1. Doc extract | 2. Transcription | 3. Design→code | 4. Browser auto |
|---|---|---|---|---|
| Market size & buyer clarity | 9 | 7 | 5 | 8 |
| Pricing comparables stability | 8 | 4 | 6 | 8 |
| Defensibility / moat | 6 | 4 | 5 | 7 |
| Infra-portfolio richness | 7 | 7 | 4 | 9 |
| AI-startup hiring signal | 7 | 6 | 4 | 9 |
| Solo 4-week MVP feasibility | 8 | 7 | 4 | 6 |
| **Total / 60** | **45** | **35** | **28** | **47** |

## Per-vertical narrative

### 1. Document extraction
**Buyer:** SMB accounting/ops, mid-market finance teams, AP automation, RPA teams. IDP market ~$14B in 2026, BFSI ~45% share. Buyer is named, budget exists, urgency is recurring.

**Pricing:** clean per-page surface to slot into. Reducto sets the floor at ~$0.015/page; LlamaParse spans $0.001 (text fast path) to $0.09 (premium VLM mode). Plenty of room for a ~$0.005/page mid-tier with pre-built schemas.

**Moat:** weak generic (raw PDF→JSON is becoming a commodity), strong vertical (pre-built schemas + accuracy-tuned per document type — invoices, bank statements, PoDs). Eval harness on FinTabNet/DocLayNet is content marketing gold.

**Infra portfolio:** queue, worker pool, large-file uploads, S3, optional GPU for VLM mode, multi-tenancy, cost-per-extraction tracking. Hits 8 of the top-10 backend-scaling skills AI startups screen for.

**Solo MVP:** 4 weeks is realistic for a single-document-type MVP (e.g. invoices only) with text-fast-path + VLM-fallback.

### 2. Audio/video transcription
**Buyer:** podcasters, journalists, support teams, sales-call analysis. Clear buyers but they already have AssemblyAI/Deepgram embedded.

**Pricing:** commoditized to the floor. Whisper at $0.006/min, Deepgram Nova-3 at $0.0043/min, GPT-4o-mini-transcribe at $0.003/min. As a solo wrapper your only headroom is value-add (speaker diarization, summaries, embedded chapters) — and even those are now table-stakes.

**Moat:** very weak. Hard to differentiate on accuracy; hard to undercut on price.

**Infra portfolio:** decent (streaming, GPU inference, large-file uploads) but you'll spend most of the engineering on accuracy/UX, not scaling — and the scaling story will live or die on the upstream model provider, not your infra.

**Solo MVP:** 4 weeks is feasible but the result will look like 50 other wrapper apps.

### 3. Design → code (screenshot/Figma → frontend or Playwright tests)
**Buyer:** unclear — designers who don't code, FE devs who don't want to convert mocks, QA teams. Each is small and well-served.

**Pricing:** mostly seat-based ($20–$100/mo). Less metered, less "infra-shaped."

**Moat:** weak — v0 (Vercel), Anima, Locofy, Builder.io are well-funded incumbents with model+IDE distribution advantages.

**Infra portfolio:** thin — most of the work is prompt engineering and code-gen quality, not infra. Doesn't demonstrate the queue/scaling/cost skills you want to show.

**Solo MVP:** 4 weeks is *not* enough to ship something credibly better than v0.

### 4. Browser-automation-as-a-service
**Buyer:** AI-agent builders (large and growing), scraping/RPA teams, QA teams running large E2E suites. Buyer is sophisticated and will pay metered.

**Pricing:** very metered, per-session/per-minute. Browserbase, Browserless, Steel all charge hourly + session fees. Easy to slot in below.

**Moat:** sticky once embedded in customer's agent loop; anti-bot capabilities + session-reuse infra take time to replicate.

**Infra portfolio:** the richest of the four. Forces you to learn container pools, fast cold-start (Firecracker / gVisor), GPU-less but resource-hungry workloads, residential proxy management, real-time WebSocket bridging, multi-tenant isolation. Excellent AI-startup hiring signal — this is exactly the infra problem the AI-agent companies are hiring for in 2026.

**Solo MVP:** harder to ship cleanly in 4 weeks. The infra is the product, and the infra is hard.

## Recommendation

**Stay with document extraction.** It scores nearly as well as browser-automation on the composite, and beats it decisively on solo-founder MVP feasibility — which matters because shipping is the hardest hurdle.

**Tighten Phase 1 to a single vertical document type** (recommended: invoices + receipts for SMB accounting). The general-purpose IDP space is too crowded; the vertical wedge is where solo founders win.

**Build the eval harness before the public API.** Accuracy comparison vs Reducto and LlamaParse on FinTabNet / DocLayNet is the single best content-marketing artifact you can produce. It also doubles as ongoing CI for extraction quality.

**Keep browser-automation as portfolio piece #2.** If doc-extract doesn't take off, ~80% of the infra (queue, worker pool, cost-tracking, multi-tenancy, observability) transfers directly. The pivot is mostly swapping the worker payload from "PDF parsing" to "headless browser session" — same surrounding system.

## Sources

- LlamaParse pricing — https://www.llamaindex.ai/pricing
- Reducto pricing — https://reducto.ai/pricing
- IDP market sizing — https://www.fortunebusinessinsights.com/intelligent-document-processing-market-108590
- AssemblyAI pricing — https://www.assemblyai.com/pricing
- Whisper / GPT-4o-transcribe pricing — https://tokenmix.ai/blog/whisper-api-pricing
- v0 pricing — https://v0.app/pricing
- Locofy pricing — https://www.locofy.ai/pricing
- Browserbase 2026 review — https://dicloak.com/blog-detail/browserbase-review-2026-cloud-headless-browsers-for-automation-ai-agents-and-jsheavy-sites
- Browserless pricing — https://www.browserless.io/pricing
- State of AI + Browser Automation 2026 — https://www.browserless.io/blog/state-of-ai-browser-automation-2026
