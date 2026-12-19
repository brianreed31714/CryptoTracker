import unittest
import json
from copy import deepcopy
from unittest.mock import patch
import test_cycle_inputs as base
from producer_capture import observe
from regime_engine import simulate_fixture


class Engine(unittest.TestCase):
    def setUp(self):
        self.f = base.Inputs()
        self.f.setUp()

    def cycle(self,price,prior=None,sell=False,ttl=60000000000,missing=False,raw=100):
        out = []
        row = dict(self.f.c,price_usd=price)
        if missing:
            row['token_address'] = 'other'
        def run(rows,settings,**kw):
            lab = base.lab
            row["paper_model_scores"] = {n:lab._model_score(row,s,lab._regime(rows))
                                         for n,s in lab.MODEL_SPECS.items()}
            if prior is None:
                kw["integrity_lookup"](row,1)
            if sell:
                kw["exit_value_lookup"](dict(self.f.c,entry_token_raw=raw))
        observe(run,[row],{},sink=out.append,integrity_lookup=lambda *_:next(iter(self.f.cache.values())),
                exit_value_lookup=lambda _:0.93)
        self.record = json.loads(out[0])
        with patch("pathlib.Path.write_text",side_effect=AssertionError):
            return simulate_fixture(json.loads(out[0]),{"NORMAL_TRADE_SIZE_USDC":1},prior,freshness_ns=ttl)

    def test_owner_is_required_before_price_and_control_readback(self):
        from analysis.cryp13.producer_capture import position_id, parent_request
        from analysis.cryp13.regime_engine import parent_receipt
        position = dict(token_address="fixture",entry_time="2026-01-01T12:00:00",
                        entry_price=1.0,size_usdc=1.0,entry_token_raw=100,roundtrip_pct=99.0)
        position["parent_link"] = dict(owner="regime_filtered",entry_time=position["entry_time"],
                    pilot=position_id(position),position=position_id(position),cycle="previous")
        event = dict(kind="sell",cycle="cycle",mint="fixture",token_raw=100,
                     owner="regime_filtered",input_unit="token_raw",output_unit="USDC",request_sequence=2,
                     offset_ns=10,end_offset_ns=15,requested_utc_ns=105,received_utc_ns=110,
                     regime_position=position_id(position),result=0.92)
        event["request_sha256"] = parent_request(event)
        other = {k:v for k,v in event.items() if k!="regime_position"}
        sale = dict(entry_time=position["entry_time"],token_address="fixture",entry_price=1.0,
                    size_usdc=1.0,roundtrip_preflight_pct=99.0,exit_quote_status="EXECUTABLE_JUPITER",
                    exit_value_usdc=0.92)
        data = dict(cycle="cycle",start_utc_ns=100,end_utc_ns=115,
                    events=[dict(other,result=0.98),event,dict(other,result=0.85)],regime_sales=[sale])
        self.assertEqual(parent_receipt(data,position,120,30),(1,0.92))
        for events in ([other],[event,event],[event,dict(event,result=None)],
                       [dict(event,token_raw=101)],[dict(event,cycle="other")],
                       [dict(event,mint="other")],[dict(event,result=0.97)]):
            self.assertRaises(ValueError,parent_receipt,dict(data,events=events),position,120,30)
        for changes in (dict(owner="whale_luna"),dict(request_sequence=1),dict(output_unit="raw"),
                        dict(input_unit="USDC"),dict(regime_position="another"),dict(cycle="old"),
                        dict(token_raw=101),dict(mint="other"),dict(result=None),dict(result=0.97)):
            modified = dict(event,**changes)
            modified["request_sha256"] = parent_request(modified)
            self.assertRaises(ValueError,parent_receipt,dict(data,events=[other,modified]),position,120,30)
        self.assertRaises(ValueError,parent_receipt,dict(data,cycle="next"),position,120,30)
        self.assertRaises(ValueError,parent_receipt,data,dict(position,parent_link=None),120,30)
        self.assertRaises(ValueError,parent_receipt,dict(data,events=[other,dict(event,requested_utc_ns=106)]),
                          position,120,30)
        for sales in ([],[sale,sale],[dict(sale,exit_quote_status="MARK_FALLBACK")],
                      [dict(sale,entry_time="2026-01-01T11:00:00")]):
            self.assertRaises(ValueError,parent_receipt,dict(data,regime_sales=sales),position,120,30)
        self.assertRaises(ValueError,parent_receipt,data,dict(position,entry_price=2.0),120,30)
        self.assertRaises(ValueError,parent_receipt,data,position,150,30)

    def test_private_model_state_and_rejected_closure(self):
        from analysis.cryp13.regime_engine import _trial_lab
        lab = base.lab
        original = deepcopy(lab.MODEL_SPECS)
        clone = _trial_lab(lab)
        clone.MODEL_SPECS.clear()
        clone.STRATEGY_DESCRIPTIONS.clear()
        clone._CYCLE_ROWS.set(["test"])
        self.assertEqual(lab.MODEL_SPECS,original)
        self.assertTrue(lab.STRATEGY_DESCRIPTIONS)
        self.assertIsNone(lab._CYCLE_ROWS.get())
        self.assertIsNot(clone._add_shadow_positions.__kwdefaults__,lab._add_shadow_positions.__kwdefaults__)
        from types import FunctionType
        flag = []
        def captured():
            return flag
        fn = FunctionType(captured.__code__,vars(lab),closure=captured.__closure__)
        with patch.object(lab,"_clip",fn):
            self.assertRaises(ValueError,_trial_lab,lab)

    def test_injected_control_fallback_stops_trial_before_lookup(self):
        from unittest.mock import Mock
        import regime_engine
        first = self.cycle(1)
        untouched = deepcopy(first)
        callback = Mock(side_effect=AssertionError("fallback reached"))
        original = regime_engine._cycle
        def inject(lab,*args,**kwargs):
            run = lab._run_paper_research
            def changed(*a,**kw):
                kw["price_lookup"] = callback
                return run(*a,**kw)
            lab._run_paper_research = changed
            return original(lab,*args,**kwargs)
        with patch.object(regime_engine,"_cycle",side_effect=inject):
            self.assertRaises(ValueError,self.cycle,1,first,missing=True)
        callback.assert_not_called()
        self.assertEqual(first,untouched)

    def test_control_isolation(self):
        original = deepcopy(base.lab.MODEL_SPECS)
        key = "dec13.regime_filtered.score_floor.1"
        first = self.cycle(1)
        self.assertEqual(len(first["models"]),7)
        self.assertEqual(first["models"][key]["position"]["entry_token_raw"],100)
        self.assertIsNone(first["models"]["dec13.regime_filtered.liquidity_usd.3"]["position"])
        waiting = self.cycle(0.90,first)
        self.assertTrue(waiting["models"][key]["position"]["pending_reason"])
        self.assertEqual(waiting["models"][key]["completed"],0)
        final = self.cycle(1.02,waiting,True)
        self.assertEqual(final["models"][key]["completed"],1)
        self.assertAlmostEqual(final["models"][key]["realized_pnl"],-0.07)
        self.assertEqual(original,base.lab.MODEL_SPECS)
        self.assertNotIn("pending_reason",first["models"][key]["position"])

    def test_stale(self):
        self.assertRaises(ValueError,self.cycle,1,ttl=1)

    def breadth_sample(self, record, slot, *, session=1, attempt=None, scanner="a"*64,
                       interval=1_000_000_000, shift=0):
        from analysis.cryp13.coverage_binding import discovery_roster, selection_record
        from analysis.cryp13.fixture_evidence import digest
        from analysis.cryp13.scan_evidence import DEX_FEEDS, external_policy
        selected = [r["token_address"] for r in record["candidates"]]
        start = record["start_utc_ns"] - 1000
        trace = dict(session=session, attempt=slot if attempt is None else attempt,
                     cycle=record["cycle"], started=start, scheduled_ns=start-10+shift,
                     interval_ns=interval, active=len(selected), selected=selected,
                     enriched_sha256=digest(record["candidates"]),
                     discovery=discovery_roster(selected, ()),
                     dex_feeds=[[key, len(selected) if not i else 0] for i,key in enumerate(DEX_FEEDS)],
                     external=dict(whale="empty", gecko="refreshed", cache="c"*64,
                                   policy=external_policy({})),
                     outcomes=[dict(address=m, mint=m, status="candidate", base_matches=True,
                                    expected_filter=True, requested=start+i*2, received=start+i*2+1)
                               for i,m in enumerate(selected)])
        trace["selection"] = selection_record(trace, selected, selected, 100, scanner,
                                              [(1,1,1)]*len(selected))
        return dict(cycle=record["cycle"], slot=slot, complete=True, mints=selected[:], scan=trace)

    def breadth_step(self, slot, n, d, prior=None, complete=True, *, adjust=None,
                     edit_prior=None, age=1200, **changes):
        from regime_engine import breadth_window
        from analysis.cryp13.fixture_evidence import digest
        rows = [dict(token_address=str(i),liquidity=20000,
                     momentum_state="SURGING" if i<n else "FLAT") for i in range(d)]
        rows.append(dict(token_address="excluded",liquidity=19999,momentum_state="SURGING"))
        start = slot*1_000_000_000
        record = dict(cycle=str(slot), candidates=rows, start_utc_ns=start,
                      end_utc_ns=start+100, elapsed_ns=100)
        sample = self.breadth_sample(record, slot, **changes)
        sample["complete"] = complete
        if adjust:
            adjust(sample)
        state = None if prior is None else dict(breadth=prior, cycle=str(prior["slot"]),
            end_utc_ns=prior["slot"]*1_000_000_000+100, breadth_sha256=digest(prior))
        if edit_prior:
            edit_prior(state)
        with patch("regime_engine.time_ns", return_value=start-1000+age):
            return breadth_window(record, dict(breadth=n/d), sample, state)

    def test_cached_discovery_holds_seven_entries_and_preserves_independent_exits(self):
        from analysis.cryp13.coverage_binding import selection_record
        from analysis.cryp13.fixture_evidence import digest
        from analysis.cryp13.producer_capture import parent_request, position_id
        from analysis.cryp13.quote_coverage import check_receipt, summarize
        from analysis.cryp13.regime_engine import stage_disposable
        from analysis.cryp13.scan_evidence import inspect_scan
        from time import time_ns
        # Isolated book input only. The disposable adapter rejects scanner proofs.
        lab = base.lab
        control = deepcopy(lab.MODEL_SPECS)
        settings = {"NORMAL_TRADE_SIZE_USDC":1}
        ttl = 30_000_000_000
        previous = {}
        for seq,price in enumerate((1.0,0.90,1.0),1):
            reference = self.cycle(price,sell=seq==2)
            record = self.record
            record["regime_entry"] = None
            if seq==1:
                position = next(m["position"] for m in reference["models"].values() if m["position"])
                parent = position_id(position)
                record["regime_entry"] = dict(owner="regime_filtered",position=parent,mint="fixture",
                                               entry_time=position["entry_time"])
            elif seq==2:
                sell = record["events"][1]
                sell.update(owner="regime_filtered",regime_position=parent,request_sequence=2,
                            input_unit="token_raw",output_unit="USDC")
                sell["request_sha256"] = parent_request(sell)
                record["regime_sales"] = [dict(entry_time=position["entry_time"],entry_price=1.0,
                    token_address="fixture",size_usdc=1.0,roundtrip_preflight_pct=99.0,
                    exit_quote_status="EXECUTABLE_JUPITER",exit_value_usdc=sell["result"])]
            entry = record["events"][0]
            with patch("analysis.cryp13.quote_coverage.time_ns",return_value=entry["received_utc_ns"]):
                prefix = dict(record, events=[entry], end_utc_ns=entry["received_utc_ns"],
                              elapsed_ns=entry["end_offset_ns"])
                receipt = check_receipt(prefix,settings,ttl,lab=lab)
            self.assertEqual(receipt["status"],"matched")
            entry["at_receipt"] = dict(receipt,completed_offset_ns=entry["end_offset_ns"])
            report = summarize(record,settings,ttl,lab=lab)
            report["binding"] = dict(mode="PAPER_ONLY",lab_sha256=lab._STRATEGY16_LAB_SOURCE_SHA256,
                                     caller=dict(kind="disposable_trial",sequence=seq))
            trace = self.breadth_sample(record,seq)["scan"]
            if seq==1:
                origin = trace["started"]
            else:
                trace["external"].update(gecko="cached",age=(trace["started"]-origin)/1_000_000_000)
                trace["selection"] = selection_record(trace,["fixture"],["fixture"],100,"a"*64,[(1,1,1)])
            scan = inspect_scan(trace,record["candidates"],time_ns(),ttl,previous.get("scan"),
                                lab_start=record["start_utc_ns"])
            report["scan"] = scan
            self.assertTrue(scan["complete"])
            self.assertEqual(scan["roster_fresh"],seq==1)
            before = deepcopy((record,report,previous))
            if seq==1:
                entry = record["regime_entry"]
                for change in (dict(owner="early_breakout"),dict(mint="other")):
                    other = dict(record,regime_entry=dict(entry,**change))
                    skipped = stage_disposable(lab,other,settings,report,previous,ttl)
                    self.assertEqual(skipped["entry_receipts"],{})
                    self.assertEqual(set(skipped["states"].values()),{"flat"})
                    self.assertEqual(list(skipped["entry_coverage"].values()).count("different_parent_buy"),6)
                broken = dict(record,regime_entry=dict(entry,position="0"*64))
                self.assertRaises(ValueError,stage_disposable,lab,broken,settings,report,previous,ttl)
            result = stage_disposable(lab,record,settings,report,previous,ttl)
            self.assertEqual((record,report,previous),before)
            self.assertEqual(lab.MODEL_SPECS,control)
            self.assertFalse(report["order_allowed"] or report["paper_execution_eligible"])
            self.assertEqual(len(result["models"]),7)
            actions = [e["action"] for _,e in result["events"] if e.get("action") in ("BUY","SELL")]
            if seq==1:
                self.assertEqual(actions,["BUY"]*6)
            else:
                self.assertEqual(result["entry_receipts"],{})
                self.assertEqual(actions,["SELL"]*6 if seq==2 else [])
                self.assertEqual(set(result["states"].values()),{"flat"})
            previous = dict(report,fixture_trial=result,fixture_sha256=digest(result))

    def test_breadth_thresholds_and_exact_rising(self):
        step = self.breadth_step
        first = step(10,2,25)
        root = "dec13.regime_filtered."
        self.assertEqual([first["gates"][root+"breadth_pct."+str(i)] for i in range(1,5)],
                         ["pass","reject","reject","reject"])
        flat = step(11,4,50,first)
        rising = step(12,3,25,flat)
        key = root+"strictly_rising.1"
        self.assertEqual([s["gates"][key] for s in (first,flat,rising)],
                         ["unavailable","reject","pass"])
        self.assertEqual(rising["gates"][root+"consecutive_samples.2"],"pass")
        gap = step(14,5,25,rising)
        self.assertEqual(gap["gates"][key],"unavailable")
        self.assertEqual(gap["gates"][root+"consecutive_samples.1"],"unavailable")
        self.assertEqual(gap["gates"][root+"breadth_pct.4"],"pass")
        bad = step(15,6,25,gap,False)
        self.assertFalse(bad["history"])
        self.assertEqual(set(bad["gates"].values()),{"unavailable"})
        self.assertRaises(ValueError,step,15,6,25,bad)

    def test_breadth_continuity_requires_the_same_scanner_and_schedule(self):
        step = self.breadth_step
        one = step(10,2,25)
        two = step(11,3,25,one)
        self.assertEqual(len(step(12,4,25,two)["history"]), 3)
        for changes in (dict(session=2), dict(session=2,attempt=1), dict(attempt=13),
                        dict(attempt=11), dict(scanner="b"*64), dict(shift=1),
                        dict(interval=2_000_000_000)):
            with self.subTest(changes=changes):
                current = step(12,4,25,two,**changes)
                self.assertEqual(current["history"], [[4,25]])
                self.assertEqual(list(current["gates"].values()).count("unavailable"), 3)
        new = step(12,4,25,two,session=2,attempt=1)
        self.assertEqual(step(13,5,25,new,session=2,attempt=2)["history"], [[4,25],[5,25]])

    def test_breadth_rejects_unbound_or_incomplete_scan_evidence(self):
        first = self.breadth_step(10,2,25)
        for adjust in (lambda s:s.pop("scan"), lambda s:s["scan"].update(invalid=True),
                       lambda s:s["scan"].update(cycle="other"),
                       lambda s:s["scan"].update(enriched_sha256="0"*64),
                       lambda s:s["scan"].pop("selection"),
                       lambda s:s["scan"]["outcomes"].pop(),
                       lambda s:s["scan"].update(scan_returned=11_000_000_001)):
            with self.subTest(adjust=adjust):
                current = self.breadth_step(11,3,25,first,adjust=adjust)
                self.assertFalse(current["complete"])
                self.assertFalse(current["history"])
                self.assertEqual(set(current["gates"].values()), {"unavailable"})

    def test_breadth_rejects_discovery_rewritten_after_selection(self):
        from analysis.cryp13.coverage_binding import selection_record
        first = self.breadth_step(10,2,25)

        def rewrite(sample):
            trace = sample["scan"]
            selected = trace["selected"]
            if field == "cache":
                trace["external"].update(gecko="cached",age=1)
            elif field == "feed":
                trace["dex_feeds"][1][1] = None
            else:
                trace["external"]["whale"] = "missing"
            trace["selection"] = selection_record(trace, selected, selected, 100,
                                                   "a"*64, [(1,1,1)]*len(selected))
            # Restore plausible values without changing the original proof.
            trace["external"].update(gecko="refreshed",whale="empty")
            trace["external"].pop("age",None)
            trace["dex_feeds"][1][1] = 0

        for field in ("cache","feed","whale"):
            with self.subTest(field=field):
                result = self.breadth_step(11,3,25,first,adjust=rewrite)
                self.assertFalse(result["complete"])
                self.assertFalse(result["history"])
                self.assertEqual(set(result["gates"].values()), {"unavailable"})

    def test_breadth_clock_and_persisted_history(self):
        step = self.breadth_step
        ttl = 30_000_000_000
        self.assertTrue(step(10,2,25,age=ttl)["complete"])
        self.assertFalse(step(10,2,25,age=ttl+1)["complete"])
        first = step(10,2,25)
        for edit in (lambda p:p.pop("breadth_sha256"), lambda p:p.update(cycle="other"),
                     lambda p:p.update(end_utc_ns=11_000_000_000),
                     lambda p:p["breadth"]["history"].append([5,25])):
            current = step(11,3,25,deepcopy(first),edit_prior=edit)
            self.assertEqual(current["history"], [[3,25]])
        second = step(11,3,25,first)
        self.assertFalse(second["scan"]["prospective_confirmation_allowed"])
        second["history"][0][0] = 0
        self.assertEqual(first["history"], [[2,25]])

    def test_fourteen_separate_books_and_no_mixed_history(self):
        from regime_engine import append_fixture_cycle
        from contextlib import closing
        from itertools import count
        from time import time_ns
        import sqlite3
        origin = time_ns()-10_000_000_000
        with closing(sqlite3.connect(":memory:")) as db:
            def write(slot,mints,exit_only=False):
                clock = count(origin+slot*1_000_000_000)
                with patch("producer_capture.time_ns", side_effect=clock.__next__):
                    self.cycle(0.90 if exit_only else 1, sell=exit_only)
                sample = self.breadth_sample(self.record, slot)
                sample["mints"] = mints
                if exit_only:
                    del sample["scan"]
                return append_fixture_cycle(db,self.record,{"NORMAL_TRADE_SIZE_USDC":1},
                                            freshness_ns=30_000_000_000,breadth_sample=sample)
            first = write(1,["fixture","missing"])
            self.assertEqual(first["breadth"]["missing"],1)
            self.assertEqual(len(first["states"]),14)
            key = "dec13.regime_filtered."
            self.assertEqual(set(first["states"].values()),{"flat"})
            self.assertEqual(first["states"][key+"breadth_pct.1"],"flat")
            for i in (2,3,4):
                state = write(i,["fixture"])
                self.assertEqual(state["states"][key+"score_floor.1"],"open")
                self.assertEqual(state["states"][key+"breadth_pct.1"],"open")
                self.assertEqual(state["states"][key+"consecutive_samples.1"],
                                 "open" if i>=3 else "flat")
                self.assertEqual(state["states"][key+"consecutive_samples.2"],
                                 "open" if i>=4 else "flat")
                self.assertEqual(state["states"][key+"strictly_rising.1"],"flat")
            closed = write(5, ["fixture"], exit_only=True)
            self.assertFalse(closed["breadth"]["complete"])
            self.assertEqual(closed["models"][key+"consecutive_samples.2"]["completed"],1)
            self.assertEqual(set(closed["states"].values()), {"flat"})
            self.cycle(1)
            self.assertRaises(ValueError,append_fixture_cycle,db,self.record,
                              {"NORMAL_TRADE_SIZE_USDC":1},freshness_ns=60000000000)
            self.assertEqual(db.execute("SELECT count(*) FROM cryp13_fixture_regime").fetchone()[0],5)

    def test_restart_and_replay(self):
        import sqlite3
        from regime_engine import append_fixture_cycle
        self.cycle(1)
        db = sqlite3.connect(":memory:")
        def write():
            return append_fixture_cycle(db,self.record,{"NORMAL_TRADE_SIZE_USDC":1},freshness_ns=60000000000)
        try:
            first = write()
            self.assertRaises(ValueError,write)
            self.cycle(0.90,first)
            second = write()
            self.assertEqual(db.execute("SELECT count(*) FROM cryp13_fixture_regime").fetchone()[0],2)
            self.assertTrue(any((v["position"] or {}).get("pending_reason")
                                for v in second["models"].values()))
        finally:
            db.close()

    def test_nullable_absent_mark_uses_only_sized_sale(self):
        from datetime import datetime, timedelta
        import regime_engine
        key = "dec13.regime_filtered.score_floor.1"
        first = self.cycle(1)
        pos = first["models"][key]["position"]
        pos["entry_time"] = (datetime.now()-timedelta(minutes=46)).isoformat()
        original = regime_engine._cycle
        def nullable(lab,*args,**kwargs):
            current = lab._current_price
            def mark(position,candidates,lookup):
                self.assertIsNone(lookup)
                if position["token_address"] not in candidates:
                    return None,None
                return current(position,candidates,lookup)
            lab._current_price = mark
            return original(lab,*args,**kwargs)
        for model in first["models"].values():
            if model.get("position"):
                model["position"]["entry_time"] = pos["entry_time"]
        with patch.object(regime_engine,"_cycle",side_effect=nullable):
            pending = self.cycle(1,first,missing=True)
            self.assertEqual(pending["models"][key]["position"]["pending_reason"],"MAX_HOLD")
            wrong = self.cycle(1,pending,True,missing=True,raw=101)
            self.assertEqual(wrong["models"][key]["completed"],0)
            final = self.cycle(1,wrong,True,missing=True)
        self.assertAlmostEqual(final["models"][key]["realized_pnl"],-0.07)
        sale, = [t for _,t in final["events"] if t.get("model")==key and t.get("action")=="SELL"]
        for field in ("exit_price","raw_return_pct","estimated_cost_pct"):
            self.assertIsNone(sale[field])
        json.dumps(final,allow_nan=False)

    def test_rejected_present_mark_cannot_open_a_pilot(self):
        import regime_engine
        original = regime_engine._cycle
        def reject(lab,*args,**kwargs):
            lab._current_price = lambda *_:(None,None)
            return original(lab,*args,**kwargs)
        with patch.object(regime_engine,"_cycle",side_effect=reject):
            self.assertRaises(ValueError,self.cycle,1)

    def test_absent_mint_expiry(self):
        from datetime import datetime, timedelta
        key = "dec13.regime_filtered.score_floor.1"
        first = self.cycle(1)
        hold = self.cycle(1,first,missing=True)
        pos = hold["models"][key]["position"]
        self.assertNotIn("pending_reason",pos)
        pos["entry_time"] = (datetime.now()-timedelta(minutes=46)).isoformat()
        due = self.cycle(1,hold,missing=True)
        pending = due["models"][key]["position"]
        self.assertEqual(pending["pending_reason"],"MAX_HOLD")
        self.assertLess(pending["expiry"],pending["pending_since"])
        wrong = self.cycle(1,due,True,missing=True,raw=101)
        self.assertEqual(wrong["models"][key]["completed"],0)
        self.assertEqual(wrong["models"][key]["position"]["pending_since"],pending["pending_since"])
        final = self.cycle(1,wrong,True,missing=True)
        self.assertEqual(final["models"][key]["completed"],1)
        self.assertAlmostEqual(final["models"][key]["realized_pnl"],-0.07)
        json.dumps(final,allow_nan=False)
        sales = [e for _,e in final["events"] if e.get("model")==key and e.get("action")=="SELL"]
        self.assertEqual(len(sales),1)
        self.assertEqual(sales[0]["pending_since"],pending["pending_since"])
        self.assertEqual(sales[0]["reason"],"MAX_HOLD")
        for field in ("exit_price","raw_return_pct","estimated_cost_pct"):
            self.assertIsNone(sales[0][field])
