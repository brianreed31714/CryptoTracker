# Recorded paper decisions, December 10–14, 2026

Run `python -B -m analysis.cryp7_funnel` from a full clone containing
da44c242e34bc356b3eef204661016f16d572030. Output is JSON by December day,
model and source hour. Absent count keys are zero within a verified cycle.
Run `python -B -m unittest analysis.test_cryp7_funnel` for synthetic checks.

| Source date | Candidate rows | Paper buys | Distinct mint and timestamp pairs |
|---|---:|---:|---:|
| Dec 10 | 2,129 | 43 | 15 |
| Dec 11 | 1,818 | 5 | 5 |
| Dec 12 | 1,689 | 12 | 4 |
| Dec 13 | 1,681 | 5 | 4 |
| Dec 14 | 1,928 | 13 | 7 |

All 15 main books recorded a decision for every one of 2,214 equity timestamps.
Of 33,210 decisions, 252 were holds. Each of 78 entries matched a paper buy by
model, timestamp and mint. Most rejections (32,122 of 32,880) recorded no
eligible candidate. The remaining first recorded reasons were a model round-trip
floor (658), DEX/Gecko divergence (86), Jupiter/market divergence (11) and
other round-trip checks (3). Multiple checks can fail together. The first
reason is a reproducible grouping and cannot establish a sole cause.

Every observed novelty_probe cycle recorded no eligible candidate. Only 13
candidate rows scored at least 58 and none met the default name floor of 45.
Loaded settings and candidate-level rejection decisions are unavailable.
The same limitation applies to the two other zero-entry books, low_friction
and whale_luna, which also recorded post-nomination rejections.

All 120 source hours contain cycles, discovery and candidates. Source labels
lack authenticated offsets. Neither the 7,200 nominal minute slots nor the
9,245 candidate rows are a denominator for per-book decisions. Missed polls,
RPC success, continuous uptime and unobserved candidates remain unknown.
Strategy 16 has a separate study and no equivalent funnel in these files.
See [follow-up coverage](cryp7_followups.md) for the fixed horizons and
limitations on estimating executable outcomes. No runtime changes.
