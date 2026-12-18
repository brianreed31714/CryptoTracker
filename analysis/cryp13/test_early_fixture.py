"""Offline Early books using the existing lab, synthetic quotes and no sender."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_cycle_parity import base, isolated
from analysis.cryp13.producer_capture import observe, parent_request, trial_exit
from analysis.cryp13.regime_engine import simulate_early_fixture


SETTINGS = dict(NORMAL_TRADE_SIZE_USDC=1, EARLY_ACCEL_TRADE_SIZE_USDC=0.75, LIVE_TRADING=False)
TTL = 30_000_000_000


class EarlyFixture(unittest.TestCase):
    def setUp(self):
        fixture = base.Inputs()
        fixture.setUp()
        self.fixture = fixture

    def cycles(self, *, capture=True, fault=None, neutral=False, delta=65):
        history, calls, records = [], [], []
        with TemporaryDirectory() as tmp, isolated(Path(tmp).resolve(),False) as lab:
            class Clock(datetime):
                @classmethod
                def now(cls,tz=None):
                    return stamp if tz is None else stamp.replace(tzinfo=timezone.utc).astimezone(tz)

            lab.datetime = Clock
            original = lab._manage_position

            def manage(name, model, spec, candidates, price_lookup, exit_lookup, now):
                tagged = partial(trial_exit,exit_lookup,name) if capture else exit_lookup
                return original(name,model,spec,candidates,price_lookup,tagged,now)

            def integrity(row,size):
                calls.append((step,"entry",row["token_address"],size))
                if size==1:
                    return deepcopy(next(iter(self.fixture.cache.values())))
                self.assertEqual(size,0.75)
                low = 742499 if fault=="below" else 742500
                pct = low/750000*100
                return dict(passed=True,reasons=[],worst_roundtrip_pct=pct,
                            samples=[dict(token_raw=76,reverse_raw=750000,return_pct=100.),
                                     dict(token_raw=75,reverse_raw=low,return_pct=pct)])

            def sell(position):
                raw = position["entry_token_raw"]
                calls.append((step,"exit",position["token_address"],raw))
                if raw==75 and step==2:
                    if fault=="empty":
                        return None
                    if fault=="timeout":
                        raise TimeoutError("fixture")
                return 0.68 if raw==75 else 0.91

            if capture:
                lab._manage_position = manage
            for step,price in enumerate((1.,1.01,0.91,0.82)):
                stamp = datetime(2026,1,1,12)+timedelta(minutes=step*2)
                row = dict(self.fixture.c,price_usd=price,score_delta=delta)
                if delta < 65:
                    row["volume_acceleration"] = 3
                rows = [row]
                if neutral:
                    rows.extend(dict(row,token_address="flat"+str(i),momentum_state="FLAT")
                                for i in range(14))
                kw = dict(integrity_lookup=integrity,exit_value_lookup=sell,
                          data_quality={"helius_status":"AVAILABLE","flags":""})
                if capture:
                    result = observe(lab.run_paper_research,rows,SETTINGS,sink=records.append,
                                     early_fixture=True,capture_parent=True,**kw)
                else:
                    result = lab.run_paper_research(rows,SETTINGS,**kw)
                history.append(deepcopy(result))
            self.assertEqual(len(records),4 if capture else 0)
            return (history,calls),list(map(json.loads,records))

    def replay(self,record,prior=None):
        value = simulate_early_fixture(base.lab,record,SETTINGS,prior,freshness_ns=TTL)
        self.assertFalse(value["order_allowed"])
        self.assertFalse(value["paper_execution_eligible"])
        self.assertEqual(len(value["models"]),4)
        return json.loads(json.dumps(value,allow_nan=False))

    def test_parent_liquidation_no_extra_callbacks_or_same_cycle_reentry(self):
        baseline,_ = self.cycles(capture=False)
        observed,records = self.cycles()
        self.assertEqual(observed,baseline)
        first,second,stop,_ = records
        before = self.replay(first)
        self.assertEqual(set(before["states"].values()),{"open"})
        for m in before["models"].values():
            p = m["position"]
            self.assertEqual((p["size_usdc"],p["entry_token_raw"],p["roundtrip_pct"]),(0.75,75,99))
        prior = self.replay(second,before)
        closed = self.replay(stop,prior)
        self.assertEqual(set(closed["states"].values()),{"flat"})
        sales = [t for _,t in closed["events"] if t.get("action")=="SELL"]
        self.assertEqual(len(sales),4)
        self.assertEqual(len({sale["parent_sell_index"] for sale in sales}),1)
        self.assertTrue(all(t["exit_value_usdc"]==0.68 for t in sales))
        self.assertTrue(all(m["completed"]==1 for m in closed["models"].values()))
        self.assertTrue(observed[0][2]["models"]["early_breakout"]["position"])
        self.assertEqual(set(prior["states"].values()),{"open"})

    def test_empty_and_exception_remain_pending_across_parent_replacement(self):
        for fault in ("empty","timeout"):
            baseline,_ = self.cycles(capture=False,fault=fault)
            observed,records = self.cycles(fault=fault)
            self.assertEqual(observed,baseline)
            result = None
            for step,record in enumerate(records):
                result = self.replay(record,result)
                if step>=2:
                    self.assertEqual(set(result["states"].values()),{"pending_exit"})
                    for model in result["models"].values():
                        self.assertEqual(model["completed"],0)
                        self.assertEqual(model["position"]["pending_reason"],"STOP")
                        self.assertEqual(model["realized_pnl"],0)

    def test_mismatched_sale_or_owner_cannot_settle(self):
        _,(a,b,c,_) = self.cycles()
        prior = self.replay(b,self.replay(a))
        for fault in ("owner","raw","sale","duplicate","missing"):
            record = deepcopy(c)
            event, = [e for e in record["events"] if "early_position" in e]
            if fault=="owner":
                event["owner"] = "regime_filtered"
            elif fault=="raw":
                event["token_raw"] += 1
                event["request_sha256"] = parent_request(event)
            elif fault=="sale":
                record["early_sales"][0]["exit_value_usdc"] += 0.01
            elif fault=="duplicate":
                record["events"].append(event)
            else:
                record["events"].remove(event)
            self.assertEqual(set(self.replay(record,prior)["states"].values()),{"pending_exit"})

    def test_threshold_regime_floor_and_source_score(self):
        for inputs,count in ((dict(delta=15),2),(dict(neutral=True),3),(dict(fault="below"),0)):
            _,records = self.cycles(**inputs)
            first = records[0]
            self.assertEqual(list(self.replay(first)["states"].values()).count("open"),count)
            first["scored"][0]["scores"]["early_breakout"] += 0.1
            self.assertRaises(ValueError,self.replay,first)

    def test_incomplete_entry_or_unlinked_position_has_no_credit(self):
        _,records = self.cycles()
        first = records[0]
        for key in ("mint","position"):
            changed = deepcopy(first)
            changed["early_entry"][key] = "other"
            if key=="mint":
                self.assertEqual(set(self.replay(changed)["states"].values()),{"flat"})
            else:
                self.assertRaises(ValueError,self.replay,changed)
        receipt, = [e for e in first["events"] if e.get("size_usdc")==0.75]
        receipt["result"]["samples"].pop(0)
        self.assertEqual(set(self.replay(first)["states"].values()),{"flat"})
        self.assertRaises(ValueError,simulate_early_fixture,base.lab,first,
                          dict(SETTINGS,LIVE_TRADING=True),None,freshness_ns=TTL)
