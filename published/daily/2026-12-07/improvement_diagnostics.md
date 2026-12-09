# CryptoTracker sleeve-improvement diagnostics — 2026-12-07

**Paper-only read-only audit. No entry/exit changes. No live orders.**
Target: +1.00% per calendar day on mark-to-market portfolio equity; unavailable until verified open-position valuation exists.

| Sleeve | Daily exits | Daily realized P&L | Inception exits | Inception realized P&L | Avg net/trade inception |
|---|---:|---:|---:|---:|---:|
| balanced_ev | 8 | $-1.4525 | 460 | $-2.0716 | -0.30% |
| runner_hunter | 5 | $-0.4912 | 295 | $-4.2690 | -1.93% |
| diy_whale | 9 | $-1.0534 | 884 | $-14.1428 | -2.13% |

## Investigation flags

- **balanced_ev**: 5 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 42 observed reentries within 60m of a loss; RISK_OFF 3 completed exits / $-0.2945 inception.
- **runner_hunter**: 3 unusual daily cost estimates; 1 severe stop overruns; 0 gains-to-loss reversals; 11 observed reentries within 60m of a loss; RISK_OFF 2 completed exits / $-0.0534 inception.
- **diy_whale**: 4 unusual daily cost estimates; 1 severe stop overruns; 0 gains-to-loss reversals; 117 observed reentries within 60m of a loss; RISK_OFF 567 completed exits / $-9.8816 inception.

## Evaluation policy

Risk-off exclusions and cooldown counts are retrospective selection diagnostics, not backtests.
Runner persistence requires independent time-ordered observations. Profit exits require modeled executable routes.
Keep Balanced EV, Runner Hunter and DIY Whale frozen as controls; compare independent prospective paper variants.
Do not increase trade size or enable live swapping without verified liquidity, slippage, out-of-sample returns and drawdowns.
A merged GitHub change is not verified on the Windows trading host.
