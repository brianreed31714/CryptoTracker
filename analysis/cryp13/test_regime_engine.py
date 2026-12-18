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

    def test_breadth_thresholds_and_exact_rising(self):
        from regime_engine import breadth_window
        def step(slot,n,d,prior=None,complete=True):
            rows = [dict(token_address=str(i),liquidity=20000,
                         momentum_state="SURGING" if i<n else "FLAT") for i in range(d)]
            rows.append(dict(token_address="excluded",liquidity=19999,momentum_state="SURGING"))
            return breadth_window(dict(cycle=str(slot),candidates=rows),dict(breadth=n/d),
                dict(slot=slot,cycle=str(slot),complete=complete,mints=[r["token_address"] for r in rows]),
                dict(breadth=prior) if prior is not None else None)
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

    def test_fourteen_separate_books_and_no_mixed_history(self):
        from regime_engine import append_fixture_cycle
        from contextlib import closing
        import sqlite3
        with closing(sqlite3.connect(":memory:")) as db:
            def write(slot,mints):
                self.cycle(1)
                sample = dict(cycle=self.record["cycle"],slot=slot,complete=True,mints=mints)
                return append_fixture_cycle(db,self.record,{"NORMAL_TRADE_SIZE_USDC":1},
                                            freshness_ns=60000000000,breadth_sample=sample)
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
            self.cycle(1)
            self.assertRaises(ValueError,append_fixture_cycle,db,self.record,
                              {"NORMAL_TRADE_SIZE_USDC":1},freshness_ns=60000000000)
            self.assertEqual(db.execute("SELECT count(*) FROM cryp13_fixture_regime").fetchone()[0],4)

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
