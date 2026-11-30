# CryptoTracker Proposals — 2026-11-28

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261128-01 — Validate follow-up and missed-opportunity outcome labels

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Surge follow-up and missed-opportunity reporting`
- **Current:** 67,064 follow-up rows with no horizons found; 53 missed-opportunity signal rows, including 46 usable rejected signals, without summarized outcome labels or false-positive cost
- **Proposed:** In shadow analysis, validate 30/60/120-minute outcome joins and report sample counts, MFE/MAE, and false-positive and false-negative costs by accepted/rejected path and score band before considering any gate changes
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incomplete or survivorship-biased outcome joins could produce misleading path or score comparisons; this is an analysis task, not evidence to change live behavior.
- **Evidence:**
  - followups.rows=67064 and horizons_found=[]
  - missed-opportunity audit has 53 signal rows and 46 usable rejected signals, but the supplied metrics contain no outcome or cost summaries

**Approve in ChatGPT:**

`Approve P-20261128-01`

**Decline in ChatGPT:**

`Decline P-20261128-01`

---

## P-20261128-02 — Continue controlled shadow entry comparisons

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper-research model evaluation and promotion process`
- **Current:** No promotion candidates are reported; xp_diy_control has 14 shadow completions and xp_diy_riskoff_strict has 8
- **Proposed:** Keep both variants in shadow research; pre-register a matched comparison and treat 12 completed observations per arm as a minimum screening floor, not proof, before any promotion review
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Small samples, overlapping candidate outcomes, and regime effects can make apparent differences unstable; 12 observations per arm would still not prove an edge.
- **Evidence:**
  - xp_diy_control: 14 completions, 64.29% hit rate, 2.9095% median net return, 3.8921 profit factor, and 17.8961% maximum drawdown
  - xp_diy_riskoff_strict: 8 completions, 87.5% hit rate, 3.1996% median net return, 6.2443 profit factor, and 12.7095% maximum drawdown; fewer than 12 observations
  - paper_research reports no promotion candidates

**Approve in ChatGPT:**

`Approve P-20261128-02`

**Decline in ChatGPT:**

`Decline P-20261128-02`

---

## P-20261128-03 — Run a matched shadow exit-policy study

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow exit evaluation`
- **Current:** Exit-model results are observational; MFE/MAE, exit reasons, and matched-entry comparisons are not reported
- **Proposed:** Compare the current exit policy with one alternative at a time on identical shadow entries; record MFE/MAE, exit reason, holding time, net return, and drawdown without changing live settings
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Unmatched entries or differing model assumptions could confound exit comparisons; shadow outcomes may not reflect live execution.
- **Evidence:**
  - fast_exit has 23 completions, 52.17% hit rate, 0.0715% median return, 1.0796 profit factor, and 34.0249% maximum drawdown
  - xp_runner_control has 16 completions, 12.5% hit rate, -5.6972% median return, and 77.8893% maximum drawdown
  - No live trades occurred, and the supplied metrics contain no MFE/MAE or exit-reason breakdown

**Approve in ChatGPT:**

`Approve P-20261128-03`

**Decline in ChatGPT:**

`Decline P-20261128-03`

---

## P-20261128-04 — Collect prospective Luna calibration outcomes

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation logging and calibration analysis`
- **Current:** 11 reviewed signals with median confidence 78.0 and 0 labeled outcomes
- **Proposed:** Record setup, confidence, review timestamp, and prespecified forward outcomes for shadow calibration; leave Luna thresholds and trading authority unchanged until outcome coverage is adequate
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Labels may be incomplete or regime-specific, and a small sample could create misleading confidence bins or setup rankings.
- **Evidence:**
  - Luna setup counts are 2 HEALTHY_SURGE, 5 EARLY_ACCELERATION, 2 CONFLICTING_SIGNAL, and 2 REACCELERATION
  - luna_outcomes reports 0 signals and 0 labeled rows

**Approve in ChatGPT:**

`Approve P-20261128-04`

**Decline in ChatGPT:**

`Decline P-20261128-04`

---

## Quick commands

`Review today's CryptoTracker proposals`
