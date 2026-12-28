# CryptoTracker Proposals — 2026-12-26

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261226-01 — Produce signal-level follow-up outcome evidence

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Daily follow-up and missed-opportunity evidence pipeline`
- **Current:** 81,443 follow-up rows, no horizon outcomes or score bands reported; 46 usable rejected signals lack reported outcome summaries.
- **Proposed:** Research-only signal/token/day deduplication with accepted-versus-rejected cohorts, reject reason, and 30/60/120-minute MFE, MAE, and executable-cost summaries; make no entry-threshold changes.
- **Confidence:** HIGH
- **Recommended mode:** SHADOW
- **Risk:** Incorrect signal joins, repeated snapshots, censoring, or survivorship bias could create misleading outcome estimates.
- **Evidence:**
  - The daily metrics report horizons_found as empty and score_bands as empty despite 81,443 follow-up rows.
  - The missed-opportunity audit reports 46 usable rejected signals but no outcome or MFE/MAE results.
  - No live trades or preflight round-trip observations are available to estimate realized execution cost.

**Approve in ChatGPT:**

`Approve P-20261226-01`

**Decline in ChatGPT:**

`Decline P-20261226-01`

---

## P-20261226-02 — Collect labeled outcomes before using Luna confidence

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation evaluation`
- **Current:** 15 reviewed signals with median confidence 73; zero labeled outcome rows.
- **Proposed:** Keep Luna advisory-only and collect linked, prospective shadow outcomes; report calibration and false-positive cost only after a suitably sized labeled cohort is available.
- **Confidence:** HIGH
- **Recommended mode:** SHADOW
- **Risk:** Outcome-linking errors or market-regime concentration could make apparent calibration non-generalizable.
- **Evidence:**
  - The daily Luna outcome metrics show 0 signals and 0 labeled rows.
  - The 15 reviewed records are insufficient to establish confidence calibration without outcomes.

**Approve in ChatGPT:**

`Approve P-20261226-02`

**Decline in ChatGPT:**

`Decline P-20261226-02`

---

## P-20261226-03 — Validate smart-money campaign evidence before ranking use

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Smart-money campaign strength and wallet-convergence evidence`
- **Current:** 33 campaign rows across 6 unique campaigns; median strength 0, convergence count 0, and empty wallet scorecard.
- **Proposed:** Keep current ranking behavior unchanged while auditing campaign joins, strength-field meaning, failed wallet checks, and prospective campaign outcomes before considering any ranking influence.
- **Confidence:** HIGH
- **Recommended mode:** SHADOW
- **Risk:** Feed-health or join defects may persist and leave the research cohort too small or biased to evaluate.
- **Evidence:**
  - Only 6 unique campaigns are reported, below the 12-observation threshold for treating campaign performance as established.
  - Median campaign strength is 0 and multi-wallet convergence count is 0.
  - The feed reports 100% latest wallet coverage but also 2,692 failed wallet checks; the scorecard has no rows.

**Approve in ChatGPT:**

`Approve P-20261226-03`

**Decline in ChatGPT:**

`Decline P-20261226-03`

---

## P-20261226-04 — Continue a shadow-only cooldown comparison

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `PAPER_RESEARCH_SHADOW_REENTRY_MINUTES`
- **Current:** 60 minutes; reported xp_balanced_cd60 n=18 and xp_balanced_cd120 n=16.
- **Proposed:** Retain 60 minutes as the comparison baseline and continue a prospective shadow comparison against 120 minutes; make no promotion or live change.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** The apparent difference may be noise, overlapping-sample bias, or a market-regime effect and may not persist prospectively.
- **Evidence:**
  - The 60-minute arm reports 38.89% wins, +0.3079% average and -0.2112% median net return, profit factor 1.3918, and 6.971% max drawdown.
  - The 120-minute arm reports 43.75% wins, +0.2321% average and -0.3389% median net return, profit factor 1.2325, and 8.7834% max drawdown.
  - Both arms have fewer than 25 reported completions, negative median returns, and may share or overlap candidate observations.

**Approve in ChatGPT:**

`Approve P-20261226-04`

**Decline in ChatGPT:**

`Decline P-20261226-04`

---

## Quick commands

`Review today's CryptoTracker proposals`
