import unittest
import sys
from pathlib import Path
from decimal import Decimal
from copy import deepcopy
from cycle_inputs import controls, roundtrip
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import paper_research_lab_v11_10 as lab


class Inputs(unittest.TestCase):
    def setUp(self):
        self.c=dict(token_address="fixture",momentum_state="SURGING",liquidity=70000,
                    price_5m=4,quant_score_raw=96,price_usd=1,buys_5m=60,sells_5m=20,
                    score_delta=65,volume_5m=50000,volume_acceleration=4,
                    buy_sell_ratio_5m=3,price_1h=10,whale_score_bonus=20,
                    birdeye_smart_bonus=2,token_social_bonus=7,
                    ai_confirmation_detail=dict(assessment="POSITIVE",confidence=90))
        self.cache={"fixture|1.00000000":dict(passed=True,reasons=[],worst_roundtrip_pct=99.,
            samples=[dict(token_raw=101,reverse_raw=1000000,return_pct=100.),
                     dict(token_raw=100,reverse_raw=990000,return_pct=99.)])}

    def test_original_lab(self):
        before=deepcopy(self.c)
        regime, votes=controls(lab,[self.c],"fixture")
        self.assertEqual(set(votes),{"whale_luna","regime_filtered","early_breakout"})
        self.assertEqual(regime["name"],"RISK_ON")
        self.assertTrue(all(v["eligible"] for v in votes.values()))
        self.assertEqual(before,self.c)

    def test_missing_inputs(self):
        self.assertRaises(ValueError,controls,lab,[self.c,self.c],"fixture")
        del self.c["quant_score_raw"]
        self.assertRaises(KeyError,controls,lab,[self.c],"fixture")

    def test_worst_leg(self):
        r=roundtrip(self.cache,"fixture",Decimal(1),98.5)
        self.assertEqual((r["token_raw"],r["reverse_raw"]),(100,990000))
        self.assertFalse(r["order_allowed"])

    def test_missing_or_changed_leg(self):
        self.assertRaises(ValueError,roundtrip,self.cache,"fixture",Decimal("0.75"),98.5)
        self.cache["fixture|1.00000000"]["samples"][1]["reverse_raw"]=980000
        self.assertRaises(ValueError,roundtrip,self.cache,"fixture",Decimal(1),98.5)

    def test_score_gate_separate_from_original_vote(self):
        from unittest.mock import patch
        from dataclasses import replace
        with patch.object(lab,"_model_score",return_value=54):
            regime, votes=controls(lab,[self.c],"fixture")
            vote=votes["regime_filtered"]
            self.assertFalse(vote["eligible"])
            self.assertTrue(vote["independent_gates"])
            lower=replace(lab.MODEL_SPECS["regime_filtered"],threshold=53)
            self.assertTrue(lab._model_safety_pass("regime_filtered",self.c,lower,regime,54)[0])
            self.c["price_usd"]=0
            _, votes=controls(lab,[self.c],"fixture")
            self.assertFalse(votes["regime_filtered"]["independent_gates"])
