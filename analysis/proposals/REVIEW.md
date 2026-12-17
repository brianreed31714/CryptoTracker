# CryptoTracker Proposals — 2026-12-15

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261215-01 — Prospectively validate shadow cooldown variants

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `paper_research cooldown comparison`
- **Current:** Shadow cooldown variants have approximately 29–33 completions each; xp_balanced_cd60 leads on reported average return and profit factor, but its median return is 0% and max drawdown is 33.0024%.
- **Proposed:** Continue a prospective SHADOW-only comparison of cooldown 0/30/60/120 with other model settings held fixed; report independent token-level sample counts, net returns after costs, MFE/MAE, and drawdown before considering any setting change.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Overlapping or market-regime-correlated observations and multiple model comparisons may create a spurious apparent leader; drawdown may remain unacceptable despite positive average return.
- **Evidence:**
  - xp_balanced_cd60: n=30, average net return 1.1765%, median 0%, profit factor 1.5879.
  - xp_balanced_cd0: n=33, average 1.0185%, median 0%, profit factor 1.4949; cd30: n=31, average 1.0141%, profit factor 1.4920; cd120: n=29, average 0.3643%, profit factor 1.1759.
  - No variant has 12 or more clearly independent observations established here, and cooldown-60's reported max drawdown is 33.0024%.

**Approve in ChatGPT:**

`Approve P-20261215-01`

**Decline in ChatGPT:**

`Decline P-20261215-01`

---

## P-20261215-02 — Complete forward-outcome and rejection-cost coverage

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `surge follow-up and missed-opportunity outcome audit`
- **Current:** The follow-up log contains 74,875 rows but reports no horizons found; the missed-opportunity audit lists 46 usable rejected signals without summarized forward outcomes.
- **Proposed:** Audit signal-to-outcome joins and collect fixed-horizon 30/60/120-minute outcomes, including MFE, MAE, net return after estimated execution costs, and accepted/rejected status; use the resulting evidence before changing entry thresholds.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Incorrect token/time joins, survivorship bias, or incomplete price sampling could produce misleading rejected-signal outcomes and encourage harmful threshold changes.
- **Evidence:**
  - The daily metrics report horizons_found as empty despite the large follow-up row count.
  - The missed-opportunity audit reports 53 signal rows and 46 usable rejected signals, but no rejection outcome or false-positive-cost summary.
  - No live trades occurred, so actual fill costs cannot currently validate the estimated cost measure.

**Approve in ChatGPT:**

`Approve P-20261215-02`

**Decline in ChatGPT:**

`Decline P-20261215-02`

---

## P-20261215-03 — Collect labeled Luna outcomes before calibration

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Luna confirmation evaluation`
- **Current:** There are 16 reviewed signals with median confidence 77, but zero labeled outcome rows; the largest setup groups each have 7 observations.
- **Proposed:** Keep Luna in its existing confirmation role and prospectively link reviewed signals to fixed-horizon outcomes by setup type; evaluate calibration only after adequate labeled observations accrue.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Small or selectively labeled samples may misstate calibration and lead to inappropriate confirmation or sizing changes.
- **Evidence:**
  - Setup counts are 7 REACCELERATION, 7 EARLY_ACCELERATION, and 2 CONFLICTING_SIGNAL.
  - luna_outcomes reports 0 signals and 0 labeled rows.
  - No hit rate, false-positive cost, or MFE/MAE by confidence or setup is available.

**Approve in ChatGPT:**

`Approve P-20261215-03`

**Decline in ChatGPT:**

`Decline P-20261215-03`

---

## P-20261215-04 — Validate smart-money strength and scorecard evidence

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SmartMoneyMonitor campaign strength and wallet scorecard`
- **Current:** Campaign data has 30 rows across 18 unique campaigns, median strength 0, zero multi-wallet convergence, and an empty wallet scorecard; latest feed status is OK with 100% coverage.
- **Proposed:** Audit campaign-strength and wallet-scorecard population, and compare validated campaign features with subsequent token outcomes in SHADOW before changing any smart-money signal weight.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** A metric or coverage artifact could be mistaken for genuine absence of smart-money activity; adding weight before validating it could increase false positives.
- **Evidence:**
  - The campaign metrics report median strength 0 and no multi-wallet convergence.
  - The wallet scorecard contains zero rows.
  - Feed health also reports 2,430 failed wallet checks, although latest status is OK and latest coverage is 100%.

**Approve in ChatGPT:**

`Approve P-20261215-04`

**Decline in ChatGPT:**

`Decline P-20261215-04`

---

## Quick commands

`Review today's CryptoTracker proposals`
