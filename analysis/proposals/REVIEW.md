# CryptoTracker Proposals — 2026-12-13

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261213-01 — Add a shadow outcome-completeness report

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Daily follow-up and missed-opportunity research reporting`
- **Current:** Follow-up metrics report no score bands or outcome horizons; missed-opportunity metrics report signal counts without outcome values; Luna outcomes are unlabeled.
- **Proposed:** For SHADOW research only, report matched accepted and rejected candidate outcomes at fixed horizons, including MFE/MAE, net return where available, execution-cost observations, cohort counts, and missing-label rates. Break results out by entry path and Luna or smart-money cohort without changing eligibility or trade behavior.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Incorrect token/time matching, survivorship bias, or incomplete quote coverage could misstate outcomes; keep the report non-voting and validate joins and missingness before interpreting results.
- **Evidence:**
  - 73,562 follow-up rows are present, but horizons_found is empty and score_bands is empty.
  - The missed-opportunity audit contains 46 usable rejected signals but supplies no outcome values in the daily metrics.
  - Luna has 7 reviewed rows and 0 labeled outcome rows; live trades and measured preflight round trips are also 0.

**Approve in ChatGPT:**

`Approve P-20261213-01`

**Decline in ChatGPT:**

`Decline P-20261213-01`

---

## Quick commands

`Review today's CryptoTracker proposals`
