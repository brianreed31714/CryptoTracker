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
from analysis.cryp13.pilot import identity, pilot_terms
from analysis.cryp13.screen import pilot_rows


BREADTH = {k:v for k,v in pilot_rows().items() if k.startswith((
    "dec13.regime_filtered.breadth_pct.", "dec13.regime_filtered.consecutive_samples.",
    "dec13.regime_filtered.strictly_rising."))}


def _scheduled_scan(record, trace, ttl):
    """Validate one offline scan before sharing its schedule across fixture gates."""
    from analysis.cryp13.scan_evidence import inspect_scan
    require("invalid" not in record)
    start = record["start_utc_ns"]
    checked = time_ns()
    require(trace["cycle"]==record["cycle"] and trace["started"]<=start)
    require(start<=record["end_utc_ns"]<=checked and 0<=record["elapsed_ns"]<=ttl)
    require(trace["enriched_sha256"]==digest(record["candidates"]))
    require(all(o.get("received",start+1)<=start for o in trace["outcomes"]))
    interval,due = trace["interval_ns"],trace["scheduled_ns"]
    require(type(interval) is int and interval>0 and type(due) is int)
    require(trace["session"] <= due <= trace["started"] < due+interval)
    scan = inspect_scan(trace,record["candidates"],checked,ttl,None,lab_start=start)
    require(scan["roster_fresh"] and scan["selection_scope"]=="selection_consistency_only")
    return dict(cycle=record["cycle"],session=scan["session"],attempt=scan["attempt"],
                selection_scope=scan["selection_scope"],prospective_confirmation_allowed=False,
                continuity_sha256=scan["continuity_sha256"],started=scan["started"],
                scheduled_ns=due,interval_ns=interval,trace_sha256=scan["trace_sha256"])


def _adjacent_scans(previous, current):
    # Scheduling jitter must neither shift the grid nor hide a skipped slot.
    return (all(previous.get(k)==current[k] for k in
                ("session","selection_scope","continuity_sha256","interval_ns"))
            and previous.get("prospective_confirmation_allowed") is False
            and previous["attempt"]+1==current["attempt"]
            and previous["started"]<current["started"]
            and previous["scheduled_ns"]+current["interval_ns"]==current["scheduled_ns"])


def breadth_window(record, regime, sample, prior, *, ttl=30_000_000_000):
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
    try:
        checkpoint = _scheduled_scan(record, sample["scan"], ttl)
    except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):
        # Incomplete optional evidence blocks entries without suppressing exits.
        checkpoint = None
    complete = (checkpoint is not None and sample.get("complete") is True and
                not missing and not extra and denominator>0)
    require(regime["breadth"] == (numerator/denominator if denominator else 0))
    history = []
    if prior is not None:
        previous = prior["breadth"]
        require(previous["slot"] < slot)
        if (complete and slot == previous["slot"]+1 and previous.get("complete") is True
                and previous.get("scan") and prior.get("breadth_sha256")==digest(previous)):
            last = previous["scan"]
            if (last["cycle"]==prior["cycle"] and prior["end_utc_ns"]<=checkpoint["started"]
                    and _adjacent_scans(last,checkpoint)):
                history = deepcopy(previous["history"][-2:])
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
    return dict(slot=slot,scan=checkpoint,expected_sha256=digest(sorted(expected)),missing=len(missing),
                extra=len(extra),complete=complete,numerator=numerator,denominator=denominator,
                history=history,gates=gates)


def _trial_lab(lab):
    """Copy lab-owned state. Imported libraries and classes remain process-local."""
    from contextvars import ContextVar
    from types import FunctionType, ModuleType
    trial = ModuleType(lab.__name__)
    for name,value in vars(lab).items():
        if name in ("_pending","_written","_CYCLE_ROWS","__builtins__"):
            continue
        if type(value) is FunctionType and value.__globals__ is vars(lab):
            require(value.__closure__ is None)
            clone = FunctionType(value.__code__,vars(trial),value.__name__,deepcopy(value.__defaults__))
            clone.__kwdefaults__ = deepcopy(value.__kwdefaults__)
            value = clone
        elif type(value) in (dict,list,tuple,set,bytearray):
            value = deepcopy(value)
        setattr(trial,name,value)
    trial._CYCLE_ROWS = ContextVar("trial_cycle_rows",default=None)
    trial._pending,trial._written = {},{}
    trial.flush_fixture = lambda: require(not trial._pending)
    return trial


FLOOR55 = "dec13.regime_filtered.score_floor.1"


def _paired_regime_entries(report, entry, *, floor_only=False):
    """A shared quote is not a Regime BUY. Never adopt an earlier position."""
    allowed, coverage = {}, {}
    for key,item in report["decisions"].items():
        if floor_only and key!=FLOOR55:
            continue
        if item["status"] != "matched":
            coverage[key] = item["status"]
            continue
        at = report["timings"][item["timing_index"]]["at_receipt"]
        if ((not floor_only and not report["scan"]["roster_fresh"]) or
                at["status"]!="matched" or key not in at["arms"]):
            coverage[key] = "unavailable"
        elif entry is None:
            coverage[key] = "no_parent_buy"
        elif entry["owner"]!="regime_filtered" or entry["mint"]!=item["mint"]:
            coverage[key] = "different_parent_buy"
        else:
            coverage[key] = "parent_buy"
            allowed[key] = item["mint"]
    return allowed,coverage


def stage_floor55(lab, record, settings, report, previous, ttl):
    """Replay one control-equivalent arm from direct callbacks, with no runtime credit."""
    binding = report["binding"]
    caller = binding["caller"]
    seq = caller["floor55_sequence"]
    require(caller["kind"]=="paper_lab" and binding["mode"]=="PAPER_ONLY")
    require(report["evidence_scope"]=="paper_callback_only" and not report["cycle_stale"])
    require(report["paper_execution_eligible"] is False and report["order_allowed"] is False)
    require(0 < ttl <= 30_000_000_000 and report["freshness_ns"]==ttl)
    require(lab._STRATEGY16_LAB_SOURCE_SHA256==binding["lab_sha256"])
    require(ARMS[FLOOR55]["definition"]["change"]=={"score_floor":55})
    base = lab.MODEL_SPECS["regime_filtered"]
    require(base.threshold==55 and base.requires_risk_on)
    prior = None
    if seq==1:
        require(previous is None)
    else:
        require(previous["binding"]==dict(binding,caller=dict(caller,floor55_sequence=seq-1)))
        require(previous["evidence_scope"]==report["evidence_scope"])
        prior = previous["floor55"]
        require(prior["cycle"]==previous["cycle"] and digest(prior)==previous["floor55_sha256"])
        require(prior["sequence"]==seq-1 and prior["source"]=="direct_callback_replay")
    # The control lab catches observer failures and can still return a sale.
    # The callback count alone cannot distinguish a failed post-commit return.
    observer = record["observer"]
    if observer=={"status":"FIXTURE"}:
        require(prior is None or prior["observer"]==observer)
    else:
        require(observer["status"]=="PAPER_STUDY_COLLECTING" and observer["duplicate"] is False)
        require(type(observer["cycles"]) is int and observer["cycles"]>0)
        require(observer["source_identity_sha256"] and observer["policy_sha256"])
        if prior:
            require(observer==dict(prior["observer"],cycles=prior["observer"]["cycles"]+1))
    entry = record["regime_entry"]
    allowed,coverage = _paired_regime_entries(report,entry,floor_only=True)
    result = _cycle(_trial_lab(lab),record,settings,prior,ttl,None,allowed,floor_only=True)
    _link_entries(lab,result,record,entry,"regime_filtered")
    position = result["models"][FLOOR55].get("position")
    if position:
        require(position.get("parent_link"))
    result.update(source="direct_callback_replay",sequence=seq,entry_coverage=coverage,observer=observer,
                  states=_states(result),order_allowed=False,paper_execution_eligible=False)
    return result


def stage_disposable(lab, record, settings, report, previous, ttl):
    """Build a synthetic seven-book result only for the isolated run_trial caller."""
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
    entry = record["regime_entry"]
    allowed,coverage = _paired_regime_entries(report,entry)

    # Rebind the disposable lab functions to private globals. Never rerun
    # module startup or share the control writer queues with these books.
    require(lab._STRATEGY16_LAB_SOURCE_SHA256 == binding["lab_sha256"])
    trial = _trial_lab(lab)
    result = _cycle(trial,record,settings,prior,ttl,None,allowed)
    _link_entries(lab,result,record,entry,"regime_filtered")
    # The mint only selects a candidate. Require the full sized position link
    # before persisting any open book, including after a reload.
    for model in result["models"].values():
        if model.get("position"):
            require(model["position"].get("parent_link"))
    result.update(source="synthetic_callbacks",lab_sha256=binding["lab_sha256"],
                  entry_receipts=allowed,entry_coverage=coverage,states=_states(result))
    return result


def _link_entries(lab,result,record,entry,owner):
    # Only a BUY from this very cycle can establish a link. Do not adopt a
    # different control position later, even if its mint and size are identical.
    from analysis.cryp13.producer_capture import position_id
    if entry is not None and entry["owner"]==owner:
        for path,trade in result["events"]:
            if path!=lab.TRADE_FILE.name or trade.get("action")!="BUY":
                continue
            p = result["models"][trade["model"]]["position"]
            if position_id(dict(p,entry_time=entry["entry_time"]))==entry["position"]:
                p["parent_link"] = dict(entry,cycle=record["cycle"],pilot=position_id(p))


def parent_receipt(record, position, now, ttl, *, owner="regime_filtered"):
    """Select by owner and exact position before examining any proceeds."""
    from analysis.cryp13.producer_capture import position_id, parent_request
    require(owner in ("early_breakout","regime_filtered"))
    prefix = "early" if owner=="early_breakout" else "regime"
    field = prefix+"_position"
    link = position.get("parent_link")
    require(link and link["owner"]==owner and link["pilot"]==position_id(position))
    require(link["cycle"] and link["cycle"]!=record["cycle"])
    tagged = [(i,e) for i,e in enumerate(record["events"]) if field in e]
    require(len(tagged)==1)
    index,event = tagged[0]
    require(event["owner"]==link["owner"] and event[field]==link["position"])
    require(position_id(dict(position,entry_time=link["entry_time"]))==link["position"])
    require(type(event["request_sequence"]) is int and event["request_sequence"]==index+1)
    require(event["input_unit"]=="token_raw" and event["output_unit"]=="USDC")
    require(event["request_sha256"]==parent_request(event))
    sales = record[prefix+"_sales"]
    require(len(sales)==1)
    sale = sales[0]
    require(sale["entry_time"]==link["entry_time"])
    require(all(sale[k]==position[k] for k in ("entry_price","size_usdc","token_address")))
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


def _early_exits(arms, spec):
    """Keep the requested values visible. Only control-equivalent exits are simulated."""
    exits = {}
    for key,row in arms.items():
        change = row["definition"]["change"]
        if not ({"stop_loss_pct","max_hold_minutes"} & change.keys()):
            continue
        terms = pilot_terms(row)
        require(-terms["stop"]==spec.stop_pct and terms["hold"]==spec.max_hold_minutes)
        label = ("capped_control_equivalent" if terms["capped_control_equivalent"]
                 else "control_equivalent")
        exits[key] = dict(requested=dict(change),stop_pct=spec.stop_pct,
                          max_hold_minutes=spec.max_hold_minutes,label=label)
    require(len(exits)==6)
    return exits


CONFIRM = "dec13.early_breakout.confirmations.1"


def _confirmation(lab,record,prior,ranked,regime,ttl):
    """Consecutive scheduled pre-allocation signals, never consecutive file rows."""
    trace = record.get("early_scan")
    if trace is None:
        return None,None
    try:
        current = _scheduled_scan(record,trace,ttl)
        owner = "early_breakout"
        spec = lab.MODEL_SPECS[owner]
        qualified = []
        for row,score in ranked:
            safe,why = lab._model_safety_pass(owner,row,spec,regime,score)
            if safe and not why and row["price_usd"]>0:
                qualified.append(row["token_address"])
        current["qualified"] = sorted(qualified)
        previous = prior.get("confirmation") if prior else None
        if not previous or not _adjacent_scans(previous,current):
            return current,None
        require(previous["cycle"]==prior["cycle"] and prior["end_utc_ns"]<=current["started"])
        require(digest(previous)==prior["confirmation_sha256"])
        return current,set(previous["qualified"])
    except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):
        # Losing optional confirmation evidence cannot prevent a required exit.
        return None,None


def simulate_early_fixture(lab, record, settings, prior, *, freshness_ns, include_confirmation=False):
    """Offline only. Follow a new Early entry, never a previously held position."""
    from analysis.cryp13.cycle_inputs import measures
    require(settings.get("LIVE_TRADING") is False and record["order_allowed"] is False)
    require(type(freshness_ns) is int and 0 < freshness_ns <= 30_000_000_000)
    entry = record["early_entry"]
    owner = "early_breakout"
    arms = {k:v for k,v in pilot_rows().items() if k.startswith((
        "dec13.early_breakout.score_floor.","dec13.early_breakout.risk_on_only.",
        "dec13.early_breakout.stop_loss_pct.","dec13.early_breakout.max_hold_minutes."))}
    require(len(arms)==10 and type(include_confirmation) is bool)
    if include_confirmation:
        arms[CONFIRM] = pilot_rows()[CONFIRM]
        require(arms[CONFIRM]["definition"]["change"]=={"confirmations":2})
    regime = checked_regime(lab,record)
    spec = lab.MODEL_SPECS[owner]
    require(spec.size_key=="EARLY" and spec.roundtrip_floor==99 and spec.threshold==62)
    require(spec.stop_pct==-4 and spec.max_hold_minutes==30)
    exits = _early_exits(arms,spec)
    if prior is not None:
        require(prior.get("exit_terms")==exits)
    ranked = []
    for row,actual in zip(record["candidates"],record["scored"]):
        measures(actual["scores"],(owner,))
        require(actual["scores"][owner]==lab._model_score(row,spec,regime))
        ranked.append((row,actual["scores"][owner]))
    ranked.sort(key=lambda pair:pair[1],reverse=True)
    confirmation,previous = None,None
    if include_confirmation:
        confirmation,previous = _confirmation(lab,record,prior,ranked,regime,freshness_ns)
    # Measure the participation constraint before applying it. A safety pass
    # without a matching parent BUY is not an executable opportunity.
    allowed, coverage = {}, {}
    for key,arm in arms.items():
        if prior and prior["models"][key].get("position"):
            coverage[key] = "held_at_cycle_start"
            continue
        if key==CONFIRM and previous is None:
            coverage[key] = "confirmation_unavailable"
            continue
        effective = _variant_spec(spec,arm["definition"]["change"])
        for row,score in ranked:
            safe,why = lab._model_safety_pass(owner,row,effective,regime,score)
            if not safe or why or row["price_usd"]<=0:
                continue
            if key==CONFIRM and row["token_address"] not in previous:
                continue
            if entry is None:
                coverage[key] = "no_parent_buy"
            elif entry["owner"]!=owner or entry["mint"]!=row["token_address"]:
                coverage[key] = "different_parent_buy"
            else:
                allowed[key] = entry["mint"]
                coverage[key] = "parent_buy"
            break
        else:
            coverage[key] = "no_signal"
    result = _cycle(_trial_lab(lab),record,settings,prior,freshness_ns,None,allowed,early=arms)
    if confirmation is not None and time_ns()-confirmation["started"]>freshness_ns:
        # Do not persist a late signal for the next attempt or credit a late BUY.
        require(not any(t.get("model")==CONFIRM and t.get("action")=="BUY"
                        for _,t in result["events"]))
        confirmation = None
    _link_entries(lab,result,record,entry,owner)
    for key,model in result["models"].items():
        if model.get("position") and not (prior and prior["models"][key].get("position")):
            require("parent_link" in model["position"])
    if include_confirmation:
        result.update(confirmation=confirmation,confirmation_sha256=digest(confirmation))
    result.update(source="synthetic_callbacks",states=_states(result),order_allowed=False,
                  exit_terms=exits,entry_coverage=coverage,
                  paper_execution_eligible=False)
    return result


def _variant_spec(base, change):
    return replace(base,threshold=change.get("score_floor",base.threshold),
                   requires_risk_on=base.requires_risk_on or change.get("risk_on_only",False))


def _cycle(lab, record, settings, prior, ttl, sample, allowed=None, *, early=None, floor_only=False):
    require(type(ttl) is int and ttl > 0)
    require(time_ns()-ttl <= record["start_utc_ns"] <= record["end_utc_ns"] <= time_ns())
    regime = checked_regime(lab,record)
    rows = deepcopy(record["candidates"])
    arms = dict(ARMS)
    require(len(arms)==7 and len(BREADTH)==7)
    if floor_only:
        require(sample is None and early is None and allowed is not None)
        arms = {FLOOR55:arms[FLOOR55]}
    if sample is not None:
        arms.update(BREADTH)
    owner = "regime_filtered"
    if early is not None:
        require(sample is None and allowed is not None)
        arms, owner = early, "early_breakout"
    terms = {key:identity(row) for key,row in arms.items()}
    if prior is not None:
        require(prior["terms"] == terms and prior["end_utc_ns"] < record["start_utc_ns"])
        require(set(prior["models"]) == set(terms) and prior["cycle"] != record["cycle"])
    state = dict(models=deepcopy(prior["models"]) if prior is not None else {})
    events = []
    base = lab.MODEL_SPECS[owner]
    breadth = breadth_window(record,regime,sample,prior,ttl=ttl) if sample is not None else None
    changes = {k:v["definition"]["change"] for k,v in arms.items()}
    lab.MODEL_SPECS = {k:_variant_spec(base,v) for k,v in changes.items()}
    safety, close, flag = lab._model_safety_pass, lab._close_position, lab._bool_env

    def gate(name, row, spec, regime, score):
        ok, why = safety(owner,row,spec,regime,score)
        if early is not None and prior and prior["models"][name].get("position"):
            return False, list(why)+["held_at_cycle_start"]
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
        value = next(e["result"] for e in record["events"] if e["cycle"] == record["cycle"]
                     and e["kind"] == kind and e["mint"] == mint and Decimal(str(e[field])) == size)
        if early is not None:
            expected = settings.get("EXEC_ROUNDTRIP_SAMPLES",2)
            require(settings.get("EXECUTION_INTEGRITY_ENABLED",True) in (True,1))
            require(type(expected) is int and expected > 0 and len(value["samples"])==expected)
        return value

    def exit_lookup(position):
        if allowed is None:
            return observed("sell",position["token_address"],position["entry_token_raw"])
        index, value = parent_receipt(record,position,time_ns(),ttl,owner=owner)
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
            trade["parent_link"] = position["parent_link"]
            field = "early_position" if early is not None else "regime_position"
            trade["parent_position_sha256"] = record["events"][index][field]
            trade["parent_receipt_sha256"] = digest(record["events"][index])

    # Only the private lab is rebound. An original-book indicative fallback
    # must never be inherited by a pilot, even when its mint disappears.
    current_price = lab._current_price
    def candidate_only(position, candidates, price_lookup):
        require(price_lookup is None)
        return current_price(position,candidates,None)

    # A present but rejected mark must never enter via the raw score path.
    from analysis.cryp13.scan_evidence import check_indicative
    by_mint = {row["token_address"]:row for row in rows}
    for mint,row in by_mint.items():
        check_indicative(row)
        price,candidate = candidate_only({"token_address":mint},by_mint,None)
        require(candidate is row and type(price) in (int,float) and price==row["price_usd"] and price>0)

    lab._current_price = candidate_only
    manage = lab._manage_position
    def manage_pending(name, model, spec, candidates, price_lookup, exit_lookup, now):
        require(price_lookup is None)
        p = model.get("position")
        if not p:
            return
        entered = datetime.fromisoformat(p["entry_time"])
        require(now >= entered)
        expiry = entered + timedelta(minutes=spec.max_hold_minutes)
        p["expiry"] = expiry.isoformat()
        price, _ = lab._current_price(p,candidates,None)
        # The original lab uses zero for a missing mint. A nullable lab uses None.
        marked = price is not None and price > 0
        require(marked == (p["token_address"] in candidates))
        if not p.get("pending_reason") and (marked or now < expiry):
            return manage(name,model,spec,candidates,None,exit_lookup,now)
        remember(p,"MAX_HOLD",now)
        try:
            value = exit_lookup(p)
        except (ValueError,KeyError,TypeError,ArithmeticError):
            return
        settle(name,model,p,price if marked else None,p["pending_reason"],now,
               exit_value_usdc=value,exit_quote_status="EXECUTABLE_JUPITER")

    lab._load_state = lambda equity: state
    lab._save_state = lambda state: None
    lab._append_csv = lambda path,row: events.append((path.name,deepcopy(row)))
    lab._bool_env = lambda key,default: False if key=="PAPER_SHADOW_EXPERIMENTS_ENABLED" else flag(key,default)
    lab._add_shadow_positions = lab._manage_shadow_positions = lambda *a,**kw: None
    lab._model_safety_pass = gate
    lab._close_position = settle
    lab._manage_position = manage_pending
    result = lab._run_paper_research(rows,settings,price_lookup=None,data_quality=record["data_quality"],
        integrity_lookup=lambda row,size: observed("roundtrip",row["token_address"],Decimal(str(size))),
        exit_value_lookup=exit_lookup)
    require(set(result.get("models",{})) == set(terms))
    require(time_ns()-record["start_utc_ns"] <= ttl)
    output = dict(models=result["models"],terms=terms,events=events,breadth=breadth,
                  cycle=record["cycle"],end_utc_ns=record["end_utc_ns"])
    if breadth is not None:
        output["breadth_sha256"] = digest(breadth)
    return output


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
