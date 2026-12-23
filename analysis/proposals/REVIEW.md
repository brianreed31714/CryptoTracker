# CryptoTracker Proposals — 2026-12-21

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261221-01 — Measure rejected-signal outcomes before changing entry gates

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `surge_followup_audit and missed_opportunity outcome analysis`
- **Current:** 78,321 follow-up rows with no horizons found; 53 audited signal rows, including 46 usable rejected signals, without outcome metrics in this report
- **Proposed:** In SHADOW research, validate signal-to-price/time linkage and report 30/60/120-minute returns, MFE, MAE, and estimated execution costs separately for accepted and rejected signals; make no entry-gate change until outcomes are validated
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Sparse or misaligned prices, token migrations, and delisted tokens may bias measured outcomes; require timestamp and token-identity validation and report missingness.
- **Evidence:**
  - The follow-up summary reports no available horizons or score-band results.
  - The missed-opportunity audit identifies 46 usable rejected signals but supplies no MFE/MAE or forward-return results.
  - Without these outcomes, false-negative benefit and false-positive cost cannot be compared.

**Approve in ChatGPT:**

`Approve P-20261221-01`

**Decline in ChatGPT:**

`Decline P-20261221-01`

---

## P-20261221-02 — Collect labeled outcomes for Luna calibration

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation review and outcome-labeling analysis`
- **Current:** 11 reviews with median confidence 78; 0 outcome rows and 0 labeled rows
- **Proposed:** Keep Luna decisions advisory in SHADOW and assemble a deduplicated, outcome-labeled cohort; assess calibration only after at least 12 relevant observations, with no confidence-threshold or prompt change in this review
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Repeated reviews of the same token or correlated market events could inflate the effective sample size; deduplicate and report both raw and independent-signal counts.
- **Evidence:**
  - The observed review sample is 11, below the 12-observation minimum for considering a change.
  - No labeled outcomes are available to calculate hit rate, calibration, or false-positive cost.

**Approve in ChatGPT:**

`Approve P-20261221-02`

**Decline in ChatGPT:**

`Decline P-20261221-02`

---

## P-20261221-03 — Evaluate smart-money campaigns against forward outcomes

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SmartMoneyMonitor campaign and wallet-scorecard analysis`
- **Current:** 22 unique campaigns, median strength 2.0, 0 multi-wallet convergence events, and an empty wallet scorecard
- **Proposed:** In SHADOW research, validate campaign and wallet-scorecard coverage and link deduplicated campaigns to forward outcomes before considering any score, convergence, or entry-weight change
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incomplete wallet coverage or survivorship and timestamp bias could make campaign strength appear more predictive than it is.
- **Evidence:**
  - The 135 campaign rows correspond to only 22 unique campaigns, limiting the independent campaign sample.
  - The wallet scorecard has 0 rows and multi-wallet convergence count is 0.
  - Feed health shows 2,519 failed wallet checks despite 100% latest and median coverage, warranting validation before predictive interpretation.

**Approve in ChatGPT:**

`Approve P-20261221-03`

**Decline in ChatGPT:**

`Decline P-20261221-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
