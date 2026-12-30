# CryptoTracker Proposals — 2026-12-28

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261228-01 — Reconcile fast_exit paper and shadow results before promotion

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `paper_research fast_exit evaluation`
- **Current:** Paper fast_exit: 15 completed, 33.33% hit rate, -0.7679% median return, 0.3340 profit factor. Shadow fast_exit: 41 completed, 60.98% hit rate, +0.7266% median return, 1.6954 profit factor.
- **Proposed:** Keep fast_exit in shadow; compare matched candidates using the same entry cohort, outcome window, and cost assumptions, and isolate exit-rule effects before considering promotion.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Matched cohorts may be too small or differ in market regime; a seemingly favorable shadow result could fail under live execution and costs.
- **Evidence:**
  - Paper and shadow fast_exit results have opposite return and profit-factor signs.
  - The paper sample is 15 completed observations; the shadow sample is 41, and neither result establishes live performance.
  - No live trades or execution observations are available to validate realized costs.

**Approve in ChatGPT:**

`Approve P-20261228-01`

**Decline in ChatGPT:**

`Decline P-20261228-01`

---

## P-20261228-02 — Continue regime_filtered as an unchanged shadow test

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `paper_shadow_research regime_filtered`
- **Current:** 10 completed shadow observations, 7 wins and 3 losses, 70.0% hit rate, +2.0215% median return, 3.5846 profit factor, and 9.4197% maximum drawdown.
- **Proposed:** Make no parameter changes; continue prospective shadow observation and reassess after at least 12 additional completed observations. Do not promote based on the current result.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** The favorable early results may regress; additional observations may still be regime-dependent and insufficient for a live decision.
- **Evidence:**
  - The current model-specific sample is below 12 observations.
  - The observed median return and profit factor are favorable, but are based on only 10 completed observations.
  - No live trade or execution evidence corroborates the shadow results.

**Approve in ChatGPT:**

`Approve P-20261228-02`

**Decline in ChatGPT:**

`Decline P-20261228-02`

---

## P-20261228-03 — Link rejected signals to forward outcomes for false-negative review

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `missed_opportunity_audit and surge follow-up outcome analysis`
- **Current:** The audit reports 46 usable rejected signals and a 53-row sample, but the supplied metrics contain no linked outcome horizons or MFE/MAE summaries.
- **Proposed:** Research-only reconciliation of rejected signals with their 30/60/120-minute follow-ups; report sample sizes, MFE/MAE medians, threshold hit rates, and false-positive cost without changing rejection rules.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incorrect token or timestamp joins, survivorship bias, or incomplete follow-up coverage could misstate missed opportunity and false-positive cost.
- **Evidence:**
  - There are 46 usable rejected signals, but their realized opportunity and false-positive costs are not quantified in the supplied metrics.
  - The follow-up summary reports 83,599 rows but an empty horizons_found field.
  - Existing missed-opportunity settings flag 30-minute MFE of 20% and 60-minute MFE of 50%, but no achieved-rate evidence is provided.

**Approve in ChatGPT:**

`Approve P-20261228-03`

**Decline in ChatGPT:**

`Decline P-20261228-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
