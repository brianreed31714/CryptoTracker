"""Read-only paper stop-loss gap and quote-cost forensics.

A STOP threshold is a trigger, not an executed exit guarantee. This audit
uses the already-recorded paper trade ledger; it never fetches quotes, trades,
changes stop settings, or claims to know quote age without a timestamp.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path

STOP_PCT = {"balanced_ev": -5.0, "runner_hunter": -7.0, "diy_whale": -8.0}


def number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError, OverflowError):
        return None


def duration_minutes(start, end):
    try:
        a = datetime.fromisoformat(str(start))
        b = datetime.fromisoformat(str(end))
        if (a.tzinfo is None) != (b.tzinfo is None):
            return None
        seconds = (b - a).total_seconds()
        return round(seconds / 60, 3) if seconds >= 0 else None
    except (TypeError, ValueError):
        return None


def public_quote_status(value):
    """Only publish known labels. Provider errors can contain private text."""
    value = str(value or "").strip()
    if value.startswith("EXIT_QUOTE_ERROR:"):
        return "EXIT_QUOTE_ERROR"
    if value in {"", "EXECUTABLE_JUPITER", "EXECUTABLE_JUPITER_REMAINDER",
                 "STAGED_MARK_CONSERVATIVE_COST", "MARK_FALLBACK",
                 "EXIT_QUOTE_EMPTY", "EXIT_QUOTE_ERROR"}:
        return value
    return "UNKNOWN"


def _status(row):
    return public_quote_status(row.get("exit_quote_status")) or "UNKNOWN"


def _reconcile(row):
    """Cross-check recorded arithmetic only. No independent price or route evidence."""
    if _status(row) != "EXECUTABLE_JUPITER":
        return "NO_POSITIVE_QUOTE_LABEL"
    size, value, raw, net, cost, pnl = (
        number(row.get(key)) for key in ("size_usdc", "exit_value_usdc", "raw_return_pct",
                                         "net_return_pct", "estimated_cost_pct", "realized_pnl_usd")
    )
    if None in (size, value, raw, net, cost, pnl) or size <= 0 or value <= 0:
        return "INCOMPLETE_OR_INVALID"
    # The ledger rounds percentages and P&L to eight decimal places.
    if (abs(100 * (value / size - 1) - net) > 1e-7
            or abs(raw - net - cost) > 1e-7 or abs(value - size - pnl) > 1e-7):
        return "MISMATCH"
    return "MATCH"


def analyze(rows, report_date):
    models = {}
    for model, trigger in STOP_PCT.items():
        exits = [r for r in rows
                 if r.get("date") == report_date
                 and r.get("model") == model
                 and r.get("action") == "SELL"]
        stops = [r for r in exits if str(r.get("reason") or "").startswith("STOP")]
        valid = []
        invalid = 0
        for row in stops:
            raw = number(row.get("raw_return_pct"))
            net = number(row.get("net_return_pct"))
            cost = number(row.get("estimated_cost_pct"))
            pnl = number(row.get("realized_pnl_usd"))
            if raw is None or net is None or cost is None or pnl is None:
                invalid += 1
                continue
            # A gap below the trigger and additional quote cost are distinct.
            # An estimated negative cost is possible and must be flagged.
            valid.append({
                "symbol": str(row.get("symbol") or "")[:24],
                "raw_return_pct": round(raw, 6),
                "estimated_net_return_pct": round(net, 6),
                "estimated_cost_pct": round(cost, 6),
                "raw_stop_overrun_pp": round(max(0, trigger - raw), 6),
                "net_stop_overrun_pp": round(max(0, trigger - net), 6),
                "estimated_pnl_usdc": round(pnl, 8),
                "holding_minutes": duration_minutes(row.get("entry_time"), row.get("timestamp")),
                "entry_regime": str(row.get("entry_regime") or "")[:20],
                "exit_quote_status": _status(row),
                "quote_arithmetic": _reconcile(row),
                "quote_timestamp_verified": False,
            })
        worst = sorted(valid, key=lambda r: r["estimated_net_return_pct"])[:3]
        models[model] = {
            "configured_stop_trigger_pct": trigger,
            "all_completed_exits": len(exits),
            "stop_exits": len(stops),
            "stop_quote_status_counts": dict(Counter(map(_status, stops))),
            "stop_quote_arithmetic_counts": dict(Counter(map(_reconcile, stops))),
            "valid_stop_exits": len(valid),
            "invalid_stop_marks": invalid,
            "stop_raw_gap_count": sum(r["raw_stop_overrun_pp"] > 0 for r in valid),
            "stop_net_overrun_count": sum(r["net_stop_overrun_pp"] > 0 for r in valid),
            "stop_over_20pct_net_loss_count": sum(r["estimated_net_return_pct"] < -20 for r in valid),
            "negative_estimated_quote_cost_count": sum(r["estimated_cost_pct"] < 0 for r in valid),
            "quote_timestamp_verified_count": 0,
            "worst_stops": worst,
        }
    return {
        "schema": "PAPER_STOP_FORENSICS_V1",
        "report_date": report_date,
        "paper_only": True,
        "quote_age_status": "UNVERIFIED_NO_QUOTE_OBSERVED_AT_IN_TRADE_LEDGER",
        "execution_note": (
            "Paper exits can use quote estimates or fallback marks. Arithmetic agreement "
            "does not verify a fill, fee, timestamp or route. "
            "Holding duration is NOT quote age; no route, fill, or timestamp provenance inferred."
        ),
        "models": models,
    }


def _verified_rows(path, report_date, receipt):
    if (not receipt or receipt["report_date"] != report_date
            or receipt["source"] != path.name or receipt["source_bytes"] <= 0
            or receipt["source_mtime_ns"] <= 0 or len(receipt["source_sha256"]) != 64
            or not datetime.fromisoformat(receipt["observed_at_utc"]).tzinfo):
        raise ValueError("missing or mismatched extraction watermark")
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != receipt["sanitized_sha256"]:
        raise ValueError("extract changed")
    # Never reopen the path between verification and parsing.
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    rows = list(reader)
    if (not rows or len(rows) != receipt["rows"]
            or any(None in r or None in r.values() or r["date"] != report_date
                   or not r["model"].strip() for r in rows)
            or receipt["focus_rows"] != {
                m: sum(r["model"] == m for r in rows) for m in STOP_PCT}):
        raise ValueError("inconsistent dated coverage")
    return rows


def generate(csv_path, report_date, destination, *, extracts=None):
    status = "EXTRACT_NOT_CONFIRMED"
    rows = []
    observed = set()
    path = Path(csv_path)
    extracts = extracts or {}
    try:
        dated = _verified_rows(path, report_date, extracts.get("paper_trades.csv"))
        if any(r["action"] not in {"BUY", "SELL", "PARTIAL_SELL"}
               or (r["action"] == "SELL" and not r["reason"].strip()) for r in dated):
            status = "INVALID_DATED_ROWS"
        else:
            rows = dated
            status = "DATED_ROWS_ONLY"
            observed.update(r["model"] for r in rows)
            # Equity samples establish activity, never full-day completeness.
            if "model_equity.csv" in extracts:
                samples = _verified_rows(path.with_name("model_equity.csv"), report_date,
                                         extracts["model_equity.csv"])
                observed.update(r["model"] for r in samples
                                if number(r["equity"]) is not None
                                and r["timestamp"].startswith(report_date + "T")
                                and datetime.fromisoformat(r["timestamp"]).date().isoformat() == report_date)
    except (OSError, ValueError, csv.Error, KeyError, TypeError, AttributeError):
        rows = []
        observed.clear()
        status = "EXTRACT_NOT_CONFIRMED"
    report = analyze(rows, report_date)
    report["ledger_status"] = status
    report["models"] = {k: v for k, v in report["models"].items() if k in observed}
    report["unobserved_models"] = sorted(set(STOP_PCT) - observed)
    report["coverage"] = {
        m: ("UNOBSERVED" if m not in observed else
            "DATED_TRADE_ROWS" if any(r["model"] == m for r in rows) else
            "OBSERVED_ZERO_TRADES_IN_EXTRACT")
        for m in STOP_PCT
    }
    dest = Path(destination)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "stop_forensics.json").write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
    )
    lines = [
        f"# CryptoTracker simulated stop-overrun forensics — {report_date}",
        "",
        f"Ledger coverage: {status}. Counts apply only to supplied dated rows.",
        "Unavailable sleeves: " + (", ".join(report["unobserved_models"]) or "none"),
        "",
        "| Sleeve | Stop trigger | Stops | Invalid | Raw gap | Net overrun | Worst net stop |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, data in report["models"].items():
        worst = data["worst_stops"][0] if data["worst_stops"] else None
        label = f"{worst['symbol']} {worst['estimated_net_return_pct']:.2f}%" if worst else "N/A"
        lines.append(
            f"| {name} | {data['configured_stop_trigger_pct']:.1f}% | "
            f"{data['stop_exits']} | {data['invalid_stop_marks']} | "
            f"{data['stop_raw_gap_count']} | {data['stop_net_overrun_count']} | {label} |"
        )
    lines.extend([
        "",
        "**No quote-observation timestamp is present in the trade ledger.** "
        "Holding minutes are not quote age. Stop triggers do not guarantee fills. "
        "Simulated costs and Jupiter labels do not establish executable returns.",
        "",
        "No orders, live swaps, baseline changes or automatic promotion.",
    ])
    (dest / "stop_forensics.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report
