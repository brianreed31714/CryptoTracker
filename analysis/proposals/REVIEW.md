# CryptoTracker Proposals — 2026-12-06

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261206-01 — Report stratified follow-up outcomes

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Daily surge follow-up analysis`
- **Current:** 70,669 follow-up rows are summarized by path, but score bands and outcome horizons are absent from the reported metrics.
- **Proposed:** In shadow research, report sample size, median MFE and MAE, hit rates, and false-positive cost at 30, 60, and 120 minutes, stratified by NONE/NORMAL/EARLY_ACCEL and score band; do not change entry rules.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Incomplete or inconsistently linked forward prices could bias cohort outcomes; overlapping token observations may inflate apparent sample size.
- **Evidence:**
  - The follow-up summary contains 61,286 NONE, 8,382 NORMAL, and 1,001 EARLY_ACCEL rows.
  - The supplied score_bands and horizons_found fields are empty, preventing evaluation of these cohorts.
  - The missed-opportunity audit has 46 usable rejected signals but no outcome values in the summary, so rejected-signal cost is not currently measurable.

**Approve in ChatGPT:**

`Approve P-20261206-01`

**Decline in ChatGPT:**

`Decline P-20261206-01`

---

## P-20261206-02 — Build an outcome-linked Luna calibration study

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation evaluation`
- **Current:** 8 reviewed signals and 0 labeled outcome rows; no calibration or threshold change is supported.
- **Proposed:** Link reviewed signals to subsequent outcomes and report confidence-band hit rates and false-positive cost in shadow research; defer calibration decisions until at least 12 distinct reviewed signals have usable labels.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Outcome labels may be missing or selectively available, and 12 observations would still be preliminary rather than proof of calibration quality.
- **Evidence:**
  - The current Luna sample is 8 reviews with median confidence 79.
  - luna_outcomes reports 0 signals and 0 labeled rows, so confidence cannot be compared with realized outcomes.

**Approve in ChatGPT:**

`Approve P-20261206-02`

**Decline in ChatGPT:**

`Decline P-20261206-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
