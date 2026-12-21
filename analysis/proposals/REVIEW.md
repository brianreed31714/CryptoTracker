# CryptoTracker Proposals — 2026-12-19

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261219-01 — Continue matched shadow cooldown comparison

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `paper_shadow_research cooldown variants`
- **Current:** xp_balanced_cd0, cd30, cd60, and cd120 are tracked in shadow; no promotion candidate is reported.
- **Proposed:** Keep the variants shadow-only and extend a deduplicated, matched comparison to at least 30 independent completed opportunities per arm. Report median and mean net return, hit rate, drawdown, MFE/MAE, and false-positive cost before considering a setting change.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Shadow arms may differ in candidate composition or share correlated opportunities; apparent return and drawdown differences may not persist or may be driven by a few outliers.
- **Evidence:**
  - cd120: n=19, 12/19 wins (63.16%), median net return 0.5177%, mean 5.3292%, max drawdown 10.9597%.
  - cd30 and cd60: n=20 each, 12/20 wins (60.0%), median 0.3521%, mean 4.8358%, max drawdown 13.7641%.
  - The median advantage for cd120 is small, while its mean is much larger than its median; candidate matching and independence are not established.

**Approve in ChatGPT:**

`Approve P-20261219-01`

**Decline in ChatGPT:**

`Decline P-20261219-01`

---

## P-20261219-02 — Audit and complete forward-outcome labels before calibration

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `surge followup, Luna outcome, smart-money campaign, and missed-opportunity research reports`
- **Current:** Followup horizons and score bands are absent from the summary; Luna has 0 labeled outcome rows; missed-opportunity outcomes are not summarized; campaign outcomes are not linked in the supplied metrics.
- **Proposed:** Run a research/data-quality audit of deduplication, token/time joins, and 30/60/120-minute outcome capture. Produce labeled, comparable reports with MFE/MAE and false-positive cost before changing entry rules, Luna thresholds, or smart-money weighting.
- **Confidence:** MEDIUM
- **Recommended mode:** SHADOW
- **Risk:** Outcome labels may be delayed, missing, or incorrectly joined, producing misleading calibration and attribution if data quality is not verified.
- **Evidence:**
  - The followup log has 76,836 rows but the reported horizons_found list is empty.
  - Luna has 8 reviewed observations but 0 labeled outcome rows.
  - The missed-opportunity audit has 46 usable rejected signals among 53 signal rows, but no reported outcome-based benefit or false-positive cost.
  - Smart-money data has 17 campaigns and no multi-wallet convergence cases; the wallet scorecard contains 0 rows.

**Approve in ChatGPT:**

`Approve P-20261219-02`

**Decline in ChatGPT:**

`Decline P-20261219-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
