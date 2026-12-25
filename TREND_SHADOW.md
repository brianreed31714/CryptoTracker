# CRYP-28 • Paper trend replay

Run from the project root on a consistent private snapshot after paper processing.

    python trend_shadow.py data/paper_research ../crypto-trend-run1

Reads candidate_observations.csv, model_decisions.csv and paper_trades.csv.
Uses token address and the lab's local timestamps. Naive times are encoded as
wall-clock seconds relative to 1970 without timezone conversion. Avoid combining
different host timezones or ambiguous DST intervals. EMA periods are 5/13/34 on
1 and 5 minute observations. Gaps over three buckets restart each series.
Sparse tokens may never warm up. Samples come from the candidate universe only.
CLOSED_ENTRY rows use SELL entry_time and final realized_pnl_usd by model,
including staged partial proceeds once. BUY and PARTIAL_SELL remain audit events.
Rows without an asset cannot be evaluated and are omitted.

## Reading the study

This standalone replay imports no trading code. Run again with a fresh private
output directory to update. Do not publish raw data. Discard incomplete runs
without summary.json. Test with python -m unittest test_trend_shadow.

events.jsonl contains decisions and entry filter labels. The final observed
price of each completed time bucket updates each EMA, seeded with the first
sample. Empty buckets are skipped. These are sampled closes, not exchange bars.
Spread is 100 × (fast / slow − 1), expansion is its signed change in percentage
points and persistence is the bullish fraction of the last ten sampled closes.
The long EMA determines warm-up. KEEP requires fast above slow on both horizons.
SKIP includes ties. UNKNOWN means unavailable history or linkage. Labels on exits
are diagnostic only. Rejections do not receive invented fills.

In summary.json compare ALL with FILTERED (KEEP plus UNKNOWN). SKIP wins are
missed winners and SKIP losses are avoided losses. Check UNKNOWN coverage first.
Drawdown is peak-to-trough closed P&L in dollars from zero, excluding open risk.
This holds sizes and exits fixed, without replacement trades or capital reuse.
It is a retrospective sensitivity check, not a simulated portfolio or forecast.
