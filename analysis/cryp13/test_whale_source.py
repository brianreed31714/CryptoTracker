"""Run original enrichment helpers against synthetic inputs and offline responses."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import test_cycle_inputs as base
from test_scan_evidence import compile_scan


class WhaleProducer(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = compile_scan(original=True,functions=(
            "safe_number","_entry_path_checks","_base_whale_points","candidate_whale_score",
            "load_birdeye_smart_money","candidate_birdeye_smart_score","apply_token_social_scores",
            "apply_ai_confirmation_scores"))

    def setUp(self):
        self.calls = []
        self.rankings = dict(smart_traders_no=[],net_flow=[
            dict(token=m,net_flow=0,smart_traders_no=0,trader_style="trenchers") for m in "ABC"])
        def get(url,*,params,**kwargs):
            key = params["sort_by"]
            self.calls.append(key)
            data = deepcopy(self.rankings[key])
            return SimpleNamespace(ok=True,json=lambda:dict(data=data))

        self.env = dict(os=SimpleNamespace(getenv=lambda name:"fixture" if name.endswith("_KEY") else None),
                        time=SimpleNamespace(time=lambda:1000),requests=SimpleNamespace(get=get),
                        _BIRDEYE_SMART_CACHE={},_warn_api_once=Mock(),print=Mock(),
                        token_social_signal=lambda c,s:self.review("social",c),
                        luna_candidate_review=lambda c,s:self.review("ai",c))
        exec(self.source,self.env)
        self.settings = {}
        for prefix in ("","EARLY_ACCEL_"):
            for key in ("SCORE","SCORE_DELTA","LIQUIDITY","5M_VOLUME","VOLUME_ACCEL",
                        "5M_PCT","1H_PCT"):
                name = "MIN_BUY_" if not prefix else "EARLY_ACCEL_MIN_"
                self.settings[name+key] = 50 if key=="SCORE" else 1
            for key in ("5M_PCT","1H_PCT"):
                name = "MAX_BUY_" if not prefix else "EARLY_ACCEL_MAX_"
                self.settings[name+key] = 100
            self.settings[prefix+"MIN_BUY_SELL_RATIO"] = 1
            self.settings[prefix+"MIN_5M_TRANSACTIONS"] = 8
        self.selected = dict(ai=[],social=[])

    def review(self,kind,row):
        mint = row["token_address"]
        self.selected[kind].append(mint)
        if kind=="social":
            return dict(status="OK",bonus=0)
        return dict(status="OK",assessment="NEUTRAL",confidence=0,ai_bonus=0)

    def candidates(self):
        data = self.env["load_birdeye_smart_money"]({})
        self.env["_warn_api_once"].assert_not_called()
        fixture = base.Inputs()
        fixture.setUp()
        rows = []
        for j,mint in enumerate("ABC"):
            row = dict(fixture.c,token_address=mint,symbol="SAME",momentum_score=96,
                       entry_priority_score=100-j)
            act = dict(chain="solana",token_mint=mint,token_symbol="SAME",scoreable=True,
                       confidence="verified-existing-watch",age_minutes=2,trader_handle="fixture",
                       campaign_strength_score=20)
            row["whale_score_bonus"],row["whale_activity"],_ = self.env["candidate_whale_score"](row,[act],{})
            row["birdeye_smart_bonus"],row["birdeye_smart_detail"] = self.env[
                "candidate_birdeye_smart_score"](row,data,{})
            rows.append(row)
        return rows

    def evaluate(self,rows,rankings):
        self.env["apply_token_social_scores"](rows,self.settings)
        self.env["apply_ai_confirmation_scores"](rows,self.settings)
        return self.coverage(rows,rankings)

    def coverage(self,rows,rankings):
        before = deepcopy((rows,rankings))
        regime = base.lab._regime(rows)
        counts = []
        for row in rows:
            result = base.whale_input_screen(base.lab,row,regime,birdeye_rankings=rankings)
            for key in ("order_allowed","paper_execution_eligible","freshness_verified"):
                self.assertIs(result[key],False)
            counts.append(sum(d["score"] is not None for d in result["decisions"].values()))
        self.assertEqual(before,(rows,rankings))
        return counts

    def test_selection_and_symbol_fallback(self):
        rows = self.candidates()
        self.assertEqual(self.evaluate(rows,self.rankings),[8,8,0])
        self.assertEqual(self.selected,dict(ai=["A","B"],social=["A","B"]))
        row = rows[0]
        row["whale_score_bonus"],row["whale_activity"],_ = self.env["candidate_whale_score"](
            row,rows[2]["whale_activity"],{})
        self.assertEqual(row["whale_score_bonus"],20)
        self.assertEqual(self.coverage(rows,self.rankings),[1,8,0])

    def test_independent_rankings_and_failed_quant(self):
        rows = self.candidates()
        rows[0]["score_delta"] = 0
        rows[1]["entry_priority_score"] = 97
        self.settings.update(TOKEN_SOCIAL_TOP_N=1,AI_CONFIRMATION_TOP_N=2)
        self.assertEqual(self.evaluate(rows,self.rankings),[0,2,8])
        self.assertEqual(self.selected,dict(ai=["B","C"],social=["C"]))

    def test_rank_change_between_enrichments(self):
        rows = self.candidates()
        self.env["apply_token_social_scores"](rows,self.settings)
        rows[1]["entry_priority_score"] -= 2
        self.env["apply_ai_confirmation_scores"](rows,self.settings)
        self.assertEqual(self.selected,dict(ai=["A","C"],social=["A","B"]))
        self.assertEqual(self.coverage(rows,self.rankings),[8,2,2])

    def test_raw_zero_distinct_from_default_and_cache(self):
        rows = self.candidates()
        self.assertEqual(self.evaluate(rows,self.rankings),[8,8,0])
        self.assertEqual(self.calls,["smart_traders_no","net_flow"])
        self.candidates()
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.coverage(rows,None),[1,1,0])
        for name in ("net_flow","smart_traders_no","trader_style"):
            del self.env["_BIRDEYE_SMART_CACHE"]["fetched_at"]
            raw = self.rankings["net_flow"][0]
            original = raw.pop(name)
            defaulted = self.candidates()
            self.assertEqual(rows[0]["birdeye_smart_detail"],defaulted[0]["birdeye_smart_detail"])
            self.assertEqual(self.evaluate(defaulted,self.rankings),[1,8,0])
            raw[name] = original

    def test_one_mint_in_both_rankings(self):
        other = dict(self.rankings["net_flow"][0],net_flow=3,smart_traders_no=4)
        self.rankings["smart_traders_no"].append(other)
        rows = self.candidates()
        detail = rows[0]["birdeye_smart_detail"]
        self.assertEqual((detail["net_flow"],detail["smart_traders_no"]),(0,4))
        self.assertEqual(self.evaluate(rows,self.rankings),[8,8,0])
        for field,value in (("net_flow",3),("smart_traders_no",0),("trader_style","other")):
            bad = deepcopy(rows)
            bad[0]["birdeye_smart_detail"][field] = value
            self.assertEqual(self.coverage(bad,self.rankings),[1,8,0])
        for field,value in (("net_flow",False),("smart_traders_no",1.5),("trader_style","")):
            bad = deepcopy(self.rankings)
            bad["smart_traders_no"][0][field] = value
            self.assertEqual(self.coverage(rows,bad),[1,8,0])
        for bad in ({},dict(self.rankings,net_flow=None),
                    dict(self.rankings,smart_traders_no=[other,other])):
            self.assertEqual(self.coverage(rows,bad),[1,1,0])

    def test_failed_second_response_cannot_supply_missing_evidence(self):
        rows = self.candidates()
        self.assertEqual(self.evaluate(rows,self.rankings),[8,8,0])
        cache = self.env["_BIRDEYE_SMART_CACHE"]
        self.env["time"].time = lambda:2000
        first = SimpleNamespace(ok=True,json=lambda:dict(data=self.rankings["net_flow"]))
        get = Mock(side_effect=[first,TimeoutError()])
        self.env["requests"].get = get
        fallback = self.env["load_birdeye_smart_money"]({})
        self.assertEqual(get.call_count,2)
        self.env["_warn_api_once"].assert_called_once()
        self.assertEqual(cache["fetched_at"],1000)
        self.assertEqual(fallback["A"],rows[0]["birdeye_smart_detail"])
        self.assertEqual(self.coverage(rows,dict(smart_traders_no=first.json()["data"])),[1,1,0])
