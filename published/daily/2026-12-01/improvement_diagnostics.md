# CryptoTracker sleeve-improvement diagnostics — 2026-12-01

**Paper-only read-only audit. No entry/exit changes. No live orders.**
Target: +1.00% per calendar day on mark-to-market portfolio equity; unavailable until verified open-position valuation exists.

| Sleeve | Daily exits | Daily realized P&L | Inception exits | Inception realized P&L | Avg net/trade inception |
|---|---:|---:|---:|---:|---:|
| balanced_ev | 2 | $+0.0276 | 443 | $-0.4960 | -0.07% |
| runner_hunter | 5 | $-0.0721 | 274 | $-3.7952 | -1.85% |
| diy_whale | 8 | $-0.4194 | 853 | $-13.0301 | -2.04% |

## Investigation flags

- **balanced_ev**: 1 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 41 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.2730 inception.
- **runner_hunter**: 3 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 9 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.0534 inception.
- **diy_whale**: 3 unusual daily cost estimates; 2 severe stop overruns; 0 gains-to-loss reversals; 116 observed reentries within 60m of a loss; RISK_OFF 547 completed exits / $-8.4339 inception.

## Evaluation policy

Risk-off exclusions and cooldown counts are retrospective selection diagnostics, not backtests.
Runner persistence requires independent time-ordered observations. Profit exits require modeled executable routes.
Keep Balanced EV, Runner Hunter and DIY Whale frozen as controls; compare independent prospective paper variants.
Do not increase trade size or enable live swapping without verified liquidity, slippage, out-of-sample returns and drawdowns.
A merged GitHub change is not verified on the Windows trading host.
