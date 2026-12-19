"""Replay the producer discovery functions with temporary CSV and in-memory HTTP only."""
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from analysis.cryp13.scan_evidence import external_status
from test_scan_evidence import compile_scan


class Discovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        names = ("external_discovery_tokens","discover_recent_whale_tokens",
                 "discover_gecko_new_pool_tokens","_gecko_relationship_mint",
                 "_valid_solana_mint","safe_number","_parse_utc_any")
        cls.original = compile_scan(original=True,functions=names)
        cls.proposed = compile_scan(functions=names)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.events = Path(directory.name)/"events.csv"
        self.header = "chain,confidence,token_mint,trade_time_utc,estimated_spend_usd\n"
        self.events.write_text(self.header,encoding="utf8")
        self.mint = "Z"*32
        self.payload = dict(data=[dict(relationships=dict(
            base_token=dict(data=dict(id="solana_"+self.mint))))])
        self.now = 1000
        self.error = False
        self.control,self.pilot = self.context(self.original),self.context(self.proposed)

    def context(self,code):
        def get(*args,**kwargs):
            if self.error:
                raise TimeoutError("synthetic")
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:self.payload)
        env = dict(active_smart_money_events_file=lambda:self.events,datetime=datetime,
                   timezone=timezone,csv=csv,print=Mock(),_warn_api_once=Mock(),
                   USDC_MINT="fixture",requests=SimpleNamespace(get=Mock(side_effect=get)),
                   time=SimpleNamespace(time=lambda:self.now),log_discovery_sources=Mock(),
                   _GECKO_DISCOVERY_CACHE=dict(fetched_at=0,tokens=[]))
        exec(code,env)
        return env

    def compare(self,previous=None,**settings):
        evidence = {}
        control = self.control["external_discovery_tokens"](settings)
        observed = self.pilot["external_discovery_tokens"](settings,evidence)
        self.assertEqual(control,observed)
        self.assertEqual(self.control["_GECKO_DISCOVERY_CACHE"],self.pilot["_GECKO_DISCOVERY_CACHE"])
        self.assertEqual(self.control["requests"].get.call_args_list,self.pilot["requests"].get.call_args_list)
        self.assertEqual(self.control["log_discovery_sources"].call_args_list,
                         self.pilot["log_discovery_sources"].call_args_list)
        tick = self.now*1_000_000_000
        report = external_status(evidence,previous,window_ns=(tick,tick))
        self.assertNotIn(self.mint,json.dumps(report))
        return report

    def test_refresh_opportunities_on_independent_synthetic_schedules(self):
        # Each run starts empty. Never renumber a subset of the control attempts.
        # This counts discovery opportunities, not verified market observations.
        for step,delays,expected in (
                (60,(0,), (30,6,1)),
                (300,(0,), (6,6,6)),
                (300,(5,0), (6,3,1)),
                (360,(29,0), (5,5,5))):
            with self.subTest(step=step,delays=delays):
                self.control = self.context(self.original)
                self.pilot = self.context(self.proposed)
                prior = None
                streak = longest = 0
                slots = range(0,1800,step)
                for i,due in enumerate(slots):
                    self.now = 1800000000+due+delays[i%len(delays)]
                    prior = self.compare(prior)
                    self.assertTrue(prior["complete"])
                    streak = streak+1 if prior["gecko"]=="refreshed" else 0
                    longest = max(longest,streak)
                self.assertEqual((len(slots),self.pilot["requests"].get.call_count,longest),expected)

    def test_cache_chain_requires_successful_refresh(self):
        first = self.compare()
        self.assertTrue(first["complete"])
        self.assertEqual((first["whale"],first["gecko"]),("empty","refreshed"))
        self.now += 299
        cached = self.compare(first)
        self.assertTrue(cached["complete"])
        self.assertEqual(cached["gecko"],"cached")
        self.now -= 1
        self.assertFalse(self.compare(cached)["complete"])
        self.now += 1
        self.assertFalse(self.compare()["complete"])
        self.assertFalse(self.compare(dict(first,cache="0"*64))["complete"])
        self.now += 1
        self.error = True
        fallback = self.compare(cached)
        self.assertEqual(fallback["gecko"],"fallback")
        self.assertFalse(fallback["complete"])
        self.assertIsNone(fallback["cache"])
        self.assertEqual(self.pilot["requests"].get.call_count,2)
        self.error = False
        self.assertTrue(self.compare(fallback)["complete"])

    def test_cache_clock_evidence_is_required_and_checked_after_roundtrip(self):
        unit = 1_000_000_000
        start = 1_800_000_000*unit
        data = dict(whale="empty", gecko="refreshed", cache="a"*64,
                    policy=dict(whale=True, gecko=True, refresh=300))
        def read(evidence, prior, window):
            return external_status(evidence, prior, window_ns=window)
        for window in (None, [], [True,start], [start,start-1], [start,start+300*unit]):
            self.assertFalse(read(data, None, window)["complete"])
        first = read(data, None, [start,start+10])
        first = json.loads(json.dumps(first))
        cached = dict(data, gecko="cached", age=0.1)
        tick = start+unit//10
        hit = read(cached, first, [tick,tick+10])
        self.assertTrue(hit["complete"])
        self.assertEqual(hit["refresh_window_ns"], [start,start+10])
        for age in (False, "0.1", -1, float("inf"), float("nan")):
            self.assertFalse(read(dict(cached,age=age), first, [tick,tick+10])["complete"])
        for change in (dict(refresh_window_ns=None), dict(discovery_window_ns=None),
                       dict(refresh_window_ns=[start+1,start+10]), dict(cache_age=0.01),
                       dict(gecko="fallback")):
            self.assertFalse(read(cached, dict(first,**change), [tick,tick+10])["complete"])
        self.assertFalse(read(cached, first, [start+9,tick])["complete"])
        next_hit = dict(cached, age=0.2)
        later = [start+unit//5,start+unit//5+10]
        self.assertTrue(read(next_hit, hit, later)["complete"])
        self.assertFalse(read(next_hit, dict(hit,cache_age=0.15), later)["complete"])

    def test_future_cache_and_malformed_refresh(self):
        first = self.compare()
        self.now -= 10
        self.assertFalse(self.compare(first)["complete"])
        self.now += 500
        self.payload = {}
        bad = self.compare(first)
        self.assertFalse(bad["complete"])
        self.assertEqual(bad["gecko"],"malformed")
        self.assertFalse(self.compare(bad)["complete"])
        self.now += 300
        self.payload = {"data":[]}
        self.assertTrue(self.compare(bad)["complete"])

    def test_whale_missing_corrupt_and_disabled(self):
        self.events.unlink()
        missing = self.compare()
        self.assertFalse(missing["complete"])
        self.assertEqual(missing["whale"],"missing")
        self.events.write_bytes(bytes([255]))
        self.assertEqual(self.compare(missing)["whale"],"error")
        self.events.write_text("chain,token_mint\n",encoding="utf8")
        self.assertEqual(self.compare(missing)["whale"],"malformed")
        self.events.write_text(self.header+"solana,verified\n",encoding="utf8")
        self.assertFalse(self.compare(missing)["complete"])
        disabled = self.compare(MULTISOURCE_DISCOVERY_ENABLED=0)
        self.assertTrue(disabled["complete"])
        self.assertEqual((disabled["whale"],disabled["gecko"]),("disabled","disabled"))
        self.assertEqual(self.pilot["requests"].get.call_count,1)

    def test_unusable_whale_rows_do_not_count_as_successful_empty_reads(self):
        now = datetime.now(timezone.utc).isoformat()
        for field,value in ((1,"not verified"),(2,"?"),(3,""),(3,"invalid"),
                            (3,"2100-01-01T00:00:00+00:00"),(4,"inf"),(4,"-1"),(4,"bad"),(4,"")):
            with self.subTest(field=field,value=value):
                row = ["solana","verified-existing-watch",self.mint,now,"500"]
                row[field] = value
                self.events.write_text(self.header+",".join(row)+"\n",encoding="utf8")
                report = self.compare(GECKO_DISCOVERY_ENABLED=0)
                self.assertEqual(report["whale"],"malformed")
                self.assertFalse(report["complete"])

    def test_size_shape_does_not_repair_ambiguous_numeric_input(self):
        now = datetime.now(timezone.utc).isoformat()
        for spend,flag in (("bad","1"),("500","2"),("500","1.5"),("500","unknown")):
            header = self.header.rstrip()+",is_first_meaningful_buy\n"
            row = f"solana,verified,{self.mint},{now},{spend},{flag}\n"
            self.events.write_text(header+row,encoding="utf8")
            report = self.compare(GECKO_DISCOVERY_ENABLED=0)
            self.assertFalse(report["complete"])

    def test_whale_precedence_preserved(self):
        now = datetime.now(timezone.utc).isoformat()
        self.events.write_text(self.header+f"solana,verified,{self.mint},{now},500\n",encoding="utf8")
        report = self.compare()
        self.assertTrue(report["complete"])
        self.assertEqual(report["whale"],"read")
        combined = self.pilot["log_discovery_sources"].call_args.args[0]
        self.assertEqual(combined[self.mint]["source"],"WHALE")
