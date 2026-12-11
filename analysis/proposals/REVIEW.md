# CryptoTracker Proposals — 2026-12-09

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261209-01 — Add deduplicated follow-up outcome reporting

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Daily follow-up evidence report`
- **Current:** 71,553 follow-up rows are summarized by path, but no outcome horizons or score bands are reported.
- **Proposed:** In SHADOW, validate signal/token joins and report unique-observation counts, median MFE and MAE, hit rates, and false-positive cost at available 30-, 60-, and 120-minute horizons, split by path. Make no entry-setting changes from the report alone.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Repeated signals, missing joins, or look-ahead in horizon construction could inflate sample size or bias outcomes; report unique denominators and missingness.
- **Evidence:**
  - The summary reports 71,553 follow-up rows but horizons_found is empty.
  - Path counts are NONE 62,049, NORMAL 8,503, and EARLY_ACCEL 1,001.
  - No MFE/MAE or outcome hit rates are supplied for evaluating entry paths.

**Approve in ChatGPT:**

`Approve P-20261209-01`

**Decline in ChatGPT:**

`Decline P-20261209-01`

---

## P-20261209-02 — Quantify rejected-signal opportunity and false-positive cost

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Missed-opportunity audit report`
- **Current:** The audit identifies 46 usable rejected signals, but the summary provides no outcome distribution or rejection-reason comparison.
- **Proposed:** In SHADOW, join rejected signals to available 30- and 60-minute outcomes and report sample size, median MFE/MAE, threshold hit rates, and false-positive cost by rejection reason; compare with accepted signals without changing gates.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Rejected and accepted cohorts may differ in data availability or selection, and repeated token observations could make apparent sample sizes misleading.
- **Evidence:**
  - The audit reports 53 signal rows, including 46 usable rejected signals.
  - The summary reports 53 observations at both 30- and 60-minute sample horizons but no MFE/MAE or hit-rate statistics.
  - No evidence in the supplied metrics establishes that relaxing any current entry gate would improve results.

**Approve in ChatGPT:**

`Approve P-20261209-02`

**Decline in ChatGPT:**

`Decline P-20261209-02`

---

## P-20261209-03 — Collect prospective Luna outcome labels

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation calibration dataset`
- **Current:** One confirmation is logged, with confidence 80 and no labeled outcomes.
- **Proposed:** In SHADOW, retain confirmation setup, confidence, timestamp, and prespecified forward outcomes for calibration review; do not adjust Luna thresholds until at least 12 relevant independent labeled observations are available.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Small or selectively labeled samples can produce misleading calibration; overlapping signals and missing outcomes must be tracked.
- **Evidence:**
  - Luna has 1 row and a single CONFLICTING_SIGNAL setup.
  - Luna outcomes report zero rows and zero labeled rows.
  - One observation cannot establish confidence calibration or a useful decision threshold.

**Approve in ChatGPT:**

`Approve P-20261209-03`

**Decline in ChatGPT:**

`Decline P-20261209-03`

---

## P-20261209-04 — Reconcile smart-money feed health and filtered event counts

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Smart-money feed audit`
- **Current:** Filtered event and campaign files each contain zero rows, while feed health reports 2,158 row deltas for each and latest wallet coverage of 100%.
- **Proposed:** In SHADOW, reconcile raw-versus-filtered counts and timestamp windows for events, campaigns, and health records before evaluating campaign strength or wallet convergence.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** The count difference may be expected from time-window filtering; treating it as a feed failure could trigger unnecessary operational changes.
- **Evidence:**
  - The filtered event and campaign summaries each report zero rows and zero unique campaigns.
  - Feed health reports event_rows_delta 2,158, campaign_rows_delta 2,158, and zero event-without-campaign cycles.
  - Latest feed status is OK with 100% wallet coverage, but 2,338 failed wallet checks are reported historically.

**Approve in ChatGPT:**

`Approve P-20261209-04`

**Decline in ChatGPT:**

`Decline P-20261209-04`

---

## Quick commands

`Review today's CryptoTracker proposals`
