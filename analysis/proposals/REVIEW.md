# CryptoTracker Proposals — 2026-11-27

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261127-01 — Validate rejected-signal forward outcomes

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SURGE_FOLLOWUP and MISSED_OPPORTUNITY outcome reporting`
- **Current:** 66,440 follow-up rows are reported, but no horizons were found; the missed-opportunity audit contains 46 usable rejected signals without summarized outcomes.
- **Proposed:** Run an offline/shadow-only audit that verifies candidate-time joins and reports 30/60/120-minute MFE, MAE, hit rates, and false-positive cost for accepted and rejected signals. Do not change entry gates.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Incorrect joins, duplicate observations, or incomplete market coverage could produce misleading outcome estimates; findings must be checked before any strategy use.
- **Evidence:**
  - The follow-up metrics report 66,440 rows but empty score_bands and horizons_found.
  - The missed-opportunity audit reports 46 usable rejected signals, but provides no MFE/MAE or outcome hit rates.

**Approve in ChatGPT:**

`Approve P-20261127-01`

**Decline in ChatGPT:**

`Decline P-20261127-01`

---

## P-20261127-02 — Audit smart-money campaign metrics

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SmartMoneyMonitor campaign-strength and wallet-scorecard aggregation`
- **Current:** 235 campaign rows, 5 unique campaigns, median campaign strength 0, zero convergence, and an empty wallet 30-minute scorecard; feed health shows 100% latest coverage and 2,078 failed wallet checks.
- **Proposed:** Perform an offline/shadow reconciliation of campaign deduplication, event-to-campaign joins, strength calculation, and failed-check denominators. Do not change signal weights, eligibility, or discovery settings.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** The apparent discrepancy may reflect valid aggregation or historical checks; treating it as a defect without reconciliation could lead to unnecessary changes or incorrect conclusions.
- **Evidence:**
  - Campaign rows substantially exceed unique campaigns (235 versus 5), while median strength and convergence are both zero.
  - The wallet scorecard is empty despite 235 campaign rows; feed health also records 2,078 failed wallet checks.

**Approve in ChatGPT:**

`Approve P-20261127-02`

**Decline in ChatGPT:**

`Decline P-20261127-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
