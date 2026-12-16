"""Prospective paper ledger clock checks only. No legacy conversion or activation."""
import re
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
