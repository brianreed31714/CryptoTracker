# December 9 paper ledger cutoff

## Private source verification

Run `python -B analysis/dec13_matched/verify_source.py PATH_TO_PAPER_RESEARCH`
from a full checkout with the original private CSVs available separately.
The verifier reads only and prints aggregate counts. Through December 9 it
matches BUY and ENTER multiplicities, checks each terminal sale against its
entry, reconstructs the timestamp and mint ranks, and compares every frozen
field including publication membership. Four entries have no terminal sale
at cutoff. Partial sales are outside this projection.

Matching the current files establishes consistency with the freeze. It cannot
prove original collection completeness, clock accuracy, process identity or
the absence of changes that leave the projection unchanged.

Run `python -B analysis/dec13_matched/replay.py` from the repository root. Python 3.11 standard library only. The input is an LF-delimited ASCII CSV with SHA-256 `10a6ebabfdabb967c30d99cfac1472f13e47555571538c97b7e38c2ed7c5c219`.

The Dec 13 archived paper ledger supplied 4,546 terminal sales through Dec 9 inclusive, including legacy winners. Each published flag matches a sale across 62 local daily exports by book, exact exit time, entry time, mint and decimal P&L. All 3,798 exported rows matched uniquely. The other 748 are retained. This extract supports downstream replay. Independent certification of private source completeness requires the original inputs.

Dates are ledger labels with unverified timezone. Time IDs rank the union of entry and exit timestamps. Mint IDs rank sorted SHA-256 mint digests. Both are zero-based and scoped to this freeze. Entry version was unavailable. No shadow or partial rows are added. Novelty Probe had no sales.

PF divides positive dollars by absolute negative dollars. Drawdown starts at $15 per book and groups simultaneous exits before tracking peaks. Published-only drawdown is synthetic because of gaps. Neither series measures portfolio MTM. Missing counts use exit dates.

Stress lines give book, sample, best mint ID, net dollars without that mint, net without the best entry day, joint minimum and maximum dollars, positive pairs and total pairs. Each pair removes the union of one entry day and one mint. Remaining sizes stay fixed. These dependent scenarios do not establish statistical significance. Full Regime and Whale both lose money without mint 326. No promotion or activation follows.

## Coverage replay

Run `python -B analysis/dec13_matched/coverage_replay.py` from the repository root. The original sales CSV is unchanged. Each cutoffs.csv row gives the last available book stamp for a local published equity date and the largest time ID at or before that label (inclusive, using the original naive lexical order). This is an export cutoff, with no assertion of an exact midnight, physical clock order or continuous coverage.

The matched ENTER digest was generated separately from the host decision log. It hashes ASCII lines of book, entry order and mint ID sorted by book and then numeric IDs with LF endings, no header. Each closed position matched one ENTER. The four purchases still open at cutoff are excluded. The digest verifies consistency with the supplied projection. It cannot authenticate private source completeness.

The script checks every published flag, groups omissions by book and prints count and realized USD. Paired lines compare the three priority books on the same dates with all three present. First pair of columns gives sales count and dollar P&L through each date's earliest shared cutoff. Second pair uses all recorded exits on those same dates. Zero-sale dates contribute zero realized dollars. No later marks, return inference, equal-size assumptions or efficacy claims.
