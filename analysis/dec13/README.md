# Paper evidence through December 9

Run `python3 analysis/dec13/reconcile.py` from this research commit. Input [daily tree](https://github.com/brianreed31714/CryptoTracker/tree/929020a9c87476bdfa7eb076c1b6f37afed48ce4/published/daily) `36ab6f0269224af977a9a6ac0faa30828aec2605`.

## Realized balances

Last shared samples 2026-12-05T23:56:41.085482 and 2026-12-09T23:59:29.192581 Pacific. USD 15 seed per book plus cumulative realized P&L. Across 15 books USD 184.3741 to 174.5085, -5.3509%, four-calendar-day geometric proxy -1.3654% per day, -2.3654 pp versus +1%. Since seed -22.4407%. Missing boundary quotes prevent a portfolio ROI or target verdict.

Book | Closed cumulative | Recovered SELL rows | Inception % | Dec 5–9 %
---|---:|---:|---:|---:
anti_chase | 418 | 350 | -22.544 | -11.015
balanced_ev | 466 | 390 | -14.120 | -10.738
diy_whale | 892 | 753 | -91.066 | -32.824
early_breakout | 201 | 168 | -3.236 | -0.180
extended_probe | 77 | 71 | -5.347 | +0.824
fast_exit | 479 | 401 | -26.813 | -12.314
flow_breakout | 210 | 171 | -24.701 | -11.378
low_friction | 97 | 76 | -17.426 | -0.459
novelty_probe | 0 | 0 | +0.000 | +0.000
patient_runner | 433 | 363 | -60.541 | -19.480
regime_filtered | 58 | 45 | +8.517 | +0.830
runner_hunter | 297 | 260 | -28.294 | -5.296
staged_runner | 387 | 338 | -17.957 | -9.507
strict_baseline | 472 | 358 | -41.486 | -2.802
whale_luna | 59 | 54 | +8.405 | +1.128

Strategy16 remains separate. No dedicated ledger here. Novelty Probe has no completed sample. [All new arms](variants/registry.json) have unavailable outcomes pending enrollment.

## Exit diagnostics

62 published dates Oct 1–Dec 9. Missing dates include Dec 8. Checked manifest counts, row dates, unique close keys and finite returns. Counts alone cannot prove source completeness. Terminal SELL only, including staged totals once. Paper uses logged simulated net percent. Shadow uses unpriced marks even though stored in net_return_pct. No pooling across rows of this table. Drop the mint with largest sum of sampled returns for sensitivity. Intervals are descriptive 2.5th and 97.5th percentiles of 2,000 whole-mint bootstrap means, conditional on observed dates. They omit day dependence and selection effects. Equal exit weights, mixed historical versions, incomplete coverage and dependent observations preclude inference or promotion.

Cohort | Model | Exits | Mints | Win % | Mean % | Median % | Mean ex best mint % | Mint interval %
---|---|---:|---:|---:|---:|---:|---:|---:
paper | anti_chase | 350 | 85 | 34.0 | -0.916 | -0.669 | -1.052 | -2.260 to +0.212
paper | balanced_ev | 390 | 105 | 33.3 | -0.847 | -1.028 | -0.980 | -1.930 to +0.098
paper | diy_whale | 753 | 202 | 36.1 | -2.045 | -1.172 | -2.177 | -3.405 to -0.993
paper | early_breakout | 168 | 55 | 33.3 | -0.331 | -0.625 | -0.449 | -0.854 to +0.196
paper | extended_probe | 71 | 62 | 46.5 | -0.952 | -1.274 | -1.643 | -4.745 to +2.331
paper | fast_exit | 401 | 106 | 30.9 | -1.084 | -1.009 | -1.191 | -2.108 to -0.241
paper | flow_breakout | 171 | 55 | 31.0 | -1.338 | -0.583 | -1.649 | -3.673 to +0.174
paper | low_friction | 76 | 28 | 31.6 | -2.159 | -0.489 | -2.242 | -6.737 to -0.379
paper | patient_runner | 363 | 100 | 36.1 | -2.287 | -1.029 | -2.452 | -4.193 to -0.889
paper | regime_filtered | 45 | 28 | 42.2 | -1.035 | -0.819 | -1.815 | -7.260 to +2.826
paper | runner_hunter | 260 | 135 | 34.2 | -2.147 | -1.788 | -2.440 | -4.030 to -0.331
paper | staged_runner | 338 | 92 | 36.7 | -0.746 | -0.922 | -0.918 | -2.086 to +0.477
paper | strict_baseline | 358 | 129 | 35.5 | -2.128 | -2.100 | -2.223 | -3.153 to -1.242
paper | whale_luna | 54 | 22 | 42.6 | +0.127 | -0.497 | -0.335 | -1.299 to +1.962
shadow | anti_chase | 1855 | 397 | 42.6 | -0.295 | -0.772 | -0.486 | -1.383 to +0.715
shadow | balanced_ev | 1770 | 423 | 42.7 | -0.126 | -0.800 | -0.327 | -1.160 to +0.886
shadow | diy_whale | 1222 | 323 | 45.2 | +0.922 | -0.545 | +0.571 | -0.159 to +2.181
shadow | early_breakout | 973 | 261 | 45.4 | -0.090 | -0.340 | -0.152 | -1.169 to +0.882
shadow | extended_probe | 368 | 237 | 38.9 | +34.511 | -4.600 | -0.571 | -2.191 to +111.798
shadow | fast_exit | 1767 | 423 | 42.9 | -0.157 | -0.720 | -0.296 | -1.142 to +0.760
shadow | flow_breakout | 1102 | 291 | 44.7 | +0.080 | -0.390 | -0.143 | -0.950 to +1.179
shadow | low_friction | 1906 | 432 | 42.3 | -0.172 | -0.856 | -0.358 | -1.245 to +0.806
shadow | patient_runner | 1767 | 422 | 40.7 | -0.164 | -1.429 | -0.387 | -1.337 to +1.067
shadow | regime_filtered | 238 | 119 | 45.8 | +1.087 | -0.401 | -0.403 | -1.486 to +4.748
shadow | runner_hunter | 749 | 352 | 40.5 | +16.589 | -2.421 | -0.648 | -1.779 to +54.805
shadow | strict_baseline | 682 | 228 | 46.9 | +0.037 | -0.505 | -0.067 | -0.906 to +1.018
shadow | whale_luna | 262 | 125 | 43.9 | +0.862 | -0.530 | +0.688 | -0.404 to +2.176
shadow | xp_balanced_cd0 | 1334 | 256 | 39.8 | -0.420 | -1.532 | -0.751 | -1.715 to +0.871
shadow | xp_balanced_cd120 | 1104 | 259 | 42.2 | -0.296 | -1.022 | -0.374 | -1.297 to +0.569
shadow | xp_balanced_cd30 | 1250 | 258 | 40.4 | -0.548 | -1.403 | -0.618 | -1.681 to +0.428
shadow | xp_balanced_cd60 | 1189 | 258 | 41.0 | -0.571 | -1.304 | -0.644 | -1.581 to +0.362
shadow | xp_diy_control | 860 | 198 | 43.0 | +0.654 | -0.909 | +0.155 | -0.680 to +2.200
shadow | xp_diy_name12 | 305 | 58 | 43.9 | -0.673 | -1.049 | -0.993 | -2.581 to +0.584
shadow | xp_diy_name12_flow | 196 | 45 | 43.9 | -1.519 | -1.258 | -1.866 | -4.435 to -0.108
shadow | xp_diy_neutral_only | 449 | 139 | 41.2 | +0.457 | -1.647 | -0.422 | -1.398 to +3.070
shadow | xp_diy_organic_flow | 607 | 161 | 43.3 | +0.485 | -0.872 | -0.222 | -1.162 to +2.634
shadow | xp_diy_raunchy | 27 | 5 | 55.6 | +3.961 | +4.010 | +1.262 | -2.847 to +12.052
shadow | xp_diy_raunchy_flow | 11 | 4 | 36.4 | -1.339 | -1.971 | -1.937 | -3.372 to +0.880
shadow | xp_diy_riskoff_strict | 551 | 156 | 43.7 | +0.683 | -1.042 | -0.032 | -1.046 to +3.000
shadow | xp_runner_confirm2 | 83 | 60 | 31.3 | -5.158 | -5.483 | -5.678 | -8.694 to -1.721
shadow | xp_runner_confirm3 | 3 | 3 | 66.7 | +8.366 | +7.454 | -4.149 | -15.752 to +33.398
shadow | xp_runner_control | 658 | 250 | 39.4 | +18.932 | -2.439 | -0.688 | -1.919 to +62.121
shadow | xp_runner_early_trail | 662 | 250 | 40.2 | +18.858 | -2.355 | -0.643 | -1.773 to +64.081

## Stop arithmetic replay

Run `python -B analysis/dec13/replay_stops.py /path/to/clean/combined/checkout` against [the combined candidate](https://github.com/brianreed31714/CryptoTracker/commit/91c169381bbf24b44c76d79822aacfe5d9340757) and compare stdout to [stops.csv](stops.csv). Receipts cover replayed public-format extracts only. Original host watermarks cannot be recovered from these files. Historical rows use the candidate's configured thresholds for comparison. The published sample contains 201 STOP exits, 200 arithmetic matches and one without a positive quote label. Net losses exceeded those thresholds on 28/55 Balanced EV, 28/39 Runner Hunter and 90/107 DIY Whale exits. Missing timestamps prevent quote-age or execution attribution. Blank cells reflect unavailable coverage.
