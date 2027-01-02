# CryptoTracker sleeve-improvement diagnostics — 2026-12-31

**Paper-only read-only audit. No entry/exit changes. No live orders.**
Target: +1.00% per calendar day on mark-to-market portfolio equity; unavailable until verified open-position valuation exists.

| Sleeve | Daily exits | Daily realized P&L | Inception exits | Inception realized P&L | Avg net/trade inception |
|---|---:|---:|---:|---:|---:|
| balanced_ev | 14 | $-0.4890 | 551 | $-5.5084 | -0.67% |
| runner_hunter | 3 | $-0.0617 | 345 | $-5.4805 | -2.12% |
| diy_whale | 0 | $+0.0000 | 942 | $-14.6987 | -2.08% |

## Investigation flags

- **balanced_ev**: 6 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 56 observed reentries within 60m of a loss; RISK_OFF 4 completed exits / $-0.3171 inception.
- **runner_hunter**: 2 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 12 observed reentries within 60m of a loss; RISK_OFF 3 completed exits / $-0.0906 inception.
- **diy_whale**: 0 unusual daily cost estimates; 0 severe stop overruns; 0 gains-to-loss reversals; 121 observed reentries within 60m of a loss; RISK_OFF 606 completed exits / $-10.2898 inception.

## Evaluation policy

Risk-off exclusions and cooldown counts are retrospective selection diagnostics, not backtests.
Runner persistence requires independent time-ordered observations. Profit exits require modeled executable routes.
Keep Balanced EV, Runner Hunter and DIY Whale frozen as controls; compare independent prospective paper variants.
Do not increase trade size or enable live swapping without verified liquidity, slippage, out-of-sample returns and drawdowns.
A merged GitHub change is not verified on the Windows trading host.
