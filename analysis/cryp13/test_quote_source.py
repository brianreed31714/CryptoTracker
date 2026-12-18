"""Exercise only producer quote helpers with an in-memory transport and clock."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import test_cycle_inputs as base
from analysis.cryp13.producer_capture import observe
from analysis.cryp13.quote_coverage import summarize
from research.strategy16_runtime import PRODUCER


def producer(callback):
    path = Path(__file__).resolve().parents[2]/PRODUCER
    names = {"jupiter_order","jupiter_roundtrip_sample","geckoterminal_token_price",
             "safe_number","execution_integrity_check","jupiter_liquidation_value_usdc"}
    nodes = [f for f in ast.parse(path.read_bytes()).body
             if isinstance(f,ast.FunctionDef) and f.name in names]
    if len(nodes) != len(names) or {f.name for f in nodes} != names:
        raise ValueError("Producer helpers changed")
    clock = SimpleNamespace(time=Mock(return_value=100),sleep=Mock())
    env = dict(requests=SimpleNamespace(get=callback),time=clock,USDC_DECIMALS=6,
               USDC_MINT="unit",JUPITER_BASE="fixture",_GECKO_PRICE_CACHE={},
               surge_entry_path=lambda *_:"NORMAL",token_decimals_rpc=lambda _:2)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),"exec"),env)
    return env


class ProducerQuotes(unittest.TestCase):
    def exercise(self,enabled):
        calls = []
        def transport(url,*,headers,timeout,params=None):
            if params is None:
                calls.append("comparison")
                body = {"data":{"attributes":{"price_usd":"1"}}}
            else:
                self.assertEqual(url,"fixture/order")
                self.assertEqual(set(params),{"inputMint","outputMint","amount"})
                calls.append((params["inputMint"],params["outputMint"],params["amount"]))
                output = "100" if params["inputMint"]=="unit" else "990000"
                body = {"outAmount":output,"router":"omit-me"}
            return SimpleNamespace(ok=True,json=lambda:body)

        env = producer(transport)
        fixture = base.Inputs()
        fixture.setUp()
        lab = base.lab
        settings = dict(NORMAL_TRADE_SIZE_USDC=1)
        def run(rows,config,**kwargs):
            row = rows[0]
            row["paper_model_scores"] = {k:lab._model_score(row,v,lab._regime(rows))
                                         for k,v in lab.MODEL_SPECS.items()}
            entry = kwargs["integrity_lookup"](row,1)
            sell = kwargs["exit_value_lookup"](dict(row,entry_token_raw=100))
            return entry,sell

        reports,results = [],[]
        for second in (100,129,130):
            env["time"].time.return_value = second
            captured = []
            result = observe(run,[dict(fixture.c)],settings,sink=captured.append if enabled else None,
                integrity_lookup=lambda row,size:env["execution_integrity_check"](row,None,size,settings),
                exit_value_lookup=lambda pos:env["jupiter_liquidation_value_usdc"](
                    None,pos["token_address"],pos["entry_token_raw"]))
            self.assertTrue(result[0]["passed"])
            self.assertEqual(result[1],0.99)
            results.append(result)
            if enabled:
                self.assertEqual(len(captured),1)
                self.assertNotIn(b"omit-me",captured[0])
                reports.append(summarize(json.loads(captured[0]),settings,30_000_000_000,lab=lab))
        self.assertEqual(env["time"].sleep.call_count,3)
        env["time"].sleep.assert_called_with(2.0)
        return (calls,results),reports

    def test_comparison_cache_is_distinct_from_roundtrip_and_sell_requests(self):
        baseline,_ = self.exercise(False)
        recorded,reports = self.exercise(True)
        self.assertEqual(recorded,baseline)
        buy,sell = ("unit","fixture","1000000"),("fixture","unit","100")
        cycle = [buy,sell,buy,sell,sell]
        self.assertEqual(recorded[0],["comparison"]+cycle+cycle+["comparison"]+cycle)
        for report in reports:
            self.assertFalse(report["provider_time_verified"])
            self.assertFalse(report["paper_execution_eligible"])
            self.assertEqual(report["timing_scope"],"local_callback_envelope")
            entry,exit_quote = report["timings"]
            facts = entry["roundtrip"]
            self.assertEqual(facts["samples"],2)
            self.assertEqual(facts["comparison_price"],"cache_age_unknown")
            self.assertEqual((facts["input_usdc_raw"],facts["worst_token_raw"],
                              facts["worst_return_usdc_raw"]),(1000000,100,990000))
            self.assertEqual(exit_quote["quoted_usdc"],0.99)

    def test_entry_path_settings_are_bound_before_quote_selection(self):
        from analysis.cryp13.coverage_binding import coverage_manifest, ENTRY_PATH_KEYS
        path = Path(__file__).resolve().parents[2]/PRODUCER
        names = {"_entry_path_checks","surge_entry_path","safe_number"}
        nodes = [n for n in ast.parse(path.read_bytes()).body
                 if isinstance(n,ast.FunctionDef) and n.name in names]
        self.assertEqual(len(nodes),len(names))
        env = {}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),"exec"),env)
        keys = {n.slice.value for f in nodes for n in ast.walk(f)
                if isinstance(n,ast.Subscript) and isinstance(n.value,ast.Name) and n.value.id=="settings"}
        self.assertEqual(keys,set(ENTRY_PATH_KEYS))
        config = {k:100 if "MAX_" in k else 0 for k in keys}
        fixture = base.Inputs()
        fixture.setUp()
        route = env["surge_entry_path"]
        self.assertEqual(route(fixture.c,config),"NORMAL")
        baseline = coverage_manifest("a"*64,base.lab,config)
        for key in sorted(keys):
            with self.subTest(key=key):
                changed = dict(config,**{key:-1 if "MAX_" in key else 100000})
                self.assertNotEqual(baseline,coverage_manifest("a"*64,base.lab,changed))
                if key.startswith("EARLY_ACCEL_"):
                    self.assertEqual(route(fixture.c,changed),"NORMAL")
                else:
                    self.assertEqual(route(fixture.c,changed),"EARLY_ACCEL")
        self.assertEqual(baseline,coverage_manifest("a"*64,base.lab,dict(config,unrelated="omit")))

    def test_transient_quote_policy_change_is_observed_without_overriding_controls(self):
        from analysis.cryp13.coverage_binding import observe_quote_settings, quote_policy

        def exercise(watch,change):
            settings = dict(EXEC_MAX_ROUNDTRIP_SAMPLE_SPREAD_PCT=2.0)
            trace = {}
            policy = quote_policy(settings)[1]
            view = observe_quote_settings(settings,trace) if watch else settings
            calls = []
            def transport(url,*,headers,timeout,params=None):
                calls.append(params)
                if params is None:
                    data = {"data":{"attributes":{"price_usd":"1"}}}
                else:
                    if change:
                        settings["EXEC_MAX_ROUNDTRIP_SAMPLE_SPREAD_PCT"] = 0.5
                    value = "100" if params["inputMint"]=="unit" else "990000" if len(calls)==3 else "1000000"
                    data = dict(outAmount=value)
                return SimpleNamespace(ok=True,json=lambda:data)
            env = producer(transport)
            fixture = base.Inputs()
            fixture.setUp()
            result = env["execution_integrity_check"](fixture.c,None,1,view)
            settings["EXEC_MAX_ROUNDTRIP_SAMPLE_SPREAD_PCT"] = 2.0
            self.assertEqual(quote_policy(settings)[1],policy)
            self.assertEqual(len(calls),5)
            self.assertEqual(result["passed"],not change)
            if watch:
                self.assertEqual(trace,dict(quote_policy_sha256=policy,quote_drift=change))
            return result,calls

        for change in (False,True):
            self.assertEqual(exercise(True,change),exercise(False,change))
