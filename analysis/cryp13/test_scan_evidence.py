"""Compile the proposed patches in a temporary tree. No trader startup or HTTP."""
import ast
from collections import defaultdict
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from contextlib import closing
from time import time_ns

import test_cycle_inputs as base
from analysis.cryp13.paper_hook import run_cycle
from analysis.cryp13.scan_evidence import inspect_scan
from analysis.cryp13.coverage_binding import discovery_roster
from research.strategy16_runtime import PRODUCER

HERE = Path(__file__).resolve().parent


def compile_scan(*,original=False,functions=("scan_candidates",),log_tail=False):
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)/PRODUCER
        target.write_bytes((HERE.parents[1]/PRODUCER).read_text(encoding="utf-8").encode())
        patches = () if original else ("disabled-caller.patch","disabled-scan.patch")
        if log_tail:
            patches += ("disabled-log-tail.patch",)
        for name in patches:
            subprocess.run(["git","apply","--whitespace=error","-"],cwd=tmp,check=True,env=os.environ.copy(),
                           input=(HERE/name).read_text(encoding="utf-8").encode())
        source = target.read_bytes()
        compile(source,PRODUCER,"exec")
        tree = ast.parse(source)
        nodes = [f for f in tree.body if isinstance(f,ast.FunctionDef) and f.name in functions]
        if len(nodes)!=len(functions):
            raise AssertionError("Unexpected scanner helpers")
        return compile(ast.Module(body=nodes,type_ignores=[]),PRODUCER,"exec")


class DiscoveryLog(unittest.TestCase):
    """Compare the optional reader against the original append-only writer."""
    @classmethod
    def setUpClass(cls):
        cls.variants = [compile_scan(original=base,log_tail=tail,
                                    functions=("log_discovery_sources",))
                        for base,tail in ((True,False),(True,True),(False,True))]

    def compare(self, raw, stamp):
        inputs = {key:dict(source="GECKO_NEW_POOL",pool_name='two, "lines"\nΔ')
                  for key in ("expired","boundary","last","new")}
        results = []
        for code in self.variants:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/"fixture.csv"
                if raw is not None:
                    path.write_bytes(raw)
                clock = Mock()
                clock.now.return_value = stamp
                env = dict(csv=csv,datetime=clock,DISCOVERY_SOURCE_LOG_FILE=path,print=Mock())
                exec(code,env)
                env["log_discovery_sources"](inputs)
                env["print"].assert_not_called()
                data = path.read_bytes()
                self.assertTrue(data.startswith(raw or b""))
                results.append(data[len(raw or b""):])
        self.assertEqual(results,[results[0]]*3)
        return results[0]

    def test_last_250_logical_rows_and_day_change(self):
        import io
        f = io.StringIO(newline="")
        writer = csv.writer(f)
        writer.writerow(["logged_at","token_address","source","symbol","detail"])
        stamp = datetime(2026,1,1,23,59,59)
        names = ["expired","boundary"]+["other"]*248+["last"]
        for name in names:
            writer.writerow([stamp.isoformat(),name,"GECKO_NEW_POOL","Δ",'a,"b"\r\nc'])
            writer.writerow([])
        raw = f.getvalue().encode()
        for now,expected in ((stamp,["expired","new"]),
                             (datetime(2026,1,2),["expired","boundary","last","new"])):
            appended = self.compare(raw,now)
            rows = list(csv.reader(io.StringIO(appended.decode(),newline="")))
            self.assertEqual([r[1] for r in rows],expected)
            self.assertEqual([r[4] for r in rows],['two, "lines"\nΔ']*len(rows))

    def test_header_and_read_failure_parity(self):
        header = b"logged_at,token_address,source\n"
        for raw in (None,b"",header,header+b"2026-01-01,last\n",
                    header+b"2026-01-01,last,GECKO_NEW_POOL,extra\n",
                    b"source,token_address,logged_at,source\nGECKO_NEW_POOL,last,2026-01-01\n",
                    header+b"2026-01-01,last,GECKO_NEW_POOL\n"+b"x"*(csv.field_size_limit()+1),
                    header+b"\xff\n"):
            self.assertTrue(self.compare(raw,datetime(2026,1,1)))


class Scans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = compile_scan()

    def scan(self,addresses,limit=100,clock=time_ns):
        def pairs(key):
            if key=="bad":
                raise TimeoutError
            if key=="missing":
                return dict(baseToken={})
            if key=="wrong":
                return dict(baseToken={"address":"excluded"})
            return None if key=="empty" else dict(baseToken={"address":key})
        get = Mock(side_effect=pairs)
        ms = SimpleNamespace(load_universe=dict,discover_tokens=lambda:addresses,
            save_universe=lambda _:None,get_token_pairs=get,choose_best_pair=lambda x:x,
            calculate_metrics=lambda p:defaultdict(float),calculate_score=lambda m:70,
            passes_filters=lambda p,m:p["baseToken"].get("address")!="excluded")
        env = dict(ms=ms,datetime=datetime,print=Mock(),load_previous_snapshots=dict,
                   external_discovery_tokens=lambda *_: {},parse_iso_datetime=datetime.fromisoformat,
                   scanner_max_tokens=lambda:limit,scanner_safe_number=lambda x:float(x or 0),
                   calculate_cross_scan=lambda *_:{"score_delta":5},classify_state=lambda _:"SURGING",
                   scanner_request_delay=lambda:0,append_auto_snapshot=Mock(),
                   time=SimpleNamespace(time_ns=clock,sleep=Mock()))
        exec(self.code,env)
        trace = dict(session=1,attempt=1,started=clock())
        rows = env["scan_candidates"](dict(UNIVERSE_RETENTION_HOURS=1,PERSISTENT_WATCH_HOURS=1),trace)
        self.assertEqual([c.args[0] for c in get.call_args_list],addresses[:limit])
        return trace,rows

    def test_selected_pool_must_confirm_base_even_for_filtered_rows(self):
        for key, status in (("missing", "candidate"), ("wrong", "filtered")):
            with self.subTest(key=key):
                trace, rows = self.scan(["valid", key])
                outcome = trace["outcomes"][1]
                self.assertEqual(outcome["status"], status)
                self.assertIs(outcome["base_matches"], False)
                if status == "candidate":
                    self.assertEqual(rows[1]["token_address"], key)
                for value in (False, 1, None):
                    if value is None:
                        del outcome["base_matches"]
                    else:
                        outcome["base_matches"] = value
                    with self.assertRaises(ValueError):
                        inspect_scan(trace, rows, time_ns(), 30_000_000_000, None)

    def test_selected_pool_identity_and_enriched_price_must_agree(self):
        from analysis.cryp13.scan_evidence import capture_pool, check_pools
        from test_grouped_pairs import pool
        a,b,c,d,e = ("1"*31+n for n in "23456")
        chosen = dict(pool(a,c,50000),quoteToken=dict(address=b),priceUsd="1.25")
        data = capture_pool([chosen],chosen)
        selected = dict(status="candidate",address=a,mint=a,pair=data)
        filtered = dict(status="filtered",address=d,pair=dict(data,base=d,pool=e))
        row = dict(token_address=a,pair_address=c,liquidity=50000,price_usd=1.25)
        def check(outcome=selected,other=filtered,candidate=row):
            return check_pools(dict(outcomes=[outcome,other]),[candidate],enriched=True)
        self.assertEqual(len(check()),64)
        chosen["quoteToken"]["address"] = a
        self.assertEqual(data["quote"],b)
        self.assertRaises(ValueError,capture_pool,[dict(chosen)],chosen)
        self.assertRaises(ValueError,capture_pool,[chosen,dict(chosen,priceUsd="9")],chosen)
        for field,bad in (("pool",b),("chain","other"),("base",d),("quote",a),
                          ("quote","0"*32),("pool","1"*31),("pool","z"*44),
                          ("usd",True),("usd","NaN"),("usd",0),("usd","1_0"),
                          ("liquidity",float("inf")),("usd",1.5)):
            self.assertRaises(ValueError,check,dict(selected,pair=dict(data,**{field:bad})))
        for field in data:
            self.assertRaises(ValueError,check,dict(selected,pair={k:v for k,v in data.items() if k!=field}))
        for bad in (None,dict(data,base=d),dict(data,base=d,pool=e,quote=d)):
            self.assertRaises(ValueError,check,other=dict(filtered,pair=bad))
        for changes in (dict(token_address=d),dict(pair_address=e),dict(price_usd=2),dict(liquidity=2)):
            self.assertRaises(ValueError,check,candidate=dict(row,**changes))

    def test_indicative_fields_survive_capture_and_must_match_the_pool(self):
        from analysis.cryp13.producer_capture import snapshot
        from analysis.cryp13.scan_evidence import check_pools
        base,quote,pool,other = ("1"*31+n for n in "2345")
        pair = dict(chain="solana",base=base,quote=quote,pool=pool,usd=1.25,liquidity=50000)
        trace = dict(outcomes=[dict(status="candidate",address=base,mint=base,pair=pair)])
        row = dict(token_address=base,liquidity=50000,price_usd=1.25,pair_address=pool,
                   mark_status="INDICATIVE",chain="solana",base_mint=base,quote_mint=quote,
                   source_price_usd="1.25",price_unit="USD_PER_BASE_TOKEN")
        captured = snapshot(dict(row,provider_note="omit"))
        self.assertEqual(captured,dict(row,ai_confirmation_detail={}))
        self.assertEqual(len(check_pools(trace,[captured],enriched=True)),64)
        for key,value in (("mark_status","UNAVAILABLE"),("chain","ethereum"),("base_mint",other),
                          ("quote_mint",other),("price_unit","NATIVE"),("source_price_usd","9")):
            self.assertRaises(ValueError,check_pools,trace,[dict(row,**{key:value})],enriched=True)
            self.assertRaises(ValueError,check_pools,trace,[{k:v for k,v in row.items() if k!=key}],enriched=True)

    def test_frozen_filter_detects_transient_policy_and_result_divergence(self):
        from unittest.mock import patch
        import market_scanner_2 as ms
        from analysis.cryp13.coverage_binding import freeze_selection
        _,_,_,expected = freeze_selection(ms,{})
        pair = dict(marketCap=500000,liquidity=dict(usd=30000))
        metrics = dict(volume_24h=50000)
        self.assertTrue(expected(pair,metrics))
        with patch.object(ms,"MIN_LIQUIDITY",40000):
            self.assertFalse(ms.passes_filters(pair,metrics))
            with self.assertRaises(ValueError):
                expected(pair,metrics)
        self.assertTrue(expected(pair,metrics))
        # A mismatch still invalidates the trace after globals have been restored.
        trace,rows = self.scan(["accepted","excluded"])
        from analysis.cryp13.coverage_binding import selection_record
        trace["discovery"] = discovery_roster(trace["selected"], ())
        from analysis.cryp13.scan_evidence import DEX_FEEDS, external_policy
        trace["external"] = dict(whale="empty",gecko="refreshed",cache="d"*64,policy=external_policy({}))
        trace["dex_feeds"] = [[key,0] for key in DEX_FEEDS]
        trace["selection"] = selection_record(trace,trace["selected"],trace["selected"],
                                              100,"b"*64,[(1,1,1)]*trace["active"])
        accepted,excluded = trace["outcomes"]
        accepted["expected_filter"] = True
        excluded["expected_filter"] = False
        self.assertTrue(inspect_scan(trace,rows,time_ns(),30_000_000_000,None)["complete"])
        for outcome in (accepted,excluded):
            valid = outcome.pop("expected_filter")
            with self.assertRaises(ValueError):
                inspect_scan(trace,rows,time_ns(),30_000_000_000,None)
            for mismatch in (not valid, None, int(valid)):
                outcome["expected_filter"] = mismatch
                with self.assertRaises(ValueError):
                    inspect_scan(trace,rows,time_ns(),30_000_000_000,None)
            outcome["expected_filter"] = valid

    def test_scan_binds_retained_roster_to_original_attempt(self):
        from copy import deepcopy
        from analysis.cryp13.coverage_binding import selection_record, selection_profile
        from analysis.cryp13.scan_evidence import DEX_FEEDS, external_policy
        active = ["fresh", "retained-a", "retained-b"]
        trace, rows = self.scan(active)
        for outcome in trace["outcomes"]:
            outcome["expected_filter"] = True
        trace["discovery"] = discovery_roster(active[:1], ())
        trace["dex_feeds"] = [[key, int(i == 0)] for i, key in enumerate(DEX_FEEDS)]
        trace["external"] = dict(whale="empty",gecko="refreshed",cache="a"*64,policy=external_policy({}))
        ranks = [(1,1,3), (0,1,2), (0,1,1)]
        trace["selection"] = selection_record(trace, active, active, 100, "b"*64, ranks)
        self.assertTrue(inspect_scan(trace, rows, time_ns(), 30_000_000_000, None)["complete"])
        for change in ("drop", "replace", "cap", "attempt", "scanner", "active",
                       "dex_count", "refresh", "old_proof", "remove_dex", "remove_external",
                       "remove_cache", "remove_age"):
            with self.subTest(change=change):
                bad, candidates = deepcopy((trace, rows))
                proof = bad["selection"]
                if change == "drop":
                    bad["active"] -= 1
                    bad["selected"].pop()
                    bad["outcomes"].pop()
                    candidates.pop()
                    proof["ranks"].pop()
                    proof["profile"] = selection_profile(ranks[:-1], 2)
                elif change == "replace":
                    bad["selected"][-1] = "substitute"
                    bad["outcomes"][-1].update(address="substitute", mint="substitute")
                    candidates[-1]["token_address"] = "substitute"
                elif change == "cap":
                    proof["cap"] = 2
                elif change == "attempt":
                    bad["attempt"] += 1
                elif change == "dex_count":
                    bad["dex_feeds"][0][1] += 1
                elif change == "refresh":
                    bad["external"]["policy"]["refresh"] += 60
                elif change == "remove_dex":
                    del bad["dex_feeds"]
                elif change == "remove_external":
                    del bad["external"]
                elif change == "remove_cache":
                    del bad["external"]["cache"]
                elif change == "remove_age":
                    bad["external"].update(gecko="cached",age=1)
                    bad["selection"] = selection_record(bad,active,active,100,"b"*64,ranks)
                    del bad["external"]["age"]
                elif change == "old_proof":
                    from analysis.cryp13.fixture_evidence import digest
                    proof["attempt_sha256"] = digest([
                        bad["session"],bad["attempt"],bad["started"],bad["active"],bad["selected"],
                        proof["cap"],proof["scanner_sha256"],proof["active_sha256"],
                        proof["profile"],bad["discovery"]])
                else:
                    proof[change + "_sha256"] = "c"*64
                with self.assertRaises(ValueError):
                    inspect_scan(bad, candidates, time_ns(), 30_000_000_000, None)

    def test_external_cache_rejects_missing_evidence_and_skipped_attempts(self):
        from analysis.cryp13.coverage_binding import selection_record
        from analysis.cryp13.scan_evidence import DEX_FEEDS, external_policy
        tick = 60_000_000_000
        trace,rows = self.scan(["accepted"], clock=lambda:tick)
        trace["outcomes"][0]["expected_filter"] = True
        trace["discovery"] = discovery_roster(trace["selected"], ())
        trace["dex_feeds"] = [[key,0] for key in DEX_FEEDS]

        def read(prior=None):
            # Each simulated attempt has its own selection record.
            trace["selection"] = selection_record(trace,trace["selected"],trace["selected"],
                                                  100,"b"*64,[(1,1,1)])
            return inspect_scan(trace,rows,tick,30_000_000_000,prior)

        self.assertFalse(read()["roster_fresh"])
        trace["external"] = dict(whale="empty",gecko="refreshed",cache="a"*64,policy=external_policy({}))
        first = read()
        tick += 60_000_000_000
        trace["started"] = tick
        trace["scan_returned"] = tick
        trace["outcomes"][0].update(requested=tick, received=tick, appended=tick)
        trace["attempt"] = 2
        trace["external"].update(gecko="cached",age=60)
        hit = read(first)
        self.assertEqual(hit["consecutive_rosters"],0)
        self.assertEqual(hit["request_window"]["consecutive_complete"],2)
        self.assertFalse(hit["roster_fresh"])
        trace["external"]["whale"] = "missing"
        self.assertFalse(read(first)["complete"])
        trace["external"]["whale"] = "read"
        trace["attempt"] = 3
        self.assertFalse(read(first)["complete"])
        trace["attempt"] = 2
        trace["session"] += 1
        self.assertFalse(read(first)["complete"])

    def test_roster_and_cache_do_not_cross_policy_changes(self):
        from analysis.cryp13.coverage_binding import selection_record
        from analysis.cryp13.scan_evidence import DEX_FEEDS, external_policy
        def read(attempt, prior=None, *, cached=False, scanner="b"*64, cap=100,
                 refresh=300, quote="e"*64, drift=False):
            tick = attempt*60_000_000_000
            trace, rows = self.scan(["accepted"], clock=lambda:tick)
            trace.update(attempt=attempt, quote_policy_sha256=quote, quote_drift=drift)
            trace["outcomes"][0]["expected_filter"] = True
            trace["discovery"] = discovery_roster(trace["selected"], ())
            trace["dex_feeds"] = [[key, 1] for key in DEX_FEEDS]
            trace["external"] = dict(whale="empty", gecko="refreshed", cache="a"*64,
                                     policy=external_policy(dict(GECKO_DISCOVERY_REFRESH_SECONDS=refresh)))
            if cached:
                trace["external"].update(gecko="cached", age=60)
            trace["selection"] = selection_record(trace, trace["selected"], trace["selected"],
                                                  cap, scanner, [(1,1,1)])
            return inspect_scan(trace, rows, tick, 30_000_000_000, prior)

        prior = read(1)
        self.assertEqual(read(2, prior, cached=True)["request_window"]["consecutive_complete"], 2)
        previous = dict(prior)
        del previous["continuity_sha256"]
        self.assertFalse(read(2, previous, cached=True)["complete"])
        self.assertRaises(ValueError, read, 2, prior, quote=None)
        for drift in (True, 0, None):
            self.assertRaises(ValueError, read, 2, prior, drift=drift)
        for changes in (dict(scanner="c"*64), dict(cap=99), dict(refresh=600), dict(quote="d"*64)):
            with self.subTest(changes=changes):
                stale = read(2, prior, cached=True, **changes)
                self.assertFalse(stale["complete"])
                self.assertEqual(stale["consecutive_rosters"], 0)
                self.assertEqual(stale["request_window"]["consecutive_complete"], 0)
                fresh = read(2, prior, **changes)
                self.assertEqual(fresh["consecutive_rosters"], 1)
                hit = read(3, fresh, cached=True, **changes)
                self.assertEqual(hit["request_window"]["consecutive_complete"], 2)
                self.assertEqual(hit["consecutive_rosters"], 0)

    def test_cache_age_must_fit_the_original_refresh_across_all_attempts(self):
        from analysis.cryp13.coverage_binding import selection_record
        from analysis.cryp13.scan_evidence import DEX_FEEDS, external_policy
        unit = 1_000_000_000

        def read(slot, age=None, prior=None, *, offset=0, duration=0):
            start = (1000 + slot*60)*unit + offset
            end = start + duration
            ticks = iter((start, end, end, end, end))
            trace, rows = self.scan(["accepted"], clock=lambda:next(ticks))
            trace.update(attempt=slot+1, discovery=discovery_roster(trace["selected"], ()),
                         dex_feeds=[[key, 1] for key in DEX_FEEDS])
            trace["outcomes"][0]["expected_filter"] = True
            trace["external"] = dict(whale="empty", gecko="refreshed", cache="a"*64,
                                     policy=external_policy({}))
            if age is not None:
                trace["external"].update(gecko="cached", age=age)
            trace["selection"] = selection_record(trace, trace["selected"], trace["selected"],
                                                  100, "b"*64, [(1,1,1)])
            result = inspect_scan(trace, rows, end, 30*unit, prior)
            return json.loads(json.dumps(result))

        first = read(0)
        hit = read(1, 60, first)
        self.assertEqual(hit["request_window"]["consecutive_complete"], 2)
        self.assertEqual(hit["consecutive_rosters"], 0)
        self.assertTrue(first["request_window"]["discovery_this_scan"])
        for age in (0.5, 30, 60):
            cached = read(1, age, first, offset=int((age-60)*unit))
            self.assertTrue(cached["complete"])
            self.assertFalse(cached["roster_fresh"])
            self.assertFalse(cached["prospective_confirmation_allowed"])
            self.assertEqual(cached["request_window"], dict(
                ttl_ns=30*unit, candidates=1, filtered=0, discovery_this_scan=False,
                consecutive_complete=2))
        refreshed = read(2, prior=hit)
        self.assertTrue(refreshed["roster_fresh"])
        self.assertEqual(refreshed["consecutive_rosters"], 1)
        self.assertEqual(refreshed["request_window"]["consecutive_complete"], 3)
        old = dict(hit, roster_fresh=True, consecutive_rosters=2)
        del old["request_window"]
        self.assertEqual(read(2, prior=old)["consecutive_rosters"], 1)
        for invalid in (60, 119, 121):
            with self.subTest(age=invalid):
                bad = read(2, invalid, hit)
                self.assertFalse(bad["complete"])
                self.assertIsNone(bad["selected_diagnostic"]["external"]["cache"])
                self.assertFalse(read(3, 180, bad)["complete"])
                self.assertEqual(read(3, prior=bad)["consecutive_rosters"], 1)

        # Adjacent pairs can each overlap without a common refresh time.
        wide = read(0, duration=2*unit)
        narrow = read(1, 59, wide)
        self.assertTrue(narrow["complete"])
        self.assertFalse(read(2, 120, narrow)["complete"])
        self.assertTrue(read(2, 119, narrow)["complete"])

        # A late discovery call is bounded by the first request, not by lab time.
        jitter = read(1, 60.25, first, duration=unit//2)
        self.assertTrue(jitter["complete"])
        self.assertFalse(jitter["roster_fresh"])
        self.assertFalse(read(2, 120.75, jitter, duration=unit//2)["complete"])
        before = read(1, 299.5, first, offset=239*unit+unit//2)
        self.assertTrue(before["complete"])
        edge = read(1, 299.5, first, offset=239*unit+unit//2, duration=unit//2)
        self.assertFalse(edge["complete"])

    def test_discovery_failures_preserve_control_and_break_continuity(self):
        import market_scanner_2 as scanner
        from unittest.mock import patch
        from analysis.cryp13.scan_evidence import DEX_FEEDS, external_policy
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)/"market_scanner_2.py"
            target.write_bytes(Path(scanner.__file__).read_text(encoding="utf8").encode())
            subprocess.run(["git","apply","--whitespace=error","-"],cwd=tmp,check=True,
                           env=os.environ.copy(),input=(HERE/"disabled-discovery.patch").read_text(encoding="utf8").encode())
            env = dict(print=Mock())
            exec(compile(target.read_bytes(),str(target),"exec"),env)
        trace,rows = self.scan(["accepted"])
        trace["external"] = dict(whale="empty",gecko="refreshed",cache="d"*64,policy=external_policy({}))
        trace["outcomes"][0]["expected_filter"] = True
        trace["attempt"] = 2
        from analysis.cryp13.coverage_binding import selection_record
        trace["discovery"] = discovery_roster(trace["selected"], ())
        earlier = dict(trace, attempt=1, started=trace["started"]-1,
                       dex_feeds=[[key,1] for key in DEX_FEEDS])
        earlier["selection"] = selection_record(earlier, earlier["selected"], earlier["selected"],
                                                100, "b"*64, [(1,1,1)]*earlier["active"])
        prior = inspect_scan(earlier, rows, time_ns(), 30_000_000_000, None)
        def read():
            trace["selection"] = selection_record(trace,trace["selected"],trace["selected"],
                                                  100,"b"*64,[(1,1,1)]*trace["active"])
            return inspect_scan(trace,rows,time_ns(),30_000_000_000,prior)
        self.assertFalse(read()["roster_fresh"])
        faults = {
            "timeout": None,
            "mapping": {},
            "missing_address": [dict(chainId="solana")],
            "padded_chain": [dict(chainId="solana ", tokenAddress="omitted")],
            "case_alias": [dict(chainId="Solana", tokenAddress="omitted")],
            "padded_address": [dict(chainId="solana", tokenAddress=" padded")],
            "mixed": [dict(chainId="solana", tokenAddress="accepted"),
                      dict(chainId=" SOLANA", tokenAddress="omitted")],
        }
        for failed in (None,*DEX_FEEDS):
            for fault, malformed in faults.items():
                def fake(url,**kwargs):
                    if failed and url.endswith(failed):
                        if fault=="timeout":
                            raise TimeoutError("untrusted response")
                        payload = malformed
                    else:
                        payload = [] if url.endswith(DEX_FEEDS[0]) else [
                            dict(chainId="ethereum",tokenAddress="other"),
                            dict(chainId="solana",tokenAddress="accepted")]
                    return SimpleNamespace(raise_for_status=lambda:None,json=lambda:payload)

                with patch.object(scanner.requests,"get",side_effect=fake) as get:
                    original = scanner.discover_tokens()
                    before = list(get.call_args_list)
                    trace["dex_feeds"] = []
                    self.assertEqual(env["discover_tokens_with_outcomes"](trace["dex_feeds"]),original)
                    self.assertEqual(get.call_args_list,before+before)
                    self.assertEqual(len(before),3)
                report = read()
                self.assertEqual(report["complete"],failed is None, (failed, fault))
                self.assertEqual(report["consecutive_rosters"],2 if failed is None else 0)
                self.assertNotIn("untrusted",json.dumps(report))
                counts = report["selected_diagnostic"]["dex_feeds"]
                if failed:
                    self.assertIsNone(counts[failed])
                else:
                    self.assertEqual(list(counts.values()),[0,1,1])
        trace["dex_feeds"].reverse()
        self.assertRaises(ValueError,read)
        trace["dex_feeds"].pop()
        self.assertRaises(ValueError,read)

    def test_scanner_stamp_at_selection_even_if_cap_restored_before_return(self):
        from unittest.mock import patch
        import market_scanner_2 as ms
        from analysis.cryp13.coverage_binding import scanner_binding
        settings = dict(PERSISTENT_WATCH_HOURS=1,UNIVERSE_RETENTION_HOURS=1,
                        MAX_ACTIVE_SCAN_TOKENS=100)
        baseline = scanner_binding(ms,settings)
        changed = scanner_binding(ms,dict(settings,MAX_ACTIVE_SCAN_TOKENS=99))
        self.assertNotEqual(baseline,changed)

        def response(url,**kwargs):
            if url.endswith("/fixture"):
                settings["MAX_ACTIVE_SCAN_TOKENS"] = 100
                payload = []
            else:
                settings["MAX_ACTIVE_SCAN_TOKENS"] = 99
                payload = [dict(chainId="solana",tokenAddress="fixture")]
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:payload)

        env = dict(ms=ms,datetime=datetime,print=Mock(),load_previous_snapshots=dict,
                   external_discovery_tokens=lambda *_: {},parse_iso_datetime=datetime.fromisoformat,
                   scanner_max_tokens=lambda:ms.MAX_TOKENS_PER_RUN,scanner_request_delay=lambda:0,
                   time=SimpleNamespace(time_ns=time_ns,sleep=Mock()))
        exec(self.code,env)
        with tempfile.TemporaryDirectory() as tmp, patch.object(ms,"DATA_DIR",tmp), \
                patch.object(ms,"SNAPSHOT_DIR",str(Path(tmp)/"snapshots")), \
                patch.object(ms,"UNIVERSE_FILE",str(Path(tmp)/"universe.json")), \
                patch.object(ms.requests,"get",side_effect=response) as get:
            trace = {}
            self.assertEqual(env["scan_candidates"](settings,trace),[])
            self.assertEqual(get.call_count,4)
            self.assertEqual(trace["selected"],["fixture"])
            self.assertEqual(trace["before_discovery"],baseline)
            self.assertEqual(trace["after_selection"],changed)
            self.assertEqual(trace["after_scan"],baseline)
            self.assertEqual(scanner_binding(ms,settings),baseline)
            self.assertNotIn("MAX_ACTIVE_SCAN_TOKENS",json.dumps(trace))

    def test_frozen_discovery_uses_the_original_order_and_one_request_per_selection(self):
        from unittest.mock import patch
        import market_scanner_2 as ms
        from analysis.cryp13.coverage_binding import check_selection
        from analysis.cryp13.fixture_evidence import digest
        # Give one late discovery priority and exclude one earlier ordinary mint.
        discovery = {f"mint{i}":dict(source="GECKO_NEW_POOL") for i in range(27)}
        discovery["mint26"]["source"] = "WHALE"
        expected = ["mint26"]+list(discovery)[:25]

        def exercise(original,mutate):
            settings = dict(PERSISTENT_WATCH_HOURS=1,UNIVERSE_RETENTION_HOURS=1,
                            MAX_ACTIVE_SCAN_TOKENS=26,unrelated="omit")
            requests = []
            def response(url,**kwargs):
                if "/token-pairs/" in url:
                    requests.append(url.rsplit("/",1)[-1])
                    settings["MAX_ACTIVE_SCAN_TOKENS"] = 26
                elif mutate:
                    settings["MAX_ACTIVE_SCAN_TOKENS"] = 25
                return SimpleNamespace(raise_for_status=lambda:None,json=lambda:[])

            def external(source,evidence=None):
                self.assertEqual(source["MAX_ACTIVE_SCAN_TOKENS"],26)
                if not original:
                    self.assertNotIn("unrelated",source)
                    with self.assertRaises(TypeError):
                        source["MAX_ACTIVE_SCAN_TOKENS"] = 25
                return discovery

            env = dict(ms=ms,datetime=datetime,print=Mock(),load_previous_snapshots=dict,
                       external_discovery_tokens=external,parse_iso_datetime=Mock(wraps=datetime.fromisoformat),
                       scanner_max_tokens=lambda:ms.MAX_TOKENS_PER_RUN,scanner_request_delay=lambda:0,
                       time=SimpleNamespace(time_ns=time_ns,sleep=Mock()))
            exec(compile_scan(original=True) if original else self.code,env)
            trace = dict(session=1,attempt=2,started=time_ns())
            with tempfile.TemporaryDirectory() as tmp, patch.object(ms,"DATA_DIR",tmp), \
                    patch.object(ms,"SNAPSHOT_DIR",str(Path(tmp)/"snapshots")), \
                    patch.object(ms,"UNIVERSE_FILE",str(Path(tmp)/"universe.json")), \
                    patch.object(ms.requests,"get",side_effect=response) as get:
                options = {} if original else dict(scan_trace=trace)
                self.assertEqual(env["scan_candidates"](settings,**options),[])
                self.assertEqual(get.call_count,3+len(expected))
            self.assertEqual(env["parse_iso_datetime"].call_count,len(discovery))
            self.assertEqual(requests,expected)
            if not original:
                self.assertEqual(trace["selected"],requests)
                self.assertEqual(trace["active"],27)
                self.assertEqual(trace["discovery"], discovery_roster([], discovery))
                self.assertEqual(trace["selection"]["active_sha256"],digest(expected+["mint25"]))
                self.assertEqual(trace["after_selection"]!=trace["before_discovery"],mutate)
                self.assertNotIn("omit",json.dumps(trace))
                report = inspect_scan(trace,[],time_ns(),30_000_000_000,None)
                self.assertEqual(report["selected_diagnostic"]["no_pair"],26)
                profile = report["selected_diagnostic"]["selection"]["profile"]
                self.assertNotIn("ranks",report["selected_diagnostic"]["selection"])
                self.assertEqual(profile["selected"],dict(at_boundary=25,counts={
                    "discovered_whale":1,"discovered_gecko":25}))
                self.assertEqual(profile["excluded"],dict(at_boundary=1,counts={"discovered_gecko":1}))
                self.assertFalse(report["complete"])
                trace["enriched_sha256"] = digest([])
                check_selection(trace,ms,settings,[])
                with self.assertRaises(ValueError):
                    check_selection(dict(trace,selected=requests[::-1]),ms,settings,[])
                with self.assertRaises(ValueError):
                    check_selection(dict(trace,attempt=3),ms,settings,[])
            return requests

        control = exercise(True,False)
        self.assertEqual(exercise(False,False),control)
        self.assertEqual(exercise(False,True),control)

    def test_discovery_union_precedes_selection_and_deduplicates_sources(self):
        from analysis.cryp13.coverage_binding import selection_record
        trace = dict(session=1, attempt=1, started=2)
        active = ["b", "a", "retained"]
        ranks = [(1, 3, 8), (1, 1, 8), (0, 1, 7)]
        trace["discovery"] = discovery_roster(["a", "a", "b"], {"b": {}})
        self.assertEqual(trace["discovery"], discovery_roster(["b", "a"], ()))
        self.assertNotEqual(discovery_roster(["a", "a"], ()), trace["discovery"])
        proof = selection_record(trace, active, active[:1], 1, "a"*64, ranks)
        self.assertEqual(proof["fresh_sha256"], trace["discovery"]["sha256"])
        # The missing or substituted address is outside the selected prefix.
        for roster, keys in [(["b", "retained"], [ranks[0], ranks[-1]]),
                             (["b", "other", "retained"], ranks),
                             (active, [ranks[0], (0, 1, 8), ranks[-1]])]:
            with self.assertRaises(ValueError):
                selection_record(trace, roster, roster[:1], 1, "a"*64, keys)
        self.assertRaises(ValueError, discovery_roster, ["a "], ())

    def test_discovery_consumer_recounts_and_checks_membership(self):
        from copy import deepcopy
        from analysis.cryp13.coverage_binding import selection_record, check_discovery
        active = ["a", "b", "retained"]
        trace = dict(session=1, attempt=1, started=2, selected=active,
                     discovery=discovery_roster(["a"], ["b"]))
        proof = selection_record(trace, active, active, 3, "a"*64,
                                 [(1, 3, 7), (1, 1, 7), (0, 1, 6)])
        check_discovery(trace, proof)
        for count in (True, 2.0, 1, 3):
            broken = deepcopy(trace)
            broken["discovery"]["distinct"] = count
            self.assertRaises(ValueError, check_discovery, broken, proof)
        other = discovery_roster(["a", "other"], ())
        self.assertRaises(ValueError, check_discovery, dict(trace, discovery=other),
                          dict(proof, fresh_sha256=other["sha256"]))
        self.assertRaises(ValueError, check_discovery, dict(trace, discovery=None), proof)
        self.assertRaises(ValueError, check_discovery, trace, dict(proof, fresh_sha256="f"*64))

    def test_discovery_priority_and_split_boundary(self):
        from analysis.cryp13.coverage_binding import selection_profile
        keys = [(1,2,10),(1,1,10)]+[(0,2,8)]*3+[(0,1,9)]
        profile = selection_profile(keys,3)
        self.assertEqual(profile["selected"],dict(at_boundary=1,counts={
            "discovered_gecko":1,"discovered_dex":1,"retained_gecko":1}))
        self.assertEqual(profile["excluded"],dict(at_boundary=2,counts={
            "retained_gecko":2,"retained_dex":1}))
        self.assertEqual(selection_profile(keys,6)["selected"]["at_boundary"],0)
        self.assertEqual(selection_profile([],0)["excluded"]["counts"],{})
        self.assertRaises(ValueError,selection_profile,keys[::-1],3)
        self.assertRaises(ValueError,selection_profile,[(1,1,float("nan"))],1)

    def test_rehashed_profile_cannot_override_observed_ranks(self):
        from copy import deepcopy
        import market_scanner_2 as ms
        from analysis.cryp13.coverage_binding import freeze_selection, selection_record, check_selection
        from analysis.cryp13.fixture_evidence import digest
        settings = dict(MAX_ACTIVE_SCAN_TOKENS=25)
        _,cap,stamp,_ = freeze_selection(ms,settings)
        active = [str(i) for i in range(28)]
        selected = active[:cap]
        ranks = [(1,1,7)]*22+[(0,2,5)]*5+[(0,2,4)]
        trace = dict(session=1,attempt=1,started=2,active=len(active),selected=selected,
                     enriched_sha256=digest([]))
        trace["discovery"] = discovery_roster(active[:22], ())
        trace["selection"] = selection_record(trace,active,selected,cap,stamp,ranks)
        check_selection(trace,ms,settings,[])
        for mutate in (
            lambda p:p.update(extra=1),
            lambda p:p.pop("excluded"),
            lambda p:p["selected"].update(extra=2),
            lambda p:p["selected"]["counts"].update(discovered_dex=21),
            lambda p:p["excluded"]["counts"].update(retained_gecko=4),
            lambda p:p["selected"]["counts"].update(discovered_dex=21,retained_gecko=4),
            lambda p:p["excluded"]["counts"].update(retained_gecko=2,unknown=1),
            lambda p:p["excluded"]["counts"].update(retained_gecko=3.0),
            lambda p:p["selected"].update(at_boundary=True),
            lambda p:p["selected"].update(at_boundary=2),
            lambda p:p["excluded"].update(at_boundary=3),
            lambda p:p.update(ranks_sha256="f"*64),
        ):
            bad = deepcopy(trace)
            proof = bad["selection"]
            mutate(proof["profile"])
            proof["attempt_sha256"] = digest([1,1,2,len(active),selected,cap,stamp,
                                              proof["active_sha256"],proof["profile"],bad["discovery"],{}])
            with self.assertRaises(ValueError):
                check_selection(bad,ms,settings,[])
        del trace["selection"]["ranks"]
        with self.assertRaises(ValueError):
            check_selection(trace,ms,settings,[])

    def test_selection_rejects_wrong_prefix_mutable_settings_and_changed_enrichment(self):
        import market_scanner_2 as ms
        from analysis.cryp13.coverage_binding import freeze_selection, selection_record, check_selection
        from analysis.cryp13.fixture_evidence import digest
        from analysis.cryp13.producer_capture import snapshot
        self.assertRaises(ValueError,freeze_selection,ms,dict(PERSISTENT_WATCH_HOURS=[]))
        _,cap,stamp,_ = freeze_selection(ms,{})
        self.assertEqual(cap,min(100,ms.MAX_TOKENS_PER_RUN))
        selected = ["a","b"]
        trace = dict(session=1,attempt=1,started=2,active=2,selected=selected)
        trace["discovery"] = discovery_roster(selected, ())
        self.assertRaises(ValueError,selection_record,trace,selected,selected[::-1],cap,stamp,[(1,1,1)]*2)
        self.assertRaises(ValueError,selection_record,trace,["a","a"],["a","a"],cap,stamp,[(1,1,1)]*2)
        trace["selection"] = selection_record(trace,selected,selected,cap,stamp,[(1,1,1)]*2)
        # The producer re-ranks after enrichment. Freeze that order separately.
        rows = [dict(token_address=m,price_usd=1) for m in selected[::-1]]
        trace["enriched_sha256"] = digest([snapshot(c) for c in rows])
        check_selection(trace,ms,{},rows)
        self.assertRaises(ValueError,check_selection,trace,ms,{},rows[::-1])
        trace["selection"]["profile"]["selected"]["at_boundary"] = 1
        self.assertRaises(ValueError,check_selection,trace,ms,{},rows)
        trace["selection"]["profile"]["selected"]["at_boundary"] = 0
        rows[0]["price_usd"] = 2
        self.assertRaises(ValueError,check_selection,trace,ms,{},rows)

    def legacy_scan(self, addresses):
        trace, rows = self.scan(addresses)
        # This mock scanner cannot freeze selection. Explicitly construct
        # the older fixture format for tests of pre-instrumentation records.
        for key in ("before_discovery", "after_selection", "after_scan"):
            self.assertIsNone(trace.pop(key))
        return trace, rows

    def test_failed_capture_retains_diagnostics_but_cannot_claim_freshness(self):
        trace, rows = self.scan(["accepted"])
        legacy, _ = self.legacy_scan(["accepted"])
        def read(data):
            return inspect_scan(data, rows, time_ns(), 30_000_000_000, None, legacy_fixture=True)
        for data in (legacy, dict(legacy,legacy_fixture=True)):
            blocked = inspect_scan(data, rows, time_ns(), 30_000_000_000, None)
            self.assertFalse(blocked["roster_fresh"] or blocked["complete"])
            self.assertEqual(blocked["selection_scope"], "missing_selection")
        diagnostic = read(legacy)
        self.assertTrue(diagnostic["roster_fresh"])
        self.assertEqual(diagnostic["selection_scope"], "legacy_analysis_only")
        self.assertFalse(diagnostic["prospective_confirmation_allowed"])
        for key in ("before_discovery", "after_selection", "after_scan",
                    "dex_feeds", "external", "selection"):
            with self.subTest(key=key):
                self.assertFalse(read(dict(legacy, **{key:None}))["complete"])
        legacy["outcomes"][0]["expected_filter"] = True
        for current in (trace, legacy):
            result = read(current)
            self.assertEqual(result["counts"]["candidate"], 1)
            self.assertIsNotNone(result["timing"])
            self.assertFalse(result["roster_fresh"])
            self.assertEqual(result["consecutive_rosters"], 0)

    def test_coverage_counts_and_source_age(self):
        trace,rows = self.scan(["accepted","excluded","bad","empty","capped"],4)
        result = inspect_scan(trace,rows,time_ns(),30_000_000_000,None)
        self.assertEqual(result["counts"],dict(candidate=1,filtered=1,error=1,no_pair=1))
        self.assertEqual(result["capped"],1)
        self.assertFalse(result["complete"])
        trace,rows = self.legacy_scan(["accepted","excluded"])
        self.assertTrue(inspect_scan(trace,rows,time_ns(),30_000_000_000,None,legacy_fixture=True)["roster_fresh"])
        self.assertFalse(inspect_scan(trace,rows,time_ns()+31_000_000_000,30_000_000_000,None,legacy_fixture=True)["roster_fresh"])
        self.assertRaises(ValueError,inspect_scan,trace,[],time_ns(),30_000_000_000,None)
        trace["outcomes"][0]["mint"] = "other"
        self.assertRaises(ValueError,inspect_scan,trace,rows,time_ns(),30_000_000_000,None)

    def test_request_window_counts_successful_queries_without_inferring_quote_freshness(self):
        trace,rows = self.scan(["a","excluded","bad","b","empty"], clock=lambda:100)
        for outcome in trace["outcomes"][1:]:
            for key in ("requested","received","appended","failed"):
                if key in outcome:
                    outcome[key] = 110
        trace["scan_returned"] = 110
        for checked,candidates,filtered in ((130,2,1),(131,1,1),(141,0,0)):
            report = inspect_scan(trace,rows,checked,30,None)
            self.assertFalse(report["roster_fresh"])
            self.assertFalse(report["prospective_confirmation_allowed"])
            self.assertEqual(report["request_window"],dict(
                ttl_ns=30,candidates=candidates,filtered=filtered,
                discovery_this_scan=False,consecutive_complete=0))

    def test_selected_diagnostic_does_not_release_cap_hold(self):
        from analysis.cryp13.fixture_evidence import digest
        def read(addresses):
            trace,rows = self.scan(addresses,2)
            return inspect_scan(trace,rows,time_ns(),30_000_000_000,None)
        report = read(["accepted","excluded","outside"])
        diag = report["selected_diagnostic"]
        self.assertEqual(diag,dict(scope="offline_selected_control_roster",active=3,
            selected=2,excluded=1,ordered_sha256=digest(["accepted","excluded"]),
            candidates=1,filtered=1,failed=0,no_pair=0,outcomes_complete=True,
            grants_eligibility=False))
        self.assertFalse(report["complete"])
        self.assertFalse(report["roster_fresh"])
        self.assertEqual(report["consecutive_rosters"],0)
        reverse = read(["excluded","accepted","outside"])["selected_diagnostic"]
        self.assertNotEqual(reverse["ordered_sha256"],diag["ordered_sha256"])
        for problem in ("bad","empty"):
            result = read(["accepted",problem,"outside"])
            self.assertFalse(result["selected_diagnostic"]["outcomes_complete"])
            self.assertFalse(result["roster_fresh"])

    def test_enrichment_stages_reconcile_and_reject_incomplete_timing(self):
        from analysis.cryp13.scan_evidence import ENRICHMENT_STAGES
        ticks = iter([1,2,3,3,4])
        trace,rows = self.scan(["accepted"],clock=lambda:next(ticks))
        stages = [[name,i+5] for i,name in enumerate(ENRICHMENT_STAGES)]
        def read(current):
            return inspect_scan(current,rows,25,30,None,lab_start=21)
        self.assertRaises(ValueError,read,dict(trace,stages=stages))
        trace["enriched"] = 17
        self.assertNotIn("stages_ns",read(trace)["timing"])
        timing = read(dict(trace,stages=stages))["timing"]
        self.assertEqual(sum(timing["stages_ns"].values()),timing["enrichment_ns"])
        self.assertEqual(timing["stages_ns"]["final_sort_and_entry"],4)
        self.assertEqual(timing["stages_ns"]["holders"],1)
        for bad in (stages[:-1],stages[::-1],stages+[stages[-1]],None,
                    stages[:-1]+[["ai",10]],stages[:-1]+[["ai",18]],
                    stages[:-1]+[["ai",True]],stages[:-1]+[["ai",13.0]]):
            self.assertRaises(ValueError,read,dict(trace,stages=bad))

    def test_lab_start_bounds_observed_events_without_enrichment_stamp(self):
        rows = [dict(token_address="A")]
        outcome = dict(address="A", status="candidate", mint="A", base_matches=True,
                       requested=3, received=4)
        trace = dict(session=1, attempt=1, started=2, selected=["A"], active=1,
                     outcomes=[outcome])
        def inspect(data, start=5):
            return inspect_scan(data, rows, 10, 30, None, lab_start=start, legacy_fixture=True)
        self.assertTrue(inspect(trace)["roster_fresh"])
        timed = dict(trace, scan_returned=5, outcomes=[dict(outcome, appended=5)])
        self.assertTrue(inspect(timed)["roster_fresh"])
        for start in (True, 1, 5.0, 11):
            self.assertRaises(ValueError, inspect, trace, start)
        for bad in (dict(trace, invalid=True), dict(trace, outcomes=[dict(outcome, received=6)]),
                    dict(trace, scan_returned=6), dict(timed, scan_returned=6),
                    dict(timed, scan_returned=6, outcomes=[dict(outcome, appended=6)])):
            self.assertRaises(ValueError, inspect, bad)
        # In a scan-only diagnostic, the later return is still before check time.
        self.assertTrue(inspect_scan(dict(trace, scan_returned=6), rows, 10, 30, None, legacy_fixture=True)["roster_fresh"])

    def test_request_time_is_separate_from_enrichment(self):
        ticks = iter([1, 5,7,8, 10,13, 14,25, 26,31, 34])
        trace,rows = self.scan(["accepted","excluded","bad","empty"],clock=lambda:next(ticks))
        trace["enriched"] = 49
        report = inspect_scan(trace,rows,70,100,None,lab_start=52)
        self.assertFalse(report["complete"])
        self.assertEqual(report["timing"],dict(before_requests_ns=4,
            requests_ns=dict(candidate=2,filtered=3,error=11,no_pair=5),
            after_last_append=dict(elapsed_ns=26,requests_ns=dict(filtered=3,error=11,no_pair=5),
                                   other_ns=7),
            other_scan_ns=8,enrichment_ns=15,setup_ns=3,lab_to_check_ns=18))
        for key,value in (("scan_returned",30),("enriched",33),("enriched",53)):
            self.assertRaises(ValueError,inspect_scan,dict(trace,**{key:value}),rows,70,100,None,52)
        error = trace["outcomes"][2]
        self.assertEqual(error.pop("failed"),25)
        self.assertRaises(ValueError,inspect_scan,trace,rows,70,100,None,52)

    def test_append_boundaries_and_trailing_requests(self):
        ticks = iter([1,2,3,4,5,6,7,8,9,10,11,12])
        trace,rows = self.scan(["first","excluded","last","empty"],clock=lambda:next(ticks))
        def timing():
            return inspect_scan(trace,rows,13,30,None)["timing"]
        tail = timing()["after_last_append"]
        self.assertEqual(tail,dict(elapsed_ns=3,requests_ns=dict(no_pair=1),other_ns=2))
        first,filtered,last,empty = trace["outcomes"]
        for bad in (8.5,True,None,7,11):
            last["appended"] = bad
            self.assertRaises(ValueError,timing)
        last["appended"] = 9
        filtered["appended"] = 6
        self.assertRaises(ValueError,timing)
        del filtered["appended"]
        del first["appended"]
        self.assertRaises(ValueError,timing)
        del last["appended"]
        self.assertNotIn("after_last_append",timing())
        for addresses in (["empty"],["excluded"],["bad"]):
            trace,rows = self.scan(addresses,clock=lambda:1)
            self.assertNotIn("after_last_append",timing())
        trace,rows = self.scan(["first"],clock=lambda:1)
        self.assertEqual(timing()["after_last_append"],dict(elapsed_ns=0,requests_ns={},other_ns=0))
        trace["outcomes"][0]["appended"] = 2
        self.assertRaises(ValueError,timing)

    def test_observation_log_limit_does_not_define_the_scanner_roster(self):
        from test_cycle_parity import isolated, SETTINGS

        fixture = base.Inputs()
        fixture.setUp()
        addresses = [f"fixture{i}" for i in range(26)]
        with tempfile.TemporaryDirectory() as tmp, isolated(Path(tmp), False) as lab, \
                closing(sqlite3.connect(":memory:")) as db, \
                patch.dict(os.environ, {"PAPER_RESEARCH_LOG_TOP_N": "25"}):
            trace, _ = self.legacy_scan(addresses)
            # Put the strongest candidate just beyond the logged prefix.
            rows = [dict(fixture.c, token_address=mint, liquidity=10000,
                         quant_score_raw=3) for mint in addresses]
            rows[-1].update(liquidity=70000, quant_score_raw=96)
            quote = Mock(return_value={})
            run_cycle(lab.run_paper_research, rows, dict(SETTINGS), lab=lab, pilot_db=db,
                      freshness_ns=30_000_000_000, scan_trace=trace, integrity_lookup=quote,
                      data_quality={"helius_status": "AVAILABLE", "flags": ""})
            with lab.OBS_FILE.open(encoding="utf-8-sig", newline="") as stream:
                logged = list(csv.DictReader(stream))
            self.assertEqual([r["token_address"] for r in logged], addresses[:25])
            self.assertIn(addresses[-1], [call.args[0]["token_address"]
                                          for call in quote.call_args_list])
            (payload,), = db.execute("SELECT payload FROM cryp13_quote_coverage").fetchall()
            report = json.loads(payload)
            self.assertTrue(report["scan"]["complete"])
            self.assertEqual(report["scan"]["counts"]["candidate"], 26)
            self.assertIn(addresses[-1], [t["mint"] for t in report["timings"]])
            self.assertFalse(report["paper_execution_eligible"])
            self.assertFalse(report["order_allowed"])
            with self.assertRaises(ValueError):
                inspect_scan(trace, logged, time_ns(), 30_000_000_000, None)

    def test_persisted_scan_resets_on_skips_and_restart(self):
        with closing(sqlite3.connect(":memory:")) as db:
            def control(rows,settings,**kw):
                return "unchanged"
            for session,attempt,expected in ((1,1,1),(1,2,2),(1,4,1),(2,1,1)):
                trace,rows = self.legacy_scan(["accepted"])
                trace.update(session=session,attempt=attempt,enriched=time_ns())
                result = run_cycle(control,rows,{},lab=base.lab,pilot_db=db,
                                   freshness_ns=30_000_000_000,scan_trace=trace)
                self.assertEqual(result,"unchanged")
                item = db.execute("SELECT payload FROM cryp13_quote_coverage ORDER BY rowid DESC LIMIT 1").fetchone()
                report = json.loads(item[0])
                self.assertEqual(report["scan"]["consecutive_rosters"],expected)
                self.assertEqual(report["scan"]["attempt"],attempt)
                timing = report["scan"]["timing"]
                self.assertGreaterEqual(timing["enrichment_ns"],0)
                self.assertEqual(set(timing["requests_ns"]),{"candidate"})
                self.assertFalse(report["paper_execution_eligible"])
                self.assertNotIn("accepted",item[0])
