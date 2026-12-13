# CryptoTracker Proposals — 2026-12-11

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261211-01 — Reconcile forward-outcome evidence before tuning entries

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `SURGE_FOLLOWUP and missed-opportunity evaluation`
- **Current:** Follow-up collection is enabled and reports 72,460 rows, but no horizons or score bands are available; the missed-opportunity summary reports 46 usable rejected signals without outcome distributions.
- **Proposed:** With human approval, run a shadow-only data-linkage audit that reconciles signal timestamps and token identifiers to 30-, 60-, and 120-minute outcomes, and reports sample sizes, hit rates, median MFE/MAE, and false-positive costs by accepted/rejected path. Do not change entry thresholds during this audit.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Linkage errors, survivorship, or duplicated signals could produce misleading outcome estimates; an audit result should be validated before it informs any trading change.
- **Evidence:**
  - followups.horizons_found is empty and followups.score_bands is empty despite 72,460 reported rows.
  - The missed-opportunity audit has 46 usable rejected signals, but the supplied metrics do not provide their outcome distribution or false-positive cost.

**Approve in ChatGPT:**

`Approve P-20261211-01`

**Decline in ChatGPT:**

`Decline P-20261211-01`

---

## P-20261211-02 — Continue controlled shadow validation of fast exits

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `paper_shadow_research exit-model evaluation`
- **Current:** fast_exit is a shadow model with 11 completed outcomes: 7 wins, 4 losses, average net return +0.5425%, median +0.4908%, and profit factor 1.552; paired same-entry comparisons and MFE/MAE are not supplied.
- **Proposed:** With human approval, keep fast_exit shadow-only and compare it against the existing exit baseline on identical eligible entries, varying only the exit rule. Collect at least 30 completed outcomes per arm as a reassessment point and report net-return hit rate, median, MFE/MAE, costs, and drawdown; do not promote to paper or live on this sample alone.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Small or non-independent samples and differences in eligible entries could make the apparent exit advantage disappear; a 30-outcome checkpoint is not proof of efficacy.
- **Evidence:**
  - fast_exit has 11 completed outcomes, fewer than 12, so the observed positive results are preliminary.
  - The existing shadow summary reports fast_exit average net return +0.5425% and profit factor 1.552, but does not provide MFE/MAE or a paired comparison.
  - The xp_balanced_cd30 comparator has 12 outcomes with average net return -1.1261% and median -1.8127%, but the summary does not establish that its entries are matched to fast_exit.

**Approve in ChatGPT:**

`Approve P-20261211-02`

**Decline in ChatGPT:**

`Decline P-20261211-02`

---

## Quick commands

`Review today's CryptoTracker proposals`
