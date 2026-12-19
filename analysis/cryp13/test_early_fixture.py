"""Offline Early books using the existing lab, synthetic quotes and no sender."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_cycle_parity import base, isolated
from analysis.cryp13.producer_capture import observe, parent_request, trial_exit
from analysis.cryp13.fixture_evidence import digest
from analysis.cryp13.regime_engine import CONFIRM, simulate_early_fixture


SETTINGS = dict(NORMAL_TRADE_SIZE_USDC=1, EARLY_ACCEL_TRADE_SIZE_USDC=0.75, LIVE_TRADING=False)
TTL = 30_000_000_000


class EarlyFixture(unittest.TestCase):
    def setUp(self):
        fixture = base.Inputs()
        fixture.setUp()
        self.fixture = fixture

    def cycles(self, *, capture=True, fault=None, neutral=False, delta=65,
               prices=(1.,1.01,0.91,0.82), minutes=(0,2,4,6), improve=False, rotate=False):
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
            for step,price in enumerate(prices):
                stamp = datetime(2026,1,1,12)+timedelta(minutes=minutes[step])
                current = 65 if improve and step else delta
                row = dict(self.fixture.c,price_usd=price,score_delta=current)
                if current < 65:
                    row["volume_acceleration"] = 3
                rows = [row]
                if rotate:
                    # The parent holds a different top-ranked mint in slot one.
                    rows.insert(0,dict(row,token_address="other",momentum_state="FLAT" if step else "SURGING",
                                       price_usd=0.90 if step else 1.,score_delta=70))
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
        self.assertEqual(len(value["models"]),10)
        return json.loads(json.dumps(value,allow_nan=False))

    def bind_selection(self, trace, *, cap=100, scanner="b"*64, refresh=300):
        from analysis.cryp13.coverage_binding import discovery_roster, selection_record
        from analysis.cryp13.scan_evidence import DEX_FEEDS, external_policy
        selected = trace["selected"]
        trace["dex_feeds"] = [[key, len(selected) if not i else 0]
                              for i, key in enumerate(DEX_FEEDS)]
        trace["external"] = dict(whale="empty", gecko="refreshed", cache="a"*64,
                                 policy=external_policy(dict(GECKO_DISCOVERY_REFRESH_SECONDS=refresh)))
        for outcome in trace["outcomes"]:
            outcome["expected_filter"] = True
        trace["discovery"] = discovery_roster(selected, ())
        trace["selection"] = selection_record(trace, selected, selected, cap, scanner,
                                               [(1,1,1)]*len(selected))

    def scheduled(self):
        from itertools import count
        interval = 60_000_000_000
        ticks = count(1)
        def clock():
            return next(ticks)
        with patch("analysis.cryp13.producer_capture.time_ns",clock):
            _,records = self.cycles(rotate=True,minutes=(0,1,2,3))
        for index,record in enumerate(records):
            start = (index+1)*interval
            offset = start+1_000_000_000-record["start_utc_ns"]
            for field in ("start_utc_ns","end_utc_ns"):
                record[field] += offset
            for event in record["events"]:
                event["requested_utc_ns"] += offset
                event["received_utc_ns"] += offset
                if "early_position" in event:
                    event["request_sha256"] = parent_request(event)
            selected = [c["token_address"] for c in record["candidates"]]
            record["early_scan"] = dict(session=1,attempt=index+1,cycle=record["cycle"],
                started=start,scheduled_ns=start,interval_ns=interval,
                enriched_sha256=digest(record["candidates"]),active=len(selected),selected=selected,
                outcomes=[dict(status="candidate",address=m,mint=m,base_matches=True,
                               requested=start+i*2,received=start+i*2+1) for i,m in enumerate(selected)])
            self.bind_selection(record["early_scan"])
        return records

    def confirmed(self,record,prior=None):
        with patch("analysis.cryp13.regime_engine.time_ns",return_value=record["end_utc_ns"]+1):
            result = simulate_early_fixture(base.lab,record,SETTINGS,prior,freshness_ns=TTL,
                                            include_confirmation=True)
        self.assertEqual(len(result["models"]),11)
        self.assertFalse(result["order_allowed"] or result["paper_execution_eligible"])
        return json.loads(json.dumps(result,allow_nan=False))

    def test_confirmation_is_preallocation_and_a_missing_scan_does_not_block_exit(self):
        first,second,stop,_ = self.scheduled()
        before = self.confirmed(first)
        self.assertEqual(before["entry_coverage"][CONFIRM],"confirmation_unavailable")
        self.assertEqual(first["early_entry"]["mint"],"other")
        self.assertEqual(before["confirmation"]["qualified"],["fixture","other"])
        opened = self.confirmed(second,before)
        self.assertEqual(opened["models"][CONFIRM]["position"]["token_address"],"fixture")
        del stop["early_scan"]
        closed = self.confirmed(stop,opened)
        self.assertEqual(closed["models"][CONFIRM]["completed"],1)
        self.assertEqual(closed["states"][CONFIRM],"flat")
        self.assertIsNone(closed["confirmation"])

    def test_missing_slot_untrusted_sequence_and_incomplete_roster_never_confirm(self):
        first,second,_,_ = self.scheduled()
        before = self.confirmed(first)
        for changes in (dict(session=2),dict(attempt=3),dict(scheduled_ns=119_000_000_000),
                        dict(interval_ns=59_000_000_000),dict(cycle="other"),dict(active=3),
                        dict(enriched_sha256="other"),dict(started=80_000_000_000,scheduled_ns=80_000_000_000)):
            bad = dict(second,early_scan=dict(second["early_scan"],**changes))
            self.assertEqual(self.confirmed(bad,before)["entry_coverage"][CONFIRM],
                             "confirmation_unavailable",changes)
        edited = deepcopy(before)
        edited["confirmation"]["qualified"] = ["fixture"]
        self.assertEqual(self.confirmed(second,edited)["states"][CONFIRM],"flat")
        del first["early_scan"]
        self.assertEqual(self.confirmed(second,self.confirmed(first))["states"][CONFIRM],"flat")

    def test_interrupted_scan_cannot_seed_or_complete_confirmation(self):
        first, second, stop, _ = self.scheduled()
        def disrupted(record):
            trace = record["early_scan"]
            boundary = record["start_utc_ns"]
            outcomes = [dict(o, appended=o["received"]) for o in trace["outcomes"]]
            outcomes[-1]["appended"] = boundary + 1
            yield dict(record, invalid=True)
            for change in (dict(invalid=True), dict(outcomes=trace["outcomes"][:-1]),
                           dict(external=dict(trace["external"],cache="d"*64)),
                           dict(scan_returned=boundary+1),
                           dict(scan_returned=boundary+1, outcomes=outcomes)):
                yield dict(record, early_scan=dict(trace, **change))

        good = self.confirmed(first)
        opened = self.confirmed(second, good)
        self.assertEqual(opened["states"][CONFIRM], "open")
        for bad in disrupted(first):
            prior = self.confirmed(bad)
            self.assertIsNone(prior["confirmation"])
            after = self.confirmed(second, prior)
            self.assertEqual(after["entry_coverage"][CONFIRM], "confirmation_unavailable")
            self.assertEqual(after["states"][CONFIRM], "flat")
            self.assertIsNotNone(after["confirmation"])
        for bad in disrupted(second):
            current = self.confirmed(bad, good)
            self.assertIsNone(current["confirmation"])
            self.assertEqual(current["states"][CONFIRM], "flat")
        for bad in disrupted(stop):
            closed = self.confirmed(bad, opened)
            self.assertIsNone(closed["confirmation"])
            self.assertEqual(closed["models"][CONFIRM]["completed"], 1)
            self.assertEqual(closed["states"][CONFIRM], "flat")

    def test_missing_selection_cannot_fall_back_to_legacy_confirmation(self):
        first, second, stop, _ = self.scheduled()

        def stripped(record, all_markers):
            bad = deepcopy(record)
            trace = bad["early_scan"]
            del trace["selection"], trace["discovery"]
            if all_markers:
                del trace["dex_feeds"], trace["external"]
                for outcome in trace["outcomes"]:
                    del outcome["expected_filter"]
            return bad

        before = self.confirmed(first)
        opened = self.confirmed(second, before)
        self.assertEqual(opened["states"][CONFIRM], "open")
        self.assertFalse(opened["confirmation"]["prospective_confirmation_allowed"])
        old = deepcopy(before)
        del old["confirmation"]["selection_scope"]
        old["confirmation_sha256"] = digest(old["confirmation"])
        self.assertEqual(self.confirmed(second, old)["states"][CONFIRM], "flat")
        for record, prior in ((first, None), (second, before), (stop, opened)):
            for all_markers in (False, True):
                with self.subTest(cycle=record["cycle"], all_markers=all_markers):
                    result = self.confirmed(stripped(record, all_markers), prior)
                    self.assertIsNone(result["confirmation"])
                    self.assertEqual(result["states"][CONFIRM], "flat")
                    if record is stop:
                        self.assertEqual(result["models"][CONFIRM]["completed"], 1)

    def test_confirmation_does_not_cross_policy_changes(self):
        first, second, stop, _ = self.scheduled()
        before = self.confirmed(first)
        opened = self.confirmed(second, before)
        self.assertEqual(opened["states"][CONFIRM], "open")

        def changed(record, field):
            row = deepcopy(record)
            trace = row["early_scan"]
            if field == "scanner":
                self.bind_selection(trace, scanner="c"*64)
            elif field == "cap":
                self.bind_selection(trace, cap=99)
            elif field == "refresh":
                self.bind_selection(trace, refresh=trace["external"]["policy"]["refresh"]+60)
            else:
                trace.update(quote_policy_sha256="e"*64, quote_drift=False)
            return row

        for field in ("scanner", "cap", "refresh", "quote"):
            with self.subTest(field=field):
                revised = changed(second, field)
                reset = self.confirmed(revised, before)
                self.assertEqual(reset["states"][CONFIRM], "flat")
                self.assertIsNotNone(reset["confirmation"])
                compatible = self.confirmed(changed(first, field))
                self.assertEqual(self.confirmed(revised, compatible)["states"][CONFIRM], "open")
                closed = self.confirmed(changed(stop, field), opened)
                self.assertEqual(closed["models"][CONFIRM]["completed"], 1)
        old = deepcopy(before)
        old["confirmation"].pop("continuity_sha256", None)
        old["confirmation_sha256"] = digest(old["confirmation"])
        self.assertEqual(self.confirmed(second, old)["states"][CONFIRM], "flat")

    def test_delayed_start_cannot_shift_the_next_scheduled_slot(self):
        first,second,_,_ = self.scheduled()
        # Both scheduled slots are one second earlier than the actual starts.
        # The second attempt can also start exactly on its scheduled boundary.
        second_ns = 1_000_000_000
        for row in (first,second):
            row["early_scan"]["scheduled_ns"] -= second_ns
        prior = self.confirmed(first)
        self.assertIsNotNone(prior["confirmation"])
        self.assertEqual(self.confirmed(second,prior)["states"][CONFIRM],"open")
        trace = second["early_scan"]
        trace["started"] = trace["scheduled_ns"]
        self.bind_selection(trace)
        self.assertEqual(self.confirmed(second,prior)["states"][CONFIRM],"open")
        for changes in (
                dict(scheduled_ns=trace["scheduled_ns"]+second_ns,started=trace["started"]+second_ns),
                dict(attempt=1),dict(attempt=3),dict(session=2),
                dict(started=first["early_scan"]["started"]),
                dict(scheduled_ns=first["early_scan"]["scheduled_ns"])):
            changed = dict(second,early_scan=dict(trace,**changes))
            result = self.confirmed(changed,prior)
            self.assertEqual(result["entry_coverage"][CONFIRM],"confirmation_unavailable",changes)
            self.assertEqual(result["states"][CONFIRM],"flat")

    def test_prior_mint_must_pass_original_safety(self):
        first,second,_,_ = self.scheduled()
        row = first["candidates"][1]
        row["liquidity"] = 0
        lab = base.lab
        regime = lab._regime(first["candidates"])
        for candidate,actual in zip(first["candidates"],first["scored"]):
            actual["scores"] = {k:lab._model_score(candidate,lab.MODEL_SPECS[k],regime)
                                for k in actual["scores"]}
        first["early_scan"]["enriched_sha256"] = digest(first["candidates"])
        prior = self.confirmed(first)
        self.assertEqual(prior["confirmation"]["qualified"],["other"])
        self.assertEqual(self.confirmed(second,prior)["entry_coverage"][CONFIRM],"no_signal")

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
        self.assertEqual(len(sales),10)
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
        for inputs,count in ((dict(delta=15),8),(dict(neutral=True),9),(dict(fault="below"),0)):
            _,records = self.cycles(**inputs)
            first = records[0]
            self.assertEqual(list(self.replay(first)["states"].values()).count("open"),count)
            first["scored"][0]["scores"]["early_breakout"] += 0.1
            self.assertRaises(ValueError,self.replay,first)

    def test_stronger_signal_while_parent_occupied_is_not_an_entry(self):
        _,(first,second,_,_) = self.cycles(delta=15,improve=True)
        before = self.replay(first)
        self.assertEqual(list(before["entry_coverage"].values()).count("no_signal"),2)
        after = self.replay(second,before)
        self.assertIsNone(second["early_entry"])
        missed = {k for k,v in after["entry_coverage"].items() if v=="no_parent_buy"}
        self.assertEqual(missed,{"dec13.early_breakout.score_floor.2",
                                 "dec13.early_breakout.score_floor.3"})
        self.assertEqual(list(after["entry_coverage"].values()).count("held_at_cycle_start"),8)
        self.assertTrue(all(after["states"][k]=="flat" for k in missed))

    def test_effective_exits_and_boundaries(self):
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):
                return stamp if tz is None else stamp.replace(tzinfo=timezone.utc).astimezone(tz)

        for reason,minutes,prices in (("MAX_HOLD",(0,29,30,31),(1.,1.,1.,1.)),
                                     ("STOP",(0,1,2,3),(1.,0.9601,0.96,0.96))):
            _,records = self.cycles(minutes=minutes,prices=prices)
            state = None
            for i in range(3):
                stamp = datetime(2026,1,1,12)+timedelta(minutes=minutes[i])
                with patch.object(base.lab,"datetime",Clock):
                    state = self.replay(records[i],state)
                self.assertEqual(set(state["states"].values()),{"open" if i<2 else "flat"})
            terms = state["exit_terms"]
            self.assertEqual(len(terms),6)
            self.assertEqual(len(set(state["terms"].values())),10)
            for key,profile in terms.items():
                expected = "control_equivalent" if key.endswith(".1") else "capped_control_equivalent"
                self.assertEqual(profile["label"],expected)
                self.assertEqual((profile["stop_pct"],profile["max_hold_minutes"]),(-4,30))
            sales = [t for _,t in state["events"] if t.get("action")=="SELL"]
            self.assertEqual(len(sales),10)
            self.assertEqual({t["reason"] for t in sales},{reason})
            self.assertTrue(all(m["completed"]==1 for m in state["models"].values()))

    def test_changed_exit_terms_and_prior_four_book_history_held(self):
        _,(a,b,_,_) = self.cycles()
        before = self.replay(a)
        changed = deepcopy(before)
        next(iter(changed["exit_terms"].values()))["stop_pct"] = -5
        self.assertRaises(ValueError,self.replay,b,changed)
        for key in before.pop("exit_terms"):
            del before["terms"][key],before["models"][key]
        self.assertRaises(ValueError,self.replay,b,before)

    def test_parent_buy_cannot_replace_a_higher_ranked_nomination(self):
        _,(first,_,_,_) = self.cycles(delta=15)
        best = dict(first["candidates"][0],token_address="stronger",score_delta=65,
                    volume_acceleration=4)
        first["candidates"].append(best)
        lab = base.lab
        score = lab._model_score(best,lab.MODEL_SPECS["early_breakout"],
                                 lab._regime(first["candidates"]))
        first["scored"].append(dict(mint="stronger",scores=dict(
            early_breakout=score,regime_filtered=lab._model_score(
                best,lab.MODEL_SPECS["regime_filtered"],lab._regime(first["candidates"])))))
        result = self.replay(first)
        self.assertEqual(set(result["entry_coverage"].values()),{"different_parent_buy"})
        self.assertEqual(set(result["states"].values()),{"flat"})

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
