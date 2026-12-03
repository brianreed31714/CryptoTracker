# CryptoTracker Proposals — 2026-12-01

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261201-01 — Publish labeled follow-up outcome cohorts

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Daily follow-up evidence report`
- **Current:** 68,465 follow-up rows are summarized by path, but no horizon outcomes or score bands are reported; path-level hit rates, MFE/MAE, and false-positive costs are unavailable.
- **Proposed:** In shadow research/reporting only, report sample counts and completed versus censored 30/60/120-minute outcomes, MFE/MAE, and fee/slippage-adjusted returns by NONE, NORMAL, and EARLY_ACCEL path. Make no entry, sizing, or execution changes.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Missing or stale price observations and correlated repeated token observations could bias cohort results; report missingness and avoid treating rows as independent trades.
- **Evidence:**
  - The follow-up summary has 68,465 rows but horizons_found is empty and score_bands is empty.
  - There are 8,118 NORMAL and 957 EARLY_ACCEL rows, but no outcome metrics to compare their entry quality.
  - Live trade count is zero, so follow-up outcomes are needed to evaluate rejected and accepted signals without implying live execution performance.

**Approve in ChatGPT:**

`Approve P-20261201-01`

**Decline in ChatGPT:**

`Decline P-20261201-01`

---

## Quick commands

`Review today's CryptoTracker proposals`
