# CRYP-29: first-detection momentum paper experiment

[CRYP-29](https://reedlabs.atlassian.net/browse/CRYP-29) owns this prospective
experiment. Brian authorized build, test and guarded paper deployment on
December 26, 2026. No original strategy, frozen variant, Strategy16, spot book,
risk setting, balance or history is changed.

Stable ID: first_detection_momentum_v1.
Opt-in: PAPER_FIRST_DETECTION_MOMENTUM_ENABLED=1, with LIVE_TRADING exactly false.
The native producer runs this independent book immediately after scanning, before
optional enrichment and the original books. It uses the existing paper quote callbacks, with at most one new
entry nomination and one open-position liquidation mark per cycle. The other books' nominations and providers remain
unchanged. No transaction signer, order submission, new feed, credential or paid
service is introduced.

## Frozen hypothesis and policy

A strong candidate can be useful at its first locally observed scanner reading
without an increasing score from a nonexistent previous reading. Accept STRONG
or SURGING, raw quant score at least 70, liquidity at least USD 20,000, five-minute
volume at least USD 5,000, at least 15 transactions, volume acceleration at least
1.5, buy/sell ratio at least 1.1, five-minute gain from 2 through 60 percent and
hourly gain at least 5 percent. There is no hourly extension ceiling or positive
score-delta requirement. These are experimental definitions, not optimized or
validated winning parameters. Evaluate prospectively across failures and winners.

Inputs must have a valid exact Solana mint, finite complete metrics, a local
scanner timestamp no older than 300 seconds and no more than 5 seconds in the
future, and no data-quality flags. Ambiguous duplicate mints cannot enter.
The new book has an independent USD 15 paper seed, USD 0.75 fixed size, one
position maximum, and a 97 percent minimum passing round-trip quote. Missing,
malformed, failing or slow (>30 seconds) quotes withhold entry. Insufficient
remaining equity withholds entry; there is no automatic top-up.

The protected paper engine supplies Extended Probe's stop (-6%), grace (5 min),
runner activation/trail (10%/10%) and maximum hold (60 min), plus its existing
two-sample momentum decay and failed-momentum exits. These exits can sell a
STRONG token after the grace period; the experiment changes first entry,
not the underlying exit model. Exit quote failures retain explicitly labeled
MARK_FALLBACK estimates. Quotes are simulations, never broker/on-chain fills.

## First-seen and accounting contract

Explicit enrollment seeds a mint registry from complete existing local discovery
and candidate history, with source hashes and enrollment time recorded privately.
Do not enroll by replaying an old runner. Each first observation is consumed,
including rejected, occupied and quote-failing observations. A token is never
rebought later as a new detection. New source/policy/lab identity mismatches
fail closed. No automatic migration, reset, balance restoration or backfill.

One SQLite transaction owns the prospective cycle, seen mints, state, original
engine event rows and accounting snapshot. Concurrent owners and duplicate
producer scan/input identities cannot append twice. Fresh producer scan identities
continue managing exits even if candidate discovery is empty or stale. A failed cycle rolls back completely.
The original engine uses its own private module namespace, paths and models;
original globals and original files are never changed by this book.

## Reporting and release acceptance

The installed standard-library EOD reader opens SQLite mode=ro/query_only and
reconciles BUY/SELL/position, closes, wins/losses, equity and net P&L.
The existing appendix retains all39 CRYP-22 rows and all four CRYP-24/26 paired
tables, and adds one separate first-detection row. Keep original15, Strategy16,
StockTracker/ZPTA and spot reporting unchanged. Daily marked percent requires fresh quote-backed ending/opening observations
around consecutive 16:00 cutoffs; since-enrollment marked return uses the independent
recorded seed. Realized seed return, net P&L and sampled realized drawdown remain
separate. Open equity is balance minus allocated size plus a fresh paper liquidation
quote. Missing marks stay unavailable; no gross scanner mark becomes executable
proceeds and realized return is never represented as total marked ROI.
Missing/stale observations never become an invented daily zero.

Use the existing sole email/Pushover senders, mutex/date locks and schedule.
Never rebuild/resend an accepted report. Install report files under that mutex.
CI is source validation; runtime acceptance requires at least three actual
fresh source-bound evaluations and independent reconciled accounting.
Actual accepted scheduled report inclusion remains a separate acceptance gate.

Release through the existing guarded Windows supervisor path. Back up current
43 variant states, change only helper-hash metadata while stopped, and preserve
every original and isolated ledger prefix. Preserve unrelated dashboard edits.
Do not submit a restart while the supervisor/identity path is unavailable.
Record a concrete blocker rather than bypassing process identity or CI.
Rollback reconciles any open new-book position, disables only the new opt-in and
preserves its ledger. A helper rollback must pair matching helper/report metadata
while stopped; never restore old balances over newer cycles.

## Guarded Windows process identity

The CRYP-29 restart dependency matches the actual absolute Python script argument
inside the canonical checkout. A diagnostic command body, another checkout,
relative path, backup, or argument mentioning a service is not a service identity.
The supervisor publishes a private `deploy/state/service_processes.json` snapshot
with PID, creation time, canonical script, parent PID and command hash. Raw command
lines and credentials are not published.

Before using the existing restart request, the authorized release coordinator must
write `deploy/state/restart_services.expected.json` with the exact fresh snapshot's
`services`, matching `root`, `project: crypto`, `mode: PAPER_ONLY`, the request's
`ticket`, and an aware `created_at_utc` no more than ten minutes old. The supervisor
compares every target before stopping anything and rechecks each PID immediately
before termination. Missing, stale or changed identity fails before process control.
This evidence does not grant restart approval. Existing approval, CI, source and
paper checks still apply. Legacy bare restart requests must supply this evidence;
they cannot bypass the identity gate. No other project supervisor is changed.

## Early native dispatch correction

The isolated quote-only call runs immediately after scan_candidates, before optional
social/holder/AI enrichment and the existing paper books. A late first host readback
found 339–368-second inputs; the 300-second freshness gate remains unchanged.
The native scan sequence and unmodified scanner timestamps remain the input identity.
No duplicate late call remains; the prior 43-book wrapper is restored byte-for-byte.
The original producer source is byte-identical after removing the marked new function
and call. Existing trading logic/parameters are preserved. Strategy16 requires its
release manifest producer hash to match this approved dispatcher-only source change;
its policy, engine identity, ledger and balances must remain unchanged. The new
strategy engine, policy, enrollment, seen registry and prior cycles are preserved.
