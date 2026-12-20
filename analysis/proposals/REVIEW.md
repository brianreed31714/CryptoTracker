# CryptoTracker Proposals — 2026-12-18

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261218-01 — Complete shadow outcome attribution for accepted and rejected signals

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SURGE_FOLLOWUP and MISSED_OPPORTUNITY audit reporting`
- **Current:** 76,281 follow-up rows with no reported outcome horizons; 46 usable rejected signals without an outcome summary
- **Proposed:** In SHADOW research, link accepted and rejected signal records to matured 30/60/120-minute outcomes; report sample counts, hit rates, median MFE/MAE, and estimated false-positive cost by path and rejection reason. Do not change entry gates based on the resulting report alone.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Missing or stale price observations and survivorship in token tracking could bias outcomes; report missing-label rates and executable-price assumptions alongside results.
- **Evidence:**
  - followups.horizons_found is empty and score_bands is empty
  - The missed-opportunity audit has 46 usable rejected signals but no supplied outcome distribution
  - No live trades were recorded, so this attribution is needed before entry quality or rejection cost can be evaluated

**Approve in ChatGPT:**

`Approve P-20261218-01`

**Decline in ChatGPT:**

`Decline P-20261218-01`

---

## P-20261218-02 — Run a matched exit-only shadow comparison

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow exit-model evaluation`
- **Current:** Exit/model summaries have roughly 18–19 completed observations for leading variants, without confirmed common-entry matching or per-trade MFE/MAE
- **Proposed:** Replay competing exit rules on the same matured shadow entries, varying only the exit rule; report median net return, hit rate, MFE/MAE, drawdown, and costs. Keep all variants in SHADOW and do not promote a winner from the current sample.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Shared tokens and market episodes can make observations dependent; apparent differences may not generalize beyond the observed regime.
- **Evidence:**
  - fast_exit: 19 completed, 52.63% win rate, median net return 0.1027%
  - patient_runner: 19 completed, 47.37% win rate, median net return -0.3493%
  - The current summaries differ and do not establish a controlled, sufficiently large exit comparison

**Approve in ChatGPT:**

`Approve P-20261218-02`

**Decline in ChatGPT:**

`Decline P-20261218-02`

---

## P-20261218-03 — Link Luna reviews to matured outcomes before calibration

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation outcome and calibration audit`
- **Current:** 9 reviews, median confidence 78, and zero linked outcome rows
- **Proposed:** Add SHADOW-only outcome attribution for reviewed signals and report calibration only after outcomes mature; make no confidence-threshold or trading-policy changes from the current reviews.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Delayed or selectively missing labels could distort confidence calibration, and the small sample may remain inadequate even after initial outcomes mature.
- **Evidence:**
  - The 9 reviews are below 12 relevant observations
  - luna_outcomes reports zero rows, signals, and labeled rows
  - Setup counts are available, but no accuracy or false-positive cost can be calculated

**Approve in ChatGPT:**

`Approve P-20261218-03`

**Decline in ChatGPT:**

`Decline P-20261218-03`

---

## P-20261218-04 — Measure campaign outcomes before using strength as a signal

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Smart-money campaign outcome attribution`
- **Current:** 53 campaign update rows represent 15 unique campaigns; median strength is 8, convergence count is 0, and the wallet scorecard is empty
- **Proposed:** Attribute subsequent shadow outcomes to unique campaigns, separating campaign updates from independent campaigns; report return distributions and label completeness by strength and convergence. Keep campaign strength from changing ranking, sizing, or execution pending evidence.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Repeated updates to the same campaign can inflate apparent sample size, and feed interruptions or failed wallet checks can bias campaign attribution.
- **Evidence:**
  - Only 15 unique campaigns are reported, despite 53 campaign rows
  - There are no multi-wallet convergence cases and no wallet scorecard rows
  - No campaign-linked return or MFE/MAE outcomes are supplied

**Approve in ChatGPT:**

`Approve P-20261218-04`

**Decline in ChatGPT:**

`Decline P-20261218-04`

---

## Quick commands

`Review today's CryptoTracker proposals`
