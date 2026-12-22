# CryptoTracker Proposals — 2026-12-20

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261220-01 — Audit follow-up outcome completeness before tuning entries

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SURGE_FOLLOWUP outcome reporting and daily summary`
- **Current:** The daily summary reports 77,557 follow-up rows but horizons_found=[] and score_bands={}; outcome completeness by path and horizon is not established.
- **Proposed:** With human approval, run a shadow-only data-quality audit that checks timestamp/price availability and 30m, 60m, and 120m outcome-label completeness by path and score band; distinguish unavailable or immature observations from true missing labels. Do not change entry thresholds or enable live trading as part of this audit.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** The audit may reveal a reporting/extraction issue rather than missing raw outcomes; incomplete observation windows or timestamp errors could still bias results. Keep findings shadow-only and avoid changing live gates.
- **Evidence:**
  - The follow-up summary contains 77,557 rows but reports no horizons found and no score bands.
  - There were 0 live buys and 0 sells, and the missed-opportunity summary supplies no aggregate MFE/MAE or false-positive cost.
  - Without reliable labeled outcomes, entry-path hit rates and missed-opportunity costs cannot be evaluated.

**Approve in ChatGPT:**

`Approve P-20261220-01`

**Decline in ChatGPT:**

`Decline P-20261220-01`

---

## Quick commands

`Review today's CryptoTracker proposals`
