import unittest
import json
from copy import deepcopy
from unittest.mock import patch
import test_cycle_inputs as base
from producer_capture import observe
from regime_engine import evaluate


class Engine(unittest.TestCase):
    def setUp(self):
        self.f = base.Inputs()
        self.f.setUp()

    def cycle(self,price,prior=None,sell=False,ttl=60000000000):
        out = []
        row = dict(self.f.c,price_usd=price)
        def run(rows,settings,**kw):
            lab = base.lab
            row["paper_model_scores"] = {n:lab._model_score(row,s,lab._regime(rows))
                                         for n,s in lab.MODEL_SPECS.items()}
            if prior is None:
                kw["integrity_lookup"](row,1)
            if sell:
                kw["exit_value_lookup"](dict(row,entry_token_raw=100))
        observe(run,[row],{},sink=out.append,integrity_lookup=lambda *_:next(iter(self.f.cache.values())),
                exit_value_lookup=lambda _:0.93)
        self.record = json.loads(out[0])
        with patch("pathlib.Path.write_text",side_effect=AssertionError):
            return evaluate(json.loads(out[0]),{"NORMAL_TRADE_SIZE_USDC":1},prior,freshness_ns=ttl)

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

    def test_restart_and_replay(self):
        import sqlite3
        from regime_engine import append_cycle
        self.cycle(1)
        db = sqlite3.connect(":memory:")
        def write():
            return append_cycle(db,self.record,{"NORMAL_TRADE_SIZE_USDC":1},freshness_ns=60000000000)
        try:
            first = write()
            self.assertRaises(ValueError,write)
            self.cycle(0.90,first)
            second = write()
            self.assertEqual(db.execute("SELECT count(*) FROM cryp13_regime").fetchone()[0],2)
            self.assertTrue(any((v["position"] or {}).get("pending_reason")
                                for v in second["models"].values()))
        finally:
            db.close()
