"""Offline lower bounds on the age of a retained roster before nomination.

The lab timestamps observation rows before writing them. The last timestamp
therefore excludes at least the final append and all subsequent quote work.
Matching a retained roster does not establish a complete scan or a cycle ID.
"""
from bisect import bisect_right
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import groupby


def _clock(value):
    if type(value) is str:
        value = datetime.fromisoformat(value)
    if type(value) is not datetime or value.tzinfo is not None:
        raise ValueError("Expected a source-local naive time")
    return value


def discovery_alignment(day, discovery, decisions, models):
    """Count timestamp coincidences only, on the recorded source-local day.

    The audit suppresses repeated tokens and can also log cached discoveries.
    No refresh status, scan start, cycle join or provider time is inferred.
    Count a lab start once regardless of the number of token or model rows.
    """
    midnight = _clock(day)
    if midnight != midnight.replace(hour=0, minute=0, second=0, microsecond=0):
        raise ValueError("Expected midnight")
    roster = set(models)
    if len(roster) != 15 or any(type(m) is not str or not m.strip() for m in roster):
        raise ValueError("Expected the 15 control models")
    unit = timedelta(microseconds=1)
    grid, limit = 360_000_000, 30_000_000

    def times(rows, field):
        last = -1
        for row in rows:
            stamp = _clock(row[field])
            elapsed = (stamp-midnight)//unit
            if stamp.date() != midnight.date() or elapsed < last:
                raise ValueError("Wrong day or clock reversal")
            last = elapsed
            yield elapsed, row

    logs = [t for t,r in times(discovery,"logged_at") if r["source"]=="GECKO_NEW_POOL"]
    log_slots = {t//grid for t in logs if t%grid <= limit}
    starts = 0
    lab_slots, paired_slots = set(), set()
    delays = []
    for start, group in groupby(times(decisions,"timestamp"), key=lambda pair:pair[0]):
        names = [r["model"] for _,r in group]
        if len(names) != len(roster) or set(names) != roster:
            raise ValueError("Incomplete or duplicated control cohort")
        starts += 1
        slot, offset = divmod(start,grid)
        if offset <= limit:
            lab_slots.add(slot)
        # Search every retained log entry before applying the grid. A future
        # log or one in the previous slot cannot satisfy the anchored pair.
        i = bisect_right(logs,start)-1
        if i >= 0:
            delays.append(start-logs[i])
            if offset <= limit and logs[i] >= slot*grid:
                paired_slots.add(slot)
    return dict(gecko_rows=len(logs), lab_starts=starts, preceding=len(delays),
                closest_us=min(delays,default=None), within_30s=sum(t<=limit for t in delays),
                log_slots=len(log_slots), lab_slots=len(lab_slots), paired_slots=len(paired_slots),
                refresh_verified=False, order_allowed=False, producer_authenticated=False)


def _roster(rows, lower, upper, *, after_start):
    prices = {}
    times = []
    for row in rows:
        mint = row["token_address"]
        if type(mint) is not str or not mint or mint.strip() != mint or mint in prices:
            raise ValueError("Missing or duplicate mint")
        raw = row["price_usd"]
        if type(raw) is not str:
            raise ValueError("Expected CSV price")
        try:
            price = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError("Invalid price") from exc
        if not price.is_finite() or price <= 0:
            raise ValueError("Invalid price")
        stamp = _clock(row["timestamp"])
        inside = lower <= stamp < upper if after_start else lower < stamp <= upper
        if not inside or (times and stamp < times[-1]):
            raise ValueError("Outside interval or clock reversal")
        prices[mint] = price
        times.append(stamp)
    if not times:
        raise ValueError("Empty interval")
    return prices, times


def bounds(previous, start, following, snapshots, observations):
    """Use adjacent lab starts and rows in original file order.

    The snapshot-to-start tail can include filtered requests, enrichment
    and setup. Inter-observation gaps can include unrelated processing.
    Counterfactuals remove an entire interval, not a measured component cost.
    """
    previous, start, following = map(_clock, (previous, start, following))
    if not previous < start < following:
        raise ValueError("Invalid lab boundaries")
    prices, scans = _roster(snapshots, previous, start, after_start=False)
    recorded, logged = _roster(observations, start, following, after_start=True)
    if prices != recorded:
        raise ValueError("Observation roster mismatch")
    unit = timedelta(microseconds=1)
    span = (scans[-1] - scans[0]) // unit
    tail = (start - scans[-1]) // unit
    setup = (logged[0] - start) // unit
    gaps = (logged[-1] - logged[0]) // unit
    age = (logged[-1] - scans[0]) // unit
    limit = 30_000_000
    return dict(rows=len(prices), scan_span_us=span, tail_us=tail,
                lab_to_first_us=setup, observation_span_us=gaps,
                age_at_start_us=span + tail, age_at_last_us=age,
                minimum_reduction_us=max(0, age - limit),
                stale_without_span=age - span > limit,
                stale_without_tail=age - tail > limit,
                stale_without_lab=span + tail > limit,
                order_allowed=False, producer_authenticated=False)
