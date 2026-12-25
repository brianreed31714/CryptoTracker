# CryptoTracker Proposals — 2026-12-23

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261223-01 — Complete outcome linkage before calibration or missed-signal tuning

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Daily evidence analysis for surge follow-ups, Luna signals, and missed-opportunity audit`
- **Current:** The follow-up summary has 79,466 rows but no horizons found; Luna has 0 outcome-labeled rows; 46 usable rejected signals are reported without matched forward-outcome metrics.
- **Proposed:** In RESEARCH/SHADOW, validate joins and produce deduplicated, horizon-specific outcomes for accepted and rejected signals, including sample sizes, hit rates, medians, MFE/MAE when available, and false-positive/false-negative cost estimates. Make no threshold changes until labels and joins are validated.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Incorrect token or timestamp joins, duplicate observations, or incomplete horizon coverage could bias outcome estimates and lead to invalid later tuning.
- **Evidence:**
  - Luna outcomes report 0 signals and 0 labeled rows for 7 reviewed signals.
  - The follow-up summary reports 79,466 rows but an empty horizons_found field.
  - The missed-opportunity audit reports 46 usable rejected signals but no matched outcome statistics.

**Approve in ChatGPT:**

`Approve P-20261223-01`

**Decline in ChatGPT:**

`Decline P-20261223-01`

---

## P-20261223-02 — Run matched-entry, one-variable exit research

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow exit evaluation protocol`
- **Current:** Shadow exit/model results vary substantially, but entry matching, trade-level MFE/MAE, and exit-reason attribution are not supplied; no promotion candidates are reported.
- **Proposed:** Keep all variants in SHADOW and compare exit alternatives on matched entries, changing one exit variable at a time. Report sample size, hit rate, median and mean net return, profit factor, drawdown, MFE/MAE, and costs before considering any promotion.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Small or overlapping cohorts and changing market regimes may make apparent exit differences unstable or confounded, even in a matched-entry analysis.
- **Evidence:**
  - fast_exit has 26 completions, 38.46% wins, -3.4753% mean net return, and 0.2548 profit factor.
  - xp_runner_control has 13 completions, 7.69% wins, and -8.58% mean net return.
  - patient_runner has 27 completions but a negative mean net return (-0.797%) and profit factor below 1 (0.8319), despite a positive median (+0.3556%).
  - The summary lists no promotion candidates and does not provide matched-entry or MFE/MAE attribution.

**Approve in ChatGPT:**

`Approve P-20261223-02`

**Decline in ChatGPT:**

`Decline P-20261223-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
