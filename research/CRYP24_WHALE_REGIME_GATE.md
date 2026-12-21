# CRYP-24: Whale Luna with the original regime gate

[CRYP-24](https://reedlabs.atlassian.net/browse/CRYP-24) owns this paper experiment.
The opt-in `PAPER_WHALE_REGIME_GATE_ENABLED=1` adds exactly one isolated book,
`whale_luna_regime_gate_v1`, through the existing CRYP-22 wrapper. It also requires
the existing paper wrapper and paper research opt-ins. It cannot enable live trading.

The model is `replace(MODEL_SPECS["whale_luna"], requires_risk_on=True)`.
Its score, threshold, execution floor, sizing, exits and original regime function
are unchanged. Entry requires RISK_ON; position management runs in every regime.
The original fifteen models, the thirty-nine CRYP-22 IDs and Strategy16 remain
separate. Only original controls invoke price/quote providers; the new book uses
the same exact-size, exact-token cached observations, or withholds its entry.
An occupied parent may not request a quote the new book needs. Exit fallback
marks retain their explicit label. Zero trades is a valid operational result.

The new directory under `data/paper_research` receives a fresh simulated seed,
state and standard ledgers. `paired_cycles.csv` records the two untouched controls
and the new book on the same prospective scan windows. Baselines are captured
before the first control cycle. Realized returns use each book's initial-window
balance; parent carry-in positions are flagged. Counts measure pre-quote candidate
eligibility/rejections (including gate-only rejections), not distinct opportunities
or fills. Costs are settled round-trip estimates included in net P&L. Drawdown is
sampled realized drawdown. Gross open exposure uses current candidate marks when
available and stays unpriced otherwise; it is not executable liquidation value.

The existing read-only EOD appendix preserves its thirty-nine-row table and adds
a separate three-row CRYP-24 comparison. It reconciles the new standard ledger,
source/config identity, fresh paired samples and accounting. No full-day baseline
is invented on enrollment day. Accepted reports, sender ownership and date locks
must never be rewritten or reset when updating the pinned reporter copy.

Release through the existing guarded paper path, after exact-candidate CI and
review requirements. Keep the main producer/lab files byte-identical so Strategy16
retains its source identity. The helper self-hash changes: while the existing
supervisor holds services stopped, back up and re-pair only that hash in the 39
existing states, verifying every other byte is unchanged. Never reset balances,
positions or history. Bind the approved reporter copy and its hash in the native
report runner. Verify actual fresh new-book evaluations and existing-book health.

Rollback: disable only the new opt-in with the existing guarded paper process,
preserving its files. If reverting helper source, restore the prior helper hash
pairing in existing states only while stopped, and restore the matching reporter
pin/copy. Preserve all new and existing trade history and accepted report artifacts.
Do not overwrite old state backups after subsequent cycles. Pending orders or
positions require reconciliation before any rollback that changes their management.

Validation: `python -m unittest -v test_whale_regime_gate test_paper_signal_actions
test_cryp22_paper_eod test_strategy16_runtime test_strategy16_paper
test_strategy16_shadow`, plus the repository's applicable CI/release contracts.
Synthetic tests are not prospective trading evidence. Neither initial operation
nor a handful of correlated closes establishes superiority or cash readiness.
