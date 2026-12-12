# CryptoTracker Proposals — 2026-12-10

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261210-01 — Validate rejected-signal outcome attribution

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SURGE_FOLLOWUP and MISSED_OPPORTUNITY outcome reporting`
- **Current:** 72,041 followup rows with no reported horizons; missed-opportunity audit has 46 usable rejected signals but no outcome breakdown in the supplied metrics.
- **Proposed:** Run an offline/shadow attribution study linking accepted and rejected signals to 30-, 60-, and 120-minute outcomes; report sample sizes, MFE/MAE, hit rates, and false-positive cost by path and decision.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Incorrect token/time matching, duplicate signals, or incomplete price histories could bias outcomes and create misleading missed-opportunity estimates.
- **Evidence:**
  - followups.horizons_found is empty and score_bands is empty.
  - The missed-opportunity audit reports 53 signal rows and 46 usable rejected signals, but no measured outcome breakdown.

**Approve in ChatGPT:**

`Approve P-20261210-01`

**Decline in ChatGPT:**

`Decline P-20261210-01`

---

## P-20261210-02 — Collect labeled outcomes for Luna calibration

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `AI confirmation outcome attribution`
- **Current:** 6 reviewed signals with median confidence 78.5 and 0 labeled outcome rows.
- **Proposed:** Evaluate Luna signals in shadow by setup type and confidence band after predefined forward-outcome windows; do not alter confirmation or trading behavior until a larger labeled sample is available.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Six observations are insufficient for reliable calibration, and selective or delayed labeling could distort results.
- **Evidence:**
  - The sample contains 3 CONFLICTING_SIGNAL and 3 REACCELERATION signals.
  - luna_outcomes reports 0 signals and 0 labeled rows, preventing calibration or false-positive-cost estimates.

**Approve in ChatGPT:**

`Approve P-20261210-02`

**Decline in ChatGPT:**

`Decline P-20261210-02`

---

## P-20261210-03 — Audit smart-money campaign signal fields

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SmartMoneyMonitor campaign strength, convergence, and wallet scorecard`
- **Current:** 19 unique campaigns; median strength 0; zero multi-wallet convergence; empty wallet scorecard. Feed health is latest OK, with 100% latest coverage and about 6.7% failed wallet checks across logged checks.
- **Proposed:** Validate campaign-strength and convergence calculations against campaign and wallet records in an offline/shadow audit; keep these fields from influencing trade decisions during the audit.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Zero values may reflect genuine absence of qualifying activity rather than a data issue; treating them as an instrumentation failure could lead to unnecessary changes.
- **Evidence:**
  - Campaign metrics show median strength 0 and multi-wallet convergence count 0.
  - The wallet scorecard contains no rows despite 19 unique campaigns.
  - Feed health reports 2,341 failed wallet checks among 34,876 checks, despite OK latest status and 100% latest coverage.

**Approve in ChatGPT:**

`Approve P-20261210-03`

**Decline in ChatGPT:**

`Decline P-20261210-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
