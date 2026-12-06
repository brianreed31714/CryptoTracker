# CryptoTracker Proposals — 2026-12-04

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261204-01 — Add a research-only outcome attribution review

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Daily outcome reporting and model-promotion evidence`
- **Current:** Follow-up horizons are absent, Luna has 0 labeled outcomes, and the missed-opportunity metrics do not report realized outcomes or false-positive cost; no promotion candidate is identified.
- **Proposed:** Keep strategies in SHADOW and produce a cohort report linked by unique signal and campaign, with 30/60/120-minute MFE/MAE, net-of-execution-cost outcomes, and missed-opportunity and false-positive costs. Do not rank or promote a strategy until it has at least 12 independent completed observations.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Additional attribution work may delay strategy decisions, and requiring independent observations may take substantial time; linkage or cost estimates may also remain incomplete.
- **Evidence:**
  - The follow-up report has 69,763 rows but horizons_found is empty.
  - Luna has 5 signals and 0 labeled outcomes.
  - The missed-opportunity audit has 46 usable rejected signals but supplies no outcome-cost summary.
  - Paper and shadow model records are small and may overlap; no promotion candidates were reported.

**Approve in ChatGPT:**

`Approve P-20261204-01`

**Decline in ChatGPT:**

`Decline P-20261204-01`

---

## Quick commands

`Review today's CryptoTracker proposals`
