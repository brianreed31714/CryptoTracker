# CryptoTracker Proposals — 2026-12-30

These are the current model-improvement proposals from the nightly review.
Each proposal has a stable ID that can be used directly in ChatGPT.

## P-20261230-01 — Continue a controlled DIY-whale shadow comparison

- **Status:** PENDING
- **Type:** RESEARCH
- **Target:** `Paper/shadow research protocol for diy_whale versus xp_diy_control`
- **Current:** diy_whale is the preliminary shadow leader with 14 completed observations; no promotion candidates are reported. Its average return is positive while its median is negative.
- **Proposed:** Keep both arms SHADOW-only and collect at least 30 non-overlapping token episodes per arm, matched where feasible on candidate and time. Change only the DIY-whale signal condition; hold entry sizing, exits, and cost assumptions constant, and report paired net returns, hit rate, median, MFE/MAE, and drawdown before considering any promotion.
- **Confidence:** LOW
- **Recommended mode:** SHADOW
- **Risk:** Results may remain inconclusive; overlapping tokens, market-regime changes, or unequal candidate opportunities could confound the comparison even with shadow matching.
- **Evidence:**
  - diy_whale: n=14, 4 wins/10 losses, 28.57% win rate, median net return -1.8928%, average +3.2083%, profit factor 2.8117, maximum drawdown 16.4903%.
  - xp_diy_control: n=17, 6 wins/11 losses, 35.29% win rate, median net return -1.7007%, average +2.4613%, profit factor 2.485, maximum drawdown 15.801%.
  - The leader is explicitly preliminary and the research summary lists no promotion candidates.

**Approve in ChatGPT:**

`Approve P-20261230-01`

**Decline in ChatGPT:**

`Decline P-20261230-01`

---

## Quick commands

`Review today's CryptoTracker proposals`
