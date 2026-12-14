# December 9 paper ledger cutoff

Run `python -B analysis/dec13_matched/replay.py` from the repository root. Python 3.11 standard library only. The input is an LF-delimited ASCII CSV with SHA-256 `10a6ebabfdabb967c30d99cfac1472f13e47555571538c97b7e38c2ed7c5c219`.

The Dec 13 archived paper ledger supplied 4,546 terminal sales through Dec 9 inclusive, including legacy winners. Each published flag matches a sale across 62 local daily exports by book, exact exit time, entry time, mint and decimal P&L. All 3,798 exported rows matched uniquely. The other 748 are retained. This extract supports downstream replay. Independent certification of private source completeness requires the original inputs.

Dates are ledger labels with unverified timezone. Time IDs rank the union of entry and exit timestamps. Mint IDs rank sorted SHA-256 mint digests. Both are zero-based and scoped to this freeze. Entry version was unavailable. No shadow or partial rows are added. Novelty Probe had no sales.

PF divides positive dollars by absolute negative dollars. Drawdown starts at $15 per book and groups simultaneous exits before tracking peaks. Published-only drawdown is synthetic because of gaps. Neither series measures portfolio MTM. Missing counts use exit dates.

Stress lines give book, sample, best mint ID, net dollars without that mint, net without the best entry day, joint minimum and maximum dollars, positive pairs and total pairs. Each pair removes the union of one entry day and one mint. Remaining sizes stay fixed. These dependent scenarios do not establish statistical significance. Full Regime and Whale both lose money without mint 326. No promotion or activation follows.
