"""Run the existing paper lab against one captured cycle, without control writes."""
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from datetime import datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from time import time_ns
from uuid import uuid4

from analysis.cryp13.fixture_evidence import require
from analysis.cryp13.producer_capture import local_observation
from analysis.cryp13.regime_inputs import ARMS
from analysis.cryp13.pilot import identity


def evaluate(record, settings, prior, *, freshness_ns):
    path = Path(__file__).resolve().parents[2] / "paper_research_lab_v11_10.py"
    spec = spec_from_file_location("_regime_" + uuid4().hex, path)
    lab = module_from_spec(spec)
    sys.modules[spec.name] = lab
    try:
        spec.loader.exec_module(lab)
        return _cycle(lab, record, settings, prior, freshness_ns)
    finally:
        sys.modules.pop(spec.name, None)


def _cycle(lab, record, settings, prior, ttl):
    require(type(ttl) is int and ttl > 0)
    require(time_ns()-ttl <= record["start_utc_ns"] <= record["end_utc_ns"] <= time_ns())
    # Regime does not depend on AI or whale enrichment. Compare every
    # Regime score directly, retaining the stricter three-vote consensus gate.
    from analysis.cryp13.cycle_inputs import measures
    universe = record["candidates"]
    require(len(universe) == len(record["scored"]) > 0)
    regime = lab._regime(universe)
    seen = set()
    for row, actual in zip(universe,record["scored"]):
        mint = row["token_address"]
        require(type(mint) is str and mint and mint not in seen and actual["mint"] == mint)
        seen.add(mint)
        require(type(row["momentum_state"]) is str and row["momentum_state"].strip())
        measures(row, ("price_usd","liquidity","price_5m","price_1h","quant_score_raw",
                       "score_delta","volume_acceleration","buy_sell_ratio_5m",
                       "buys_5m","sells_5m","volume_5m"))
        measures(actual["scores"], ("regime_filtered",))
        require(actual["scores"]["regime_filtered"] == lab._model_score(
            row,lab.MODEL_SPECS["regime_filtered"],regime))
    rows = deepcopy(record["candidates"])
    terms = {key:identity(row) for key,row in ARMS.items()}
    require(len(terms) == 7)
    if prior is not None:
        require(prior["terms"] == terms and prior["end_utc_ns"] < record["start_utc_ns"])
        require(set(prior["models"]) == set(terms) and prior["cycle"] != record["cycle"])
    state = dict(models=deepcopy(prior["models"]) if prior is not None else {})
    events = []
    base = lab.MODEL_SPECS["regime_filtered"]
    changes = {k:v["definition"]["change"] for k,v in ARMS.items()}
    lab.MODEL_SPECS = {k:replace(base, threshold=v.get("score_floor",base.threshold))
                       for k,v in changes.items()}
    safety, close, flag = lab._model_safety_pass, lab._close_position, lab._bool_env

    def gate(name, row, spec, regime, score):
        ok, why = safety("regime_filtered",row,spec,regime,score)
        if not row["liquidity"] >= changes[name].get("liquidity_usd",0) or row["price_usd"] <= 0:
            return False, list(why)+["pilot_liquidity_or_price"]
        return ok, why

    def observed(kind, mint, size):
        now = time_ns()
        local_observation(record,record["cycle"],kind,mint,size,now-ttl,now)
        field = "token_raw" if kind == "sell" else "size_usdc"
        return next(e["result"] for e in record["events"] if e["cycle"] == record["cycle"]
                    and e["kind"] == kind and e["mint"] == mint and Decimal(str(e[field])) == size)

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
    result = lab._run_paper_research(rows,settings,
        integrity_lookup=lambda row,size: observed("roundtrip",row["token_address"],Decimal(str(size))),
        exit_value_lookup=lambda p: observed("sell",p["token_address"],p["entry_token_raw"]))
    require(set(result.get("models",{})) == set(terms))
    require(time_ns()-record["start_utc_ns"] <= ttl)
    return dict(models=result["models"],terms=terms,events=events,
                cycle=record["cycle"],end_utc_ns=record["end_utc_ns"])


def append_cycle(db, record, settings, *, freshness_ns):
    """Caller owns a dedicated pilot SQLite connection. Commit rows and state together."""
    import json
    require(not db.in_transaction)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("CREATE TABLE IF NOT EXISTS cryp13_regime ("
                   "seq INTEGER PRIMARY KEY, cycle TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)")
        last = db.execute("SELECT payload FROM cryp13_regime ORDER BY seq DESC LIMIT 1").fetchone()
        result = evaluate(record, settings, json.loads(last[0]) if last else None,
                          freshness_ns=freshness_ns)
        result["states"] = {}
        for key, model in result["models"].items():
            position = model.get("position")
            result["states"][key] = ("flat" if not position else
                                     "pending_exit" if position.get("pending_reason") else "open")
        result["source"] = "paper_lab_local_callbacks"
        result["start_utc_ns"] = record["start_utc_ns"]
        result["quotes"] = record["events"]
        db.execute("INSERT INTO cryp13_regime(cycle,payload) VALUES (?,?)",
                   (result["cycle"],json.dumps(result,allow_nan=False)))
        db.commit()
        return result
    except BaseException:
        db.rollback()
        raise
