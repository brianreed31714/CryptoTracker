# CryptoTracker Proposals — 2026-12-22

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261222-01 — Complete forward-outcome attribution for entry paths and rejected signals

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Surge follow-up and missed-opportunity reporting`
- **Current:** Follow-up summary reports 78,777 rows with no horizons found; the missed-opportunity summary reports 46 usable rejected signals without outcome statistics.
- **Proposed:** In shadow research, validate outcome linkage and report 30/60/120-minute hit rates, median return, MFE/MAE, and false-positive cost for accepted and usable rejected signals, segmented by entry path.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incomplete or mismatched token/time joins could bias comparisons; overlapping signals and market-regime differences may make accepted-versus-rejected results non-causal.
- **Evidence:**
  - The follow-up summary has no available horizons, preventing entry-quality and MFE/MAE assessment.
  - The audit identifies 46 usable rejected signals, but supplies no outcome breakdown from which to estimate missed gains or rejection cost.

**Approve in ChatGPT:**

`Approve P-20261222-01`

**Decline in ChatGPT:**

`Decline P-20261222-01`

---

## P-20261222-02 — Investigate shadow return skew and exit attribution before tuning

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow trade outcome attribution`
- **Current:** Shadow runner_hunter has 13 completed trades with positive average but negative median return and 35.4469% maximum drawdown; fast_exit and early_breakout have hit rates above 59% but negative average returns and profit factors below 1.
- **Proposed:** Perform a shadow-only, trade-level attribution of entry price, execution assumptions, exit reason, and MFE/MAE; report medians and tail contributions before considering any exit-setting change.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Small samples, shared underlying opportunities across models, and unmodeled execution costs could make apparent differences unstable or misleading.
- **Evidence:**
  - Runner_hunter's +1.062% average return contrasts with its -5.1763% median across 13 observations.
  - Fast_exit (27 observations) and early_breakout (25 observations) show positive hit rates but negative average returns and profit factors of 0.7963 and 0.7796.

**Approve in ChatGPT:**

`Approve P-20261222-02`

**Decline in ChatGPT:**

`Decline P-20261222-02`

---

## P-20261222-03 — Build outcome labels for Luna calibration review

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna signal outcome linkage and calibration report`
- **Current:** 18 reviewed Luna signals have median confidence 75, but the outcome summary contains zero labeled rows.
- **Proposed:** In shadow research, link reviewed signals to prespecified forward outcomes and report calibration and hit rates by setup only after adequate labeled samples accumulate; do not change Luna thresholds or confidence use yet.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Outcome-linkage errors, selective labeling, or changing market conditions could produce misleading calibration estimates.
- **Evidence:**
  - The signal log has 18 rows across three setup labels, while the outcome summary has zero labeled rows.
  - The 11-observation shadow whale_luna result is below the preferred sample size and does not provide signal-level calibration.

**Approve in ChatGPT:**

`Approve P-20261222-03`

**Decline in ChatGPT:**

`Decline P-20261222-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
