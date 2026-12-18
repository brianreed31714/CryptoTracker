import json
import unittest
from decimal import Decimal
from unittest.mock import Mock
import test_cycle_inputs as base
from cycle_inputs import controls, roundtrip
from producer_capture import observe


class Capture(unittest.TestCase):
    def test_passive(self):
        f = base.Inputs()
        f.setUp()
        row = dict(f.c, secret="hidden")
        check = dict(next(iter(f.cache.values())), secret="hidden")
        buy, sell = Mock(return_value=check), Mock(return_value=2)
        observer = object()
        out = []

        def run(rows, settings, **kw):
            self.assertIs(kw["strategy16_observer"], observer)
            self.assertIs(kw["integrity_lookup"](row, 1), check)
            self.assertEqual(kw["exit_value_lookup"](dict(row, entry_token_raw=100)), 2)
            row.pop("secret")
            return observer

        self.assertIs(observe(run, [row], {"key":"hidden"}, sink=out.append,
                              integrity_lookup=buy, exit_value_lookup=sell,
                              strategy16_observer=observer), observer)
        buy.assert_called_once()
        sell.assert_called_once()
        self.assertNotIn(b"hidden", out[0])
        record = json.loads(out[0])
        self.assertFalse(record["producer_authenticated"])
        self.assertEqual(controls(base.lab, record["candidates"], "fixture"),
                         controls(base.lab, [f.c], "fixture"))
        a,b = record["events"]
        self.assertLessEqual(a["end_offset_ns"], b["offset_ns"])
        self.assertEqual(b["token_raw"], 100)
        self.assertEqual(roundtrip({"fixture|1.00000000":a["result"]},
                                   a["mint"], Decimal(a["size_usdc"]), 98)["token_raw"],100)

    def test_failure_isolation(self):
        sink = Mock(side_effect=ValueError)
        run = Mock(return_value=42)
        self.assertEqual(observe(run, [], {}, sink=sink), 42)
        sink.assert_called_once()
        run.assert_called_once()
        self.assertEqual(observe(run, [None], {}, sink=sink), 42)
        sink.assert_called_once()

    def test_original_exception(self):
        callback = Mock(side_effect=TimeoutError)
        sink = Mock()
        def run(rows, settings, **kw):
            kw["integrity_lookup"](rows[0], 1)
        with self.assertRaises(TimeoutError):
            observe(run, [{"token_address":"fixture"}], {}, sink=sink, integrity_lookup=callback)
        callback.assert_called_once()
        sink.assert_not_called()

    def test_universe_and_both_legs(self):
        from producer_capture import checked_universe, local_observation
        f = base.Inputs()
        f.setUp()
        rows = [f.c, dict(f.c,token_address="second")]
        out = []
        def run(rows, settings, **kw):
            for row in rows:
                _, votes = controls(base.lab,rows,row["token_address"])
                row["paper_model_scores"] = {k:v["score"] for k,v in votes.items()}
            kw["integrity_lookup"](rows[0], 1)
            kw["exit_value_lookup"](dict(rows[0],entry_token_raw=100))
        observe(run, rows, {}, sink=out.append, integrity_lookup=lambda *_:next(iter(f.cache.values())),
                exit_value_lookup=lambda _:0.98)
        r = json.loads(out[0])
        self.assertEqual(list(checked_universe(base.lab,r)), ["fixture","second"])
        r["scored"].pop()
        self.assertRaises(ValueError,checked_universe,base.lab,r)
        for kind,size in [("sell",100),("roundtrip",Decimal(1))]:
            args = [r,r["cycle"],kind,"fixture",size,r["start_utc_ns"],r["end_utc_ns"]]
            self.assertFalse(local_observation(*args)["provider_time_verified"])
            for i,x in [(1,"other"),(3,"second"),(4,size+1),(5,args[6]+1),(6,args[5]-1)]:
                bad = args.copy()
                bad[i] = x
                self.assertRaises(ValueError,local_observation,*bad)
