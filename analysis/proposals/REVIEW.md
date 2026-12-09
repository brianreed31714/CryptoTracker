# CryptoTracker Proposals — 2026-12-07

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261207-01 — Label Luna outcomes before recalibration

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation outcome dataset`
- **Current:** 9 reviewed signals; 0 labeled outcome rows
- **Proposed:** In SHADOW, collect and join forward outcomes for reviewed signals, including defined 30/60/120-minute returns and MFE/MAE; defer confidence or threshold changes until at least 12 relevant labeled observations are available.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Outcome joins or horizon definitions may be inconsistent or incomplete, producing misleading calibration; the initial sample will still be too small for strong conclusions.
- **Evidence:**
  - The daily summary reports 9 Luna reviews and median confidence 76.0.
  - Luna outcomes report 0 rows, 0 signals, and 0 labeled rows, so calibration and false-positive cost are unknown.

**Approve in ChatGPT:**

`Approve P-20261207-01`

**Decline in ChatGPT:**

`Decline P-20261207-01`

---

## P-20261207-02 — Quantify rejected-signal opportunity cost

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Missed-opportunity audit and surge follow-up reporting`
- **Current:** Report available with 53 signal rows and 46 usable rejected signals; no outcome, MFE/MAE, or false-positive-cost summaries are reported, and follow-up horizons are unavailable.
- **Proposed:** In SHADOW, report 30/60/120-minute outcomes, MFE/MAE, and false-positive cost by rejection reason and entry path; do not relax entry gates until the resulting evidence is sufficiently sized and reviewed.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incomplete price histories, token mapping errors, or survivorship bias could overstate missed opportunity; added reporting may not produce enough independent observations promptly.
- **Evidence:**
  - The audit reports 46 usable rejected signals out of 53 signal rows.
  - The 71,076 follow-up rows have no reported horizons or score bands in this daily summary.
  - Configured missed-opportunity thresholds are 20% MFE at 30 minutes and 50% at 60 minutes, but achieved rates and associated false-positive costs are not provided.

**Approve in ChatGPT:**

`Approve P-20261207-02`

**Decline in ChatGPT:**

`Decline P-20261207-02`

---

## P-20261207-03 — Reconcile exit-model cohorts and drawdowns

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow exit-model evaluation`
- **Current:** Shadow patient_runner (n=16) reports median +1.5877% and maximum drawdown 24.2593%; paper patient_runner (n=8) reports median -2.9455% and maximum drawdown 99.1025%. Shadow fast_exit (n=15) reports median +1.4657% and maximum drawdown 20.2045%; paper fast_exit (n=8) reports median -1.2071% and maximum drawdown 99.0667%.
- **Proposed:** Keep configured exits unchanged and run a matched-entry SHADOW comparison; verify cohort membership, return units, and drawdown calculations before interpreting differences or considering a one-variable exit change.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Cohort differences may be real rather than a calculation issue; a matched replay could still have low power and may not reflect live execution.
- **Evidence:**
  - The paper and shadow summaries show large outcome and drawdown differences for the same-named exit models.
  - Each reported model sample is small, and the summary does not establish that the compared trades are paired or independent.
  - No live exit outcomes or MFE/MAE are available.

**Approve in ChatGPT:**

`Approve P-20261207-03`

**Decline in ChatGPT:**

`Decline P-20261207-03`

---

## P-20261207-04 — Validate smart-money feed before using campaign strength

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SmartMoneyMonitor feed health and campaign-strength validation`
- **Current:** Whale discovery is enabled; campaign data reports 36 unique campaigns, median strength 0.0, and zero multi-wallet convergence. Latest feed health is DEGRADED at 50% wallet coverage.
- **Proposed:** Keep smart-money observations discovery-only in SHADOW; audit coverage and campaign-strength distributions and test predictive value before adding any ranking, sizing, or entry influence.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Restricting use to discovery-only may miss useful early signals; feed recovery or score normalization could change these diagnostics, and 36 unique campaigns may be insufficient for predictive validation.
- **Evidence:**
  - Latest wallet coverage is 50.0% versus a 100.0% median, with 2,323 failed wallet checks.
  - Median campaign strength is 0.0 and reported multi-wallet convergence count is 0.
  - The wallet scorecard contains 0 rows, so the available summary does not validate wallet-level performance.

**Approve in ChatGPT:**

`Approve P-20261207-04`

**Decline in ChatGPT:**

`Decline P-20261207-04`

---

## Quick commands

`Review today's CryptoTracker proposals`
