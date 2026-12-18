# CryptoTracker Proposals — 2026-12-16

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261216-01 — Continue matched shadow cooldown comparison

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `paper_shadow_research cooldown variants`
- **Current:** xp_balanced_cd30, cd60, and cd120 have 28, 26, and 23 completed observations respectively; no production cooldown change is supported.
- **Proposed:** Keep the variants shadow-only and compare them on common candidate events with all other entry and exit rules held constant; report net return, hit rate, drawdown, and MFE/MAE before considering any promotion.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Overlapping candidate events, regime changes, or outlier returns could make apparent cooldown differences disappear in a prospective cohort.
- **Evidence:**
  - cd30 leads on mean return (+1.3439%) and profit factor (2.0788), but its median is +0.1643% and the mean may be influenced by a small number of large outcomes.
  - cd60 has a slightly higher hit rate (57.69% versus 57.14%) but lower mean return (+1.0567%) and profit factor (1.6437%).
  - Each variant has fewer than 30 completions, and the summary does not establish that their observations are independent or matched.

**Approve in ChatGPT:**

`Approve P-20261216-01`

**Decline in ChatGPT:**

`Decline P-20261216-01`

---

## P-20261216-02 — Add outcome labels for Luna calibration research

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `AI confirmation outcome attribution`
- **Current:** Eight Luna reviews with median confidence 77.5; zero labeled outcome rows.
- **Proposed:** In shadow analysis, link each reviewed signal to fixed-horizon outcomes and MFE/MAE, segmented by setup type and confidence; do not change Luna weights or trading eligibility.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Outcome labels may be incomplete or biased by token survivorship, and eight existing reviews are far too few to validate calibration.
- **Evidence:**
  - The eight reviews comprise 3 REACCELERATION, 1 HEALTHY_SURGE, and 4 EARLY_ACCELERATION setups.
  - No labeled outcomes are available, preventing calculation of calibration, hit rate, or false-positive cost.

**Approve in ChatGPT:**

`Approve P-20261216-02`

**Decline in ChatGPT:**

`Decline P-20261216-02`

---

## P-20261216-03 — Complete fixed-horizon rejected-signal outcome audit

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `missed_opportunity_audit and surge_followup outcome reporting`
- **Current:** The audit reports 53 signal rows and 46 usable rejected signals, but no outcome rates; follow-up summary reports no horizons found.
- **Proposed:** For rejected and accepted signals, retain decision reason and fixed-horizon outcomes, including MFE/MAE and whether configured 30-minute and 60-minute thresholds were reached; use the results for research only.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incomplete price coverage, duplicate token events, or hindsight selection could distort measured opportunity and false-positive rates.
- **Evidence:**
  - There are 46 usable rejected signals, but the summary does not quantify how many later became opportunities or the cost of false positives.
  - The follow-up log contains 75,355 rows, yet no horizon outcomes are reported, so hit rates and missed-opportunity costs cannot currently be assessed.

**Approve in ChatGPT:**

`Approve P-20261216-03`

**Decline in ChatGPT:**

`Decline P-20261216-03`

---

## Quick commands

`Review today's CryptoTracker proposals`
