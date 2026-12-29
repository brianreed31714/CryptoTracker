# CryptoTracker Proposals — 2026-12-27

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261227-01 — Audit and validate forward-outcome attribution

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Surge follow-up, Luna outcome, and missed-opportunity research joins`
- **Current:** 82,453 follow-up rows with no horizons found; 15 Luna reviews with zero labeled outcomes; missed-opportunity aggregates without measured forward outcomes in the supplied metrics.
- **Proposed:** In research/shadow, validate token and timestamp joins and report 30/60/120-minute returns, MFE, MAE, and outcome labels for accepted and rejected signals before using these datasets for tuning.
- **Confidence:** HIGH
- **Recommended mode:** SHADOW
- **Risk:** Incorrect joins, survivorship bias, or look-ahead leakage could create misleading outcome estimates and lead to harmful tuning.
- **Evidence:**
  - followups.rows is 82,453 and horizons_found is empty.
  - luna_outcomes reports zero rows, signals, and labeled rows.
  - The missed-opportunity audit reports 46 usable rejected signals but no supplied outcome or false-positive-cost measurements.

**Approve in ChatGPT:**

`Approve P-20261227-01`

**Decline in ChatGPT:**

`Decline P-20261227-01`

---

## P-20261227-02 — Keep early_breakout as a shadow-only research candidate

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow model evaluation protocol for early_breakout`
- **Current:** 18 shadow completions; reported 66.67% win rate, 0.6018% median net return, 3.3787 profit factor, and 6.9322% maximum drawdown; no promotion candidates.
- **Proposed:** Continue shadow observation without promotion or entry-threshold changes; evaluate against a matched baseline with independent candidate-level outcomes, execution-cost assumptions, and MFE/MAE.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Continued shadow evaluation consumes research capacity, and overlapping candidates or selection differences may still confound comparisons.
- **Evidence:**
  - The 18-completion shadow result is still a small sample and is not evidence of a proven advantage.
  - Strict_baseline reports 14 shadow completions with a -0.3036% median return and 31.8701% maximum drawdown, but the supplied results do not establish a controlled or independent comparison.
  - The research summary lists no promotion candidates, and shadow realized PnL is zero.

**Approve in ChatGPT:**

`Approve P-20261227-02`

**Decline in ChatGPT:**

`Decline P-20261227-02`

---

## P-20261227-03 — Measure smart-money signal reliability before weighting it

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SmartMoneyMonitor campaign and wallet validation`
- **Current:** 30 campaign rows, 19 unique campaigns, median strength 2.0, zero multi-wallet convergence observations, empty wallet scorecard, and 2,738 failed wallet checks despite current 100% coverage.
- **Proposed:** Keep smart-money information out of any increased ranking or sizing influence while shadow research verifies failed-check handling, wallet-scorecard coverage, and campaign outcomes against forward token returns.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Delaying use of the signal could miss genuinely predictive wallet activity; conversely, incomplete or biased validation could still overstate its value.
- **Evidence:**
  - No multi-wallet convergence observations or wallet 30-minute scorecard results are reported.
  - There are 19 unique campaigns and a median campaign strength of 2.0, but no supplied predictive outcome attribution.
  - Feed health is currently OK with 100% latest coverage, while the historical failed-wallet-check count is 2,738.

**Approve in ChatGPT:**

`Approve P-20261227-03`

**Decline in ChatGPT:**

`Decline P-20261227-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
