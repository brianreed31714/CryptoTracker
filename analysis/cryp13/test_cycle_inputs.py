import unittest
import sys
from pathlib import Path
from decimal import Decimal
from copy import deepcopy
from cycle_inputs import controls, roundtrip, whale_input_screen
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import paper_research_lab_v11_10 as lab


class WhaleInputs(unittest.TestCase):
    def setUp(self):
        fixture = Inputs()
        fixture.setUp()
        self.row = dict(fixture.c,momentum_score=96,
            whale_activity=[dict(chain="solana",token_mint="fixture",scoreable=True,
                                 points=20,age_minutes=2,confidence="Verified-Existing-Watch")],
            birdeye_smart_detail=dict(token="fixture",net_flow=20,smart_traders_no=0,trader_style="other"),
            ai_confirmation_detail=dict(status="OK",assessment="POSITIVE",confidence=90),
            token_social_detail=dict(status="OK",bonus=7))

    def screen(self,row):
        import json
        rankings = dict(smart_traders_no=[],net_flow=[self.row["birdeye_smart_detail"].copy()])
        result = whale_input_screen(lab,row,lab._regime([row]),birdeye_rankings=rankings)
        for flag in ("order_allowed","paper_execution_eligible","freshness_verified"):
            self.assertIs(result[flag],False)
        self.assertNotIn("private-text",json.dumps(result,allow_nan=False))
        self.assertEqual(len(result["decisions"]),8)
        return {k.split("whale_luna.")[1]:v for k,v in result["decisions"].items()}

    def test_clipped_inputs_original_gates_and_unmodified_control(self):
        self.row["token_social_detail"]["top_posts"] = ["private-text"]
        self.row["whale_activity"][0]["trader_handle"] = "private-text"
        self.row["ai_confirmation_detail"]["summary"] = "private-text"
        before = deepcopy(self.row)
        expected = controls(lab,[self.row],"fixture")
        arms = self.screen(self.row)
        self.assertEqual(len({v["terms_sha256"] for v in arms.values()}),8)
        self.assertEqual({v["status"] for v in arms.values()},{"SIGNAL"})
        self.assertAlmostEqual(arms["weights_pct.1"]["score"],50*.8+35*.88+10*.9+5*.7)
        self.assertEqual(before,self.row)
        self.assertEqual(expected,controls(lab,[self.row],"fixture"))
        for field in ("price_usd","liquidity"):
            blocked = self.screen(dict(self.row,**{field:0}))
            self.assertTrue(all(v["status"]=="NO_SIGNAL" for v in blocked.values()))
        incomplete = dict(self.row)
        del incomplete["price_1h"]
        self.assertTrue(all(v["missing"]==["control_inputs"] for v in self.screen(incomplete).values()))

    def test_all_sixteen_feature_combinations(self):
        from itertools import product
        columns = ("momentum_score","whale_activity","ai_confirmation_detail","token_social_detail")
        expected = ({"omit_and_renormalize.1"},{"omit_and_renormalize.2"},
                    {"omit_and_renormalize.3","weights_pct.3"},
                    {"omit_and_renormalize.4","weights_pct.4"})
        for flags in product((False,True),repeat=4):
            row = deepcopy(self.row)
            valid = set(self.screen(row))
            for drop,key,remaining in zip(flags,columns,expected):
                if drop:
                    del row[key]
                    valid &= remaining
            arms = self.screen(row)
            self.assertEqual({k for k,v in arms.items() if v["status"]!="UNAVAILABLE"},valid,flags)
            self.assertTrue(all(v["score"] is None for k,v in arms.items() if k not in valid))

    def test_zero_and_failed_queries_are_distinct_before_projection(self):
        from analysis.cryp13.producer_capture import snapshot
        observed = dict(self.row,token_social_bonus=0,
            token_social_detail=dict(status="OK",bonus=0),
            ai_confirmation_detail=dict(status="OK",assessment="NEUTRAL",confidence=0))
        self.assertTrue(all(v["score"] is not None for v in self.screen(observed).values()))
        for code in ("NOT_QUERIED","DISABLED","NO_KEY","ERROR"):
            other = deepcopy(observed)
            other["ai_confirmation_detail"]["status"] = code
            other["token_social_detail"]["status"] = code
            self.assertEqual(snapshot(observed),snapshot(other))
            self.assertTrue(all(v["status"]=="UNAVAILABLE" for v in self.screen(other).values()))
        cached = deepcopy(observed)
        cached["ai_confirmation_detail"].update(status="CACHED",assessment="NEGATIVE",confidence=99)
        self.assertEqual(self.screen(observed),self.screen(cached))

    def test_reject_fallback_identity_and_invalid_inputs(self):
        activity = self.row["whale_activity"][0]
        for changes in (dict(whale_activity=[]),dict(birdeye_smart_detail={}),
                        dict(whale_activity=[dict(activity,token_mint="different")]),
                        dict(whale_activity=[dict(activity,scoreable=False)]),
                        dict(whale_activity=[dict(activity,confidence="unverified")]),
                        dict(whale_activity=[dict(activity,confidence="not verified")]),
                        dict(whale_activity=[dict(activity,age_minutes=-1)]),
                        dict(birdeye_smart_detail=dict(token="other",net_flow=0,smart_traders_no=0)),
                        dict(birdeye_smart_bonus=True),dict(whale_score_bonus=float("nan"))):
            arms = self.screen(dict(self.row,**changes))
            self.assertEqual([k for k,v in arms.items() if v["score"] is not None],
                             ["omit_and_renormalize.2"])
        for changes,feature in ((dict(quant_score_raw=95),"quant"),
                                (dict(token_social_bonus=0),"social"),
                                (dict(ai_confirmation_detail=dict(status="OK",assessment="POSITIVE",
                                                                  confidence=True)),"ai")):
            self.assertEqual(self.screen(dict(self.row,**changes))["weights_pct.1"]["missing"],[feature])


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
