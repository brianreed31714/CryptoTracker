# Video-outline spot paper lab

Owner: Codex. Tracking: [TradingOps issue 5](https://github.com/brianreed31714/TradingOps/issues/5#issuecomment-7269063394).
Source baseline: 01b8a7862b092e9160370e062ffe8714c7589e76.
Branch: codex/issue-5-video-trend-lab. Claim: VIDEO-STRATEGY-LAB-20261129.

## Provenance

Brian approved the published outline after caption endpoints returned empty content.
The [Crypto Banter video](https://www.youtube.com/watch?v=Ehi_nc7BNd8) is 48:26 long.
The [third-party AI-generated outline](https://www.kazuha.ai/sources/crypto-banter/posts/they-re-using-this-strategy-to-print-million-on-repeat-copy-it)
discusses higher-timeframe trend, a completed Monday range, waiting for confirmation and retests,
and weekly ETH/BTC relative strength. We did not verify spoken rules or promotional returns.

**All numerical thresholds, timeframes, sizing, assets, exits and cost scenarios below are
Codex research choices, not quotations or an exact reconstruction of the speaker's system.**
Fixed market-price predictions and grid/DCA automation were not adopted.

## Three distinct experiments

All models are long-only spot simulations across BTC-USD, ETH-USD and SOL-USD from one venue.
BTC and the selected asset must close above a rising 21-day EMA, calculated using 35 fully
completed UTC daily candles. Daily and weekly context never includes unfinished periods.

| ID | Entry rule |
| --- | --- |
| video_trend_reclaim | After Monday completes, a six-hour close crosses its high from below, within one ATR of the level. |
| video_breakout_retest | A close exceeds the preceding 20 six-hour highs by 0.1 ATR. A different candle within the next three bars retests within -0.5/+0.25 ATR and closes bullish above the level. Stop is one ATR below that level. |
| video_strength_rotation | ETH or SOL closes a completed week at a relative-strength ratio above a rising eight-week EMA and the preceding four weekly closes. Select the highest four-week relative return. At most one entry per UTC week; registration week is skipped. |

Reclaim ranks simultaneous candidates by trailing 20-bar return; breakout/retest does the same.
Ties use asset name. ATR is the mean of 14 true ranges of completed six-hour candles.
Reclaim/rotation stops begin 1.5 ATR below signal close. All models have a two-risk-unit target,
a 28-bar maximum holding period, and a gross entry-price stop (before costs) only after a completed bar reaches one risk unit.
A failed daily trend produces a delayed exit intent; rotation additionally requires weekly strength.
No pyramiding, shorts, leverage, compounding of position size, or automatic parameter optimization.

Each independent virtual book starts at 1,000 virtual units with a fixed 60-unit modeled notional per entry.
These are simulation units, not allocated funds or changes to production risk settings.
Cash and marked positions reconcile with entry/exit costs. Returns use total book equity,
including idle cash, not percentage change on deployed notional.

## Causal fill assumptions and limitations

A signal at time T registers an intent for the open at T+6h, **after one full additional bar**.
The fill is recorded only after that target candle closes. Event records distinguish signal,
effective candle and observation time. Missing target bars cancel intents; a gap exceeding one
signal ATR or opening below the stop invalidates entry.

Default costs are 60 basis points per side plus 10 basis points adverse slippage per side.
These are assumptions, not a verified account fee tier. Replay 0/25/60/100 fee-bps cases without
choosing parameters on the results. If stop and target are touched in one bar, stop wins;
gaps through stops use the worse open. A breakeven adjustment starts on the following candle.
Valuation includes modeled exit costs.

**OHLC-modeled observations are not orders, executable quotes, or verified exchange fills.**
They do not establish intrabar liquidity, spread, venue eligibility, minimum order size, or
a cash-ready advantage. Fixed-notional buy/hold controls and cash are comparisons, not equal
risk portfolios. Results are not directly comparable to the existing Solana-token strategies.

## Data and reproducibility

Use only [Coinbase Exchange public candles](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles):
UTC six-hour OHLCV, 60-second close cooldown, bounded pagination, 15-second HTTP timeout.
A request covers no more than 275 buckets. Capture at most 48 requests per invocation, with pacing.
Cache skips HTTP until another six-hour candle closes. No keys, balances, signers or paid providers.
Provider raw responses and request/hash metadata stay in the private output directory.

Never interpolate missing candles. Duplicate/conflicting rows, stale data, accepted historical
revisions, policy drift and engine/collector hash drift stop observation rather than rewriting the past.
The SQLite transaction serializes concurrent observers and atomically commits books, events
and valuation snapshots. A crash rolls back the whole cycle.
SQLite handles are closed explicitly on Windows.

## Operation

From the isolated checkout, set DIRECTORY to an absolute, dedicated directory under the
checkout's parent workspace outputs folder. Do not point at any production data directory.

```text
python -B -m unittest -v test_video_trend_lab
python -B -m infrastructure.registry_contract
python -B -m research.video_trend_data collect --directory DIRECTORY
python -B -m research.video_trend_data replay --directory DIRECTORY --start 2025-11-30T00:00:00Z --fee-bps 60
python -B -m research.video_trend_data observe --directory DIRECTORY
```

Replay is retrospective diagnostic evidence. Its ledger is separate from PAPER.
First PAPER observation registers the latest closed candle and empty books; it never
backfills historical trades. Subsequent observations act only on newly closed candles.
After downtime, old bars can resolve previously persisted intents, but only the latest
bar can create new intents. Scheduled observation must run after EOD delivery priorities.
A zero-trade state is valid; report it honestly with registration and data timestamps.

Generated files: candles.json; sources/; paper.sqlite3; paper-latest.json; replay-*.sqlite3/json.
Keep all local financial results and raw provider data out of public GitHub.
The existing fifteen strategies and Strategy 16 retain their identifiers and ledgers.
No supervisor, deployment agent, production manifest or cash-trading path imports this lab.

## Acceptance and rollback

Acceptance: positive signal fixtures for all models; no unfinished-period lookahead;
delayed fills; conservative ambiguous-bar accounting; no negative cash; duplicate, concurrent
and crash-safe persistence; policy/source/input-drift rejection; public-data boundaries;
Linux/Windows CI and registry mapping; locally evidenced real-data replay and fresh paper registration.

Rollback: stop only the added research observation invocation. Retain its SQLite database and
raw source evidence for audit. Do not reset a baseline or reuse a changed model's ledger.
Do not stop/restart any trading or Windows supervisor process. PR merge remains a review action.
