# CryptoTracker sleeve-improvement diagnostics — 2026-12-06

**Paper-only read-only audit. No entry/exit changes. No live orders.**
Target: +1.00% per calendar day on mark-to-market portfolio equity; unavailable until verified open-position valuation exists.

| Sleeve | Daily exits | Daily realized P&L | Inception exits | Inception realized P&L | Avg net/trade inception |
|---|---:|---:|---:|---:|---:|
| balanced_ev | 3 | $-0.0507 | 452 | $-0.6191 | -0.09% |
| runner_hunter | 5 | $-0.1352 | 290 | $-3.7778 | -1.74% |
| diy_whale | 2 | $-0.0842 | 875 | $-13.0894 | -1.99% |

## Investigation flags

- **balanced_ev**: 2 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 41 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.2730 inception.
- **runner_hunter**: 4 unusual daily cost estimates; 1 severe stop overruns; 0 gains-to-loss reversals; 11 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.0534 inception.
- **diy_whale**: 2 unusual daily cost estimates; 1 severe stop overruns; 0 gains-to-loss reversals; 116 observed reentries within 60m of a loss; RISK_OFF 564 completed exits / $-8.7342 inception.

## Evaluation policy

Risk-off exclusions and cooldown counts are retrospective selection diagnostics, not backtests.
Runner persistence requires independent time-ordered observations. Profit exits require modeled executable routes.
Keep Balanced EV, Runner Hunter and DIY Whale frozen as controls; compare independent prospective paper variants.
Do not increase trade size or enable live swapping without verified liquidity, slippage, out-of-sample returns and drawdowns.
A merged GitHub change is not verified on the Windows trading host.
