"""Read-only coverage check for the Dec 10–14 registered cohort."""
import argparse
import csv
import hashlib
import io
import json
import subprocess
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

BASE = "da44c242e34bc356b3eef204661016f16d572030"
HORIZONS = (30, 60, 120)


def key(row):
    return row["signal_id"], row["token_address"]


def registrations():
    for day in range(10, 15):
        name = f"published/daily/2026-12-{day}/raw/surge_followup_audit.csv"
        raw = subprocess.check_output(["git", "show", BASE + ":" + name])
        for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True):
            if row["event"] == "SIGNAL_REGISTERED":
                yield key(row)


def usable(row, signal, horizon):
    try:
        elapsed, start, end, ret = (Decimal(row[k]) for k in
            ("actual_elapsed_minutes", "signal_price_usd", "sample_price_usd", "return_pct"))
        logged = datetime.fromisoformat(row["logged_at"])
        created = datetime.fromisoformat(signal["signal_time"])
        return (logged >= created + timedelta(minutes=horizon)
                and all(v.is_finite() for v in (elapsed, start, end, ret))
                and elapsed <= Decimal(str((logged-created).total_seconds()))/60 + Decimal("0.0005")
                and elapsed >= horizon and start > 0 and end > 0
                and row["sample_status"] == "OK"
                and all(row[k] == signal[k] for k in
                        ("signal_time", "signal_score", "local_entry_pass", "signal_price_usd")))
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return False


def holder_timing(row):
    """Diagnostic only. The pinned December window assumes Pacific UTC-8."""
    try:
        signal = datetime.fromisoformat(row["signal_time"])
        logged = datetime.fromisoformat(row["logged_at"])
        holder = datetime.fromisoformat(row["sample_holder_observed_at"])
        if holder.utcoffset() != timedelta(0):
            return None
        if any(t.tzinfo is not None or (t.year, t.month) != (2026, 12) for t in (signal, logged)):
            return None
        pacific = timezone(timedelta(hours=-8))
        signal = signal.replace(tzinfo=pacific)
        logged = logged.replace(tzinfo=pacific)
        if holder > logged or logged < signal:
            return None
        return holder > signal, logged - holder > timedelta(hours=6)
    except (KeyError, TypeError, ValueError):
        return None


def audit(cohort, records):
    cohort = list(cohort)
    keys = set(cohort)
    if not keys or len(keys) != len(cohort) or any(not all(k) for k in keys):
        raise ValueError("Empty, duplicate or incomplete registration")
    rows = [r for r in records if key(r) in keys]
    signals, samples = defaultdict(list), defaultdict(list)
    for row in rows:
        if row["record_type"] == "SIGNAL":
            signals[key(row)].append(row)
        elif row["record_type"] == "SAMPLE":
            samples[key(row), row["horizon_minutes"]].append(row)
    counts = {}
    clusters = set()
    for k in keys:
        if len(signals[k]) != 1:
            continue
        try:
            t = datetime.fromisoformat(signals[k][0]["signal_time"])
        except (KeyError, ValueError, TypeError):
            continue
        clusters.add((k[1], t.replace(minute=0, second=0, microsecond=0)))
    for h in HORIZONS:
        valid = []
        timings = []
        for k in keys:
            matches = samples[k, str(h)]
            if len(signals[k]) == len(matches) == 1 and usable(matches[0], signals[k][0], h):
                valid.append(Decimal(matches[0]["actual_elapsed_minutes"]))
                timing = holder_timing(matches[0])
                if timing is not None:
                    timings.append(timing)
        counts[h] = dict(valid=len(valid), unavailable=len(keys)-len(valid),
                         holder_assuming_pacific=dict(
                             unknown=len(keys)-len(timings),
                             after_signal=sum(t[0] for t in timings),
                             older_than_six_hours_at_log=sum(t[1] for t in timings)),
                         elapsed_minutes=[str(min(valid)), str(max(valid))] if valid else None)
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode())
    return dict(registered=len(keys), distinct_mints=len({k[1] for k in keys}),
                distinct_mint_source_hours=len(clusters),
                matched_rows_sha256=digest.hexdigest(), horizons=counts, executable_outcomes=None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    with args.log.open(encoding="utf-8-sig", newline="") as stream:
        print(json.dumps(audit(registrations(), csv.DictReader(stream)), indent=2))
