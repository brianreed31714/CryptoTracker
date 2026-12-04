# CryptoTracker Proposals — 2026-12-02

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261202-01 — Validate rejected-signal outcome coverage before threshold review

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SURGE_FOLLOWUP and MISSED_OPPORTUNITY_AUDIT reporting`
- **Current:** 69,096 follow-up rows with no horizons reported; 46 usable rejected signals without reported MFE/MAE or false-positive cost summaries.
- **Proposed:** In SHADOW research, validate timestamp/token linkage and publish accepted-versus-rejected 30m/60m/120m MFE/MAE and false-positive-cost summaries; make no entry-threshold changes until outcomes are usable.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incomplete follow-up, token-matching errors, or censored observations could bias the comparisons and make rejected signals appear better or worse than they were.
- **Evidence:**
  - The follow-up metrics report 69,096 rows but horizons_found is empty.
  - The missed-opportunity audit has 46 usable rejected signals, but no outcome or false-positive-cost statistics are supplied.
  - Without horizon outcomes, the configured 30m and 60m missed-opportunity thresholds cannot be evaluated from this report.

**Approve in ChatGPT:**

`Approve P-20261202-01`

**Decline in ChatGPT:**

`Decline P-20261202-01`

---

## P-20261202-02 — Collect linked outcomes before Luna calibration

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation outcome dataset`
- **Current:** 6 reviewed signals, median confidence 78.0, and 0 labeled outcome rows.
- **Proposed:** Keep current Luna settings unchanged and, in SHADOW research, link review confidence and setup type to subsequent outcomes; assess calibration only after at least 12 labeled observations.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** A 12-observation minimum remains a small sample and may not represent changing market regimes; premature interpretation could still miscalibrate confidence.
- **Evidence:**
  - Only 6 reviews are available, below the 12-observation threshold for drawing a useful calibration conclusion.
  - The outcome summary reports 0 signals and 0 labeled rows, so no confidence-versus-outcome relationship can currently be measured.

**Approve in ChatGPT:**

`Approve P-20261202-02`

**Decline in ChatGPT:**

`Decline P-20261202-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
