# CRYP-25 / CRYP-27 paper evidence tools

[CRYP-25](https://reedlabs.atlassian.net/browse/CRYP-25) owns logged-input attribution
for original Whale Luna and its eight existing weight/omission arms.
[CRYP-27](https://reedlabs.atlassian.net/browse/CRYP-27) owns original Whale Luna and
Regime Filtered profit concentration/durability, with unchanged Balanced EV as reference.
One reader is shared; separate reports and acceptance findings remain distinct.

The stdlib CLI imports no trader, calls no provider/broker and never writes inside
the production root. It cannot create strategies, tune weights or trade. Captures
and reports contain private performance and token/entry details: keep them outside
Git, in a private output directory. Do not upload actual financial data with this code.

Capture a new immutable input set from an accepted dated EOD report and its existing
content-addressed equity/trade archives, plus the enrolled arms' existing logs:

```powershell
python -B -m analysis.whale_evidence capture --root <production-checkout> --eod <accepted-private-report.json> --archives <private-source-archives> --output <new-private-directory>
python -B -m analysis.whale_evidence capture-history --root <production-checkout> --directory <same-private-directory>
python -B -m analysis.whale_evidence analyze --directory <same-private-directory>
python -B -m unittest -v test_whale_evidence
```

Capture uses fixed byte prefixes, filters at the actual 16:00 source-clock cutoff,
records original-prefix and filtered-file hashes, verifies enrolled identities/weights,
and never overwrites a capture. Analysis verifies all frozen input hashes and can
rerun without reading mutable production files. Output includes CRYP-25/27 JSON
and Markdown, component/decision/trade links and weekly CSV. Preserve source paths,
dates, source/version metadata and exact reproduction arguments in private Jira evidence.
Source clocks remain naive unless separately authenticated; capture UTC is not proof
of upstream feature freshness or loaded historical code.
The optional historical supplement retains all original Whale Luna ENTER/REJECT
decisions and same-mint candidate neighborhoods within a fixed 30-second clock
window. It adds complete older trade/decision linkage coverage without loading an
entire multi-month candidate history into memory. It never creates missing features,
turns a later observation into time-available evidence, or changes the frozen common
forward-window comparison. Supplement hashes bind it to the original capture.

For CRYP-25, the common window begins at the latest first equity sample among the
eight arms. Exact original score contributions are reconstructed from logged inputs,
including the unclipped penalized balanced composite before Whale Luna blending.
Scores are checked against logged scores. Zero, absent/nonfinite, negative and positive
inputs remain distinct, with explicit source-presence/age uncertainty. In particular,
zero positive AI confidence cannot distinguish absent/nonpositive assessment/zero
confidence; no upstream observation is inferred. Candidate logs are Top-N samples.

Decision and entry/exit links require the same mint and reconciled score within a
fixed 30-second clock window. Ambiguous differing feature sets are not attributed.
Candidate rows logged after the decision/entry clock are diagnostic, never valid
time-available replay. No hypothetical fills or missed-profit estimates are created.
Source timestamps/presence/scan-ID collection gaps are reported as a minimal proposal,
not silently repaired. Actual nomination/fill counts are distinct from mechanical
pre-quote eligibility. Paired P&L uses common-window balance changes with an unchanged
$15 reference denominator, while retaining actual opening balances/carry-in qualifiers.
Trade/quote costs and exposure limitations remain visible. Progress to existing 30/100
closed-position checkpoints is reported; sparse data never blocks initial delivery.

CRYP-27 reconciles final SELL totals and observed balances to the accepted report.
Final staged totals include partial profits once. It reports wins/losses/breakevens,
trade returns, payoff/profit factor, modeled costs, expectancy, sampled realized
drawdown, holding/exposure, coverage gaps, weekly fresh-endpoint comparisons and
concentration. Stress removals use the original seed denominator and remove entire
profitable mint/entry groups or every trade on the top net-profitable mint.
Insufficient groups produce nulls. Exact and anchored five-minute cohort definitions
are shown separately; neither establishes statistical independence. Quote/fallback
labels are separated, and recorded executable quotes are never called fills.
Marked drawdown requires a comparable verified liquidation-equity series and stays
unresolved when absent. Missing days are not flat periods. Extra-cost sensitivity
adds to already-modeled costs without subtracting the original costs twice.

Initial results, leading hypotheses and falsification criteria belong in their Jira
tickets with private artifacts. Reuse the same tool on a new frozen capture for later
30/100-close checks. No in-sample optimization or automatic promotion is performed;
these paper analyses do not establish live-trading readiness.
