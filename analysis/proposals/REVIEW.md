# CryptoTracker Proposals — 2026-11-30

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261130-01 — Reconcile outcome and return reporting before tuning

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Follow-up, paper, and shadow outcome reporting`
- **Current:** 68,032 follow-up rows but no horizon outcomes reported; live trade count is 0; paper and shadow summaries include materially different diy_whale return statistics at the same reported sample size and win count.
- **Proposed:** With human approval, produce a token-level deduplicated outcome audit covering 30m/60m/120m outcome completeness, cohort definitions, return and profit-factor calculations, and available quote/fill costs. Do not change trading settings as part of this audit.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Audit effort may delay strategy evaluation; incomplete source data may prevent reconciliation and leave conclusions inconclusive.
- **Evidence:**
  - The follow-up summary reports 68,032 rows but horizons_found is empty.
  - Paper and shadow diy_whale each report 15 completed and 4 wins, while average returns and profit factors differ substantially.
  - No live trades or realized execution observations are reported.

**Approve in ChatGPT:**

`Approve P-20261130-01`

**Decline in ChatGPT:**

`Decline P-20261130-01`

---

## P-20261130-02 — Continue anti_chase as a prospective shadow study

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper research anti_chase cohort`
- **Current:** Shadow anti_chase reports 21 completed, 12 wins (57.14%), median net return +0.6168%, PF 2.095, and max drawdown 10.1798%; paper anti_chase reports 8 completed, 4 wins, and median net return -0.1597%.
- **Proposed:** With human approval, keep the existing anti_chase hypothesis unchanged in SHADOW and collect at least 30 additional prospective, non-overlapping completed observations against a documented baseline, reporting net costs and MFE/MAE before considering any promotion.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Shadow estimates may not transfer to executable fills; overlapping candidates, market-regime changes, or outlier returns could distort the apparent result.
- **Evidence:**
  - The shadow cohort exceeds 12 observations but remains modest and has no reported realized dollar PnL.
  - The smaller paper cohort has a negative median return, so results are not yet consistent across the supplied summaries.
  - No model has a promotion candidate in the reported research metrics.

**Approve in ChatGPT:**

`Approve P-20261130-02`

**Decline in ChatGPT:**

`Decline P-20261130-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
