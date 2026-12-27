"""CRYP-34. Quote-only inventory observations, separate from every trading ledger.

One scheduled invocation per minute. Only keyless GETs for already held inventory.
No wallet, transaction, order execution, strategy mutation or paper settlement.
"""
import argparse
import ast
from collections import defaultdict
from contextlib import closing
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sqlite3
import time

from analysis import cryp22_paper_eod as report
from research.paper_jupiter_quote_capture import USDC_MINT, _read_only_get, _validate_quote
from research.paper_liquidation_mtm import PACIFIC, positive_raw_amount
from research.paper_main_books import MAIN_BOOKS, _normalize
from research.paper_mark_identity import _solana_key

FIRST = "first_detection_momentum_v1"
S16 = "strategy16"
CAP = 6
PERIOD = 60
MAX_LATENCY = 5
SAMPLE_LIMIT = 120
MAX_SOURCE_LAG = 1200
SCHEMA = "paper-watch-1"


def require(valid, message):
    if not valid:
        raise ValueError(message)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()).hexdigest()


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def epoch(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        early = stamp.replace(tzinfo=PACIFIC)
        require(early.utcoffset() == early.replace(fold=1).utcoffset(), "ambiguous source time")
        stamp = early
    return stamp.timestamp()


def ro(path):
    db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=1)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def specs(root):
    # Read pinned literals, without loading the trader or running model code.
    lab = (root / "paper_research_lab_v11_10.py").read_bytes()
    require(sha256(lab.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")).hexdigest() == report.LAB,
            "lab differs from registration")
    tree = ast.parse(lab)
    node, = [n.value for n in tree.body if isinstance(n, ast.Assign)
             and any(getattr(t, "id", "") == "MODEL_SPECS" for t in n.targets)]
    output = {}
    for name, spec in zip(node.keys, node.values):
        require(spec.func.id == "ModelSpec", "unexpected spec")
        output[ast.literal_eval(name)] = (ast.literal_eval(spec.args[2]), 60*ast.literal_eval(spec.args[6]))
    require(set(output) == set(MAIN_BOOKS), "original roster drift")
    src = (root / "research/first_detection_momentum.py").read_bytes().replace(b"\r\n", b"\n")
    require(sha256(src).hexdigest() == report.FIRST_DETECTION_IMPLEMENTATION, "first detection drift")
    node, = [n.value for n in ast.parse(src).body if isinstance(n, ast.Assign)
             and any(getattr(t, "id", "") == "SPEC" for t in n.targets)]
    output[FIRST] = (ast.literal_eval(node.args[2]), 60*ast.literal_eval(node.args[6]))
    return output


def holding(name, model, stop, seconds, stamp, now):
    pos = model["position"]
    if pos is None:
        return None
    if name == S16:
        mint, raw, cost = pos["token_address"], positive_raw_amount(pos["units"]), float(pos["cost"])
        entered = pos["entered_at"]
    else:
        norm = _normalize(name, model)["position"]
        mint, raw, cost = norm["token_address"], norm["entry_token_raw"], norm["size_usdc"]
        entered = pos["entry_time"]
    require(_solana_key(mint) and mint != USDC_MINT and raw and math.isfinite(cost) and cost > 0,
            "invalid position")
    require(math.isfinite(stop) and -100 <= stop < 0 and math.isfinite(seconds) and seconds > 0, "invalid policy")
    start = epoch(entered)
    require(start <= epoch(stamp)+1 and start <= now+1, "future position")
    key = digest([name, mint, entered])
    return dict(book=name, trade=key, entered=entered, mint=mint, units=raw, cost=cost,
                stop_pct=stop, deadline=utc(start+seconds), state_stamp=stamp, inventory=digest(pos))


def inventory(root, now):
    data = root/"data"
    folder = data/"paper_research"
    limits = specs(root)
    result, errors, states = {}, {}, {}
    def add(name, model, stamp, policy):
        require(name not in states, "duplicate book")
        states[name] = stamp
        entry = holding(name, model, *policy, stamp, now)
        if entry:
            result[name] = entry
        if not -2 <= now-epoch(stamp) <= MAX_SOURCE_LAG:
            errors[name] = "STALE_SOURCE"
    parent = json.loads((folder/"state.json").read_bytes())
    require(set(parent["models"]) == set(MAIN_BOOKS), "main roster")
    for name, model in parent["models"].items():
        add(name, model, parent["last_cycle_at"], limits[name])
    for name in sorted(set(report.BOOKS) | set(report.CRYP26) | {"whale_luna_regime_gate_v1"}):
        state = json.loads((folder/name/"state.json").read_bytes())
        require(set(state["models"]) == {name} and state["lab_sha256"] == report.LAB
                and state["helper_sha256"] == report.HELPER, "isolated book identity")
        if name in report.BOOKS:
            require(report.fingerprint(state) == report.BOOKS[name][1], "variant spec")
        spec = state["spec"]
        add(name, state["models"][name], state["last_cycle_at"], (spec["stop_pct"], spec["max_hold_minutes"]*60))
    with closing(ro(folder/FIRST/"study.sqlite3")) as db:
        stamp, raw, audit = db.execute("SELECT stamp,state,audit FROM cycles ORDER BY stamp DESC LIMIT 1").fetchone()
        meta = json.loads(audit)
        require(meta["mode"] == "PAPER_ONLY" and meta["lab_sha256"] == report.LAB
                and meta["implementation_sha256"] == report.FIRST_DETECTION_IMPLEMENTATION
                and meta["policy_sha256"] == report.FIRST_DETECTION_POLICY, "first detection identity")
        add(FIRST, json.loads(raw)["models"][FIRST], stamp, limits[FIRST])
    s = json.loads((data/S16/"latest.json").read_bytes())
    with closing(ro(data/S16/"study.sqlite3")) as db:
        last = db.execute("SELECT stamp,payload FROM cycles ORDER BY stamp DESC LIMIT 1").fetchone()
        require(last is not None and last[0] == s["as_of_utc"], "strategy16 publication pending")
        cycle = json.loads(last[1])
        require(cycle["source_sha256"] == report.LAB and
                cycle["configuration_sha256"] == "95292d26e9082fb15c0626c136dc7d23cd6727d10ed03d52f4a0539a30c53591",
                "strategy16 source or settings changed")
    require(not s["fault"] and s["status"] == "PAPER_STUDY_COLLECTING"
            and s["policy_sha256"] == "a05b4a7ff797d83e2d56040f9d4a0336426c54bfd85cd92a982dcc04347c3ad8"
            and s["source_identity_sha256"] == digest([cycle["source_sha256"],cycle["configuration_sha256"]]),
            "strategy16 evidence")
    book, = [x for x in s["books"] if x["book"] == S16]
    add(S16, book, s["as_of_utc"], (-float(s["policy"]["stop_loss_pct"]), s["policy"]["max_hold_seconds"]))
    require(len(states) == 60, "incomplete roster")
    return result, errors, states


def quote(mint, units, get=_read_only_get):
    require(_solana_key(mint) and mint != USDC_MINT and type(units) is int and units > 0, "quote input")
    raw = get(dict(inputMint=mint, outputMint=USDC_MINT, amount=str(units)), {"Accept":"application/json"}, 4)
    value = _validate_quote(raw, mint, units)
    require(raw.get("inputMint") == mint and raw.get("outputMint") == USDC_MINT
            and raw.get("inAmount") == str(units) and raw.get("swapMode") == "ExactIn"
            and not raw.get("taker") and raw.get("router"), "unbound quote")
    floor = positive_raw_amount(raw.get("otherAmountThreshold"))
    require(floor and floor <= int(raw["outAmount"]) and math.isfinite(value), "invalid quote floor")
    indicative = raw.get("inUsdValue")
    if type(indicative) not in (int, float) or not math.isfinite(indicative) or indicative <= 0:
        indicative = None
    return dict(indicative_usd=indicative, divergence_pct=100*(value/indicative-1) if indicative else None,
                value_usdc=value, floor_usdc=floor/1e6, router=raw["router"], response_sha256=digest(raw),
                fee_bps=raw.get("feeBps"), fee_mint=raw.get("feeMint"), impact_pct=raw.get("priceImpactPct"),
                signature_lamports=raw.get("signatureFeeLamports"), priority_lamports=raw.get("prioritizationFeeLamports"),
                rent_lamports=raw.get("rentFeeLamports"))


def disposition(root, item):
    """Never infer a fill from disappearance. Match the original lot to a final sale."""
    name, mint, entered = item["book"], item["mint"], item["entered"]
    folder = root/"data/paper_research"
    if name == S16:
        with closing(ro(root/"data/strategy16/study.sqlite3")) as db:
            rows = db.execute("SELECT cycle,payload FROM events WHERE book=? AND kind='SELL' AND cycle>=? ORDER BY id",
                              (name, entered))
            for stamp, raw in rows:
                payload = json.loads(raw)
                if payload.get("token") == mint and str(payload.get("units")) == str(item["units"]):
                    return dict(status="PAPER_STUDY_SELL", stamp=stamp, proceeds=payload.get("proceeds_usd"))
        return None
    if name == FIRST:
        with closing(ro(folder/FIRST/"study.sqlite3")) as db:
            trades = [json.loads(x[0]) for x in db.execute("SELECT payload FROM events WHERE stream='paper_trades.csv'")]
    else:
        path = (folder if name in MAIN_BOOKS else folder/name)/"paper_trades.csv"
        if not path.exists():
            return None
        with path.open(encoding="utf-8-sig", newline="") as stream:
            trades = list(csv.DictReader(stream))
    closed = [t for t in trades if t["action"] == "SELL" and t["model"] == name and
              t["token_address"] == mint and t["entry_time"] == entered]
    if not closed:
        return None
    require(len(closed) == 1, "duplicate settlement")
    t = closed[0]
    return dict(status="PAPER_QUOTED" if t.get("exit_quote_status") == "EXECUTABLE_JUPITER"
                and t.get("exit_value_usdc") else "UNVERIFIED_FALLBACK",
                stamp=t["timestamp"], reason=t["reason"], basis=t.get("exit_quote_status"),
                proceeds=t.get("exit_value_usdc") or None, pnl=t.get("realized_pnl_usd"))


def observe(root, dest, *, clock=time.time, sleep=time.sleep, fetch=quote, read=inventory):
    """Claim once before I/O. An interrupted slot remains visible and is never reissued."""
    initial = clock()
    slot = int(initial//PERIOD)
    source = sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    with closing(sqlite3.connect(dest, timeout=1)) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS ticks(slot INTEGER PRIMARY KEY,started REAL,finished REAL,head TEXT,result TEXT);
        CREATE TABLE IF NOT EXISTS samples(slot INTEGER,trade TEXT,payload TEXT,PRIMARY KEY(slot,trade));
        CREATE TABLE IF NOT EXISTS open_lots(trade TEXT PRIMARY KEY,position TEXT);
        CREATE TABLE IF NOT EXISTS exits(trade TEXT PRIMARY KEY,slot INTEGER,payload TEXT);
        """)
        db.execute("BEGIN IMMEDIATE")
        prev = db.execute("SELECT slot,started,finished,head FROM ticks ORDER BY slot DESC LIMIT 1").fetchone()
        if prev:
            require(prev[3] == source, "monitor source changed")
            if slot <= prev[0] or initial-(prev[2] or prev[1]) < (3 if prev[2] else PERIOD):
                return {"status":"ALREADY_RESERVED"}
        db.execute("INSERT INTO ticks VALUES(?,?,NULL,?,NULL)", (slot, initial, source))
        db.commit()
        positions, errors, stamps = read(root, clock())
        groups = defaultdict(list)
        for name, item in positions.items():
            if name not in errors:
                groups[(item["mint"],item["units"])].append(item)
        observed = {}
        for name in errors:
            if name in positions:
                observed[name] = dict(status=errors[name])
        keys = sorted(groups)
        # Rotate any excess inventory rather than silently dropping the same books.
        if keys:
            index = (slot*CAP)%len(keys)
            keys = keys[index:]+keys[:index]
        attempts = 0
        for key in keys:
            if attempts >= CAP or clock()-initial >= 36:
                row = dict(status="BUDGET_DEFERRED")
            else:
                if attempts:
                    sleep(2.1)
                before = clock()
                attempts += 1
                try:
                    data = fetch(*key)
                except (ValueError, RuntimeError, OSError, TypeError, KeyError, OverflowError):
                    data = None
                after = clock()
                row = dict(requested=utc(before), received=utc(after), latency=after-before)
                if data is None:
                    row.update(status="QUOTE_UNAVAILABLE")
                elif not 0 <= after-before <= MAX_LATENCY:
                    row.update(status="STALE_QUOTE")
                else:
                    row.update(status="QUOTED", **data)
            for item in groups[key]:
                observed[item["book"]] = row.copy()
        checked, changed, _ = read(root, clock()) if positions else (positions,errors,stamps)
        end = clock()
        db.execute("BEGIN IMMEDIATE")
        statuses = defaultdict(int)
        known = dict(db.execute("SELECT trade,position FROM open_lots"))
        for name, item in positions.items():
            row = observed[name]
            if name in changed or checked.get(name) != item:
                row = dict(status="STALE_SOURCE" if name in changed else "INVENTORY_CHANGED")
            elif row["status"] == "QUOTED":
                age = end-epoch(row["received"])
                if not 0 <= age <= 45:
                    row = dict(status="STALE_QUOTE")
                else:
                    value = row["value_usdc"]
                    change = 100*(value/item["cost"]-1)
                    row.update(age_seconds=age, quote_change_pct=change,
                               quote_stop_crossed=change <= item["stop_pct"],
                               stop_reference_pct=item["stop_pct"],
                               trigger_time=row["received"] if change <= item["stop_pct"] else None)
            key = item["trade"]
            previous = db.execute("SELECT slot FROM samples WHERE trade=? ORDER BY slot DESC LIMIT 1",(key,)).fetchone()
            gap = None if previous is None else (slot-previous[0])*PERIOD
            payload = dict(position=item, observed=utc(end), deadline_due=end >= epoch(item["deadline"]),
                           slot_gap_seconds=gap, gap_over_limit=gap is not None and gap > SAMPLE_LIMIT,
                           source_age_seconds=end-epoch(item["state_stamp"]), **row)
            statuses[row["status"]] += 1
            db.execute("INSERT INTO samples VALUES(?,?,?)",(slot,key,json.dumps(payload,allow_nan=False)))
            if row["status"] != "INVENTORY_CHANGED":
                require(db.execute("SELECT 1 FROM exits WHERE trade=?",(key,)).fetchone() is None,"closed inventory replay")
                db.execute("INSERT OR REPLACE INTO open_lots VALUES(?,?)",(key,json.dumps(item)))
        current_keys = {x["trade"] for x in list(positions.values())+list(checked.values())}
        pending, reconciled = [], 0
        for key, raw in known.items():
            item = json.loads(raw)
            if key in current_keys or item["book"] in errors or item["book"] in changed:
                continue
            result = disposition(root,item)
            if result is None:
                pending.append(key)
                continue
            db.execute("INSERT INTO exits VALUES(?,?,?)",(key,slot,json.dumps(result)))
            db.execute("DELETE FROM open_lots WHERE trade=?",(key,))
            reconciled += 1
        result = dict(schema=SCHEMA, status="OBSERVED" if not (errors or changed or pending
                      or set(statuses)-{"QUOTED"}) else "PARTIAL",slot=slot, as_of_utc=utc(end), lab=report.LAB,
                      coverage=len(stamps), source_stamps=stamps, faults={**errors,**changed},
                      open_positions=len(positions), requests=attempts, dispositions=reconciled,
                      samples=dict(statuses), unmatched_exits=pending, paper_settlements_written=0,
                      clock_basis="Host UTC, naive ledger times interpreted as Pacific and unverified")
        db.execute("UPDATE ticks SET finished=?,result=? WHERE slot=?",(end,json.dumps(result),slot))
        db.commit()
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observe-paper", action="store_true", required=True)
    parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    from dotenv import dotenv_values
    config = dotenv_values(root/".env.config", interpolate=False)
    env = dotenv_values(root/".env", interpolate=False)
    require(config.get("LIVE_TRADING") == "false" and "LIVE_TRADING" not in env
            and os.environ.get("LIVE_TRADING","false").lower()=="false", "paper mode required")
    require(config.get("PAPER_RESEARCH_ENABLED")=="1", "paper research disabled")
    result = observe(root,root/"data/paper_research/position-watch-v1.sqlite3")
    print(json.dumps({k:v for k,v in result.items() if k not in ("source_stamps","unmatched_exits")}))


if __name__ == "__main__":
    main()
