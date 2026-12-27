"""CRYP-35. Forward-only paired virtual lots for the First Detection paper control.

Consume actual control entries and exits. An observer may supply a pre-exit
full-size quote. Only a separately priced half or remainder creates proceeds.
The control database is never writable through this module.
"""
from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import time

from research.paper_position_watch import FIRST, digest, epoch, quote, report, require, ro, utc
from research.paper_mark_identity import _solana_key

ID = "first_detection_half_at_double_v1"
SEED = 15_000_000
SIZE = 750_000
EXTRA_COST = 5_000
MAX_DELAY = 90
POLICY = dict(name=ID, seed=SEED, size=SIZE, extra_sale_cost=EXTRA_COST, threshold=2,
              fraction="floor(raw/2)", max_delay=MAX_DELAY, lab=report.LAB,
              parent_policy=report.FIRST_DETECTION_POLICY,
              parent_impl=report.FIRST_DETECTION_IMPLEMENTATION)


def money(n):
    amount = Decimal(str(n))*1_000_000
    require(amount.is_finite() and amount > 0 and amount == amount.to_integral_value(), "invalid USDC")
    return int(amount)


def initial():
    return dict(cash=SEED, control_cash=SEED, lot=None, completed=0, partials=0, entered=0,
                missed=0, outages=0, peak=SEED, max_drawdown_pct=0, lost_upside=0,
                locked=None, quoted_count=0, net_extra_costs=0)


def observe_pair(state, control, now, price, *, mark=None):
    """Pure accounting step, except for an injected quote-only callback."""
    state = json.loads(json.dumps(state, allow_nan=False))
    notes = []
    if state["locked"]:
        return state, ["LOCKED"]
    lot = state["lot"]
    if control.get("exit"):
        # Exit has priority even on a simultaneous threshold crossing.
        close = control["exit"]
        if not lot:
            state["locked"] = "UNMATCHED_CONTROL_EXIT"
            return state, [state["locked"]]
        require(close["key"] == lot["key"], "different control lot")
        if close.get("value") is None or close.get("units") != lot["units"]:
            state["locked"] = "CONTROL_EXIT_WITHOUT_BOUND_QUOTE"
            return state, [state["locked"]]
        control_proceeds = money(close["value"])
        proceeds = control_proceeds
        if lot["sold"]:
            proceeds = price(lot["mint"], lot["units"]-lot["sold"])
            if proceeds is None:
                state["locked"] = "UNPRICED_REMAINDER"
                return state, [state["locked"]]
            require(type(proceeds) is int and proceeds > 0, "invalid remainder")
        state["cash"] += proceeds
        state["control_cash"] += control_proceeds
        state["completed"] += 1
        state["lost_upside"] += max(0,control_proceeds-(lot["partial_net"]+proceeds))
        state["lot"] = None
        state["peak"] = max(state["peak"], state["cash"])
        state["max_drawdown_pct"] = max(state["max_drawdown_pct"],100*(1-state["cash"]/state["peak"]))
        notes.append("CONTROL_EXIT")
        lot = None
    if control.get("entry"):
        buy = control["entry"]
        require(not lot and buy["size"] == SIZE and _solana_key(buy["mint"]) and
                type(buy["units"]) is int and buy["units"]>0, "invalid paired entry")
        if min(state["cash"],state["control_cash"]) < SIZE:
            state["missed"] += 1
            state["locked"] = "INSUFFICIENT_PAIRED_CASH"
            return state, notes+[state["locked"]]
        state["cash"] -= SIZE
        state["control_cash"] -= SIZE
        state["entered"] += 1
        lot = dict(buy, sold=0, partial_net=0)
        state["lot"] = lot
        notes.append("MATCHED_ENTRY")
    if lot and not lot["sold"] and not control.get("exit"):
        require(lot["key"] == control.get("key"), "unmatched control")
        if not mark or mark["key"] != lot["key"] or mark["units"] != lot["units"] or not 0 <= now-mark["stamp"] <= MAX_DELAY:
            state["outages"] += 1
            return state,notes+["NO_TIMELY_FULL_MARK"]
        value = money(mark["value"])
        state["quoted_count"] += 1
        units = lot["units"]//2
        if value >= 2*SIZE and units:
            half = price(lot["mint"],units)
            if type(half) is not int or half <= EXTRA_COST:
                return state,notes+["HALF_QUOTE_UNAVAILABLE"]
            lot.update(sold=units, partial_net=half-EXTRA_COST)
            state["partials"] += 1
            state["net_extra_costs"] += EXTRA_COST
            state["cash"] += lot["partial_net"]
            notes.append("HALF_QUOTED")
    return state,notes or ["HOLD" if lot else "FLAT"]


def results(state):
    """Settled comparisons exclude both unmatched observations and open lots."""
    settled = not state["locked"] and not state["lot"] and state["completed"]>0
    return dict(entered=state["entered"], completed=state["completed"], missing=state["missed"],
                uncovered=state["outages"], priced=state["quoted_count"], locked=state["locked"],
                paired_return_pct=100*(state["cash"]/SEED-1) if settled else None,
                control_return_pct=100*(state["control_cash"]/SEED-1) if settled else None,
                max_realized_drawdown_pct=state["max_drawdown_pct"] if settled else None,
                upside_forgone_usd=state["lost_upside"]/1e6 if settled else None)


def lot_key(mint, entered):
    return digest([FIRST,mint,entered])


def control_event(audit, trades):
    require(audit["mode"]=="PAPER_ONLY" and audit["implementation_sha256"]==POLICY["parent_impl"]
            and audit["lab_sha256"]==POLICY["lab"] and audit["policy_sha256"]==POLICY["parent_policy"],
            "unregistered control release")
    pos = audit["state"]["models"][FIRST]["position"]
    action = {"key":lot_key(pos["token_address"],pos["entry_time"]) if pos else None}
    mark = None
    for t in trades:
        require(t["model"] == FIRST and t["action"] in ("BUY","SELL"), "unexpected control event")
        mint = t["token_address"]
        key = lot_key(mint,t["entry_time"])
        if t["action"]=="SELL":
            require("exit" not in action, "duplicate close")
            for_exit = [q for q in audit["liquidation_quotes"] if q["mint"]==mint]
            quoted = (t.get("exit_quote_status")=="EXECUTABLE_JUPITER" and for_exit
                      and for_exit[0]["status"]=="PAPER_QUOTE"
                      and for_exit[0]["value_usdc"]==t.get("exit_value_usdc"))
            action["exit"] = dict(key=key,value=t["exit_value_usdc"] if quoted else None,
                                  units=for_exit[0]["token_raw"] if for_exit else None)
        else:
            require("entry" not in action and action["key"]==key
                    and pos["entry_time"]==t["entry_time"] and money(t["size_usdc"])==SIZE
                    and any(q["mint"]==mint and q["passed"] is True and money(q["size_usdc"])==SIZE
                            for q in audit["entry_quotes"])
                    and any(e["mint"]==mint and e["eligible"] and e["first_detection"] for e in audit["eligibility"]),
                    "entry missing eligibility or quote")
            action["entry"] = dict(key=key,mint=mint,units=pos["entry_token_raw"],size=money(pos["size_usdc"]))
    if pos:
        for q in audit["liquidation_quotes"]:
            if q["mint"]==pos["token_address"] and q["token_raw"]==pos["entry_token_raw"] and q["status"]=="PAPER_QUOTE":
                mark = dict(key=action["key"],units=q["token_raw"],stamp=epoch(q["observed_at_utc"]),value=q["value_usdc"])
    return action,mark


def drive(root, path, *, budget=0, fetch=quote, clock=time.time, sleep=time.sleep):
    """Consume at most one fresh control event and the latest new monitor mark.
    If a material control event was missed, stop rather than trade retrospectively.
    """
    folder = root/"data/paper_research"
    now = clock()
    require(type(budget) is int and 0 <= budget <= 1, "invalid quota")
    with closing(ro(folder/FIRST/"study.sqlite3")) as src, closing(sqlite3.connect(path,timeout=1)) as out:
        stamp,raw,key = src.execute("SELECT stamp,audit,id FROM cycles ORDER BY stamp DESC LIMIT 1").fetchone()
        audit = json.loads(raw)
        trades = [json.loads(t[0]) for t in src.execute(
            "SELECT payload FROM events WHERE cycle=? AND stream='paper_trades.csv' ORDER BY id",(key,))]
        action,mark = control_event(audit,trades)
        out.executescript("""
        CREATE TABLE IF NOT EXISTS policy (id TEXT PRIMARY KEY, version TEXT, started REAL, rule TEXT);
        CREATE TABLE IF NOT EXISTS evaluations (stamp REAL PRIMARY KEY,cycle TEXT,watch INTEGER,state TEXT,evidence TEXT);
        CREATE TABLE IF NOT EXISTS reservations (slot INTEGER PRIMARY KEY,request TEXT);
        """)
        out.execute("BEGIN IMMEDIATE")
        version = digest([POLICY,Path(__file__).read_text(encoding="utf-8")])
        reg = out.execute("SELECT version,started FROM policy WHERE id=?",(ID,)).fetchone()
        if not reg:
            require(not out.execute("SELECT 1 FROM evaluations").fetchone(), "missing enrollment")
            require(not action["key"] and 0<=now-epoch(stamp)<=MAX_DELAY,"need a timely flat baseline")
            out.execute("INSERT INTO policy VALUES(?,?,?,?)",(ID,version,now,json.dumps(POLICY)))
            out.execute("INSERT INTO evaluations VALUES(?,?,?,?,?)",
                        (now,stamp,-1,json.dumps(initial()),json.dumps({"status":"ENROLLED_NO_REPLAY","key":key})))
            out.commit()
            return "ENROLLED_NO_REPLAY"
        require(reg[0]==version,"policy drift")
        last,prior,slot,saved=out.execute("SELECT stamp,cycle,watch,state FROM evaluations ORDER BY stamp DESC LIMIT 1").fetchone()
        state=json.loads(saved)
        require(now>=last and stamp>=prior and epoch(stamp)<=now, "source time reversal")
        require(src.execute("SELECT 1 FROM cycles WHERE stamp=?", (prior,)).fetchone(), "control history missing")
        if state["locked"]:
            return "LOCKED"
        if stamp!=prior and bool(state["lot"]) != bool(action.get("exit") or (action["key"] and not action.get("entry"))):
            state["locked"]="UNMATCHED_INVENTORY"
            out.execute("INSERT INTO evaluations VALUES(?,?,?,?,?)",(now,stamp,slot,json.dumps(state),json.dumps({"status":state["locked"],"key":key})))
            out.commit()
            return "LOCKED"
        if stamp!=prior:
            require(epoch(stamp)>reg[1], "pre-enrollment event")
            omitted=src.execute("SELECT count(*) FROM cycles WHERE stamp>? AND stamp<?",(prior,stamp)).fetchone()[0]
            stale = not 0<=now-epoch(stamp)<=MAX_DELAY
            state["missed"] += omitted + int(stale)
            material = bool(omitted and (state["lot"] or src.execute(
                """SELECT 1 FROM cycles c WHERE stamp>? AND stamp<? AND
                (json_type(audit,?) IS NOT 'null' OR EXISTS
                (SELECT 1 FROM events e WHERE e.cycle=c.id AND stream='paper_trades.csv')) LIMIT 1""",
                (prior,stamp,"$.state.models."+FIRST+".position")).fetchone()))
            if material or stale:
                if material or state["lot"] or action["key"] or trades:
                    state["locked"]="MISSED_CONTROL_EVIDENCE"
                out.execute("INSERT INTO evaluations VALUES(?,?,?,?,?)",(now,stamp,slot,json.dumps(state),json.dumps({"status":"STALE_OR_MISSING","key":key})))
                out.commit()
                return "STALE_OR_MISSING"
        else:
            if not state["lot"] or not action["key"] or state["lot"]["sold"]:
                return "UNCHANGED"
            action={"key":action["key"]}
            mark=None
        latest=slot
        if action["key"] and not action.get("exit"):
            with closing(ro(folder/"position-watch-v1.sqlite3")) as watcher:
                r = watcher.execute("SELECT slot,payload FROM samples WHERE trade=? AND slot>? ORDER BY slot DESC LIMIT 1",
                                    (action["key"],slot)).fetchone()
                if r:
                    latest,value=r[0],json.loads(r[1])
                    if value["status"]=="QUOTED" and epoch(value["received"])>reg[1] and (
                            not mark or mark["stamp"]<epoch(value["received"])):
                        mark=dict(key=action["key"],stamp=epoch(value["received"]),
                                  units=value["position"]["units"],value=value["value_usdc"])
        if stamp==prior and latest==slot:
            return "UNCHANGED"
        quotes=[]
        def leg(mint,units):
            if not budget or quotes:
                return None
            request=dict(mint=mint,units=units,observed_utc=utc(clock()))
            # Persist a unique request reservation before the bounded network call.
            try:
                out.execute("INSERT INTO reservations VALUES(?,?)",(int(now//60),json.dumps(request)))
            except sqlite3.IntegrityError:
                return None
            out.commit()
            out.execute("BEGIN IMMEDIATE")
            require(out.execute("SELECT max(stamp) FROM evaluations").fetchone()[0]==last, "other evaluation")
            sleep(2.1)
            start = clock()
            try:
                q=fetch(mint,units)
                require(0<=clock()-start<=5,"quote expired")
                with closing(ro(folder/FIRST/"study.sqlite3")) as current:
                    require(current.execute("SELECT max(stamp) FROM cycles").fetchone()[0]==stamp,"control moved")
                require(0<=clock()-(epoch(stamp) if action.get("exit") else mark["stamp"])<=MAX_DELAY,
                        "observation expired")
                gross=money(q["value_usdc"])
                request.update(quote=q,received=utc(clock()))
                quotes.append(request)
                return gross
            except (OSError,ValueError,TypeError,OverflowError,KeyError,sqlite3.Error):
                request.update(error="NO_VALID_SIZE_QUOTE")
                quotes.append(request)
                return None
        state,notes=observe_pair(state,action,now,leg,mark=mark)
        evidence=dict(key=key,source_digest=digest(audit),control=action,full_mark=mark,
                      notes=notes,quotes=quotes,host_utc=utc(now))
        out.execute("INSERT INTO evaluations VALUES(?,?,?,?,?)",(now,stamp,latest,json.dumps(state),json.dumps(evidence)))
        out.commit()
        return notes
