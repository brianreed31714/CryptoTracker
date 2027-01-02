# CryptoTracker Proposals — 2026-12-31

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261231-01 — Run matched shadow exit-policy comparisons

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow exit evaluation`
- **Current:** Multiple exit/model results are reported by model, without a matched-entry comparison or MFE/MAE in the supplied summary.
- **Proposed:** In SHADOW research, compare exit policies on the same eligible entry cohort and report sample sizes, net-return medians, hit rates, profit factor, MFE/MAE, and execution costs. Do not promote a policy based on this run.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Matched cohorts may reduce usable sample size, and incomplete cost or outcome data could still make apparent policy differences misleading.
- **Evidence:**
  - Paper fast_exit has 15 completed trades, a 20% win rate, median net return -1.4184%, and profit factor 0.2914.
  - Shadow fast_exit has 25 completed trades and 48% wins, but average net return is -0.5829% and profit factor is 0.5323.
  - Shadow xp_balanced_cd30 has 37 completed trades, median net return -0.3657%, and profit factor 0.6831; no shadow model has a positive reported average net return.
  - The supplied summary does not establish that model samples are independent or matched, and does not report MFE/MAE.

**Approve in ChatGPT:**

`Approve P-20261231-01`

**Decline in ChatGPT:**

`Decline P-20261231-01`

---

## P-20261231-02 — Reconcile forward outcomes for entries and rejected signals

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Surge follow-up and missed-opportunity outcome reporting`
- **Current:** Follow-up summary has 85,251 rows but no reported horizons; missed-opportunity audit has 46 usable rejected signals but no outcome or false-positive-cost summary.
- **Proposed:** Research a consistent signal-to-follow-up join and report per-path and accepted/rejected cohort counts, hit rates, median returns, MFE/MAE at defined horizons, and false-positive cost before considering entry-threshold changes.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Timestamp, token-identity, or duplicate-signal mismatches could bias the joins and produce misleading cohort outcomes.
- **Evidence:**
  - The follow-up summary reports empty score bands and no horizons found.
  - The missed-opportunity audit reports 53 signal rows and 46 usable rejected signals, but provides no reported forward-performance breakdown.
  - Without linked outcomes, the current evidence cannot estimate the benefit of relaxing entry gates or the cost of admitting false positives.

**Approve in ChatGPT:**

`Approve P-20261231-02`

**Decline in ChatGPT:**

`Decline P-20261231-02`

---

## P-20261231-03 — Validate smart-money feed-to-campaign reconciliation

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SmartMoneyMonitor feed-health and campaign export audit`
- **Current:** Filtered smart-money event and campaign files each report 0 rows, while feed health reports event and campaign row deltas of 3,172.
- **Proposed:** In SHADOW research, verify export time windows, row-count semantics, and event-to-campaign reconciliation; keep smart-money strength out of decision changes until the daily evidence is consistent.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** The delta and filtered-row counts may refer to different windows or meanings; treating them as directly comparable could trigger unnecessary investigation or incorrect signal conclusions.
- **Evidence:**
  - The daily manifest reports 0 filtered rows for smart-money events, campaigns, trader performance, and wallet scorecards.
  - Feed health reports 49,993 rows, 100% latest and median wallet coverage, 2,881 failed wallet checks, and event/campaign row deltas of 3,172.
  - No campaign-strength median or multi-wallet convergence count is available for this review.

**Approve in ChatGPT:**

`Approve P-20261231-03`

**Decline in ChatGPT:**

`Decline P-20261231-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
