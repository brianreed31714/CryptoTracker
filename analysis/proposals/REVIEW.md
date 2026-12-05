# CryptoTracker Proposals — 2026-12-03

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261203-01 — Audit forward-outcome attribution before tuning rules

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Daily outcome attribution for surge follow-ups, Luna reviews, and missed-opportunity audit`
- **Current:** The report shows 69,376 follow-up rows but no outcome horizons, 0 labeled Luna outcomes, and no missed-opportunity outcome distribution.
- **Proposed:** With human approval, perform a SHADOW-only reconciliation of token, timestamp, and horizon joins; report matched and unmatched counts and, where valid, sample sizes, hit rates, median returns, MFE/MAE, and false-positive cost before using these datasets for rule changes.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Join or survivorship errors could produce misleading outcome labels; require documented timestamp rules and manual spot checks before interpreting results.
- **Evidence:**
  - followups.horizons_found is empty despite 69,376 rows.
  - luna_outcomes reports 0 rows and 0 labeled rows for 3 Luna reviews.
  - The missed-opportunity audit reports 46 usable rejected signals but no outcome statistics in the supplied metrics.

**Approve in ChatGPT:**

`Approve P-20261203-01`

**Decline in ChatGPT:**

`Decline P-20261203-01`

---

## P-20261203-02 — Validate anti-chase entry as a matched shadow hypothesis

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow entry research`
- **Current:** anti_chase is a shadow model with 21 completed observations; no preliminary leader or promotion candidate is authorized.
- **Proposed:** With human approval, continue anti_chase in SHADOW and run a pre-specified matched comparison that holds exit rules and cost assumptions constant while varying only the entry rule; report unique matched opportunities and MFE/MAE before considering any promotion.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** The apparent advantage may be sampling noise, overlapping observations, regime dependence, or unmeasured execution costs; a shadow comparison may not predict live fills.
- **Evidence:**
  - anti_chase: 21 completed, 11 wins and 10 losses, 52.38% hit rate.
  - anti_chase median net return is 1.2224%, average net return 2.7312%, profit factor 2.7194, and maximum drawdown 10.6953%.
  - Other shadow entry/model results are not shown to be matched, and the overall 284 completed model observations may include overlapping opportunities.

**Approve in ChatGPT:**

`Approve P-20261203-02`

**Decline in ChatGPT:**

`Decline P-20261203-02`

---

## P-20261203-03 — Isolate exit policy effects in shadow testing

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow exit research`
- **Current:** Multiple shadow exit/model results are reported, but the supplied summary does not establish matched entries or isolate exit rules.
- **Proposed:** With human approval, run a pre-specified SHADOW comparison on the same eligible entries, varying only one exit rule at a time; record net returns, hit rate, median return, MFE/MAE, drawdown, and outcome counts.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Non-matched entries, overlapping token observations, and market-regime changes could confound the comparison; shadow returns may not reflect executable fills.
- **Evidence:**
  - fast_exit has 21 completed, 9 wins and 11 losses, average net return -0.9781%, median -0.1222%, and profit factor 0.7014.
  - patient_runner has 21 completed, 7 wins and 14 losses, average net return -1.0326%, and median -0.7699%.
  - These samples are small and the metrics do not establish that the models used identical entries or differ only in exit logic.

**Approve in ChatGPT:**

`Approve P-20261203-03`

**Decline in ChatGPT:**

`Decline P-20261203-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
