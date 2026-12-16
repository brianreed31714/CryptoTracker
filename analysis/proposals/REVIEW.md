# CryptoTracker Proposals — 2026-12-14

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261214-01 — Reconcile forward-outcome coverage before signal judgments

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Daily follow-up and missed-opportunity outcome reporting`
- **Current:** 74,265 follow-up rows with no reported horizons or score bands; 46 usable rejected signals without reported outcome distribution
- **Proposed:** Conduct an analysis-only completeness and join audit for 30-, 60-, and 120-minute outcomes, including denominators, MFE/MAE, and rejected-signal labels; make no entry-rule change until coverage is verified
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Incorrect token/time joins, missing outcomes, or survivorship bias could make the resulting hit rates and false-positive costs misleading.
- **Evidence:**
  - The reported follow-up horizons_found and score_bands are empty.
  - The missed-opportunity audit reports 46 usable rejected signals but no later-outcome rates or MFE/MAE.
  - Live trade and preflight metrics provide no alternative realized evidence for entry quality.

**Approve in ChatGPT:**

`Approve P-20261214-01`

**Decline in ChatGPT:**

`Decline P-20261214-01`

---

## P-20261214-02 — Continue cooldown comparison in shadow only

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper-research shadow cooldown variants`
- **Current:** Parallel xp_balanced cooldown variants at 30, 60, and 120 minutes; no validated winner
- **Proposed:** Continue a prospective shadow-only comparison varying cooldown alone on a matched candidate universe, with outcome-label completeness checked and no promotion based on current results
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Shared candidates and changing market regimes may confound the comparison; shadow outcomes may not predict executable live returns.
- **Evidence:**
  - The variants have only 19, 23, and 24 reported completions.
  - All three median net returns are negative despite positive averages and profit factors above 3.
  - Win rates range from 36.84% to 43.48%, while max drawdowns are similar at approximately 23.2%; results do not consistently favor one cooldown.

**Approve in ChatGPT:**

`Approve P-20261214-02`

**Decline in ChatGPT:**

`Decline P-20261214-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
