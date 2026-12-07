# CryptoTracker sleeve-improvement diagnostics — 2026-12-05

**Paper-only read-only audit. No entry/exit changes. No live orders.**
Target: +1.00% per calendar day on mark-to-market portfolio equity; unavailable until verified open-position valuation exists.

| Sleeve | Daily exits | Daily realized P&L | Inception exits | Inception realized P&L | Avg net/trade inception |
|---|---:|---:|---:|---:|---:|
| balanced_ev | 1 | $+0.0231 | 449 | $-0.5684 | -0.08% |
| runner_hunter | 3 | $+0.1725 | 285 | $-3.6426 | -1.70% |
| diy_whale | 2 | $+0.1959 | 873 | $-13.0052 | -1.99% |

## Investigation flags

- **balanced_ev**: 1 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 41 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.2730 inception.
- **runner_hunter**: 0 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 10 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.0534 inception.
- **diy_whale**: 1 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 116 observed reentries within 60m of a loss; RISK_OFF 563 completed exits / $-8.7377 inception.

## Evaluation policy

Risk-off exclusions and cooldown counts are retrospective selection diagnostics, not backtests.
Runner persistence requires independent time-ordered observations. Profit exits require modeled executable routes.
Keep Balanced EV, Runner Hunter and DIY Whale frozen as controls; compare independent prospective paper variants.
Do not increase trade size or enable live swapping without verified liquidity, slippage, out-of-sample returns and drawdowns.
A merged GitHub change is not verified on the Windows trading host.
