# CryptoTracker Proposals — 2026-12-17

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261217-01 — Continue flow_breakout validation in shadow

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `paper_research.flow_breakout`
- **Current:** 15 completed shadow outcomes; 9 wins and 6 losses; median net return +0.9491%; mean +0.4755%; profit factor 1.2396; maximum drawdown 13.1505%; no promotion candidate
- **Proposed:** Keep the model unchanged in SHADOW; collect a larger, independently deduplicated sample with MFE/MAE and execution-cost reporting before considering any promotion or parameter change.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Results may regress as the sample grows; shared candidates or regime concentration could make the apparent edge non-independent, while the observed drawdown may be unacceptable.
- **Evidence:**
  - The reported 15 outcomes are above the 12-observation minimum for preliminary review but remain a small sample.
  - The 60.0% hit rate and positive median net return are offset by 6 losses and 13.1505% maximum drawdown.
  - The report lists no promotion candidates, and cross-model observations may overlap.

**Approve in ChatGPT:**

`Approve P-20261217-01`

**Decline in ChatGPT:**

`Decline P-20261217-01`

---

## P-20261217-02 — Label Luna reviews before recalibrating

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `AI confirmation outcome tracking and calibration`
- **Current:** 7 Luna reviews, median confidence 76, and 0 labeled outcome rows
- **Proposed:** Make no confidence-threshold or signal-weight change; in SHADOW, link each reviewed signal to predefined forward outcomes and report calibration by setup type before proposing a threshold change.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Outcome linkage may be incomplete or biased by token coverage and signal selection; seven reviews cannot support reliable calibration even after labels are added.
- **Evidence:**
  - The reviewed sample is 7, below the 12-observation threshold for even preliminary subgroup conclusions.
  - The setup mix is 2 REACCELERATION, 4 EARLY_ACCELERATION, and 1 CONFLICTING_SIGNAL.
  - There are 0 labeled outcome rows, so hit rate, calibration, and false-positive cost are currently unavailable.

**Approve in ChatGPT:**

`Approve P-20261217-02`

**Decline in ChatGPT:**

`Decline P-20261217-02`

---

## P-20261217-03 — Quantify rejected-signal outcomes and costs

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `missed_opportunity_audit`
- **Current:** 46 usable rejected signals are reported, with no summarized forward hit rates, MFE/MAE, or false-positive cost
- **Proposed:** Continue the audit in SHADOW and report deduplicated 30/60-minute outcomes, MFE/MAE, rejection reason, and estimated executable return after costs for rejected signals and comparable accepted signals.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Sparse or mismatched token/time observations could distort MFE and missed-opportunity estimates; headline peaks may not have been executable after spread, liquidity, and fees.
- **Evidence:**
  - The audit reports 46 usable rejected signals, enough to justify analysis but not proof of a general missed-opportunity pattern.
  - The supplied metrics contain no outcome rates or execution-adjusted results for those rejected signals.
  - Follow-up horizons are reported as unavailable, so current data cannot determine whether missed moves were capturable.

**Approve in ChatGPT:**

`Approve P-20261217-03`

**Decline in ChatGPT:**

`Decline P-20261217-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
