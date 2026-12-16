# December 10–14, 2026 paper signal coverage

Run from the repository root with the recovered commit available locally.

```sh
python -B -m unittest analysis.test_cryp7_followups
python -B analysis/cryp7_followups.py data/surge_followup_log.csv
```

The audit reads the five daily registration files from commit
`da44c242e34bc356b3eef204661016f16d572030`. It joins the private follow-up
CSV by signal ID and mint across date boundaries. Keep the log local.
CI uses synthetic fixtures only.

The December 15 replay found 242 registrations across 71 mints and 202
distinct mint and source-clock hour pairs. Multiple observations in a pair
can reflect the same move. These groups are descriptive and do not establish
independence. The matched row SHA-256 was
`a4aadfd5f4c33ec70bb269c68f08b0c5a0251c8d5e9ff88b50b815552727725b`.
It covers matching CSV dictionaries in file order serialized as compact
sorted-key JSON, including other horizons.

| Horizon in minutes | Valid samples / registered | Recorded elapsed minutes |
|---|---|---|
| 30 | 242 / 242 | 30.012–33.925 |
| 60 | 242 / 242 | 60.027–65.498 |
| 120 | 242 / 242 | 120.004–125.098 |

Each key must have one signal and exactly one matching sample at the requested
horizon. A later sample cannot substitute for a missing one. The audit checks
the recorded elapsed time against the log time with half a thousandth of a
minute allowed for rounding. Log time cannot authenticate price observation
time. Late samples count as coverage at their recorded delays.

Missing opportunities and executable outcomes remain unavailable. The log
does not establish position-sized entry and exit quotes, costs, or outcomes
for unobserved tokens. Local signal eligibility cannot identify individual
model decisions. No daily returns or strategy rankings follow from this audit.
