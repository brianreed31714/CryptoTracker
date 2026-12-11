# CryptoTracker sleeve-improvement diagnostics — 2026-12-09

**Paper-only read-only audit. No entry/exit changes. No live orders.**
Target: +1.00% per calendar day on mark-to-market portfolio equity; unavailable until verified open-position valuation exists.

| Sleeve | Daily exits | Daily realized P&L | Inception exits | Inception realized P&L | Avg net/trade inception |
|---|---:|---:|---:|---:|---:|
| balanced_ev | 2 | $-0.0089 | 466 | $-2.1180 | -0.30% |
| runner_hunter | 0 | $+0.0000 | 297 | $-4.2441 | -1.91% |
| diy_whale | 1 | $+0.4628 | 892 | $-13.6600 | -2.04% |

## Investigation flags

- **balanced_ev**: 0 unusual daily cost estimates; 1 severe stop overruns; 0 gains-to-loss reversals; 42 observed reentries within 60m of a loss; RISK_OFF 3 completed exits / $-0.2945 inception.
- **runner_hunter**: 0 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 11 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.0534 inception.
- **diy_whale**: 1 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 118 observed reentries within 60m of a loss; RISK_OFF 572 completed exits / $-9.4448 inception.

## Evaluation policy

Risk-off exclusions and cooldown counts are retrospective selection diagnostics, not backtests.
Runner persistence requires independent time-ordered observations. Profit exits require modeled executable routes.
Keep Balanced EV, Runner Hunter and DIY Whale frozen as controls; compare independent prospective paper variants.
Do not increase trade size or enable live swapping without verified liquidity, slippage, out-of-sample returns and drawdowns.
A merged GitHub change is not verified on the Windows trading host.
