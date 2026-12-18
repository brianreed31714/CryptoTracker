"""Offline lower bounds on the age of a retained roster before nomination.

The lab timestamps observation rows before writing them. The last timestamp
therefore excludes at least the final append and all subsequent quote work.
Matching a retained roster does not establish a complete scan or a cycle ID.
"""
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation


def _clock(value):
    if type(value) is str:
        value = datetime.fromisoformat(value)
    if type(value) is not datetime or value.tzinfo is not None:
        raise ValueError("Expected a source-local naive time")
    return value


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
