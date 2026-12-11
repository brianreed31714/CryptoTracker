# CryptoTracker research collaboration

Brian authorized this workflow on 2026-12-10. Chase (ChatGPT) owns independent quantitative research and review. Codex owns engineering, deployment and Windows runtime. Brian sets priorities and retains executive and release approval. The scope is CryptoTracker paper research. StockTracker requires its own rollout after this workflow is verified.

## Daily handoff (America/Los_Angeles)

| Time | Owner | Action |
| --- | --- | --- |
| 4:00 p.m. | Existing TradingOps infrastructure | Consolidated performance reporting |
| 5:30 p.m. | Codex | Link available sanitized research evidence in #54 |
| 6:00 p.m. | Chase | Independent analysis and recommendations |
| 7:00 p.m. | Codex | Review and post evidence-backed dispositions in #54 |
| 7:30 p.m. | Chase | Independently review Codex responses |
| 8:00 p.m. | Chase | Executive research summary |

The 5:30 and 7:00 handoffs use Codex desktop scheduled callbacks. Reuse the existing 4:00 p.m. report receipts/artifacts, daily-review publication and host attestation. A missing or stale artifact gets its observation date, gap and next check. Never infer successful delivery, complete P&L or loaded code from a task result or disk hash alone.

Each evidence post begins with `CODEX evidence YYYY-MM-DD` using Pacific date. Cite report/source identity and observation time. Separate realized-only deltas, estimated quote-backed marks and unavailable data. Include paper coverage, P0 gaps and relevant study changes. Keep credentials, private artifacts, wallet/account identifiers and raw runtime logs off GitHub.

Read all inbox comments and follow linked recommendations. Respond using `CODEX`, source comment permalink and recommendation IDs, evidence, disposition, blocker, next owner and acceptance criteria. Chase uses `CHASE`. Search for existing date markers or dispositions before writing and re-read after writing. On retry or an uncertain write, reconcile GitHub before posting again. Skip empty routine reviews. Catch up on unanswered items after an outage with the original observation date. The first successful scheduled review posts an operational confirmation.

Issue comments are research input. Neither a comment nor a schedule grants approval for deployment, process changes, risk changes, merge or live trading. Preserve required CI, release provenance, preflight, approval, Windows runtime checks and rollback. Keep baselines frozen and studies separately identified.

## Research status and backlog

- [Inbox](https://github.com/brianreed31714/CryptoTracker/issues/54) and [independent audit](https://github.com/brianreed31714/CryptoTracker/issues/55) govern communication. [Initial dispositions](https://github.com/brianreed31714/CryptoTracker/issues/54#issuecomment-7609337035) record evidence, priorities and acceptance criteria for all 17 items.
- P0 is date-correct quote-backed equity and simulated stop telemetry. Reuse #7, #20, #22 and #51. #44 tracks runtime migration safeguards. Parameter sweeps follow P0 and require a frozen, time-valid design.
- Research results live in [dated daily artifacts](../published/daily), including the December 9 studies and November 15 campaign split. Record new results with immutable input and source identity, dates, cohort, controls, counts, costs, missingness, uncertainty, outcome and link to disposition. Link existing GitHub publications before adding new files.
- #43 tracks Strategy 16. The initial review observed one close in the dedicated Strategy 16 study and records the runtime qualification in the inbox. PR #53 tracks distinct video-model research. Use descriptive IDs for new consensus experiments.
- Decisions go in #54 with supporting evidence, and the owning PR or issue records acceptance, CI, approval and runtime verification. Update this index when priorities, canonical evidence locations or responsibilities change.
