"""Prospective paper ledger clock checks only. No legacy conversion or activation."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from research.paper_main_books import MAIN_BOOKS

UTC = timezone.utc
PACIFIC = ZoneInfo("America/Los_Angeles")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")


def utc_stamp(label):
    if not isinstance(label, str) or not STAMP.fullmatch(label):
        raise ValueError("explicit UTC timestamp required")
    return datetime.fromisoformat(label.replace("Z", "+00:00"))


def day_bounds(day):
    return tuple(datetime.combine(d, time.min, PACIFIC).astimezone(UTC)
                 for d in (day, day + timedelta(days=1)))


def check_cycle(rows, *, observed_utc, day, previous=None):
    """Check a complete batch. Caller must independently authenticate source and clock."""
    observed = utc_stamp(observed_utc)
    lower, upper = day_bounds(day)
    seen = set()
    identity = None
    for book, sequence, label in rows:
        if book not in MAIN_BOOKS or book in seen:
            raise ValueError("duplicate or unknown book")
        if type(sequence) is not int or sequence < 0:
            raise ValueError("invalid sequence")
        current = (sequence, utc_stamp(label))
        if identity is not None and identity != current:
            raise ValueError("mixed cycles")
        identity = current
        seen.add(book)
    if seen != set(MAIN_BOOKS):
        raise ValueError("incomplete cycle")
    sequence, stamp = identity
    if not lower <= stamp <= observed < upper:
        raise ValueError("future or outside day")
    if observed - stamp > timedelta(seconds=120):
        raise ValueError("stale cycle")
    if previous is not None:
        prior_sequence, prior_stamp = previous
        if sequence != prior_sequence + 1 or stamp <= prior_stamp:
            raise ValueError("sequence gap or clock regression")
    return identity


def check_persisted_cycle(rows, *, day, completed_utc, persisted_utc, observed_utc, previous=None):
    """Check timing only. Row labels must be authentic UTC cycle starts.

    Completion and persistence cannot refresh an old observation. Callers must
    verify the producer, stored bytes and quote provenance separately.
    """
    completed = utc_stamp(completed_utc)
    persisted = utc_stamp(persisted_utc)
    observed = utc_stamp(observed_utc)
    identity = check_cycle(rows, day=day, observed_utc=observed_utc, previous=previous)
    if not identity[1] <= completed <= persisted <= observed:
        raise ValueError("invalid cycle completion or persistence order")
    return identity


@dataclass(frozen=True)
class ClockReceipt:
    sequence: int
    started: datetime
    digest: str
    runtime_digest: str
    completed: datetime
    persisted: datetime
    observed: datetime


@dataclass(frozen=True)
class SnapshotReceipt:
    digest: str
    clock: ClockReceipt


def verify_snapshot_bytes(binding, *, expected_sha256, clock, state, ledger,
                          runtime_sha256, day, observed_utc, previous):
    """Offline companion v1. The caller supplies a trusted digest, observation
    at quote completion, runtime identity and the last committed receipt.
    Persist the returned head atomically before accepting another snapshot.
    This binds bytes only. Accounting and quote validity need separate checks.
    """
    if not all(type(raw) is bytes and raw for raw in (binding, clock, state, ledger)):
        raise ValueError("missing immutable snapshot bytes")
    if hashlib.sha256(binding).hexdigest() != expected_sha256:
        raise ValueError("snapshot digest mismatch")
    doc = json.loads(binding.decode("utf-8"), object_pairs_hook=_unique_fields)
    fields = {"version", "previous_snapshot_sha256", "clock_sha256", "state_sha256",
              "ledger_sha256", "persisted_utc"}
    if (type(doc) is not dict or set(doc) != fields or type(doc["version"]) is not int
            or doc["version"] != 1):
        raise ValueError("invalid snapshot format")
    if previous is not None and type(previous) is not SnapshotReceipt:
        raise ValueError("missing trusted snapshot head")
    if doc["previous_snapshot_sha256"] != (previous.digest if previous else None):
        raise ValueError("broken snapshot chain")
    for name, raw in (("state", state), ("ledger", ledger)):
        if hashlib.sha256(raw).hexdigest() != doc[name + "_sha256"]:
            raise ValueError(name + " digest mismatch")
    receipt = verify_clock_bytes(
        clock, expected_sha256=doc["clock_sha256"], runtime_sha256=runtime_sha256,
        day=day, persisted_utc=doc["persisted_utc"], observed_utc=observed_utc,
        previous=previous.clock if previous else None)
    snapshot = json.loads(state.decode("utf-8-sig"), object_pairs_hook=_unique_fields)
    local = receipt.started.astimezone(PACIFIC).replace(tzinfo=None)
    if (not isinstance(snapshot, dict) or snapshot.get("last_cycle_at") != local.isoformat()
            or not isinstance(snapshot.get("models"), dict)
            or set(snapshot["models"]) != set(MAIN_BOOKS)):
        raise ValueError("snapshot cycle or book mismatch")
    return SnapshotReceipt(expected_sha256, receipt)


def advance_snapshot_head(path, binding, *, previous, **evidence):
    """Offline consumer of an already anchored chain. Never bootstrap on loss.

    A separate trusted custodian supplies the last accepted receipt and
    authenticated evidence. The only stored pointer is the binding digest.
    Keep immutable input bytes available for recovery before committing.
    """
    if type(previous) is not SnapshotReceipt:
        raise ValueError("independent previous receipt required")
    candidate = verify_snapshot_bytes(binding, previous=previous, **evidence)
    uri = Path(path).resolve(strict=True).as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        if db.execute("PRAGMA journal_mode").fetchone()[0] not in ("delete", "truncate", "persist", "wal"):
            raise ValueError("unsafe journal mode")
        db.execute("PRAGMA synchronous=FULL")
        with db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT slot,digest FROM snapshot_head").fetchall() != [(1, previous.digest)]:
                raise ValueError("untrusted snapshot head")
            updated = db.execute("UPDATE snapshot_head SET digest=? WHERE slot=1 AND digest=?",
                                 (candidate.digest, previous.digest))
            if updated.rowcount != 1 or db.execute(
                    "SELECT slot,digest FROM snapshot_head").fetchall() != [(1, candidate.digest)]:
                raise ValueError("snapshot head update failed")
    return candidate


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate clock field")
        result[key] = value
    return result


def verify_clock_bytes(raw, *, expected_sha256, runtime_sha256, day, persisted_utc,
                       observed_utc, previous):
    """Verify a prospective clock record against independent receipts.

    The caller must authenticate the digests, times and previous receipt.
    None starts a new chain at sequence zero only. This does not attest the
    process or validate accounting, inventory or liquidation quotes.
    """
    if not isinstance(raw, bytes) or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("stored clock digest mismatch")
    record = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    fields = {"runtime_sha256", "previous_sha256", "completed_utc", "rows"}
    if not isinstance(record, dict) or set(record) != fields:
        raise ValueError("invalid clock record")
    if (not isinstance(runtime_sha256, str) or not re.fullmatch("[0-9a-f]{64}", runtime_sha256)
            or record["runtime_sha256"] != runtime_sha256):
        raise ValueError("runtime identity mismatch")
    prior = None
    if previous is not None:
        if (not isinstance(previous, ClockReceipt) or previous.runtime_digest != runtime_sha256
                or previous.digest != record["previous_sha256"]):
            raise ValueError("broken clock chain")
        prior = previous.sequence, previous.started
    elif record["previous_sha256"] is not None:
        raise ValueError("missing previous receipt")
    rows = record["rows"]
    if not isinstance(rows, list) or any(
            not isinstance(row, list) or len(row) != 3 or not isinstance(row[0], str)
            for row in rows):
        raise ValueError("invalid clock rows")
    sequence, started = check_persisted_cycle(
        rows, day=day, completed_utc=record["completed_utc"], persisted_utc=persisted_utc,
        observed_utc=observed_utc, previous=prior)
    if previous is None and sequence != 0:
        raise ValueError("missing chain origin")
    receipt = ClockReceipt(sequence, started, expected_sha256, runtime_sha256,
                           utc_stamp(record["completed_utc"]), utc_stamp(persisted_utc),
                           utc_stamp(observed_utc))
    # A valid hash link alone cannot establish chronological receipt order.
    if previous is not None and (receipt.completed < previous.completed
                                 or receipt.persisted < previous.persisted
                                 or receipt.observed < previous.observed):
        raise ValueError("clock receipt time regression")
    return receipt
