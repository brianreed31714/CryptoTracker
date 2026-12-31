# CryptoTracker Proposals — 2026-12-29

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261229-01 — Complete shadow outcome attribution

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Surge follow-up and missed-opportunity outcome audit`
- **Current:** 84,227 follow-up rows are summarized without outcome horizons or score bands; 46 usable rejected signals are reported without MFE/MAE or hit-rate summaries.
- **Proposed:** In SHADOW research, produce deduplicated accepted-versus-rejected cohorts with explicit denominators and linked 30/60/120-minute outcomes, including median MFE, median MAE, threshold hit rates, and available round-trip cost estimates. Do not alter entry or execution rules.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Token lifecycle mismatches, duplicate observations, or incomplete price paths could bias the matched cohorts; incomplete cases must remain explicitly excluded and counted.
- **Evidence:**
  - followups.horizons_found is empty and followups.score_bands is empty despite 84,227 follow-up rows.
  - The missed-opportunity audit reports 53 signal rows and 46 usable rejected signals but no outcome statistics in the supplied metrics.
  - There are no live trades, so the current evidence cannot quantify realized execution cost or false-positive cost.

**Approve in ChatGPT:**

`Approve P-20261229-01`

**Decline in ChatGPT:**

`Decline P-20261229-01`

---

## P-20261229-02 — Reconcile research drawdown accounting

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow model-equity and drawdown reporting`
- **Current:** Some small paper cohorts report very large maximum drawdowns alongside comparatively small realized losses; the supplied summary does not identify the drawdown denominator or reconciliation.
- **Proposed:** Audit each model's equity baseline, position sizing, mark-to-market path, and drawdown calculation in SHADOW research; report the calculation definition and reconcile peak-to-trough equity with trade-level outcomes before using drawdown to rank models.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** An audit may show the drawdown is valid mark-to-market behavior rather than a reporting defect; changing the metric or model based on this small sample could create misleading comparisons.
- **Evidence:**
  - The configured paper starting equity is 15 USDC.
  - balanced_ev reports 7 completed trades, -1.437819 USD realized PnL, and 99.586% maximum drawdown.
  - staged_runner reports 7 completed trades, -1.19125503 USD realized PnL, and 72.9626% maximum drawdown.

**Approve in ChatGPT:**

`Approve P-20261229-02`

**Decline in ChatGPT:**

`Decline P-20261229-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
