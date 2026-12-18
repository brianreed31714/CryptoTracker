"""Synthetic simulation only, including the guarded disposable caller."""
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from datetime import datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from time import time_ns
from uuid import uuid4

from analysis.cryp13.fixture_evidence import digest, require
from analysis.cryp13.producer_capture import local_observation
from analysis.cryp13.regime_inputs import ARMS, checked_regime
from analysis.cryp13.pilot import identity
from analysis.cryp13.screen import pilot_rows


BREADTH = {k:v for k,v in pilot_rows().items() if k.startswith((
    "dec13.regime_filtered.breadth_pct.", "dec13.regime_filtered.consecutive_samples.",
    "dec13.regime_filtered.strictly_rising."))}


def breadth_window(record, regime, sample, prior):
    """The source supplies scheduled slots and the expected pre-allocation roster.

    Never count adjacent ledger rows as proof of adjacent scheduled samples.
    """
    slot = sample["slot"]
    require(type(slot) is int and slot >= 0 and sample["cycle"] == record["cycle"])
    expected = sample["mints"]
    require(type(expected) is list and all(type(m) is str and m.strip() for m in expected))
    require(len(expected)==len(set(expected)))
    current = {row["token_address"] for row in record["candidates"]}
    missing,extra = set(expected)-current,current-set(expected)
    usable = [row for row in record["candidates"] if row["liquidity"] >= 20000]
    numerator = sum(row["momentum_state"].upper()=="SURGING" for row in usable)
    denominator = len(usable)
    complete = (sample["complete"] is True and not missing and not extra and denominator>0)
    require(regime["breadth"] == (numerator/denominator if denominator else 0))
    history = []
    if prior is not None:
        previous = prior["breadth"]
        require(previous["slot"] < slot)
        if slot == previous["slot"]+1:
            history = previous["history"][-2:]
    if complete:
        history = history + [[numerator,denominator]]
    else:
        history = []
    gates = {}
    for key,row in BREADTH.items():
        change = row["definition"]["change"]
        count = change.get("consecutive_samples",2 if "strictly_rising" in change else 1)
        if len(history) < count:
            gates[key] = "unavailable"
            continue
        if "strictly_rising" in change:
            (a,b),(c,d) = history[-2:]
            passed = c*b > a*d
        else:
            # Parent RISK_ON floor is 8 percent. Keep the other safety gates.
            floor = change.get("breadth_pct",8)
            passed = all(n*100 >= floor*d for n,d in history[-count:])
        gates[key] = "pass" if passed else "reject"
    return dict(slot=slot,expected_sha256=digest(sorted(expected)),missing=len(missing),
                extra=len(extra),complete=complete,numerator=numerator,denominator=denominator,
                history=history,gates=gates)


def stage_disposable(lab, record, settings, report, previous, ttl):
    """Build a synthetic seven-book result only for the isolated run_trial caller."""
    from types import FunctionType, ModuleType
    binding = report["binding"]
    caller = binding["caller"]
    require(caller["kind"]=="disposable_trial" and binding["mode"]=="PAPER_ONLY")
    require(report["paper_execution_eligible"] is False and report["order_allowed"] is False)
    require(not report["cycle_stale"] and record["start_utc_ns"] >= report["scan"]["started"])
    seq = caller["sequence"]
    prior = None
    if seq == 1:
        require(not previous)
    else:
        require(previous["binding"] == dict(binding,caller=dict(caller,sequence=seq-1)))
        prior = previous["fixture_trial"]
        require(prior["cycle"] == previous["cycle"] and prior["source"]=="synthetic_callbacks")
        require(prior["lab_sha256"]==binding["lab_sha256"])
        require(digest(prior)==previous["fixture_sha256"])
    allowed = {}
    if report["scan"]["roster_fresh"]:
        for key,item in report["decisions"].items():
            if item["status"] != "matched":
                continue
            timing = report["timings"][item["timing_index"]]
            at = timing["at_receipt"]
            if at["status"]=="matched" and key in at["arms"]:
                allowed[key] = item["mint"]

    # Rebind the disposable lab functions to private globals. Never rerun
    # module startup or share the control writer queues with these books.
    require(lab._STRATEGY16_LAB_SOURCE_SHA256 == binding["lab_sha256"])
    trial = ModuleType(lab.__name__)
    vars(trial).update(vars(lab))
    for name,fn in vars(lab).items():
        if type(fn) is FunctionType and fn.__globals__ is vars(lab):
            clone = FunctionType(fn.__code__,vars(trial),fn.__name__,fn.__defaults__,fn.__closure__)
            clone.__kwdefaults__ = fn.__kwdefaults__
            setattr(trial,name,clone)
    trial._pending,trial._written = {},{}
    trial.flush_fixture = lambda: require(not trial._pending)
    result = _cycle(trial,record,settings,prior,ttl,None,allowed)
    result.update(source="synthetic_callbacks",lab_sha256=binding["lab_sha256"],
                  entry_receipts=allowed,states=_states(result))
    return result


def parent_receipt(record, position, now, ttl):
    """Select by owner and exact position before examining any proceeds."""
    from analysis.cryp13.producer_capture import position_id
    tagged = [(i,e) for i,e in enumerate(record["events"]) if "regime_position" in e]
    require(len(tagged)==1)
    index,event = tagged[0]
    require(event["regime_position"]==position_id(position))
    require(len(record["regime_sales"])==1)
    sale = record["regime_sales"][0]
    require(all(sale[k]==position[k] for k in ("entry_time","entry_price","size_usdc","token_address")))
    require(sale["roundtrip_preflight_pct"]==position["roundtrip_pct"])
    local_observation(dict(record,events=[event]),record["cycle"],"sell",
                      position["token_address"],position["entry_token_raw"],now-ttl,now)
    require(sale["exit_quote_status"]=="EXECUTABLE_JUPITER")
    require(sale["exit_value_usdc"]==round(event["result"],8))
    return index, event["result"]


def _states(result):
    states = {}
    for key, model in result["models"].items():
        position = model.get("position")
        states[key] = ("flat" if not position else
                       "pending_exit" if position.get("pending_reason") else "open")
    return states


def simulate_fixture(record, settings, prior, *, freshness_ns, breadth_sample=None):
    path = Path(__file__).resolve().parents[2] / "paper_research_lab_v11_10.py"
    spec = spec_from_file_location("_regime_" + uuid4().hex, path)
    lab = module_from_spec(spec)
    sys.modules[spec.name] = lab
    try:
        spec.loader.exec_module(lab)
        return _cycle(lab, record, settings, prior, freshness_ns, breadth_sample)
    finally:
        sys.modules.pop(spec.name, None)


def _cycle(lab, record, settings, prior, ttl, sample, allowed=None):
    require(type(ttl) is int and ttl > 0)
    require(time_ns()-ttl <= record["start_utc_ns"] <= record["end_utc_ns"] <= time_ns())
    regime = checked_regime(lab,record)
    rows = deepcopy(record["candidates"])
    arms = dict(ARMS)
    require(len(arms)==7 and len(BREADTH)==7)
    if sample is not None:
        arms.update(BREADTH)
    terms = {key:identity(row) for key,row in arms.items()}
    if prior is not None:
        require(prior["terms"] == terms and prior["end_utc_ns"] < record["start_utc_ns"])
        require(set(prior["models"]) == set(terms) and prior["cycle"] != record["cycle"])
    state = dict(models=deepcopy(prior["models"]) if prior is not None else {})
    events = []
    base = lab.MODEL_SPECS["regime_filtered"]
    breadth = breadth_window(record,regime,sample,prior) if sample is not None else None
    changes = {k:v["definition"]["change"] for k,v in arms.items()}
    lab.MODEL_SPECS = {k:replace(base, threshold=v.get("score_floor",base.threshold))
                       for k,v in changes.items()}
    safety, close, flag = lab._model_safety_pass, lab._close_position, lab._bool_env

    def gate(name, row, spec, regime, score):
        ok, why = safety("regime_filtered",row,spec,regime,score)
        if allowed is not None and allowed.get(name) != row["token_address"]:
            return False, list(why)+["unverified_entry_receipt"]
        if breadth is not None and not breadth["complete"]:
            return False, list(why)+["incomplete_universe"]
        if name in BREADTH and breadth["gates"][name] != "pass":
            return False, list(why)+["breadth_"+breadth["gates"][name]]
        if not row["liquidity"] >= changes[name].get("liquidity_usd",0) or row["price_usd"] <= 0:
            return False, list(why)+["pilot_liquidity_or_price"]
        return ok, why

    def observed(kind, mint, size):
        now = time_ns()
        local_observation(record,record["cycle"],kind,mint,size,now-ttl,now)
        field = "token_raw" if kind == "sell" else "size_usdc"
        return next(e["result"] for e in record["events"] if e["cycle"] == record["cycle"]
                    and e["kind"] == kind and e["mint"] == mint and Decimal(str(e[field])) == size)

    def exit_lookup(position):
        if allowed is None:
            return observed("sell",position["token_address"],position["entry_token_raw"])
        index, value = parent_receipt(record,position,time_ns(),ttl)
        position["parent_sell_index"] = index
        return value

    def remember(position, reason, now):
        position.setdefault("pending_reason",reason)
        position.setdefault("pending_since",now.isoformat())
        position["last_exit_attempt"] = now.isoformat()

    def settle(name, model, position, price, reason, now, **kw):
        if kw["exit_quote_status"] != "EXECUTABLE_JUPITER":
            remember(position,reason,now)
            return
        require(position["size_usdc"] > 0 and kw["exit_value_usdc"] > 0)
        # The parent computes realized P&L from the sized sell alone. Missing
        # mark-derived fields must stay unavailable in the pilot ledger.
        close(name,model,position,float("nan") if price is None else price,
              position.get("pending_reason",reason),now,**kw)
        file, trade = events[-1]
        require(file == lab.TRADE_FILE.name and trade["action"] == "SELL" and trade["model"] == name)
        if price is None:
            trade.update(exit_price=None,raw_return_pct=None,estimated_cost_pct=None)
        trade["pending_since"] = position.get("pending_since")
        trade["expiry"] = position.get("expiry")
        if allowed is not None:
            index = position["parent_sell_index"]
            trade["parent_sell_index"] = index
            trade["parent_position_sha256"] = record["events"][index]["regime_position"]
            trade["parent_receipt_sha256"] = digest(record["events"][index])

    manage = lab._manage_position
    def manage_pending(name, model, spec, candidates, price_lookup, exit_lookup, now):
        p = model.get("position")
        if not p:
            return
        entered = datetime.fromisoformat(p["entry_time"])
        require(now >= entered)
        expiry = entered + timedelta(minutes=spec.max_hold_minutes)
        p["expiry"] = expiry.isoformat()
        price, _ = lab._current_price(p,candidates,None)
        if not p.get("pending_reason") and (price > 0 or now < expiry):
            return manage(name,model,spec,candidates,price_lookup,exit_lookup,now)
        remember(p,"MAX_HOLD",now)
        try:
            value = exit_lookup(p)
        except (ValueError,KeyError,TypeError,ArithmeticError):
            return
        settle(name,model,p,price if price > 0 else None,p["pending_reason"],now,
               exit_value_usdc=value,exit_quote_status="EXECUTABLE_JUPITER")

    lab._load_state = lambda equity: state
    lab._save_state = lambda state: None
    lab._append_csv = lambda path,row: events.append((path.name,deepcopy(row)))
    lab._bool_env = lambda key,default: False if key=="PAPER_SHADOW_EXPERIMENTS_ENABLED" else flag(key,default)
    lab._add_shadow_positions = lab._manage_shadow_positions = lambda *a,**kw: None
    lab._model_safety_pass = gate
    lab._close_position = settle
    lab._manage_position = manage_pending
    result = lab._run_paper_research(rows,settings,data_quality=record["data_quality"],
        integrity_lookup=lambda row,size: observed("roundtrip",row["token_address"],Decimal(str(size))),
        exit_value_lookup=exit_lookup)
    require(set(result.get("models",{})) == set(terms))
    require(time_ns()-record["start_utc_ns"] <= ttl)
    return dict(models=result["models"],terms=terms,events=events,breadth=breadth,
                cycle=record["cycle"],end_utc_ns=record["end_utc_ns"])


def append_fixture_cycle(db, record, settings, *, freshness_ns, breadth_sample=None):
    """Caller owns a dedicated pilot SQLite connection. Commit rows and state together."""
    import json
    require(not db.in_transaction)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("CREATE TABLE IF NOT EXISTS cryp13_fixture_regime ("
                   "seq INTEGER PRIMARY KEY, cycle TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)")
        last = db.execute("SELECT payload FROM cryp13_fixture_regime ORDER BY seq DESC LIMIT 1").fetchone()
        result = simulate_fixture(record, settings, json.loads(last[0]) if last else None,
                          freshness_ns=freshness_ns,breadth_sample=breadth_sample)
        result["states"] = _states(result)
        result["source"] = "synthetic_callbacks"
        result["start_utc_ns"] = record["start_utc_ns"]
        result["quotes"] = record["events"]
        db.execute("INSERT INTO cryp13_fixture_regime(cycle,payload) VALUES (?,?)",
                   (result["cycle"],json.dumps(result,allow_nan=False)))
        db.commit()
        return result
    except BaseException:
        db.rollback()
        raise
