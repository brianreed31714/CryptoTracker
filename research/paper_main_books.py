"""Read-only normalization for the 15 main paper models, excluding shadow studies."""
from math import isfinite
from hashlib import sha256
from pathlib import Path
import re

from research.paper_liquidation_mtm import finite_number, positive_raw_amount

MAIN_BOOKS = (
    "anti_chase", "balanced_ev", "diy_whale", "early_breakout", "extended_probe",
    "fast_exit", "flow_breakout", "low_friction", "novelty_probe", "patient_runner",
    "regime_filtered", "runner_hunter", "staged_runner", "strict_baseline", "whale_luna",
)
BOUNDARY_SECONDS = 300


def capture_source_digest():
    """Fingerprint on-disk accounting sources, not the running paper trader."""
    digest = sha256()
    for name in ("paper_main_books.py", "paper_liquidation_mtm.py",
                 "paper_jupiter_quote_capture.py"):
        source = Path(__file__).with_name(name).read_bytes().replace(b"\r\n", b"\n")
        digest.update(name.encode("ascii") + b"\0" + sha256(source).digest())
    return digest.hexdigest()


def normalize_books(models):
    """Return private quote inputs. Reject incomplete coverage before any requests."""
    if not isinstance(models, dict) or set(models) != set(MAIN_BOOKS):
        raise ValueError("BOOK_SET_MISMATCH")
    return {name: _normalize(name, models[name]) for name in MAIN_BOOKS}


def _normalize(name, model):
    if not isinstance(model, dict) or "position" not in model:
        raise ValueError("MISSING_POSITION_STATE")
    seed = finite_number(model.get("starting_equity"))
    closed = finite_number(model.get("realized_pnl"))
    if seed is None or seed <= 0 or closed is None or not isfinite(seed + closed) or seed + closed < 0:
        raise ValueError("INVALID_LEDGER")
    out = dict(starting_equity=seed, realized_pnl=closed, position=None)
    pos = model["position"]
    if pos is None:
        return out
    if not isinstance(pos, dict):
        raise ValueError("INVALID_POSITION")
    size = finite_number(pos.get("size_usdc"))
    raw = positive_raw_amount(pos.get("entry_token_raw"))
    mint = pos.get("token_address")
    if (not isinstance(mint, str) or not mint.strip() or not raw
            or size is None or not 0 < size <= seed + closed):
        raise ValueError("INVALID_PROVENANCE")
    fraction = finite_number(pos.get("remaining_fraction", 1))
    partial = finite_number(pos.get("staged_realized_pnl", 0))
    if fraction is None or not 0 < fraction <= 1 or partial is None:
        raise ValueError("INVALID_STAGE")
    if fraction < 1:
        if name != "staged_runner" or "staged_realized_pnl" not in pos or raw > 2**53:
            raise ValueError("UNVERIFIED_STAGE")
        # Mirror the producer's integer truncation. The model books partial
        # gains only at final close, so add them only while still open.
        raw = int(raw * fraction)
        size *= fraction
        closed += partial
        if not raw or size <= 0 or not isfinite(seed + closed) or seed + closed < size:
            raise ValueError("INVALID_REMAINDER")
    elif partial != 0:
        raise ValueError("INCONSISTENT_STAGE")
    out.update(realized_pnl=closed, position=dict(
        token_address=mint, entry_token_raw=raw, size_usdc=size))
    return out


def assess_capture(doc, day, boundary, now):
    """Validate a private archive before returning sanitized point-in-time amounts.

    A boundary label alone does not establish full-day coverage.
    """
    from research.paper_jupiter_quote_capture import _cycle_is_recent, _position_request
    from research.paper_liquidation_mtm import (
        MAX_QUOTE_AGE_SECONDS, PACIFIC, _assess, aware_time, capture_id,
    )

    if not isinstance(doc, dict) or doc.get("schema") != "PAPER_MAIN_BOOKS_V1":
        raise ValueError("INVALID_SCHEMA")
    for field in ("capture_source_sha256", "state_sha256"):
        if not isinstance(doc.get(field), str) or not re.fullmatch("[0-9a-f]{64}", doc[field]):
            raise ValueError("INVALID_PROVENANCE")
    when = aware_time(doc.get("captured_at_utc"))
    if (not now.tzinfo or not when or when > now or when.astimezone(PACIFIC).date() != day
            or doc.get("capture_id") != capture_id(when)
            or boundary not in ("open", "close", "point") or doc.get("boundary") != boundary):
        raise ValueError("INVALID_CAPTURE_TIME_OR_BOUNDARY")
    state = doc.get("state")
    cycle = state.get("last_cycle_at") if isinstance(state, dict) else None
    if (not _cycle_is_recent(cycle, when, MAX_QUOTE_AGE_SECONDS)
            or doc.get("state_last_cycle_at") != cycle or cycle[:10] != day.isoformat()):
        raise ValueError("INVALID_CAPTURE_CYCLE")
    models = normalize_books(state.get("models"))
    if models != state["models"]:
        raise ValueError("EXPECTED_NORMALIZED_ARCHIVE")
    held = {k for k, v in models.items() if _position_request(v) is not None}
    quotes = doc.get("quotes")
    if (not isinstance(quotes, list) or len(quotes) != len(held)
            or any(not isinstance(q, dict) or not isinstance(q.get("model"), str)
                   for q in quotes) or {q["model"] for q in quotes} != held):
        raise ValueError("QUOTE_COVERAGE_MISMATCH")
    for row in quotes:
        observed = aware_time(row.get("observed_at_utc"))
        if not observed or not _cycle_is_recent(cycle, observed, MAX_QUOTE_AGE_SECONDS):
            raise ValueError("INVALID_QUOTE_CYCLE")
    result = _assess(state, doc, day.isoformat(), when, MAX_QUOTE_AGE_SECONDS, names=MAIN_BOOKS)
    if not result["all_sleeves_point_in_time_equity_available"]:
        raise ValueError("UNVERIFIED_LIQUIDATION")
    amounts = {}
    for name, model in models.items():
        cost = (model["position"] or {}).get("size_usdc", 0)
        value = result["sleeves"][name]["quoted_open_liquidation_value_usdc"]
        cash = model["starting_equity"] + model["realized_pnl"] - cost
        amounts[name] = dict(seed=model["starting_equity"], cash=cash,
                             realized=model["realized_pnl"], unrealized=value - cost,
                             liquidation=value, equity=cash + value)
    return dict(captured_at_utc=when.isoformat(), boundary=boundary, books=amounts)


def reconcile_day(paper_dir, day, now):
    """Estimate a Pacific calendar day from the earliest open and latest close.

    Five-minute boundary tolerance is a research convention. Report the actual
    uncovered seconds. Never use rolling state or impute missing marks.
    """
    from datetime import datetime, time, timedelta, timezone
    import json
    from math import fsum, isclose
    from research.paper_liquidation_mtm import PACIFIC, aware_time

    root = Path(paper_dir) / "main_books" / "liquidation_captures" / day.isoformat()
    start = datetime.combine(day, time.min, PACIFIC).astimezone(timezone.utc)
    end = (datetime.combine(day + timedelta(days=1), time.min, PACIFIC)
           .astimezone(timezone.utc))
    if not now.tzinfo or now < end:
        raise ValueError("DAY_NOT_COMPLETE")
    lineage = {}
    snapshots = {}
    for boundary, index, edge in (("open", 0, start), ("close", -1, end)):
        files = sorted((root / boundary).glob("*.json"))
        if not files:
            raise ValueError("MISSING_" + boundary.upper())
        path = files[index]
        raw = path.read_bytes()
        doc = json.loads(raw)
        snapshot = assess_capture(doc, day, boundary, now)
        if path.stem != doc["capture_id"]:
            raise ValueError("CAPTURE_FILE_ID_MISMATCH")
        observed = aware_time(snapshot["captured_at_utc"])
        gap = abs((observed - edge).total_seconds())
        quote_times = [aware_time(q["observed_at_utc"]) for q in doc["quotes"]]
        if gap > BOUNDARY_SECONDS or any(
                t.astimezone(PACIFIC).date() != day
                or abs((t - edge).total_seconds()) > BOUNDARY_SECONDS for t in quote_times):
            raise ValueError("OFF_BOUNDARY_" + boundary.upper())
        lineage[boundary] = dict(capture_id=path.stem, sha256=sha256(raw).hexdigest(),
                                 capture_source_sha256=doc["capture_source_sha256"],
                                 state_sha256=doc["state_sha256"],
                                 earliest_quote_utc=min(quote_times).isoformat() if quote_times else None,
                                 latest_quote_utc=max(quote_times).isoformat() if quote_times else None,
                                 observed_utc=observed.isoformat(), gap_seconds=gap)
        snapshots[boundary] = snapshot["books"]
    if lineage["open"]["capture_source_sha256"] != lineage["close"]["capture_source_sha256"]:
        raise ValueError("CAPTURE_SOURCE_CHANGED")

    def compare(a, b):
        if a["seed"] != b["seed"]:
            raise ValueError("SEED_CHANGED")
        pnl = b["equity"] - a["equity"]
        if not isclose(pnl, (b["realized"] - a["realized"]) +
                       (b["unrealized"] - a["unrealized"]), abs_tol=1e-8):
            raise ValueError("PNL_MISMATCH")
        daily = 100 * pnl / a["equity"] if a["equity"] > 0 else None
        return dict(opening=a, closing=b, pnl=pnl, daily_pct=daily,
                    target_gap_pp=None if daily is None else 1.0 - daily,
                    inception_pct=100 * (b["equity"] / b["seed"] - 1))

    books = {k: compare(snapshots["open"][k], snapshots["close"][k]) for k in MAIN_BOOKS}
    totals = [{key: fsum(row[key] for row in rows.values())
               for key in rows[MAIN_BOOKS[0]]} for rows in snapshots.values()]
    return dict(date=day.isoformat(), status="ESTIMATED_MAIN_15", paper_only=True,
                day_seconds=(end - start).total_seconds(), lineage=lineage,
                books=books, portfolio=compare(*totals), drawdown_pct=None)


def reconcile_window(paper_dir, first, last, now):
    """Include every Pacific day or reject the window. No intraday interpolation."""
    from datetime import timedelta
    from math import fsum

    if first > last:
        raise ValueError("INVALID_DATE_RANGE")
    days = [reconcile_day(paper_dir, first + timedelta(days=i), now)
            for i in range((last - first).days + 1)]
    if len({day["lineage"]["open"]["capture_source_sha256"] for day in days}) != 1:
        raise ValueError("CAPTURE_SOURCE_CHANGED")

    def summarize(rows):
        seed = rows[0]["opening"]["seed"]
        peak = worst = 0.0
        marks = []
        for row in rows:
            for edge in ("opening", "closing"):
                point = row[edge]
                if point["seed"] != seed:
                    raise ValueError("SEED_CHANGED")
                value = point["equity"]
                marks.append(value)
                peak = max(peak, value)
                if peak > 0:
                    worst = max(worst, 100 * (peak - value) / peak)
        # Retain changes across the unobserved midnight gaps in the window
        # return. Never attribute them to either adjacent daily estimate.
        gaps = fsum(marks[i] - marks[i-1] for i in range(2, len(marks), 2))
        daily = [row["daily_pct"] for row in rows]
        mean = None if None in daily else fsum(daily) / len(rows)
        return dict(max_observed_boundary_drawdown_pct=worst if peak else None,
                    boundary_count=len(marks), between_day_pnl=gaps,
                    window_return_pct=100 * (marks[-1] / marks[0] - 1) if marks[0] else None,
                    mean_daily_pct=mean, target_gap_pp=None if mean is None else 1.0 - mean)

    return dict(first=first.isoformat(), last=last.isoformat(), paper_only=True,
                status="ESTIMATED_MAIN_15_BOUNDARIES_ONLY",
                lineage={day["date"]: day["lineage"] for day in days},
                portfolio=summarize([day["portfolio"] for day in days]),
                books={k: summarize([day["books"][k] for day in days]) for k in MAIN_BOOKS})


def publication_summary(paper_dir, day, now):
    """Sanitized daily evidence with an optional seven-day boundary sample."""
    from datetime import timedelta

    def missing(exc):
        # Never publish exception text, filenames or provider input.
        if isinstance(exc, ValueError) and str(exc) in {
            "DAY_NOT_COMPLETE", "MISSING_OPEN", "MISSING_CLOSE", "OFF_BOUNDARY_OPEN",
            "OFF_BOUNDARY_CLOSE", "SEED_CHANGED", "PNL_MISMATCH",
            "UNVERIFIED_LIQUIDATION", "QUOTE_COVERAGE_MISMATCH", "CAPTURE_SOURCE_CHANGED",
        }:
            return str(exc)
        return "INVALID_OR_UNREADABLE_ARCHIVE"

    report = dict(report_date=day.isoformat(), scope="MAIN_15_ONLY", paper_only=True,
                  verified=False, trader_runtime_verified=False,
                  boundary_tolerance_seconds=BOUNDARY_SECONDS, daily=None,
                  trailing_seven_days=None, status="UNAVAILABLE")
    errors = (ValueError, OSError, OverflowError, TypeError, RecursionError)
    try:
        daily = reconcile_day(paper_dir, day, now)
    except errors as exc:
        report["reason"] = missing(exc)
        return report
    report.update(status="ESTIMATED", daily=daily)
    try:
        window = reconcile_window(paper_dir, day - timedelta(days=6), day, now)
        if window["lineage"][day.isoformat()] != daily["lineage"]:
            raise ValueError("CAPTURE_CHANGED")
        report["trailing_seven_days"] = window
    except errors as exc:
        report["window_unavailable_reason"] = missing(exc)
    return report
