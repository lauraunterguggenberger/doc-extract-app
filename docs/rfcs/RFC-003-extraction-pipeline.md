# RFC-003: Extraction Pipeline Architecture

- **Status:** Accepted
- **Date:** 2026-05-05
- **Phase target:** Phase 1
- **Related:** RFC-001 (queue), RFC-002 (storage), RFC-004 (caching), RFC-008 (autoscaling)

## Context

Workers convert PDFs/images into schema-shaped JSON. Documents fall into three buckets:

1. **Native-text PDFs** — text is already in the PDF (e.g. Stripe/QuickBooks invoices). Parsing is ~10ms, near-zero cost.
2. **Scanned PDFs / images** — needs OCR. ~30s/page on CPU, ~$0.0001/page.
3. **Complex layout / handwriting / table-heavy** — text-extraction order is wrong, OCR confidence is low, or the document has visual structure. VLM is the only correct choice. ~5–30s/page, ~$0.01–0.05/page.

We need a router that picks the right strategy per document, with a fallback chain when one fails or returns low confidence.

## Decision drivers

| Driver | Weight | Notes |
|---|---|---|
| Cost-per-extraction | High | Margin collapses if we route everything to VLM |
| Accuracy on customer schema | High | Bad output → churn |
| Latency p95 | Medium | Async, but two-strategy fallback adds visible latency |
| Strategy add/swap independence | High | Must add a strategy without rewriting the router |
| Cache-key stability | Medium | Strategy version must invalidate cache (RFC-004) |
| Cost tracking per request | High | Drives margin dashboard (RFC-009) and Stripe meter (RFC-006) |

## Options considered

### Option 1 — Always VLM

**Pros:** simple router, best accuracy.
**Cons:** ~$0.05/page kills margin at $0.005/page price; latency floor is seconds. Reject as default.

### Option 2 — Always text-fast or fail

**Pros:** free, fast.
**Cons:** breaks on every scanned doc. Useless as a public API. Reject.

### Option 3 — User picks strategy per request

**Pros:** transparent; customer controls cost.
**Cons:** customers don't know which strategy to pick; pushes complexity into SDK. Reject as default; **expose as optional `?strategy=` override.**

### Option 4 — Router: text-fast first, confidence-driven escalation

**Pros:** matches real-world cost distribution (most docs are native-text). VLM only fires when needed.
**Cons:** confidence thresholds need tuning per document type; two-strategy path doubles latency for the unlucky 3–5%.
**Verdict:** **Selected.**

## Decision

### Strategy interface

```python
class Strategy(Protocol):
    name: str
    version: str        # bump invalidates cache (RFC-004)
    requires_gpu: bool  # routes to GPU pool (RFC-008)

    async def extract(self, doc: Document, schema: dict) -> StrategyResult: ...
```

`StrategyResult` carries: `data` (dict matching schema), `confidence` (per-field 0–1), `cost_usd`, `pages_processed`, `strategy_chain` (list — useful for debugging escalation).

### Router decision tree (Phase 1)

1. **Probe text density** — `pdfplumber` first page; if > 100 visible chars, branch to text-fast.
2. **text-fast** (pdfplumber + Pydantic validation) — if any required schema field has `confidence < 0.7`, escalate.
3. **OCR** (Tesseract for English / PaddleOCR for multilingual) — if any layout-sensitive field has `confidence < 0.85`, escalate.
4. **VLM** (Claude Sonnet 4.7 primary; GPT-4o-mini fallback on Anthropic 5xx) — last resort.
5. **User override** — `?strategy=vlm` forces and skips escalation.

### Schema-guided output

- text-fast: deterministic parsing + Pydantic validate.
- OCR/VLM: `instructor` library wraps the LLM call with Pydantic-validation + auto-retry (max 2) on schema mismatch.
- Phase-3 self-hosted models: [Outlines](https://github.com/outlines-dev/outlines) for grammar-constrained generation.

### Worker pool placement

- **CPU pool** — text-fast + OCR. Many replicas, cheap nodes.
- **GPU/hosted pool** — VLM. Few replicas, expensive cold-start, separate scaling profile (RFC-008). In Phase 1 the "GPU pool" is logical — workers are network-bound to hosted models.

Arq dispatches via separate queue keys (`docx:jobs:cpu`, `docx:jobs:gpu`) per `requires_gpu`.

### Per-document vs per-page routing

Phase 1: per-document, using page-1 as the probe. Phase 2: per-page (mixed-content docs) once we have eval data.

### Cost tracking

Each `StrategyResult.cost_usd` is written to `jobs.cost_usd`. Consumed by:
- Stripe meter events (RFC-006)
- Per-strategy margin dashboard (RFC-009)
- Customer-visible cost preview before paid extractions

## Consequences

**Positive**
- Native-text docs stay cheap — typical invoice ~$0.0005 cost vs $0.005 price (90% margin).
- Adding a strategy is local: one file under `worker/strategies/` plus a router entry.
- Strategy versioning composes with cache key (RFC-004) — shipping accuracy fixes is safe.

**Negative**
- Two-strategy escalation doubles latency on the unlucky path (~3–5% of traffic in informal eval).
- Confidence thresholds need tuning data — must build the eval harness early.
- A flood of low-confidence scans could blow VLM cost. Mitigate via per-tenant daily VLM cap (RFC-005).

**Neutral**
- Reversible. Router is one module; swap to a learned classifier later is local change.

## Open questions

1. Hard-coded if-else router (debuggable) vs learned classifier (more accurate)? Phase 1 hardcoded; revisit at Phase 3.
2. text-fast confidence calibration — pdfplumber doesn't natively expose confidence; use heuristics (garbled-char ratio, missing-required-field, table-detection mismatch) for Phase 1.
3. VLM provider primary/fallback — recommend Claude Sonnet 4.7 primary, GPT-4o-mini fallback. Re-evaluate quarterly on internal eval set.
4. Should the eval harness ship as a public benchmark (content marketing) or internal-only? Lean public per vertical-comparison recommendation.

## References

- `instructor` — https://github.com/jxnl/instructor
- Outlines — https://github.com/outlines-dev/outlines
- pdfplumber — https://github.com/jsvine/pdfplumber
- PaddleOCR — https://github.com/PaddlePaddle/PaddleOCR
- RFC-001, RFC-002, RFC-004, RFC-008
