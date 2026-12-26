# CryptoTracker Proposals — 2026-12-24

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261224-01 — Continue prospective shadow validation of flow_breakout

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper research evaluation protocol`
- **Current:** flow_breakout is a preliminary shadow leader with 20 completed observations; there are no promotion candidates.
- **Proposed:** Keep the model logic frozen and SHADOW-only while collecting at least 30 prospective, non-overlapping completed observations. Report candidate-level paired comparisons, net-return median and hit rate, profit factor, drawdown, MFE/MAE, and execution-cost assumptions before considering any promotion.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** The apparent edge may be due to selection, overlapping candidates, regime dependence, or unmodeled live execution costs; 30 observations would still be preliminary.
- **Evidence:**
  - The 20-observation shadow sample has an 11/20 hit rate, +0.3239% median net return, +0.8708% average net return, and 1.5565 profit factor.
  - Maximum drawdown is 8.9149%, and the system lists no promotion candidates.
  - Other model results and aggregate completed counts may share candidates, so they do not establish independent comparative evidence.

**Approve in ChatGPT:**

`Approve P-20261224-01`

**Decline in ChatGPT:**

`Decline P-20261224-01`

---

## P-20261224-02 — Reconcile outcome and rejection-cost reporting before threshold review

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Follow-up, Luna, and missed-opportunity evidence reporting`
- **Current:** Follow-up metrics report 80,414 rows but no horizons or score bands; Luna has 10 reviews and zero labeled outcomes; missed-opportunity reporting has 46 usable rejected signals without supplied matched outcome costs.
- **Proposed:** Run a research-only data-quality and attribution audit that verifies timestamp/token joins and reports matched outcome coverage, horizon-level MFE/MAE, accepted-versus-rejected outcomes, and false-positive and false-negative costs. Make no trading-behavior or threshold changes until coverage is validated.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Join or labeling errors could produce misleading costs and coverage; the audit itself does not demonstrate that any strategy threshold should change.
- **Evidence:**
  - The daily follow-up summary has an empty horizons_found list and empty score_bands despite 80,414 rows.
  - Luna outcomes contain 0 rows and 0 labeled rows for 10 reviewed signals.
  - The missed-opportunity audit identifies 46 usable rejected signals, but the supplied metrics do not include their matched outcomes or false-positive cost.

**Approve in ChatGPT:**

`Approve P-20261224-02`

**Decline in ChatGPT:**

`Decline P-20261224-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
