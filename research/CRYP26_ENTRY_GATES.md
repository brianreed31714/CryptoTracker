# CRYP-26: original risk-on gate on three original parents

[CRYP-26](https://reedlabs.atlassian.net/browse/CRYP-26) owns three isolated paper
books. Activate and verify them in order: Balanced EV, Flow Breakout, Fast Exit.
Disabled definitions do not create a directory, seed, ledger or simulated order.
Every activation uses the existing CRYP-22 supervisor/release path; the preceding
book must have genuine-cycle acceptance before the next opt-in is enabled.

| Book | Opt-in | Original parent |
|---|---|---|
| balanced_ev_risk_on_v1 | PAPER_BALANCED_RISK_ON_ENABLED | balanced_ev |
| flow_breakout_risk_on_v1 | PAPER_FLOW_RISK_ON_ENABLED | flow_breakout |
| fast_exit_risk_on_v1 | PAPER_FAST_EXIT_RISK_ON_ENABLED | fast_exit |

Each specification is exactly `replace(parent_spec, requires_risk_on=True)`.
Scores, thresholds, normal sizing, quote floors and distinct stops/grace/trailing
and holding times remain those of each parent. The original regime computation
is reused unchanged. Only new entries are gated; exits run in every regime.
No original parent is globally gated. Original fifteen models, frozen thirty-nine
CRYP-22 arms, CRYP-24 and Strategy16 keep their parameters and histories.

All providers remain owned by original control cycles. New books reuse exact
token/size cached quotes; missing quotes withhold entries. An occupied control
may not request a quote needed by a clone. Unmatched exits retain explicit fallback
mark labels. No extra provider requests, forced fills or new credentials are used.

The existing CRYP-24 same-scan comparison is reused while retaining its existing
schema and return definition. CRYP-26 books each begin with a fresh $15 simulated
seed and compare with the untouched parent and original Regime Filtered control.
For CRYP-26, paired returns and sampled realized drawdown use a common $15
seed-reference index of prospective net P&L; actual parent opening-window balances
and carry-in positions are separately recorded. This is not a claim that historical
parent balances were reset or equal at enrollment, nor certified portfolio ROI.
Daily changes still require fresh consecutive 16:00 observations. Costs already
enter net P&L and must not be subtracted again. Eligibility/rejection counts are
pre-quote candidate evaluations; actual simulated buys are separate. Exposure
cycles count positions open at observation, not intracycle time. Gross feed marks
are not executable liquidation proceeds. No missed-profit estimate is supplied
without valid time-available replay. Shared signals are correlated.

The existing native EOD appendix adds only enabled, enrolled CRYP-26 comparisons
after the existing CRYP-22 and CRYP-24 sections. Preserve sender ownership,
mutex/date locks, report schedules and all accepted artifacts. New-book enrollment
after a cutoff never invents a daily opening or zero daily return.

The producer/lab stay byte-identical. First helper deployment requires backed-up
helper-hash-only pairing of the existing forty private states while the existing
supervisor holds services stopped. Later opt-ins use the same reviewed helper
and require no identity repair. Keep source, active flags, state and reporter pins
paired. Verify fresh source-bound configuration, real input evaluation, independent
accounting and existing-book health for every activation. Zero trades is valid.

Rollback only the new opt-in through the same guarded process after reconciling
any open position; preserve all histories. A helper source rollback also restores
matching helper identities and reporter pins while stopped. Never restore old
accounting state over later genuine cycles. Retain prior source/state/runner evidence.

Validation: `python -m unittest -v test_risk_on_clones test_whale_regime_gate
test_paper_signal_actions test_cryp22_paper_eod test_strategy16_runtime
test_strategy16_paper test_strategy16_shadow` and applicable exact-source CI.
Synthetic tests, initial paper operation and positive paper returns do not establish
independent acceptance or suitability for live funds.
