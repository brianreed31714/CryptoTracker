# CryptoTracker sleeve-improvement diagnostics — 2026-11-29

**Paper-only read-only audit. No entry/exit changes. No live orders.**
Target: +1.00% per calendar day on mark-to-market portfolio equity; unavailable until verified open-position valuation exists.

| Sleeve | Daily exits | Daily realized P&L | Inception exits | Inception realized P&L | Avg net/trade inception |
|---|---:|---:|---:|---:|---:|
| balanced_ev | 10 | $-0.5312 | 434 | $-0.4350 | -0.07% |
| runner_hunter | 6 | $-0.0603 | 263 | $-2.8179 | -1.43% |
| diy_whale | 13 | $-0.0629 | 830 | $-11.6394 | -1.87% |

## Investigation flags

- **balanced_ev**: 5 unusual daily cost estimates; 1 severe stop overruns; 0 gains-to-loss reversals; 41 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.2730 inception.
- **runner_hunter**: 4 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 9 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.0534 inception.
- **diy_whale**: 5 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 113 observed reentries within 60m of a loss; RISK_OFF 534 completed exits / $-7.5774 inception.

## Evaluation policy

Risk-off exclusions and cooldown counts are retrospective selection diagnostics, not backtests.
Runner persistence requires independent time-ordered observations. Profit exits require modeled executable routes.
Keep Balanced EV, Runner Hunter and DIY Whale frozen as controls; compare independent prospective paper variants.
Do not increase trade size or enable live swapping without verified liquidity, slippage, out-of-sample returns and drawdowns.
A merged GitHub change is not verified on the Windows trading host.
