import json
import unittest
from unittest.mock import patch

import test_cycle_inputs as base
from analysis.cryp13.producer_capture import observe
from analysis.cryp13.quote_coverage import check_write_window, summarize

S = 1_000_000_000
KEY = "dec13.regime_filtered.score_floor.1"


class WriteWindow(unittest.TestCase):
    def test_deadline_is_inclusive_and_clock_cannot_rewind(self):
        with patch("analysis.cryp13.quote_coverage.time_ns",
                   side_effect=[29*S,29*S-1,30*S,30*S+1]):
            self.assertIsNone(check_write_window(None))
            staged = check_write_window((S,30*S))
            self.assertEqual(staged,(29*S,30*S))
            with self.assertRaises(ValueError):
                check_write_window(staged)
            self.assertEqual(check_write_window(staged),(30*S,30*S))
            with self.assertRaises(ValueError):
                check_write_window(staged)


class Coverage(unittest.TestCase):
    def setUp(self):
        fixture = base.Inputs()
        fixture.setUp()
        out = []
        def run(rows,settings,**kw):
            lab = base.lab
            row = rows[0]
            row["paper_model_scores"] = {k:lab._model_score(row,spec,lab._regime(rows))
                                         for k,spec in lab.MODEL_SPECS.items()}
            kw["integrity_lookup"](row,1)
        with patch("analysis.cryp13.producer_capture.time_ns",side_effect=[S,3*S,6*S,10*S]), \
             patch("analysis.cryp13.producer_capture.monotonic_ns",side_effect=[0,2*S,5*S,9*S]):
            observe(run,[fixture.c],{},sink=out.append,
                    data_quality=dict(helius_status="DEGRADED",flags="test",other="omit"),
                    integrity_lookup=lambda *_:next(iter(fixture.cache.values())))
        self.record = json.loads(out[0])

    def report(self,now=11*S):
        with patch("analysis.cryp13.quote_coverage.time_ns",return_value=now):
            return summarize(self.record,{"NORMAL_TRADE_SIZE_USDC":1},30*S,lab=base.lab)

    def test_breakdown_and_no_credit(self):
        r = self.report()
        self.assertFalse(r["paper_execution_eligible"])
        self.assertFalse(r["order_allowed"])
        self.assertNotIn("models",r)
        self.assertEqual(r["data_quality"],dict(helius_status="DEGRADED",flags="test"))
        item = r["decisions"][KEY]
        self.assertEqual(item["status"],"matched")
        self.assertEqual(item["roundtrip_cost_pct"],1)
        t = r["timings"][item["timing_index"]]
        self.assertEqual(t["request_offset_ns"],2*S)
        self.assertEqual(t["callback_ns"],3*S)
        self.assertEqual(t["after_callback_ns"],4*S)
        self.assertEqual(t["receipt_age_ns"],5*S)
        self.assertEqual(self.report(32*S)["decisions"][KEY]["status"],"stale")

    def test_missing_is_distinct_from_rejection(self):
        self.record["events"] = []
        results = self.report()["decisions"]
        self.assertEqual(results[KEY]["status"],"unavailable")
        self.assertEqual(results[KEY]["reason"],"missing_receipt")
        self.assertEqual(results["dec13.regime_filtered.liquidity_usd.3"]["status"],"no_signal")

    def test_unusable_roundtrips_never_match_or_reveal_callback_text(self):
        from analysis.cryp13.producer_capture import legs
        event = self.record["events"][0]
        for source,expected in [
                (dict(passed=False,reasons=["private detail"]), "integrity_rejected"),
                (dict(error="private detail",passed=False), "callback_error"),
                (dict(passed=True,reasons=["private detail"]), "invalid_receipt"),
                ({}, "invalid_receipt")]:
            event["result"] = legs(source)
            self.assertNotIn("private detail",json.dumps(event))
            report = self.report()
            item = report["decisions"][KEY]
            self.assertEqual((item["status"],item["reason"]),("unavailable",expected))
            self.assertNotIn("timing_index",item)
            self.assertNotIn("roundtrip",report["timings"][0])
            self.assertFalse(any(d["status"]=="matched" for d in report["decisions"].values()))
        event["result"] = dict(passed=False,outcome="private detail")
        self.assertNotIn("private detail",json.dumps(self.report()))

    def test_missing_size_ambiguous_and_under_floor_are_distinct(self):
        event = self.record["events"][0]
        event["size_usdc"] = 2
        self.assertEqual(self.report()["decisions"][KEY]["reason"],"size_mismatch")
        event["size_usdc"] = 1
        second = dict(event,offset_ns=6*S,end_offset_ns=7*S,requested_utc_ns=7*S,
                      received_utc_ns=8*S,result=dict(passed=False,outcome="integrity_rejected"))
        self.record["events"].append(second)
        self.assertEqual(self.report()["decisions"][KEY]["reason"],"ambiguous_receipt")
        self.record["events"].pop()
        quote = event["result"]
        quote["samples"][1].update(reverse_raw=980000,return_pct=98.)
        self.assertEqual(self.report()["decisions"][KEY]["reason"],"invalid_receipt")
        quote["worst_roundtrip_pct"] = 98.
        item = self.report()["decisions"][KEY]
        self.assertEqual((item["status"],item["reason"]),("unavailable","below_model_floor"))
        self.assertNotIn("timing_index",item)

    def test_incomplete_sampling_never_matches(self):
        self.record["events"][0]["result"]["samples"].pop(0)
        result = self.report()["decisions"][KEY]
        self.assertEqual((result["status"],result["reason"]),("unavailable","sample_count_mismatch"))

    def test_sell_matching_requires_unique_exact_size_including_failed_calls(self):
        events = self.record["events"]
        def sell(size,value):
            return dict(cycle=self.record["cycle"],mint="fixture",kind="sell",token_raw=size,
                        result=value,requested_utc_ns=8*S,received_utc_ns=8*S,
                        offset_ns=7*S,end_offset_ns=7*S)
        events.extend([sell(100,0.95),sell(99,None)])
        def coverage():
            return [t["sell_coverage"] for t in self.report()["timings"] if t["kind"]=="sell"]
        self.assertEqual(coverage(),["unique_local_receipt","unavailable"])
        events.append(sell(100,None))
        self.assertEqual(coverage(),["ambiguous","unavailable","ambiguous"])

    def test_no_self_authorization_or_clock_reversal(self):
        self.record["producer_authenticated"] = True
        self.assertRaises(ValueError,self.report)
        self.record["producer_authenticated"] = False
        self.record["events"][0]["end_offset_ns"] = 1
        self.assertRaises(ValueError,self.report)

    def test_boundary_excludes_subsequent_delay(self):
        from analysis.cryp13.quote_coverage import check_receipt
        fixture = base.Inputs()
        fixture.setUp()
        for wait, expected in [(2,"matched"),(32,"stale_snapshot")]:
            out = []
            checked = []
            def boundary(prefix):
                result = check_receipt(prefix,{"NORMAL_TRADE_SIZE_USDC":1},30*S,lab=base.lab)
                checked.append(result["status"])
                return result
            def run(rows,settings,**kw):
                rows[0]["paper_model_scores"] = dict(self.record["scored"][0]["scores"])
                kw["integrity_lookup"](rows[0],1)
                self.assertEqual(checked,[expected])
            with patch("analysis.cryp13.producer_capture.time_ns",
                       side_effect=[S,(wait+1)*S,(wait+2)*S,151*S]), \
                 patch("analysis.cryp13.producer_capture.monotonic_ns",
                       side_effect=[0,wait*S,(wait+1)*S,(wait+1)*S+100,150*S]), \
                 patch("analysis.cryp13.quote_coverage.time_ns",return_value=(wait+2)*S+90):
                observe(run,[fixture.c],{},sink=out.append,at_receipt=boundary,
                        integrity_lookup=lambda *_:next(iter(fixture.cache.values())))
            record = json.loads(out[0])
            with patch("analysis.cryp13.quote_coverage.time_ns",return_value=152*S):
                report = summarize(record,{"NORMAL_TRADE_SIZE_USDC":1},30*S,lab=base.lab)
            item = report["timings"][0]["at_receipt"]
            self.assertEqual(item["status"],expected)
            self.assertEqual(KEY in item["arms"],wait == 2)
            self.assertEqual(item["evaluation_ns"],100)
            self.assertEqual(item["receipt_age_ns"],90)
            self.assertEqual(item["remaining_control_ns"],(149-wait)*S-100)
            self.assertEqual(report["decisions"][KEY]["status"],"stale")
            self.assertFalse(report["paper_execution_eligible"])
