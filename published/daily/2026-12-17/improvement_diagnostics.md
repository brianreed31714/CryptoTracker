# CryptoTracker sleeve-improvement diagnostics — 2026-12-17

**Paper-only read-only audit. No entry/exit changes. No live orders.**
Target: +1.00% per calendar day on mark-to-market portfolio equity; unavailable until verified open-position valuation exists.

| Sleeve | Daily exits | Daily realized P&L | Inception exits | Inception realized P&L | Avg net/trade inception |
|---|---:|---:|---:|---:|---:|
| balanced_ev | 1 | $-0.0141 | 479 | $-2.3311 | -0.32% |
| runner_hunter | 2 | $-0.0553 | 309 | $-3.9607 | -1.71% |
| diy_whale | 0 | $+0.0000 | 911 | $-14.0137 | -2.05% |

## Investigation flags

- **balanced_ev**: 1 unusual daily cost estimates; 0 severe stop overruns; 1 gains-to-loss reversals; 44 observed reentries within 60m of a loss; RISK_OFF 3 completed exits / $-0.2945 inception.
- **runner_hunter**: 2 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 12 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.0534 inception.
- **diy_whale**: 0 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 119 observed reentries within 60m of a loss; RISK_OFF 587 completed exits / $-9.5639 inception.

## Evaluation policy

Risk-off exclusions and cooldown counts are retrospective selection diagnostics, not backtests.
Runner persistence requires independent time-ordered observations. Profit exits require modeled executable routes.
Keep Balanced EV, Runner Hunter and DIY Whale frozen as controls; compare independent prospective paper variants.
Do not increase trade size or enable live swapping without verified liquidity, slippage, out-of-sample returns and drawdowns.
A merged GitHub change is not verified on the Windows trading host.
