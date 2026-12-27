# CRYP-32 Helius on-chain paper study

This Windows research task runs separately from the trader and the CRYP-31 collector. The forward clock starts after 2026-12-26 23:57 Pacific. Study C reads completed CRYP-31 intervals, recorded eligibility, the original control's actual fills and the underlying local observations. It only adds a confirmation gate to B. It never reconstructs news, alters the control, signs a transaction or fetches a quote. All books retain their own positions. The table counts closes in the common observation period. A or B could carry an earlier position. Realized figures exclude open marks.

## Rules fixed for the forward study

- One fresh scanner candidate per five-minute slot, prioritizing surges, unobserved candidates and higher recorded novelty strategy scores. Suppress repeat samples for nine minutes and wait an hour after a capped sample.
- Read only getTokenAccounts, no more than two pages of 1,000. Aggregate positive balances by locally pseudonymized owner. Never infer a complete count from two full pages. Raw balances expire after 72 hours. No raw wallet IDs, keys or response payloads go to the report.
- Use only evidence strictly before the decision. Latest snapshot must be complete and at most 30 minutes old, with a complete prior observation 9–60 minutes earlier. Require at least 100 holders at both times and no more than a 1% change in aggregate observed units.
- Require growth of at least three owners and 1%, at least two increases among the previous ten largest owners, and a net increase for that cohort of at least 0.1% of prior observed units. Current largest owner must hold at most 25%, top ten at most 60%. Owner balances include pools and custodians. These are unvalidated proxy thresholds. Transfers can resemble purchases and multiple addresses can have common control.
- The existing 0.75 USDC same-size, same-cycle paper fill requirement, 97% floor, exits and mark-cost assumptions are unchanged. A confirmation is not a fill. Missing evidence blocks entry but does not block exit checks. Keep missing and rejected signals separate.
- The shared HeliusUsage ledger must allow each attempted request before dispatch. There are no automatic retries. Additional limits are 240/5,760/178,560 estimated credits per rolling hour/day/31 days. Denials and uncertain calls are never refunded in the local attempt allowance. Free capacity outside the tracked project is not measured. Stop on billing or access errors and preserve the ledger.

## Validation and recovery

Use sibling private directories cryp30-src, cryp31 and cryp32. Use the original pinned CRYP-30 lab and helius_usage.py plus the exact Windows CRYP-31 files specified by pins.json. See the CRYP-31 reproduction notes. Run python -B -m unittest test_chain from cryp32 for offline checks. Keep credential and data files out of Git. The limited sign-in task calls pythonw -B run.py with overlap prevention. It owns chain.db, status.json and comparison.html. Score intervals are atomic and keyed by the control timestamp. Replaying a completed interval is a no-op.

To pause, disable only CRYP-32 Helius Paper Study. Retain both the shared budget ledger and private database, including the salt. Verify source hashes, free capacity, latest paired timestamp, clock and version before resuming. Do not substitute another source or enable paid methods. Production rollout remains subject to independent review and release gates.
