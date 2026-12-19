"""Local coverage. Only the disposable test caller stages synthetic books."""
from collections import Counter
from dataclasses import replace
from decimal import Decimal
import json
from time import time_ns

from analysis.cryp13.cycle_inputs import roundtrip
from analysis.cryp13.fixture_evidence import digest, require
from analysis.cryp13.pilot import identity
from analysis.cryp13.producer_capture import local_observation
from analysis.cryp13.regime_inputs import ARMS, checked_regime


def check_receipt(prefix, settings, ttl, *, lab):
    """Check the current entry callback before the control lab resumes."""
    current = len(prefix["events"])-1
    event = prefix["events"][current]
    require(event["kind"] == "roundtrip")
    # Do not rescore a universe that is already past the observation bound.
    if (prefix["elapsed_ns"] > ttl or
            prefix["end_utc_ns"]-prefix["start_utc_ns"] > ttl):
        return dict(status="stale_snapshot", arms=[], checked_utc_ns=time_ns())
    report = summarize(prefix, settings, ttl,lab=lab)
    checked = report.get("checked_utc_ns")
    if checked is None:
        return dict(status="unavailable", arms=[], checked_utc_ns=time_ns())
    matched = [k for k,item in report["decisions"].items()
               if item["status"] == "matched" and item["timing_index"] == current]
    return dict(status="stale_snapshot" if report["cycle_stale"] else
                "matched" if matched else "unavailable", arms=matched,
                checked_utc_ns=checked)


def summarize(record, settings, ttl, *, lab):
    require(type(ttl) is int and 0 < ttl <= 30_000_000_000)
    require(record["order_allowed"] is False and record["producer_authenticated"] is False)
    start, end = record["start_utc_ns"], record["end_utc_ns"]
    elapsed = record["elapsed_ns"]
    require(0 < start <= end and elapsed >= 0)
    cycle = record["cycle"]
    timings = []
    previous = 0
    for e in record["events"]:
        require(e["cycle"] == cycle and e["kind"] in ("roundtrip", "sell"))
        require(start <= e["requested_utc_ns"] <= e["received_utc_ns"] <= end)
        require(previous <= e["offset_ns"] <= e["end_offset_ns"] <= elapsed)
        previous = e["end_offset_ns"]
        timings.append(dict(kind=e["kind"], mint=e["mint"],
                            amount=e["token_raw" if e["kind"]=="sell" else "size_usdc"],
                            requested_utc_ns=e["requested_utc_ns"], received_utc_ns=e["received_utc_ns"],
                            request_offset_ns=e["offset_ns"], callback_ns=previous-e["offset_ns"],
                            after_callback_ns=elapsed-previous))
        if "at_receipt" in e:
            check = e["at_receipt"]
            completed = check["completed_offset_ns"]
            require(previous <= completed <= elapsed)
            previous = completed
            at = check["checked_utc_ns"]
            require(e["received_utc_ns"] <= at <= end)
            stale = completed > ttl or at-start > ttl
            timings[-1]["at_receipt"] = dict(
                status="stale_snapshot" if stale else check["status"],
                arms=[] if stale else check["arms"], checked_utc_ns=at,
                evaluation_ns=completed-e["end_offset_ns"],
                receipt_age_ns=at-e["received_utc_ns"],
                remaining_control_ns=elapsed-completed)
    # Multiple controls can request the same sized sell during one cycle.
    # Count all receipts, including failures. Never pick one by price or order.
    sell_counts = Counter((t["mint"],t["amount"]) for t in timings if t["kind"]=="sell")
    for timing,event in zip(timings,record["events"]):
        if timing["kind"] != "sell":
            continue
        mint, amount = timing["mint"], timing["amount"]
        if "regime_position" in event:
            timing.update({k:event[k] for k in ("regime_position","request_sequence","owner",
                                                 "input_unit","output_unit","request_sha256")})
            if "cycle_row" in event:
                timing["cycle_row"] = event["cycle_row"]
        count = sell_counts[mint,amount]
        timing["same_size_requests"] = count
        timing["sell_coverage"] = "ambiguous" if count > 1 else "unavailable"
        if count == 1:
            try:
                local_observation(record,cycle,"sell",mint,amount,start,end)
                timing["sell_coverage"] = "unique_local_receipt"
                timing["quoted_usdc"] = event["result"]
            except (ValueError,KeyError,TypeError,ArithmeticError):
                pass
    decisions = {key:dict(status="unavailable",terms_sha256=identity(arm))
                 for key,arm in ARMS.items()}
    report = dict(cycle=cycle, source="paper_lab_local_callbacks", paper_execution_eligible=False,
                  order_allowed=False, producer_authenticated=False, provider_time_verified=False,
                  start_utc_ns=start, end_utc_ns=end, elapsed_ns=elapsed, timings=timings,
                  data_quality=record["data_quality"], decisions=decisions)
    report["freshness_ns"] = ttl
    # Existing producer callbacks aggregate several GETs and may include
    # cached comparison prices. They do not expose per-leg provider times.
    report["timing_scope"] = "local_callback_envelope"
    try:
        regime = checked_regime(lab,record)
        size = Decimal(str(settings.get("NORMAL_TRADE_SIZE_USDC",1.5)))
        require(size.is_finite() and size > 0)
    except (ValueError,KeyError,TypeError,ArithmeticError):
        return report
    ranked = sorted(zip(record["candidates"],record["scored"]),
                    key=lambda pair:pair[1]["scores"]["regime_filtered"], reverse=True)
    base = lab.MODEL_SPECS["regime_filtered"]
    for key, arm in ARMS.items():
        change = arm["definition"]["change"]
        spec = replace(base,threshold=change.get("score_floor",base.threshold))
        for row, actual in ranked:
            score = actual["scores"]["regime_filtered"]
            passed, reasons = lab._model_safety_pass("regime_filtered",row,spec,regime,score)
            if not passed or reasons or row["liquidity"] < change.get("liquidity_usd",0):
                continue
            mint = row["token_address"]
            item = decisions[key]
            item.update(mint=mint, size_usdc=str(size), score=score)
            try:
                offered = [i for i,e in enumerate(record["events"])
                           if e["kind"]=="roundtrip" and e["mint"]==mint]
                matches = [i for i in offered if Decimal(str(record["events"][i]["size_usdc"]))==size]
                if not matches:
                    item["reason"] = "size_mismatch" if offered else "missing_receipt"
                    break
                if len(matches)!=1:
                    item["reason"] = "ambiguous_receipt"
                    break
                i, = matches
                quote = record["events"][i]["result"]
                if type(quote) is dict and quote.get("passed") is False:
                    # Never copy free-form provider failures into coverage.
                    code = quote.get("outcome")
                    item["reason"] = code if code in ("callback_error","integrity_rejected") else "invalid_receipt"
                    break
                local_observation(record,cycle,"roundtrip",mint,size,start,end)
                # local_observation has already reconciled both raw legs at floor zero.
                if quote["worst_roundtrip_pct"] < spec.roundtrip_floor:
                    item["reason"] = "below_model_floor"
                    break
                legs = roundtrip({f"{mint}|{size:.8f}":quote},mint,size,spec.roundtrip_floor)
                expected = (max(1,int(settings.get("EXEC_ROUNDTRIP_SAMPLES",2)))
                            if settings.get("EXECUTION_INTEGRITY_ENABLED",1) else 1)
                if len(quote["samples"]) != expected:
                    item["reason"] = "sample_count_mismatch"
                    break
                timings[i]["roundtrip"] = dict(
                    samples=expected, sample_digest=legs["sample_digest"],
                    input_usdc_raw=legs["input_raw"], worst_token_raw=legs["token_raw"],
                    worst_return_usdc_raw=legs["reverse_raw"],
                    comparison_price="cache_age_unknown" if quote.get("gecko_present") else "absent")
                item.update(status="matched", timing_index=i,
                            roundtrip_cost_pct=100-quote["worst_roundtrip_pct"])
            except (ValueError,KeyError,TypeError,ArithmeticError):
                item["reason"] = "invalid_receipt"
            break
        else:
            decisions[key]["status"] = "no_signal"
    now = time_ns()
    require(now >= end)
    report["checked_utc_ns"] = now
    report["cycle_stale"] = elapsed > ttl or now-start > ttl
    for timing in timings:
        timing["receipt_age_ns"] = now-timing["received_utc_ns"]
    for item in decisions.values():
        if item["status"] == "matched" and report["cycle_stale"]:
            item["status"] = "stale"
    return report


def evidence_scope(binding, traced):
    kind = (binding or {}).get("caller",{}).get("kind")
    if kind=="paper_lab":
        return "scanner_coverage" if traced else "paper_callback_only"
    if kind=="disposable_trial":
        return "disposable_fixture" if traced else "disposable_callback_only"
    return "unbound_diagnostic"


def annotate_receipt_rosters(report):
    """Retrospective scanner diagnostics only. Keep callback and final checks separate."""
    require(report["evidence_scope"] == "scanner_coverage")
    require(report["order_allowed"] is False and report["paper_execution_eligible"] is False)
    scan = report["scan"]
    start, lab_start = scan["started"], report["start_utc_ns"]
    end, checked, ttl = report["end_utc_ns"], scan["checked_ns"], report["freshness_ns"]
    require(all(type(x) is int for x in (start, lab_start, end, checked, ttl)))
    require(0 < start <= lab_start <= end <= checked and 0 < ttl <= 30_000_000_000)
    require(type(scan["complete"]) is bool and type(scan["capped"]) is int and scan["capped"] >= 0)
    require(not scan["complete"] or scan["capped"] == 0)
    require(not scan["complete"] or scan.get("selection_scope") == "selection_consistency_only")
    # Only the enriched trace establishes scanner return before lab start.
    timing = scan["timing"]
    traced = timing is not None and "lab_to_check_ns" in timing
    if traced:
        require(type(timing["lab_to_check_ns"]) is int)
        require(timing["lab_to_check_ns"] == checked - lab_start)
    # Discovery is fixed before the callback. Use its origin, not the
    # final roster_fresh flag which can expire after a timely receipt.
    window = scan.get("request_window")
    gecko = scan.get("selected_diagnostic",{}).get("external",{}).get("gecko")
    current = (type(window) is dict and window.get("discovery_this_scan") is True
               and gecko in ("refreshed","disabled"))
    previous = lab_start
    for item in report["timings"]:
        if "at_receipt" not in item:
            continue
        point = item["at_receipt"]
        at = point["checked_utc_ns"]
        received = item["received_utc_ns"]
        require(item["kind"] == "roundtrip" and type(at) is int and type(received) is int)
        require(previous <= received <= at <= end)
        previous = at
        elapsed = at - start
        status = ("incomplete" if not scan["complete"] else
                  "unverified" if not traced else
                  "cached_discovery" if gecko=="cached" else
                  "unverified" if not current else
                  "stale" if elapsed > ttl else "within_bound")
        # The raw callback match does not guarantee a complete, timely roster.
        matched = status == "within_bound" and point["status"] == "matched"
        point["roster"] = dict(status=status, elapsed_ns=elapsed, within_ttl=elapsed <= ttl,
                               matched_arms=list(point["arms"]) if matched else [],
                               grants_eligibility=False)


def check_write_window(window):
    """Track the last clock sample without extending the original deadline."""
    if window is None:
        return None
    earliest,deadline = window
    now = time_ns()
    require(earliest <= now <= deadline)
    return now,deadline


def append_coverage(db, data, frozen, ttl, *, lab, binding, inputs, receipts, recheck, scan="null"):
    """Return the exact staged row and commit window for disposable trials."""
    require(db.in_transaction)
    db.execute("SAVEPOINT coverage_insert")
    try:
        recheck()
        record = json.loads(data)
        require(digest(record["candidates"]) == inputs)
        require(tuple(map(digest,record["events"])) == receipts)
        report = summarize(record,json.loads(frozen),ttl,lab=lab)
        report["binding"] = binding
        if (binding or {}).get("caller",{}).get("kind")=="paper_lab":
            report["regime_entry"] = record.get("regime_entry")
        report["inputs_sha256"] = inputs
        report["receipt_digests"] = receipts
        db.execute("CREATE TABLE IF NOT EXISTS cryp13_quote_coverage ("
                   "cycle TEXT PRIMARY KEY NOT NULL, payload TEXT NOT NULL)")
        trace = json.loads(scan)
        report["evidence_scope"] = evidence_scope(binding,trace is not None)
        seq = (binding or {}).get("caller",{}).get("floor55_sequence")
        if seq is not None:
            from hashlib import sha256
            from analysis.cryp13.regime_engine import stage_floor55
            require(type(seq) is int and seq>0 and report["evidence_scope"]=="paper_callback_only")
            count,first,last = db.execute("SELECT COUNT(*),MIN(rowid),MAX(rowid) FROM cryp13_quote_coverage").fetchone()
            require(count==seq-1 and (not count or (first,last)==(1,count)))
            prior = None
            if count:
                cycle,payload = db.execute("SELECT cycle,payload FROM cryp13_quote_coverage WHERE rowid=?",
                                           (count,)).fetchone()
                prior = json.loads(payload)
                require(prior["cycle"]==cycle)
            control = sha256(lab.STATE_FILE.read_bytes()).hexdigest()
            if prior:
                require(control!=prior["floor55"]["control_state_sha256"])
            report["floor55"] = stage_floor55(lab,record,json.loads(frozen),report,prior,ttl)
            report["floor55"]["control_state_sha256"] = control
            report["floor55_sha256"] = digest(report["floor55"])
        if trace is not None:
            from analysis.cryp13.scan_evidence import inspect_scan
            last = db.execute("SELECT payload FROM cryp13_quote_coverage ORDER BY rowid DESC LIMIT 1").fetchone()
            prior = json.loads(last[0]) if last else {}
            caller = (binding or {}).get("caller",{})
            disposable = caller.get("kind")=="disposable_trial"
            expected = (dict(binding,caller=dict(caller,sequence=caller["sequence"]-1))
                        if disposable else binding)
            previous = prior.get("scan") if prior.get("binding")==expected else None
            # Only offline diagnostics can request legacy interpretation.
            legacy = report["evidence_scope"] in ("disposable_fixture", "unbound_diagnostic")
            report["scan"] = inspect_scan(trace,record["candidates"],time_ns(),ttl,previous,
                                          lab_start=record["start_utc_ns"],legacy_fixture=legacy)
            if report["evidence_scope"] == "scanner_coverage":
                annotate_receipt_rosters(report)
            if disposable:
                report["scan"]["monotonic_started"] = trace["monotonic_started"]
                from analysis.cryp13.regime_engine import stage_disposable
                report["fixture_trial"] = stage_disposable(lab,record,json.loads(frozen),report,prior,ttl)
                from analysis.cryp13.cycle_guard import trial_receipt
                report["fixture_trial"]["control_effects"] = trial_receipt(lab,caller["sequence"])
                report["fixture_sha256"] = digest(report["fixture_trial"])
        report["cycle_sha256"] = digest([record,binding,json.loads(frozen),ttl,trace])
        payload = json.dumps(report,allow_nan=False)
        db.execute("INSERT INTO cryp13_quote_coverage VALUES (?,?)",(record["cycle"],payload))
        require(db.execute("SELECT payload FROM cryp13_quote_coverage WHERE cycle=?",
                           (record["cycle"],)).fetchall() == [(payload,)])
        recheck()
        window = None
        if "fixture_trial" in report:
            timing = report["scan"]
            window = check_write_window((timing["checked_ns"],timing["started"]+ttl))
        elif "floor55" in report:
            window = check_write_window((report["checked_utc_ns"],record["start_utc_ns"]+ttl))
        db.execute("RELEASE coverage_insert")
        return (window,record["cycle"],payload) if window else None
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK TO coverage_insert")
            db.execute("RELEASE coverage_insert")
        raise
