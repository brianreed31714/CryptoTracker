"""Offline adapter around the paper lab. No installed hook or quote source."""
from contextvars import ContextVar
from time import time_ns, monotonic_ns
from uuid import uuid4
import json

FIELDS = """token_address momentum_state liquidity price_5m quant_score_raw price_usd
buys_5m sells_5m score_delta volume_5m volume_acceleration buy_sell_ratio_5m
price_1h whale_score_bonus birdeye_smart_bonus token_social_bonus
pair_address mark_status chain base_mint quote_mint source_price_usd price_unit""".split()


_trial_exit = ContextVar("disposable_exit",default=(None,None))


def trial_exit(lookup, model, position):
    """Used only in the disposable lab, before the original callback runs."""
    context = _trial_exit.set((model,position))
    try:
        return lookup(position)
    finally:
        _trial_exit.reset(context)


def position_id(position):
    from analysis.cryp13.fixture_evidence import digest, require
    from math import isfinite
    for key in ("token_address","entry_time"):
        require(type(position[key]) is str and position[key].strip())
    for key in ("size_usdc","entry_price","roundtrip_pct","entry_token_raw"):
        require(type(position[key]) in (float,int) and isfinite(position[key]) and position[key]>0)
    require(type(position["entry_token_raw"]) is int)
    return digest([position[k] for k in ("token_address","entry_time","size_usdc",
                                        "entry_price","entry_token_raw","roundtrip_pct")])


def parent_request(event):
    from analysis.cryp13.fixture_evidence import digest
    field = "early_position" if event["owner"]=="early_breakout" else "regime_position"
    keys = ("cycle","request_sequence","owner",field,"kind","mint","token_raw",
            "input_unit","output_unit","requested_utc_ns","offset_ns")
    if "cycle_row" in event:
        keys += ("cycle_row",)
    return digest([event[k] for k in keys])


def _regime_slot(lab):
    """Each occupied ordinary book before Regime writes one HOLD or SELL."""
    try:
        models = json.loads(lab.STATE_FILE.read_text(encoding="utf-8"))["models"]
        before = []
        for name in lab.MODEL_SPECS:
            if name=="staged_runner":  # Can emit several rows or none.
                return None
            position = models[name]["position"]
            if name=="regime_filtered":
                return (before,position_id(position)) if position else None
            if position:
                before.append(name)
    except (OSError,ValueError,TypeError,KeyError,ArithmeticError):
        return None


def _prefix(lab, rows, before):
    if len(rows)!=len(before):
        return False
    for (path,t),name in zip(rows,before):
        if t["model"]!=name:
            return False
        if path==lab.DECISION_FILE and t["action"] in ("HOLD","HOLD_NO_PRICE"):
            continue
        if path!=lab.TRADE_FILE or t["action"]!="SELL":
            return False
    return True


def _check_regime_row(lab, result, slot, rows, event):
    """Confirm the reserved row by object identity before inspecting proceeds."""
    from analysis.cryp13.fixture_evidence import require
    before,position = slot
    index = event["cycle_row"]
    require(index==len(before) and index<len(rows) and _prefix(lab,rows[:index],before))
    require(event["regime_position"]==position and parent_request(event)==event["request_sha256"])
    path,sale = rows[index]
    require(path==lab.TRADE_FILE)
    def matches(t):
        return t["model"]=="regime_filtered" and t["action"]=="SELL"
    require(matches(sale))
    require(sum(matches(t) for p,t in rows if p==path)==1)
    trades = [t for t in result["trade_events"] if matches(t)]
    require(len(trades)==1 and trades[0] is sale)
    require(position_id(dict(sale,entry_token_raw=event["token_raw"],
                             roundtrip_pct=sale["roundtrip_preflight_pct"]))==position)


def parent_entry(result, owner="regime_filtered"):
    buys = [t for t in result["trade_events"]
            if t["model"]==owner and t["action"]=="BUY"]
    if len(buys)!=1:
        return None
    trade = buys[0]
    position = result["models"][owner].get("position")
    if not position or any(position[k]!=trade[k] for k in (
            "token_address","entry_time","entry_price","size_usdc")):
        return None
    if trade["roundtrip_preflight_pct"]!=position["roundtrip_pct"]:
        return None
    return dict(owner=owner,position=position_id(position),entry_time=position["entry_time"],
                mint=position["token_address"])


def scalar(value):
    if type(value) not in (int, float, str, bool, type(None)):
        raise ValueError
    return value


def select(row, keys):
    return {k: scalar(row[k]) for k in keys if k in row}


def snapshot(row):
    return dict(select(row, FIELDS), ai_confirmation_detail=select(
        row.get("ai_confirmation_detail") or {}, ("assessment", "confidence")))


def legs(check):
    # Do not retain free-form errors or provider metadata.
    if "error" in check or check.get("reasons") != [] or check.get("passed") is not True:
        if "error" in check:
            return dict(passed=False,outcome="callback_error")
        if check.get("passed") is False:
            return dict(passed=False,outcome="integrity_rejected")
        return dict(passed=False,outcome="invalid_receipt")
    return dict(passed=True, reasons=[], worst_roundtrip_pct=scalar(check["worst_roundtrip_pct"]),
                gecko_present=check.get("gecko_price_usd") is not None,
                samples=[select(s, ("token_raw", "reverse_raw", "return_pct"))
                         for s in check["samples"]])


def observe(run, candidates, settings, *, sink=None, at_receipt=None, seal=None, capture_parent=False,
            early_fixture=False, direct_lab=None, **kwargs):
    if sink is None or type(candidates) not in (list, tuple):
        return run(candidates, settings, **kwargs)
    try:
        owner = "early_breakout" if early_fixture else "regime_filtered"
        prefix_name = "early" if early_fixture else "regime"
        field = prefix_name+"_position"
        start = monotonic_ns()
        prior = [row.get('paper_model_scores') for row in candidates]
        events = []
        record = dict(cycle=uuid4().hex, start_utc_ns=time_ns(), events=events,
                      producer_authenticated=False, order_allowed=False,
                      data_quality=select(kwargs.get("data_quality") or {}, ("helius_status","flags")),
                      candidates=[snapshot(c) for c in candidates])
    except Exception:
        return run(candidates, settings, **kwargs)

    def current_scores():
        if len(candidates) != len(prior) or any(
                old is not None and row.get("paper_model_scores") is old
                for old,row in zip(prior,candidates)):
            raise ValueError("Candidate scores were not refreshed")
        return [dict(mint=scalar(row["token_address"]),
                     scores=select(row.get("paper_model_scores", {}),
                                   ("regime_filtered", "whale_luna", "early_breakout")))
                for row in candidates]

    issued = 0
    direct = (direct_lab is not None and run is direct_lab.run_paper_research
              and settings.get("LIVE_TRADING") is False and not early_fixture)
    slot = _regime_slot(direct_lab) if direct else None
    reserved = []

    def wrap(callback, sell):
        def lookup(row, *args):
            nonlocal issued
            issued += 1
            try:
                event = dict(cycle=record["cycle"], kind="sell" if sell else "roundtrip",
                             mint=scalar(row["token_address"]), offset_ns=monotonic_ns()-start,
                             requested_utc_ns=time_ns())
                if sell:
                    event["token_raw"] = int(row.get("entry_token_raw") or 0)
                    model, position = _trial_exit.get()
                    if slot is not None:
                        rows = direct_lab._CYCLE_ROWS.get()
                        if _prefix(direct_lab,rows,slot[0]) and position_id(row)==slot[1]:
                            event["cycle_row"] = len(rows)
                            reserved.append((rows,event))
                    if "cycle_row" in event or (not direct and model==owner and position is row):
                        event[field] = position_id(row)
                        event.update(owner=owner,
                                     request_sequence=issued,input_unit="token_raw",output_unit="USDC")
                        event["request_sha256"] = parent_request(event)
                else:
                    event["size_usdc"] = scalar(args[0])
            except Exception:
                record["invalid"] = True
                return callback(row, *args)
            try:
                result = callback(row, *args)
            except Exception:
                # Preserve a failed Early sell as unavailable. The control still
                # receives the original exception and applies its own policy.
                if early_fixture and sell:
                    event.update(received_utc_ns=time_ns(), end_offset_ns=monotonic_ns()-start,
                                 result=None)
                    events.append(event)
                else:
                    record["invalid"] = True
                raise
            try:
                event.update(received_utc_ns=time_ns(), end_offset_ns=monotonic_ns()-start)
                event["result"] = scalar(result) if sell else legs(result)
                if field in event and position_id(row)!=event[field]:
                    record["invalid"] = True
                events.append(event)
                if at_receipt is not None and not sell:
                    # Only observations already returned by this point are visible.
                    prefix = dict(record, scored=current_scores(), events=list(events),
                                  elapsed_ns=event["end_offset_ns"],
                                  end_utc_ns=event["received_utc_ns"])
                    check = at_receipt(prefix)
                    check["completed_offset_ns"] = monotonic_ns()-start
                    event["at_receipt"] = check
                if seal is not None:
                    seal(event)
            except Exception:
                record["invalid"] = True
            return result
        return lookup

    for key in ("integrity_lookup", "exit_value_lookup"):
        if callable(kwargs.get(key)):
            kwargs[key] = wrap(kwargs[key], key == "exit_value_lookup")
    result = run(candidates, settings, **kwargs)
    try:
        if not record.get("invalid"):
            if reserved:
                (rows,event), = reserved
                _check_regime_row(direct_lab,result,slot,rows,event)
            if capture_parent or direct:
                record[prefix_name+"_entry"] = parent_entry(result,owner)
            if direct:
                record["observer"] = select(result.get("strategy16") or {},
                    ("status","cycles","duplicate","source_identity_sha256","policy_sha256"))
            if any(field in e for e in events):
                record[prefix_name+"_sales"] = [select(t,("entry_time","entry_price","size_usdc",
                    "roundtrip_preflight_pct","token_address","exit_quote_status","exit_value_usdc"))
                    for t in result["trade_events"]
                    if t["model"]==owner and t["action"]=="SELL"]
            record["scored"] = current_scores()
            record["end_utc_ns"] = time_ns()
            record["elapsed_ns"] = monotonic_ns()-start
            sink(json.dumps(record, allow_nan=False, sort_keys=True).encode())
    except Exception:
        # Missing evidence cannot authorize enrollment or affect a control book.
        pass
    return result


def checked_universe(lab, record):
    """Reconcile every captured candidate to the lab's three original scores."""
    from analysis.cryp13.cycle_inputs import controls
    from analysis.cryp13.fixture_evidence import require
    rows = record["candidates"]
    scored = record["scored"]
    require(len(rows) == len(scored) > 0)
    result = {}
    for row, actual in zip(rows, scored):
        mint = row["token_address"]
        require(actual["mint"] == mint and mint not in result)
        _, votes = controls(lab, rows, mint)
        require(all(type(v) in (float, int) for v in actual["scores"].values()))
        require(actual["scores"] == {k:v["score"] for k,v in votes.items()})
        result[mint] = votes
    return result


def local_observation(record, cycle, kind, mint, amount, earliest_ns, latest_ns):
    """Coverage only. Local intervals cannot prove provider time or authenticity."""
    from decimal import Decimal
    from analysis.cryp13.fixture_evidence import require
    require(cycle and record["cycle"] == cycle and mint)
    require(kind in ("roundtrip", "sell"))
    sell = kind == "sell"
    require(type(amount) is (int if sell else Decimal) and amount > 0)
    field = "token_raw" if sell else "size_usdc"
    matches = []
    for e in record["events"]:
        if (e["cycle"], e["kind"], e["mint"]) != (cycle, kind, mint):
            continue
        require(type(e[field]) in ((int,) if sell else (int,float)))
        if Decimal(str(e[field])) == amount:
            matches.append(e)
    require(len(matches) == 1)
    e = matches[0]
    require(0 <= e["offset_ns"] <= e["end_offset_ns"])
    require(max(record["start_utc_ns"], earliest_ns) <= e["requested_utc_ns"]
            <= e["received_utc_ns"] <= min(record["end_utc_ns"], latest_ns))
    if sell:
        from math import isfinite
        require(type(e["result"]) in (int,float) and isfinite(e["result"]) and e["result"] > 0)
    else:
        from analysis.cryp13.cycle_inputs import roundtrip
        roundtrip({f"{mint}|{amount:.8f}":e["result"]}, mint, amount, 0)
    return dict(local_match=True, provider_time_verified=False, order_allowed=False)
