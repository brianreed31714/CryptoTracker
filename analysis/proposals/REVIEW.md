# CryptoTracker Proposals — 2026-12-05

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261205-01 — Extend matched shadow comparison without promoting a leader

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `paper_shadow_research: low_friction vs anti_chase`
- **Current:** Both models have 13 completed shadow observations; low_friction is listed as preliminary leader, with no promotion candidates.
- **Proposed:** Keep both in SHADOW and collect candidate-matched trade outcomes before selecting a leader; report paired net returns, MFE/MAE, drawdown, and execution costs. Make no live or configuration change from this sample.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Overlapping or selected shadow observations may create an apparent advantage that does not persist out of sample; shadow returns may also differ from executable net returns.
- **Evidence:**
  - Low-friction win rate is 53.85% and median net return is 0.0689%; anti-chase is 61.54% and 0.2935%, respectively.
  - Low-friction has higher reported average return (3.2114% vs 2.8204%) and profit factor (5.5542 vs 5.4153), while anti-chase has lower max drawdown (6.0416% vs 7.1227%).
  - Each model has only 13 completed observations, and the supplied summary does not establish that model outcomes are independent or candidate-matched.

**Approve in ChatGPT:**

`Approve P-20261205-01`

**Decline in ChatGPT:**

`Decline P-20261205-01`

---

## P-20261205-02 — Add linked forward-outcome analysis for accepted and rejected signals

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `surge_followup and missed_opportunity_audit outcome reporting`
- **Current:** 70,124 follow-up rows but no reported outcome horizons or score bands; 46 usable rejected signals have no reported MFE/MAE or executable net outcomes.
- **Proposed:** In SHADOW research, link each signal to 30/60/120-minute outcomes, MFE/MAE, acceptance path, and available execution-cost estimates; report accepted and rejected hit rates and false-positive cost separately.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Incorrect signal-to-outcome linkage, survivorship bias, or unavailable quotes could misstate performance and false-positive cost.
- **Evidence:**
  - The supplied follow-up metrics list horizons_found as empty and score_bands as empty.
  - The missed-opportunity audit counts 46 usable rejected signals but provides no outcome metrics needed to distinguish missed winners from costly false positives.

**Approve in ChatGPT:**

`Approve P-20261205-02`

**Decline in ChatGPT:**

`Decline P-20261205-02`

---

## P-20261205-03 — Collect outcome labels before changing Luna confidence use

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation and outcome-calibration records`
- **Current:** 2 REACCELERATION signals with median confidence 80.5; 0 labeled outcome rows.
- **Proposed:** Continue observation in SHADOW and collect timestamped confidence/setup records linked to forward returns and MFE/MAE; defer calibration or confidence-threshold changes until labeled evidence is available.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Small or selectively labeled samples may produce misleading calibration estimates and encourage inappropriate confidence adjustments.
- **Evidence:**
  - The Luna sample contains only 2 signals.
  - luna_outcomes reports 0 signals and 0 labeled rows, so confidence cannot be compared with realized outcomes.

**Approve in ChatGPT:**

`Approve P-20261205-03`

**Decline in ChatGPT:**

`Decline P-20261205-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
