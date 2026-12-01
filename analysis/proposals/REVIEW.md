# CryptoTracker Proposals — 2026-11-29

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261129-01 — Extend organic-flow shadow replication

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `paper_research / xp_diy_organic_flow`
- **Current:** Shadow model has 10 completed observations; no promotion candidate is reported.
- **Proposed:** Keep the model rules and size unchanged in SHADOW until at least 30 completed, outcome-reconciled observations; report median and mean net return, hit rate, profit factor, drawdown, and MFE/MAE against a matched control. Do not promote during this test.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** The small result may reflect chance, market-regime selection, or unresolved outcome labeling; further shadow observations may not reproduce the positive returns.
- **Evidence:**
  - The model reports mean net return +1.6907%, median +0.4898%, 60% win rate, profit factor 5.5431, and max drawdown 2.98% on only 10 completed observations.
  - Reported wins and losses sum to 9 despite 10 completed observations, requiring outcome reconciliation before relying on the apparent result.
  - The report lists no promotion candidates, and the sample is below 12 observations.

**Approve in ChatGPT:**

`Approve P-20261129-01`

**Decline in ChatGPT:**

`Decline P-20261129-01`

---

## P-20261129-02 — Audit outcome linkage before performance tuning

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Follow-up, Luna, and missed-opportunity outcome reporting`
- **Current:** Follow-up horizons are absent, Luna has 0 labeled outcome rows, and missed-opportunity metrics provide rejected-signal counts without outcome-level MFE/MAE or false-positive cost.
- **Proposed:** Run a research-only data-integrity and cohort-linkage review; publish matched counts and 30/60/120-minute outcomes, including MFE/MAE and false-positive cost where available, before changing entry, Luna, or rejection thresholds.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incomplete identifiers, timing gaps, or survivorship bias may leave the cohorts unmatched and delay decisions without producing reliable estimates.
- **Evidence:**
  - The follow-up summary reports 67,520 rows but an empty horizons_found list and empty score_bands.
  - Luna reports 11 reviewed rows but 0 outcome rows and 0 labeled rows.
  - The missed-opportunity audit reports 46 usable rejected signals but supplies no outcome distribution in the metrics.

**Approve in ChatGPT:**

`Approve P-20261129-02`

**Decline in ChatGPT:**

`Decline P-20261129-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
