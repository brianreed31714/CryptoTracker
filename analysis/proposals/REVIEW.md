# CryptoTracker Proposals — 2026-12-12

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261212-01 — Audit forward-outcome attribution before strategy changes

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SURGE_FOLLOWUP outcome analysis (analysis-only; no runtime changes)`
- **Current:** 72,744 follow-up rows are reported, but score_bands is empty and horizons_found is empty; path-level forward outcomes and MFE/MAE are unavailable.
- **Proposed:** Run a deduplicated completeness and outcome analysis at available 30/60/120-minute horizons, grouped by NONE/NORMAL/EARLY_ACCEL and accepted/rejected status. Report sample sizes, medians, hit rates, MFE/MAE, and false-positive cost; make no trading or configuration change.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incomplete follow-up, duplicate token-time signals, or selection/survivorship effects could bias outcome and false-positive estimates; validate denominators and missingness before interpreting results.
- **Evidence:**
  - The follow-up summary reports 72,744 rows but no score bands and no horizons found.
  - The missed-opportunity audit reports 46 usable rejected signals but provides no summarized outcome metrics.
  - No live trades or live execution outcomes are available to independently assess entry or execution quality.

**Approve in ChatGPT:**

`Approve P-20261212-01`

**Decline in ChatGPT:**

`Decline P-20261212-01`

---

## Quick commands

`Review today's CryptoTracker proposals`
