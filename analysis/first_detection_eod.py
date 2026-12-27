"""Read-only EOD coverage for CRYP-29. Standard library only; no trader/provider imports."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
from html import escape
import json
import math
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

ID = "first_detection_momentum_v1"
PAC = ZoneInfo("America/Los_Angeles")
FRESH = timedelta(minutes=10)


def collect(root, day, *, implementation_sha256, policy_sha256, lab_sha256, as_of_utc=None):
    path = Path(root) / "data/paper_research" / ID / "study.sqlite3"
    if not path.is_file():
        return {"strategy_id": ID, "status": "NOT_ENROLLED"}
    source = Path(root) / "research/first_detection_momentum.py"
    if hashlib.sha256(source.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != implementation_sha256:
        raise ValueError("CRYP-29 installed strategy differs from report pin")
    end = datetime.fromisoformat(day).replace(hour=16, tzinfo=PAC).astimezone(timezone.utc)
    start = end - timedelta(days=1)
    if as_of_utc is not None:
        if as_of_utc.tzinfo is None:
            raise ValueError("Aware report observation required")
        end = min(end, as_of_utc.astimezone(timezone.utc))
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        registration = json.loads(db.execute(
            "SELECT value FROM metadata WHERE key='registration'").fetchone()[0])
        expected = dict(strategy_id=ID, mode="PAPER_ONLY", implementation_sha256=implementation_sha256,
                        policy_sha256=policy_sha256, lab_sha256=lab_sha256)
        policy_hash = hashlib.sha256(json.dumps(registration["policy"], sort_keys=True,
            separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        if policy_hash != policy_sha256 or any(registration.get(k) != v for k, v in expected.items()):
            raise ValueError("CRYP-29 registration/source mismatch")
        query = "SELECT stamp,state,audit,id FROM cycles WHERE stamp<=? ORDER BY stamp DESC LIMIT 1"
        ending = db.execute(query, (end.isoformat(),)).fetchone()
        opening = db.execute(query, (start.isoformat(),)).fetchone()
        if not ending:
            return dict(strategy_id=ID, status="NO_CYCLE_BY_CUTOFF", registration=registration)
        stamp, raw, audit_raw, cycle = ending
        audit = json.loads(audit_raw)
        if any(audit.get(k) != v for k, v in expected.items()):
            raise ValueError("CRYP-29 cycle/source mismatch")
        state = json.loads(raw)
        if set(state["models"]) != {ID} or audit["state"] != state:
            raise ValueError("CRYP-29 ledger identity mismatch")
        model = state["models"][ID]
        events = [(s, json.loads(p)) for s, p in db.execute(
            "SELECT stream,payload FROM events WHERE cycle IN "
            "(SELECT id FROM cycles WHERE stamp<=?) ORDER BY events.id", (stamp,))]
        count_cycles = db.execute("SELECT count(*) FROM cycles WHERE stamp<=?", (stamp,)).fetchone()[0]
    trades = [r for s, r in events if s == "paper_trades.csv"]
    position, entered = None, set()
    for event in trades:
        if event["action"] == "BUY":
            if position or event["token_address"] in entered or float(event["size_usdc"]) != .75:
                raise ValueError("CRYP-29 duplicate/invalid entry")
            position = event
            entered.add(event["token_address"])
        elif event["action"] == "SELL":
            if (not position or event["token_address"] != position["token_address"]
                    or event["entry_time"] != position["entry_time"]
                    or float(event["size_usdc"]) != float(position["size_usdc"])):
                raise ValueError("CRYP-29 unmatched exit")
            position = None
        else:
            raise ValueError("Unexpected CRYP-29 trade event")
    if (position is not None) != bool(model["position"]):
        raise ValueError("CRYP-29 terminal position mismatch")
    if position and position["token_address"] != model["position"]["token_address"]:
        raise ValueError("CRYP-29 open mint mismatch")
    closes = [r for r in trades if r["action"] == "SELL"]
    rounded_ledger_pnl = sum(float(r["realized_pnl_usd"]) for r in closes)
    pnl = float(model["realized_pnl"])
    tolerance = max(1e-7, len(closes) * 5.1e-9)
    if (len(closes) != model["completed"] or abs(rounded_ledger_pnl - pnl) > tolerance
            or sum(float(r["realized_pnl_usd"]) > 0 for r in closes) != model["wins"]
            or sum(float(r["realized_pnl_usd"]) < 0 for r in closes) != model["losses"]):
        raise ValueError("CRYP-29 close/PnL reconciliation failed")
    if sum(r["action"] == "BUY" for r in trades) != len(closes) + bool(model["position"]):
        raise ValueError("CRYP-29 entry/position reconciliation failed")
    seed = float(model["starting_equity"])
    if seed != 15 or registration["policy"]["seed_usdc"] != seed:
        raise ValueError("CRYP-29 independent seed changed")
    balance = seed + pnl
    daily_pct = daily_closes = daily_pnl = daily_realized_pct = None
    marked = audit.get("marked_equity")
    if marked is not None:
        if isinstance(marked, bool) or not math.isfinite(float(marked)) or marked < 0:
            raise ValueError("Invalid CRYP-29 liquidation equity")
        expected_mark = balance
        if model["position"]:
            quotes = audit["liquidation_quotes"]
            quote = quotes[-1] if quotes else {}
            if (quote.get("status") != "PAPER_QUOTE"
                    or quote.get("mint") != model["position"]["token_address"]
                    or quote.get("token_raw") != model["position"]["entry_token_raw"]):
                raise ValueError("CRYP-29 liquidation identity mismatch")
            expected_mark = balance - model["position"]["size_usdc"] + quote["value_usdc"]
        if abs(marked - expected_mark) > 1e-7:
            raise ValueError("CRYP-29 liquidation equity mismatch")
    fresh = timedelta(0) <= end - datetime.fromisoformat(stamp) <= FRESH
    if opening and timedelta(0) <= start - datetime.fromisoformat(opening[0]) <= FRESH and fresh:
        prior = json.loads(opening[1])["models"][ID]
        previous = float(prior["starting_equity"]) + float(prior["realized_pnl"])
        daily_pnl = pnl - float(prior["realized_pnl"])
        daily_realized_pct = 100 * (balance / previous - 1) if previous > 0 else None
        prior_marked = json.loads(opening[2]).get("marked_equity")
        if marked is not None and prior_marked is not None and prior_marked > 0:
            daily_pct = 100 * (marked / prior_marked - 1)
        daily_closes = model["completed"] - prior["completed"]
    equity = [float(r["equity"]) for s, r in events if s == "model_equity.csv"]
    if not equity or abs(equity[-1] - balance) > 1e-7:
        raise ValueError("CRYP-29 equity reconciliation failed")
    peak, dd = seed, 0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            dd = max(dd, 100 * (1 - value / peak))
    costs = sum(float(r["size_usdc"]) * float(r["estimated_cost_pct"]) / 100 for r in closes)
    output = dict(strategy_id=ID, status="ACTIVE_RECONCILED" if fresh else "STALE",
        as_of_utc=stamp, enrolled_at_utc=registration["enrolled_at_utc"],
        mode="PAPER_ONLY", implementation_sha256=implementation_sha256,
        policy_sha256=policy_sha256, lab_sha256=lab_sha256, seed_usdc=seed, balance=balance,
        realized_pnl=pnl, since_enrollment_pct=100 * pnl / seed,
        daily_pct=daily_pct, daily_realized_pct=daily_realized_pct, daily_pnl=daily_pnl, daily_closes=daily_closes,
        marked_equity=marked, since_enrollment_marked_pct=100*(marked/seed-1) if marked is not None else None,
        marked_sampled_drawdown_pct=state.get("marked_drawdown_pct"),
        mark_basis=audit.get("mark_basis"),
        completed=model["completed"], wins=model["wins"], losses=model["losses"],
        realized_sampled_drawdown_pct=dd, settled_cost_estimate_usd=costs,
        fallback_closes=sum(r.get("exit_quote_status") != "EXECUTABLE_JUPITER" for r in closes),
        open=bool(model["position"]), open_symbol=(model["position"] or {}).get("symbol"),
        observed_cycles=count_cycles, fresh=fresh, opening_as_of_utc=opening[0] if opening else None,
        reconciled=True, source_clock_authenticated=False,
        cycle_evidence_sha256=hashlib.sha256(audit_raw.encode()).hexdigest(),
        last_input_id=cycle)
    if not all(math.isfinite(output[k]) for k in
               ("seed_usdc", "balance", "realized_pnl", "since_enrollment_pct", "realized_sampled_drawdown_pct")):
        raise ValueError("Nonfinite CRYP-29 accounting")
    return output


def appendix(data, html=False):
    if data.get("status") == "NOT_ENROLLED":
        return ""
    def pct(value):
        return "\u2014" if value is None else f"{value:+.3f}%"
    if not data.get("reconciled"):
        message = ID + ": " + data["status"] + ". No supported return yet."
        return "<h2>First-detection momentum</h2><p>" + escape(message) + "</p>" if html else "\n## First-detection momentum\n\n" + message + "\n"
    cells = [ID, pct(data["daily_pct"]), pct(data["since_enrollment_marked_pct"]),
        pct(data["since_enrollment_pct"]),
        str(data["completed"]), f'{data["wins"]}/{data["losses"]}',
        f'{data["realized_sampled_drawdown_pct"]:.3f}%', f'USD {data["realized_pnl"]:+.6f}',
        "Open: " + str(data["open_symbol"]) if data["open"] else "Flat",
        data["status"]]
    headers = ["Strategy", "Daily marked %", "Since enrollment marked %", "Since enrollment realized %", "Closes", "W/L", "Realized DD",
               "Net realized P&L", "Position", "Status"]
    note = (f'Independent USD 15 paper book. As of {data["as_of_utc"]}; enrolled {data["enrolled_at_utc"]}. '
        f'{data["observed_cycles"]} genuine input cycles. Marked returns use fresh paper liquidation quotes; missing marks stay unavailable. '
        f'Realized figures and sampled realized drawdown are separate. Settled cost estimate USD {data["settled_cost_estimate_usd"]:+.6f}; '
        f'{data["fallback_closes"]} fallback closes. Costs are estimates, paper quotes are not broker fills, '
        'and the scanner source clock remains unauthenticated. An em dash means no supported daily opening baseline or liquidation mark.')
    if html:
        return ("<h2>First-detection momentum</h2><table><thead><tr>" +
            "".join("<th>" + escape(c) + "</th>" for c in headers) +
            "</tr></thead><tbody><tr>" + "".join("<td>" + escape(c) + "</td>" for c in cells) +
            "</tr></tbody></table><p>" + escape(note) + "</p>")
    return ("\n## First-detection momentum\n\n| " + " | ".join(headers) +
            " |\n| " + " | ".join("---" for _ in headers) + " |\n| " +
            " | ".join(cells) + " |\n\n" + note + "\n")
