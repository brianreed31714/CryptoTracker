# CryptoTracker Proposals — 2026-12-25

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261225-01 — Complete shadow outcome reporting

- **Status:** PENDING
- **Type:** CODE
- **Target:** `Daily evidence aggregation/reporting`
- **Current:** The daily metrics show 81,010 follow-up rows but no horizon outcomes or score bands; rejected-signal outcomes and execution/exit MFE/MAE are not available in the summary.
- **Proposed:** In SHADOW reporting only, add sample counts and token-event-deduplicated 30/60/120-minute MFE/MAE, hit rates, and labeled false-positive costs by entry path and score band. Report execution, exit, and Luna calibration metrics only when labeled observations exist, and mark unavailable metrics as unavailable rather than zero. Do not change entry, sizing, execution, or exit decisions.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Incorrect token-event joins or repeated observations could inflate sample sizes and apparent hit rates; deduplication and explicit denominators are required, and the added metrics must not be interpreted as independent model trials when observations overlap.
- **Evidence:**
  - Follow-ups contain 81,010 rows, while horizons_found and score_bands are empty.
  - The missed-opportunity audit has 46 usable rejected signals but supplies no outcome summary in the daily metrics.
  - Live trades are 0, and Luna outcome rows and labeled rows are both 0.

**Approve in ChatGPT:**

`Approve P-20261225-01`

**Decline in ChatGPT:**

`Decline P-20261225-01`

---

## Quick commands

`Review today's CryptoTracker proposals`
