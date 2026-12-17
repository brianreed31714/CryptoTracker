# Prospective paper snapshot contract

Offline design only. No producer, bootstrap, provider call or scheduled job is enabled. December 17 lacks a verified opening observation.

## Producer and independent witness

1. Obtain authenticated UTC at cycle start and one monotonic sequence for all 15 books. Preserve the corresponding Pacific wall time for legacy archive dates. Never derive UTC from historical local times.
2. Freeze a consistent generation of state, ledger and clock bytes. Persist immutable copies. Bind all three SHA-256 digests, UTC persistence time and previous companion digest in the version 1 companion. Preserve the clock record's own previous link.
3. An independent witness must authenticate the companion digest, loaded source, configuration, process identity, time quality and persistence order. A digest supplied alongside untrusted files is insufficient.
4. Collect sized liquidation quotes and stop telemetry against that inventory. Observe UTC after the last quote. Reject changed inputs, future times, age over 120 seconds or a Pacific day crossing. The UTC chain distinguishes repeated-hour instants.

## Consumer and recovery

Before advancing, separately verify cash replay, fills, inventory, quote identity, size, freshness, stop traces and archive completeness. The verifier checks byte binding, book names and timing only. Pointer advancement cannot establish valuation.

Use one controlled local SQLite database per chain. An independent custodian must provision and attest the origin separately. The fixture table snapshot_head has a single slot constrained to 1 and a non-null digest identifying the retained immutable companion. Never initialize automatically after loss.

Supply the authenticated last accepted receipt. An immediate transaction, full synchronization and a conditional update allow one winner. Publish nothing until the committed pointer and independent witness agree.

After a crash, read the committed pointer. If the candidate committed, reconcile the retained evidence without replay. If the prior head remains, revalidate freshness before advancement. Missing, corrupt, stale or divergent state requires reconciliation against the independently retained chain. Restoring both database and witness to a stale copy defeats replay protection.

## Outstanding release evidence

Require an independent witness, controlled durable storage, loaded identity readback, genuine paired boundaries, all 15 books reconciled with sized quotes and stop telemetry, and specific release approval. Preserve historical results. Missing evidence leaves measurement unavailable.
