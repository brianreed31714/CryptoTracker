"""Offline CRYP-29 prospective-entry, restart, accounting, concurrency and EOD contracts."""
from contextlib import ExitStack, closing
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import paper_research_lab_v11_10 as lab
from research import first_detection_momentum as strategy
from research import regime_floor55 as wrapper
from test_paper_signal_actions import with_test_mark
from analysis import first_detection_eod as report

A = "11111111111111111111111111111112"
B = "11111111111111111111111111111113"
C = "11111111111111111111111111111114"
PAC = ZoneInfo("America/Los_Angeles")


class FirstDetectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / strategy.ID
        self.time = datetime(2026, 12, 26, 15, 0, tzinfo=PAC)
        strategy.enroll(self.directory, [B], evidence={"synthetic_history_sha256": "a"*64},
                        now=self.time - timedelta(minutes=1))
        self.calls = []
        self.passed = True

    def candidate(self, **changes):
        row = dict(token_address=A, symbol="SYNTHETIC", name="Synthetic fixture",
            timestamp=self.time.astimezone().replace(tzinfo=None).isoformat(),
            price_usd=1, liquidity=34124, volume_5m=25000, buys_5m=100, sells_5m=20,
            volume_acceleration=5, buy_sell_ratio_5m=5, score_delta=0,
            price_5m=39.17, price_1h=313, quant_score_raw=225, momentum_state="STRONG")
        row.update(changes)
        return with_test_mark(row)

    def quote(self, candidate, size):
        self.calls.append(("entry", candidate["token_address"], size))
        return dict(passed=self.passed, worst_roundtrip_pct=99.6,
                    samples=[dict(return_pct=99.6, token_raw=100)], reasons=[])

    def run_cycle(self, rows=None, **kwargs):
        return strategy.run(rows if rows is not None else [self.candidate()],
            {"LIVE_TRADING": False}, directory=self.directory, now=self.time,
            integrity_lookup=self.quote, exit_value_lookup=lambda p: .66, **kwargs)

    def state(self):
        with closing(sqlite3.connect(self.directory / "study.sqlite3")) as db, db:
            return json.loads(db.execute("SELECT value FROM metadata WHERE key='state'").fetchone()[0])

    def events(self, stream="paper_trades.csv"):
        with closing(sqlite3.connect(self.directory / "study.sqlite3")) as db, db:
            return [json.loads(x[0]) for x in db.execute(
                "SELECT payload FROM events WHERE stream=? ORDER BY id", (stream,))]

    def test_strong_zero_delta_extended_hour_first_detection_enters_own_book(self):
        before = asdict(lab.MODEL_SPECS["extended_probe"])
        result = self.run_cycle()
        self.assertEqual(result["status"], "EVALUATED")
        self.assertEqual(result["eligible_candidates"], 1)
        self.assertEqual(self.calls, [("entry", A, .75)])
        self.assertEqual(set(self.state()["models"]), {strategy.ID})
        self.assertEqual(self.state()["models"][strategy.ID]["starting_equity"], 15)
        self.assertEqual(before, asdict(lab.MODEL_SPECS["extended_probe"]))
        self.assertNotIn(strategy.ID, lab.MODEL_SPECS)

    def test_every_input_and_missing_value_gate(self):
        baseline = self.candidate()
        local = self.time.astimezone().replace(tzinfo=None)
        for changes, reason in [
            ({"liquidity": 19999}, "liquidity"), ({"volume_5m": 4999}, "volume"),
            ({"buys_5m": 1, "sells_5m": 1}, "transactions"),
            ({"volume_acceleration": 1.49}, "volume_acceleration"),
            ({"buy_sell_ratio_5m": 1.09}, "buy_sell"),
            ({"price_5m": 61}, "price_5m"), ({"price_1h": 4}, "price_1h"),
            ({"momentum_state": "BUILDING"}, "not_strong_momentum"),
            ({"quant_score_raw": 69}, "quant"), ({"price_usd": 0}, "price"),
            ({"price_usd": float("nan")}, "invalid_or_missing_features"),
            ({"price_1h": None}, "invalid_or_missing_features"),
            ({"timestamp": (local - timedelta(minutes=6)).isoformat()}, "stale_or_future_input"),
            ({"timestamp": (local + timedelta(seconds=6)).isoformat()}, "stale_or_future_input"),
            ({"token_address": "ambiguous-symbol"}, "invalid_mint")]:
            with self.subTest(changes=changes):
                passed, reasons = strategy.gate(dict(baseline, **changes), {A},
                    local - timedelta(minutes=10), local)
                self.assertFalse(passed)
                self.assertIn(reason, reasons)
        self.assertTrue(strategy.gate(dict(baseline, score_delta=-10), {A},
                        local-timedelta(minutes=1), local)[0])
        self.assertTrue(strategy.gate(dict(baseline, price_1h=1000), {A},
                        local-timedelta(minutes=1), local)[0])

    def test_pre_enrollment_and_historical_mints_never_enter(self):
        self.run_cycle([self.candidate(token_address=B)])
        self.assertEqual(self.calls, [])
        self.time += timedelta(minutes=4)
        self.run_cycle([self.candidate(timestamp=(self.time.astimezone().replace(tzinfo=None)
                                                  - timedelta(hours=1)).isoformat())])
        self.assertEqual(self.calls, [])
        self.assertFalse(self.state()["models"][strategy.ID]["position"])

    def test_duplicate_input_restart_and_old_mint_never_rebuy(self):
        self.run_cycle()
        self.assertEqual(self.run_cycle()["status"], "DUPLICATE_INPUT")
        self.time += timedelta(minutes=4)
        self.run_cycle([self.candidate(price_usd=.9)])
        self.assertEqual([r["action"] for r in self.events()], ["BUY", "SELL"])
        self.assertEqual(self.events()[-1]["reason"], "STOP")
        self.time += timedelta(minutes=4)
        self.run_cycle()
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(self.state()["models"][strategy.ID]["position"])
        self.assertEqual(self.state()["models"][strategy.ID]["completed"], 1)
        self.assertAlmostEqual(self.state()["models"][strategy.ID]["realized_pnl"], -.09)

    def test_quote_failure_burns_first_observation_without_fake_entry(self):
        self.passed = False
        self.run_cycle()
        self.passed = True
        self.time += timedelta(minutes=4)
        self.run_cycle()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.events(), [])

    def test_duplicate_mint_and_data_quality_reject(self):
        self.run_cycle([self.candidate(), self.candidate(symbol="SECOND")])
        self.assertEqual(self.calls, [])
        self.time += timedelta(minutes=4)
        self.run_cycle([self.candidate(token_address=C)], data_quality={"flags": "STALE_FEED"})
        self.assertEqual(self.calls, [])
        self.assertEqual(self.events(), [])

    def test_sqlite_concurrent_owner_and_atomic_failed_cycle(self):
        db = sqlite3.connect(self.directory / "study.sqlite3")
        try:
            db.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.run_cycle()["status"], "OWNED_BY_OTHER_CYCLE")
        finally:
            db.rollback()
            db.close()
        with patch.object(strategy, "_private_book", side_effect=RuntimeError("synthetic crash")):
            with self.assertRaises(RuntimeError):
                self.run_cycle()
        self.assertEqual(self.run_cycle()["status"], "EVALUATED")
        self.assertEqual(len(self.events()), 1)

    def test_live_disabled_missing_enrollment_and_wrong_source_fail_closed(self):
        self.assertEqual(strategy.run([], {"LIVE_TRADING": True}, directory=self.directory)["status"],
                         "DISABLED_LIVE_MODE")
        self.assertEqual(strategy.run([], {"LIVE_TRADING": False}, directory=self.root/"missing")["status"],
                         "NOT_ENROLLED")
        with closing(sqlite3.connect(self.directory / "study.sqlite3")) as db, db:
            raw = json.loads(db.execute("SELECT value FROM metadata WHERE key='registration'").fetchone()[0])
            raw["implementation_sha256"] = "b"*64
            db.execute("UPDATE metadata SET value=? WHERE key='registration'", (json.dumps(raw),))
        with self.assertRaises(ValueError):
            self.run_cycle()
        self.assertEqual(self.calls, [])

    def test_occupied_book_consumes_new_mint_instead_of_delayed_entry(self):
        self.run_cycle()
        self.time += timedelta(minutes=2)
        self.run_cycle([self.candidate(), self.candidate(token_address=C)])
        self.time += timedelta(minutes=2)
        self.run_cycle([self.candidate(price_usd=.9)])
        self.time += timedelta(minutes=2)
        self.run_cycle([self.candidate(token_address=C)])
        self.assertEqual([x[1] for x in self.calls], [A])

    def test_eod_source_binding_daily_baselines_closes_and_stale_data(self):
        host = self.root / "host"
        path = host / "data/paper_research" / strategy.ID
        path.parent.mkdir(parents=True)
        self.directory.rename(path)
        self.directory = path
        source = host / "research/first_detection_momentum.py"
        source.parent.mkdir()
        source.write_bytes(Path(strategy.__file__).read_bytes())
        self.time = datetime(2026, 12, 26, 15, 59, tzinfo=PAC)
        self.run_cycle()
        kwargs = dict(implementation_sha256=strategy.SOURCE, policy_sha256=strategy.POLICY_SHA,
                      lab_sha256=lab._STRATEGY16_LAB_SOURCE_SHA256)
        initial = report.collect(host, "2026-12-26", **kwargs)
        self.assertEqual(initial["status"], "ACTIVE_RECONCILED")
        self.assertIsNone(initial["daily_pct"])
        self.assertEqual(initial["since_enrollment_pct"], 0)
        self.time = datetime(2026, 12, 27, 15, 59, tzinfo=PAC)
        self.run_cycle([self.candidate(price_usd=.9)])
        current = report.collect(host, "2026-12-27", **kwargs)
        self.assertEqual(current["completed"], 1)
        self.assertEqual(current["daily_closes"], 1)
        self.assertAlmostEqual(current["daily_pct"], 0)
        self.assertAlmostEqual(current["daily_realized_pct"], -.6)
        self.assertAlmostEqual(current["since_enrollment_marked_pct"], -.6)
        self.assertAlmostEqual(current["since_enrollment_pct"], -.6)
        for html in (False, True):
            body = report.appendix(current, html)
            self.assertEqual(body.count(strategy.ID), 1)
            self.assertIn("-0.600%", body)
            self.assertIn("liquidation quotes", body)
            from analysis import cryp22_paper_eod as outer
            legacy = dict(active=0, as_of="2026-12-27T16:00:00",
                books={name: {"status": "enablement unverified"} for name in outer.BOOKS})
            before = outer.appendix(legacy, html)
            after = outer.appendix(dict(legacy, first_detection=current), html)
            self.assertTrue(after.startswith(before))
            self.assertEqual(after.count(strategy.ID), 1)
            for name in outer.BOOKS:
                self.assertEqual(after.count(name), 1)
        stale = report.collect(host, "2026-12-28", **kwargs)
        self.assertEqual(stale["status"], "STALE")
        self.assertIsNone(stale["daily_pct"])
        with self.assertRaises(ValueError):
            report.collect(host, "2026-12-27", **dict(kwargs, implementation_sha256="f"*64))


    def test_exits_continue_across_distinct_empty_producer_scans(self):
        self.run_cycle(scan_sequence=1)
        self.time += timedelta(minutes=2)
        self.run_cycle([], scan_sequence=2, price_lookup=lambda token: self.candidate(price_usd=1))
        self.time += timedelta(minutes=2)
        self.run_cycle([], scan_sequence=3, price_lookup=lambda token: self.candidate(price_usd=.9))
        self.assertEqual([r["action"] for r in self.events()], ["BUY", "SELL"])
        self.assertEqual(self.events()[-1]["reason"], "STOP")

    def test_slow_quote_and_candidate_expiring_during_quote_cannot_enter(self):
        with patch.object(strategy.time, "monotonic", side_effect=[0, 31]):
            self.run_cycle()
        self.assertEqual(self.events(), [])
        self.time += timedelta(minutes=1)
        row = self.candidate(token_address=C,
            timestamp=(self.time.astimezone().replace(tzinfo=None)-timedelta(seconds=290)).isoformat())
        with patch.object(strategy.time, "monotonic", side_effect=[0, 20]):
            self.run_cycle([row])
        self.assertEqual(self.events(), [])

    def test_invalid_features_do_not_poison_accounting(self):
        self.run_cycle([self.candidate(quant_score_raw=float("nan"))])
        self.assertEqual(self.events(), [])
        self.assertEqual(self.state()["models"][strategy.ID]["starting_equity"], 15)


    def test_real_concurrent_acquisition_produces_one_entry(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        started, release = Event(), Event()
        def blocked_quote(candidate, size):
            started.set()
            self.assertTrue(release.wait(5))
            return self.quote(candidate, size)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(strategy.run, [self.candidate()], {"LIVE_TRADING": False},
                directory=self.directory, now=self.time, integrity_lookup=blocked_quote)
            self.assertTrue(started.wait(5))
            try:
                second = pool.submit(self.run_cycle)
                self.assertEqual(second.result(timeout=5)["status"], "OWNED_BY_OTHER_CYCLE")
            finally:
                release.set()
            self.assertEqual(first.result(timeout=5)["status"], "EVALUATED")
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(len(self.calls), 1)

    def test_missing_liquidation_mark_never_becomes_flat_return(self):
        row = self.candidate()
        strategy.run([row], {"LIVE_TRADING": False}, directory=self.directory, now=self.time,
            integrity_lookup=self.quote, exit_value_lookup=lambda p: None)
        with closing(sqlite3.connect(self.directory / "study.sqlite3")) as db:
            audit = json.loads(db.execute("SELECT audit FROM cycles").fetchone()[0])
        self.assertIsNone(audit["marked_equity"])
        self.assertEqual(audit["mark_basis"], "UNAVAILABLE")
        self.assertIsNotNone(self.state()["models"][strategy.ID]["position"])


    def test_quote_completion_after_cutoff_does_not_leak_into_eod(self):
        host = self.root / "host"
        path = host / "data/paper_research" / strategy.ID
        path.parent.mkdir(parents=True)
        self.directory.rename(path)
        self.directory = path
        source = host / "research/first_detection_momentum.py"
        source.parent.mkdir()
        source.write_bytes(Path(strategy.__file__).read_bytes())
        self.time = datetime(2026, 12, 26, 15, 59, 59, tzinfo=PAC)
        with patch.object(strategy.time, "perf_counter", side_effect=[0, 20, 21, 21]):
            self.run_cycle()
        data = report.collect(host, "2026-12-26", implementation_sha256=strategy.SOURCE,
            policy_sha256=strategy.POLICY_SHA, lab_sha256=lab._STRATEGY16_LAB_SOURCE_SHA256)
        self.assertEqual(data["status"], "NO_CYCLE_BY_CUTOFF")


def native_dispatch(**overrides):
    import ast
    producer = Path(__file__).with_name("auto_trader_with_alerts_v11_10_research_fairness.py")
    node = next(n for n in ast.parse(producer.read_text(encoding="utf-8")).body
                if isinstance(n, ast.FunctionDef) and n.name == "first_detection_paper_cycle")
    context = dict(os=os, direct_token_market_snapshot=lambda token: {},
        execution_integrity_check=lambda *args: {},
        jupiter_liquidation_value_usdc=lambda *args: None, helius_data_quality=lambda: "AVAILABLE")
    context.update(overrides)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(producer), "exec"), context)
    return context["first_detection_paper_cycle"]


class IntegrationTests(unittest.TestCase):
    def test_new_book_quotes_even_when_every_original_rejects_and_preserves_controls(self):
        outputs = []
        for enabled in (False, True):
            with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
                root = Path(temp)
                paths = {k: root / getattr(lab,k).name for k in
                    ("STATE_FILE","OBS_FILE","DECISION_FILE","TRADE_FILE","SHADOW_TRADE_FILE","EQUITY_FILE")}
                stack.enter_context(patch.multiple(lab, DATA_DIR=root, **paths))
                clock = datetime.now(timezone.utc)
                strategy.enroll(root / strategy.ID, [], evidence={"synthetic": True},
                                now=clock-timedelta(minutes=1))
                stack.enter_context(patch.dict(os.environ, {"PAPER_RESEARCH_ENABLED":"1",
                    "PAPER_SHADOW_EXPERIMENTS_ENABLED":"0","PAPER_REGIME_FLOOR55_ENABLED":"1",
                    strategy.FLAG: "1" if enabled else "0"}, clear=True))
                c = dict(token_address=A,symbol="SYNTHETIC",price_usd=1,momentum_state="STRONG",
                    liquidity=35000,buys_5m=100,sells_5m=20,volume_5m=25000,
                    volume_acceleration=5,buy_sell_ratio_5m=5,score_delta=0,
                    price_5m=39,price_1h=313,quant_score_raw=225,
                    timestamp=clock.astimezone().replace(tzinfo=None).isoformat())
                calls = []
                def quote(c,size):
                    calls.append((c["token_address"],size))
                    return dict(passed=True,worst_roundtrip_pct=99.6,
                                samples=[dict(return_pct=99.6,token_raw=100)])
                dispatch = native_dispatch(execution_integrity_check=lambda c,key,size,settings: quote(c,size))
                early = dispatch([with_test_mark(c)], {"LIVE_TRADING":False}, "synthetic-quote-key", 1)
                result = wrapper.run_with_floor55([c],{"LIVE_TRADING":False},integrity_lookup=quote)
                self.assertNotIn(strategy.ID, result["models"])
                self.assertFalse(any(m["position"] for m in result["models"].values()))
                self.assertEqual(calls, [(A,.75)] if enabled else [])
                if enabled:
                    self.assertEqual(early["status"],"EVALUATED")
                # Drop volatile wall-clock fields when comparing original results.
                outputs.append({k:{f:v for f,v in m.items() if f!="shadow_last_entry"}
                                for k,m in result["models"].items()})
        self.assertEqual(outputs[0], outputs[1])




class NativeDispatchTests(unittest.TestCase):
    def test_identity_checked_producer_and_unchanged_wrapper_outside_new_adapter(self):
        import hashlib, re
        source = Path(__file__).with_name("auto_trader_with_alerts_v11_10_research_fairness.py").read_text(encoding="utf-8")
        original = re.sub(r"# CRYP29_EARLY_DISPATCH_BEGIN\n.*?# CRYP29_EARLY_DISPATCH_END\n\n", "", source, flags=re.S)
        original = re.sub(r"    # CRYP29_EARLY_CALL_BEGIN\n.*?    # CRYP29_EARLY_CALL_END\n", "", original, flags=re.S)
        self.assertEqual(hashlib.sha256(original.encode()).hexdigest(),
                         "e8622e9973166e3c8ab869d90a02499a5cdabbc9ca25e8108a0133c75c6e0c86")
        wrapper_source = Path(wrapper.__file__).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.assertEqual(hashlib.sha256(wrapper_source).hexdigest(),
                         "f77dfa4d8e3c504c35dc092ba606fb9f37950815bb6e7ec0f98c7f0698ce266e")

    def test_actual_native_pipeline_dispatches_before_slow_enrichment(self):
        import ast
        source = Path(__file__).with_name("auto_trader_with_alerts_v11_10_research_fairness.py").read_text(encoding="utf-8")
        cycle = next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=="run_cycle")
        start = next(i for i,n in enumerate(cycle.body) if isinstance(n,ast.Assign)
                     and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name)
                     and n.value.func.id=="scan_candidates")
        pipeline = cycle.body[start:start+3]
        calls = []
        candidate = {"timestamp":"2026-12-26T16:00:00","momentum_state":"STRONG"}
        context=dict(settings={},api_key="synthetic",_PAPER_SCAN_SEQUENCE=7,
            scan_candidates=lambda s:calls.append("scan")or[candidate],
            first_detection_paper_cycle=lambda c,s,k,n:calls.append(("first_detection",c[0]["timestamp"],n)),
            apply_social_scores=lambda c,s:calls.append("slow_enrichment")or c)
        exec(compile(ast.Module(body=pipeline,type_ignores=[]),"<native scanner pipeline>","exec"),context)
        self.assertEqual(calls,["scan",("first_detection","2026-12-26T16:00:00",7),"slow_enrichment"])

    def test_disabled_live_or_research_off_never_calls_book(self):
        from unittest.mock import patch
        dispatch=native_dispatch()
        for flag,settings in (("0",{"LIVE_TRADING":False}),("1",{"LIVE_TRADING":True}),
                              ("1",{"LIVE_TRADING":False,"PAPER_RESEARCH_ENABLED":0})):
            with self.subTest(flag=flag,settings=settings),patch.dict(os.environ,{strategy.FLAG:flag}),patch.object(strategy,"run")as run:
                self.assertEqual(dispatch([],settings,"unused",1)["status"],"DISABLED")
                run.assert_not_called()

    def test_no_unverified_or_duplicate_mark_enters_first_detection(self):
        dispatch = native_dispatch()
        row = with_test_mark(dict(token_address=A, price_usd=1))
        with patch.dict(os.environ, {strategy.FLAG: "1"}), patch.object(strategy, "run") as run:
            for batch in [[row, row], [dict(row, base_mint=C)], [dict(row, price_usd=0)]]:
                self.assertEqual(dispatch(batch, {"LIVE_TRADING": False}, "unused", 1)["status"], "FAILED")
            run.assert_not_called()

    def test_quote_only_wiring_copies_input_and_failure_does_not_suppress_originals(self):
        from unittest.mock import patch
        calls=[]
        dispatch=native_dispatch(execution_integrity_check=lambda *args:calls.append(("quote",args))or{},
            jupiter_liquidation_value_usdc=lambda *args:calls.append(("mark",args))or.7)
        candidate=with_test_mark({"token_address":A,"timestamp":"2026-12-26T16:00:00","price_usd":1})
        settings={"LIVE_TRADING":False}
        def run(c,s,**kwargs):
            c[0]["changed"]=True;s["changed"]=True
            kwargs["integrity_lookup"]({"token_address":A},.75)
            kwargs["exit_value_lookup"]({"token_address":A,"entry_token_raw":123})
            self.assertNotIn("signer",kwargs)
            return {"status":"EVALUATED"}
        with patch.dict(os.environ,{strategy.FLAG:"1"}),patch.object(strategy,"run",side_effect=run):
            self.assertEqual(dispatch([candidate],settings,"synthetic",9)["status"],"EVALUATED")
        self.assertNotIn("changed",candidate);self.assertNotIn("changed",settings)
        self.assertEqual(calls[0][1][1],"synthetic")
        self.assertEqual(calls[1][1],("synthetic",A,123))
        with patch.dict(os.environ,{strategy.FLAG:"1"}),patch.object(strategy,"run",side_effect=ValueError("fixture")):
            self.assertEqual(dispatch([],settings,"synthetic",10)["status"],"FAILED")


if __name__ == "__main__":
    unittest.main()
