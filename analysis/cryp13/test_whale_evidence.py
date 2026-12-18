"""Synthetic cycles. Never import or run a provider client."""
from copy import deepcopy
import csv
from hashlib import sha256
import io
import json
from unittest import TestCase

import test_cycle_inputs as base
from analysis.cryp13.fixture_evidence import digest
from analysis.cryp13.whale_history import HEADER
from analysis.cryp13.whale_evidence import (
    FEEDS, LIMIT_NS, RANKS, input_digest, rank_fixtures, screen_fixture,
)


def snapshot_fixture(rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output,fieldnames=HEADER,extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    raw = output.getvalue().encode("utf-8")
    return raw,dict(day="1970-01-01",size=len(raw),rows=len(rows),sha256=sha256(raw).hexdigest())


class WhaleReceipts(TestCase):
    @classmethod
    def setUpClass(cls):
        from test_scan_evidence import compile_scan
        cls.ai_source = compile_scan(original=True,functions=(
            "luna_candidate_review","_ai_candidate_payload","_trajectory_summary",
            "_ai_bonus_from_review","_extract_responses_output_text","safe_number"))
        cls.rank_source = compile_scan(original=True,functions=(
            "load_birdeye_smart_money","candidate_birdeye_smart_score","safe_number"))
        cls.social_source = compile_scan(original=True,functions=(
            "token_social_signal","safe_number","_parse_utc","_normalize_post_text"))

    def setUp(self):
        example = base.WhaleInputs()
        example.setUp()
        self.row = example.row
        self.row["whale_activity"][0].update(age_minutes=0.1,trader_name="private-text",
            campaign_id="sample",last_signal_utc="1970-01-01T00:01:29Z")
        self.regime = base.lab._regime([self.row])
        self.rankings = dict(smart_traders_no=[],net_flow=[self.row["birdeye_smart_detail"].copy()])
        self.rankings["net_flow"][0]["trader_style"] = "trenchers"
        self.now = 100_000_000_000
        pins = {name:digest(["fixture",name]) for name in FEEDS}
        self.expected = dict(cycle="cycle-a",mint="fixture",config=digest("settings"),sources=pins)
        self.items = {}
        self.evidence = dict(cycle="cycle-a",mint="fixture",config=digest("settings"),
                             started_ns=self.now-LIMIT_NS,decision_ns=self.now,receipts=self.items)
        for i,name in enumerate(FEEDS):
            stamp = self.now - (6-i)*1_000_000_000
            self.items[name] = dict(feed=name,cycle="cycle-a",mint="fixture",source=pins[name],
                request="private-text-"+str(i),cached=False,queried_ns=stamp,observed_ns=stamp,
                received_ns=stamp+1,inputs=input_digest(name,self.row,self.regime,self.rankings))
        self.items["campaigns"]["signal_times"] = {"sample":"1970-01-01T00:01:29Z"}
        self.rank_cache = {}
        score,detail = self.load_ranks()
        self.row.update(birdeye_smart_bonus=score,birdeye_smart_detail=detail)
        for key in RANKS:
            self.items[key]["inputs"] = input_digest(key,self.row,self.regime,self.rankings)
        self.pin_ranks()
        self.render_social({"meta":{"result_count":0}})
        self.review = dict(assessment="POSITIVE",confidence=90,risk_level="LOW",
            setup_type="HEALTHY_SURGE",contradiction_detected=False,continuation_band="HIGH",
            summary="private-text",strengths=[],risks=[])
        self.render_ai(self.review)
        self.expected["evidence"] = digest(self.evidence)

    def screen(self,*,repin=False,ttl=LIMIT_NS,delay=0):
        pins = self.expected.copy()
        if repin:
            pins["evidence"] = digest(self.evidence)
        result = screen_fixture(base.lab,self.row,self.regime,self.rankings,self.evidence,pins,
                                now_ns=self.now+delay,ttl_ns=ttl,social_exchange=self.exchange,
                                rank_exchanges=self.rank_exchanges,ai_exchange=self.ai_exchange)
        for flag in ("order_allowed","paper_execution_eligible","producer_authenticated","freshness_verified"):
            self.assertIs(result[flag],False)
        self.assertNotIn("private-text",json.dumps(result,allow_nan=False))
        return sum(x["score"] is not None for x in result["decisions"].values())

    def roster(self,*,scores=(108,84),confidence=(40,100),liquidity=(70000,70000),
               mints=("fixture-a","fixture-b"),first=None):
        # Two candidates, one shared ranking response, independent mint reads.
        rows = [dict(deepcopy(self.row),token_address=mint,quant_score_raw=score,
                     momentum_score=score,liquidity=liq)
                for mint,score,liq in zip(mints,scores,liquidity)]
        rows[0].update(first or {})
        self.regime = base.lab._regime(rows)
        self.rankings["net_flow"] = [dict(self.rankings["net_flow"][0],token=m) for m in mints]
        packets = []
        for i,row in enumerate(rows):
            self.row = row
            mint = mints[i]
            row["whale_activity"][0].update(token_mint=mint,campaign_id=mint)
            self.items["campaigns"]["signal_times"] = {mint:"1970-01-01T00:01:29Z"}
            self.expected["mint"] = self.evidence["mint"] = mint
            for name,item in self.items.items():
                item["mint"] = mint
                if name in ("ai","social","market"):
                    item["request"] = name+"-"+mint
            self.rank_cache = {}
            score,detail = self.load_ranks()
            row.update(birdeye_smart_bonus=score,birdeye_smart_detail=detail)
            self.render_social({"meta":{"result_count":0}})
            self.render_ai(dict(self.review,confidence=confidence[i]))
            for name,item in self.items.items():
                item["inputs"] = input_digest(name,row,self.regime,self.rankings)
            self.pin_ranks()
            self.expected["evidence"] = digest(self.evidence)
            packets.append(deepcopy(dict(row=row,rankings=self.rankings,evidence=self.evidence,
                expected=self.expected,rank_exchanges=self.rank_exchanges,
                social_exchange=self.exchange,ai_exchange=self.ai_exchange)))
        return packets

    def winners(self,packets,pin=None,*,prior=None,snapshot=None,receipt=None):
        before = deepcopy(packets)
        if prior:
            snapshot,receipt = snapshot_fixture(prior)
        roster = packets if receipt is None else [packets,receipt]
        result = rank_fixtures(base.lab,packets,pin or digest(roster),now_ns=self.now,
                               ttl_ns=LIMIT_NS,snapshot=snapshot,snapshot_receipt=receipt)
        self.assertEqual(before,packets)
        self.assertEqual(result["candidate_count"],len(packets))
        self.assertEqual(len(result["decisions"]),8)
        for flag in ("order_allowed","paper_execution_eligible","producer_authenticated","freshness_verified"):
            self.assertIs(result[flag],False)
        encoded = json.dumps(result,allow_nan=False)
        for value in ("fixture-a","fixture-b","private-text","1"*31):
            self.assertNotIn(value,encoded)
        return {k.split("whale_luna.")[1]:v for k,v in result["decisions"].items()}

    def test_independent_winners_and_no_control_substitution(self):
        packets = self.roster()
        spec = base.lab.MODEL_SPECS["whale_luna"]
        scores = [base.lab._model_score(p["row"],spec,self.regime) for p in packets]
        # The control uses a balanced composite. Its winner differs from six
        # variants that use the frozen quant feature directly.
        self.assertAlmostEqual(scores[1]-scores[0],4.8)
        for packet,score in zip(packets,scores):
            self.assertTrue(base.lab._model_safety_pass(
                "whale_luna",packet["row"],spec,self.regime,score)[0])
        winners = self.winners(packets)
        second = {"weights_pct.2","omit_and_renormalize.1"}
        for name,decision in winners.items():
            self.assertEqual(decision["status"],"NOMINATED")
            self.assertEqual(decision["candidate_index"],int(name in second))
        # Losing the second AI receipt can also invalidate the first candidate's win.
        packets[1]["ai_exchange"] = None
        for name,decision in self.winners(packets).items():
            if name in ("weights_pct.3","omit_and_renormalize.3"):
                self.assertEqual(decision["candidate_index"],0)
            else:
                self.assertEqual(decision["unavailable"],1)
                self.assertEqual(decision["status"],"UNAVAILABLE")
                self.assertIsNone(decision["candidate_index"])

    def test_ties_preserve_observed_order_and_pin(self):
        packets = self.roster(scores=(96,96),confidence=(90,90))
        pin = digest(packets)
        for order in (packets,packets[::-1]):
            self.assertEqual({x["candidate_index"] for x in self.winners(order).values()},{0})
        for altered in ([],packets[:1],packets[::-1]):
            self.assertRaises(ValueError,self.winners,altered,pin)
        self.assertRaises(ValueError,self.winners,[])
        self.assertRaises(ValueError,self.winners,[packets[0]]*2)

    def test_equal_weighted_totals_with_different_components(self):
        # With whale=23 and social=0, these pairs have exactly equal
        # normalized scores. Rounding the components used to favor row 2.
        for name,quant,ai in (("weights_pct.1",(60,66),(71,46)),
                              ("weights_pct.2",(78,60),(42,67)),
                              ("weights_pct.4",(65,62),(41,51)),
                              ("omit_and_renormalize.4",(67,60),(43,68))):
            with self.subTest(name=name):
                packets = self.roster(scores=quant,confidence=ai)
                for order in (packets,packets[::-1]):
                    self.assertEqual(self.winners(order)[name]["candidate_index"],0)
        # A genuinely higher score still wins. Never round to a fixed epsilon.
        packets = self.roster(scores=(60,66.000000001),confidence=(71,46))
        self.assertEqual(self.winners(packets)["weights_pct.1"]["candidate_index"],1)

    def test_either_candidate_can_block_only_dependent_arms(self):
        packets = self.roster()
        complete = self.winners(packets)
        whale_free = {"omit_and_renormalize.2"}
        independent = {"campaigns":whale_free,"smart_traders_no":whale_free,"net_flow":whale_free,
                       "social":{"weights_pct.4","omit_and_renormalize.4"},
                       "ai":{"weights_pct.3","omit_and_renormalize.3"}}
        for index in range(2):
            for feed,unaffected in independent.items():
                with self.subTest(index=index,feed=feed):
                    partial = deepcopy(packets)
                    packet = partial[index]
                    del packet["evidence"]["receipts"][feed]
                    packet["expected"]["evidence"] = digest(packet["evidence"])
                    result = self.winners(partial)
                    for name,decision in result.items():
                        if name in unaffected:
                            self.assertEqual(decision,complete[name])
                        else:
                            self.assertEqual(decision["status"],"UNAVAILABLE")
                            self.assertIsNone(decision["candidate_index"])

    def test_known_rejection_is_distinct_from_missing_evidence(self):
        packets = self.roster(scores=(110,96),confidence=(100,90),liquidity=(19999,70000))
        self.assertEqual({x["candidate_index"] for x in self.winners(packets).values()},{1})
        for packet in packets:
            packet["rank_exchanges"] = None
        for name,decision in self.winners(packets).items():
            if name=="omit_and_renormalize.2":
                self.assertEqual(decision["candidate_index"],1)
            else:
                self.assertEqual(decision["unavailable"],2)
                self.assertIsNone(decision["candidate_index"])

    def test_whole_roster_rejected_and_mixed_receipts(self):
        packets = self.roster(liquidity=(19000,19000))
        for decision in self.winners(packets).values():
            self.assertEqual(decision["status"],"NO_SIGNAL")
            self.assertIsNone(decision["candidate_index"])
        for key,value in (("cycle","other"),("decision_ns",self.now-1)):
            altered = deepcopy(packets)
            altered[1]["evidence"][key] = value
            altered[1]["expected"]["evidence"] = digest(altered[1]["evidence"])
            self.assertRaises(ValueError,self.winners,altered)
        second = packets[1]
        second["evidence"]["receipts"]["ai"]["request"] = packets[0]["evidence"]["receipts"]["ai"]["request"]
        second["expected"]["evidence"] = digest(second["evidence"])
        self.assertRaises(ValueError,self.winners,packets)

    def test_shared_ranking_cannot_change_between_candidates(self):
        packets = self.roster()
        other = packets[1]
        other["rank_exchanges"][0]["body"]["page"] = "other"
        bundle,pins = other["evidence"],other["expected"]
        pins["rank_pair"] = digest([pins["config"],[bundle["receipts"][k] for k in RANKS],
                                    other["rank_exchanges"]])
        self.assertRaises(ValueError,self.winners,packets)

    def market_case(self,*,buys=4,sells=3,m5=4,h1=10,observation=None):
        """Exercise the original scanner on a synthetic selected pool."""
        import ast
        from pathlib import Path
        path = Path(__file__).resolve().parents[2]/"market_scanner_2.py"
        tree = ast.parse(path.read_bytes())
        functions = {"choose_best_pair","safe_number","calculate_metrics","passes_filters"}
        limits = {"MIN_LIQUIDITY","MIN_MARKET_CAP","MAX_MARKET_CAP","MIN_24H_VOLUME"}
        env = {}
        for node in tree.body:
            if isinstance(node,ast.Assign) and getattr(node.targets[0],"id",None) in limits:
                env[node.targets[0].id] = ast.literal_eval(node.value)
        nodes = [n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in functions]
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),"exec"),env)
        base_mint = "1"*31+"2"
        pool = dict(chainId="solana",pairAddress="1"*31+"3",baseToken=dict(address=base_mint),
                    quoteToken=dict(address="1"*31+"4"),liquidity=dict(usd=70000),priceUsd="1",
                    priceChange=dict(m5=m5,h1=h1),txns=dict(m5=dict(buys=buys,sells=sells)),
                    marketCap=500000,volume=dict(h24=100000,m5=50000,h1=150000))
        pairs = [dict(pool,pairAddress="1"*31+"5",liquidity=dict(usd=65000)),pool]
        self.assertIs(env["choose_best_pair"](pairs),pool)
        metrics = env["calculate_metrics"](pool)
        self.assertTrue(env["passes_filters"](pool,metrics))
        self.assertFalse(env["passes_filters"](dict(pool,liquidity=dict(usd=19999)),metrics))
        fields = {k:metrics[k] for k in ("buys_5m","sells_5m","price_5m","price_1h")}
        fields["buy_sell_ratio_5m"] = round(metrics["buy_sell_ratio_5m"],4)
        fields.update(observation or {})
        packets = self.roster(mints=(base_mint,"1"*31+"6"),first=dict(fields,pair_address=pool["pairAddress"]))
        first = packets[0]
        first["ai_exchange"] = None
        item = first["evidence"]["receipts"]["market"]
        first["market_pairs"] = pairs
        first["expected"]["market_pairs"] = digest([first["expected"]["config"],item,pairs])
        return packets

    def test_independent_veto_requires_observed_pair(self):
        packets = self.market_case()
        self.assertEqual(base.lab._safety_pass(packets[0]["row"]),(False,["tx5_lt_8"]))
        for result in self.winners(packets).values():
            self.assertEqual(result["candidate_index"],1)
            self.assertEqual(result["independent_rejections"],1)
        del packets[0]["market_pairs"]
        del packets[0]["expected"]["market_pairs"]
        self.assertEqual(sum(v["status"]=="UNAVAILABLE" for v in self.winners(packets).values()),6)

    def test_independent_rejection_boundaries(self):
        for buys,m5,h1,rejected in ((5,4,10,False),(5,25,100,False),(5,25.1,10,True),
                                    (5,0.5,10,False),(5,0.49,10,True),
                                    (5,4,-20,False),(5,4,-21,True),(5,4,101,True)):
            packets = self.market_case(buys=buys,m5=m5,h1=h1)
            decisions = self.winners(packets)
            self.assertEqual(sum(v["status"]=="UNAVAILABLE" for v in decisions.values()),
                             0 if rejected else 6)
            if rejected:
                self.assertEqual({d["candidate_index"] for d in decisions.values()},{1})

    def test_raw_market_mismatch_never_removes_a_candidate(self):
        packets = self.market_case()
        for change in (dict(priceUsd="2"),dict(chainId="other"),dict(pairAddress="1"*31+"7"),
                       dict(baseToken=dict(address="1"*31+"8")),dict(liquidity=dict(usd=64000)),
                       dict(txns=dict(m5=dict(buys=4))),dict(txns=dict(m5=dict(buys=True,sells=3))),
                       dict(priceChange=dict(m5=25,h1=10))):
            altered = deepcopy(packets)
            p = altered[0]
            p["market_pairs"][1].update(change)
            p["expected"]["market_pairs"] = digest([
                p["expected"]["config"],p["evidence"]["receipts"]["market"],p["market_pairs"]])
            self.assertRaises(ValueError,self.winners,altered)
        packets[0]["market_pairs"].reverse()
        self.assertRaises(ValueError,self.winners,packets)

    def test_market_rejection_requires_current_and_distinct_reads(self):
        packets = self.market_case()
        for key,value in (("cached",True),("observed_ns",93999999999),
                          ("request",packets[1]["evidence"]["receipts"]["market"]["request"])):
            altered = deepcopy(packets)
            p = altered[0]
            item = p["evidence"]["receipts"]["market"]
            item[key] = value
            p["expected"]["evidence"] = digest(p["evidence"])
            p["expected"]["market_pairs"] = digest([p["expected"]["config"],item,p["market_pairs"]])
            self.assertRaises(ValueError,self.winners,altered)
        del packets[0]["expected"]["market_pairs"]
        self.assertRaises(ValueError,self.winners,packets)

    def test_one_rejection_does_not_resolve_another_missing_observation(self):
        packets = self.market_case()
        packets[1]["social_exchange"] = None
        for name,decision in self.winners(packets).items():
            self.assertEqual(decision["independent_rejections"],1)
            if name in ("weights_pct.4","omit_and_renormalize.4"):
                self.assertEqual(decision["candidate_index"],1)
            else:
                self.assertIsNone(decision["candidate_index"])
                self.assertEqual(decision["unavailable"],1)

    def pin_ai(self):
        self.expected["ai_exchange"] = digest([
            self.expected["config"],self.items["ai"],self.ai_exchange])

    def render_ai(self,review):
        from types import SimpleNamespace
        text = review if type(review) is str else json.dumps(review)
        part = dict(type="output_text",text=text)
        message = dict(type="message",role="assistant",status="completed",content=[part])
        body = dict(status="completed",output=[message])
        exchanges = []
        def post(url,*,headers,json,timeout):
            exchanges.append(dict(request=self.items["ai"]["request"],mint=self.row["token_address"],
                method="POST",url=url,payload=deepcopy(json),status=200,body=deepcopy(body)))
            return SimpleNamespace(ok=True,json=lambda:deepcopy(body))
        env = dict(os=SimpleNamespace(getenv=lambda key:"fixture"),json=json,
                   _openai_model_name=lambda:"fixture",time=SimpleNamespace(time=lambda:99),
                   _recent_token_snapshot_history=lambda token,max_points:[],
                   surge_entry_path=lambda candidate,settings:"fixture",
                   requests=SimpleNamespace(post=post),_AI_CONFIRMATION_CACHE={})
        exec(self.ai_source,env)
        candidate = dict(self.row,ai_test_mode=True)
        result = env["luna_candidate_review"](candidate,{})
        self.assertEqual(result["status"],"OK")
        self.assertEqual(env["luna_candidate_review"](candidate,{})["status"],"CACHED")
        self.ai_exchange, = exchanges
        self.row["ai_confirmation_detail"] = result
        self.items["ai"]["inputs"] = input_digest("ai",self.row,self.regime,self.rankings)
        self.pin_ai()
        return result

    def test_explicit_zero_and_producer_defaults(self):
        explicit = dict(self.review,assessment="NEUTRAL",confidence=0,risk_level="MEDIUM")
        original = self.render_ai(explicit)
        self.assertEqual(self.screen(repin=True),8)
        for key in ("assessment","confidence","risk_level"):
            partial = explicit.copy()
            del partial[key]
            self.assertEqual(self.render_ai(partial),original)
            self.assertEqual(self.screen(repin=True),2)
        self.render_ai({})
        self.assertEqual(self.screen(repin=True),2)

    def test_ai_coercion_and_duplicate_fields(self):
        for bad in (-1,101,True,"90",90.5,None):
            self.render_ai(dict(self.review,confidence=bad))
            self.assertEqual(self.screen(repin=True),2)
        for change in (dict(assessment="positive"),dict(contradiction_detected=1),
                       dict(strengths=[1]),dict(risks=["a"]*4),dict(extra=True)):
            self.render_ai(dict(self.review,**change))
            self.assertEqual(self.screen(repin=True),2)
        self.render_ai('{"confidence":0,'+json.dumps(self.review)[1:])
        self.assertEqual(self.screen(repin=True),2)

    def test_ai_receipt_and_schema_binding(self):
        saved = deepcopy(self.ai_exchange)
        self.ai_exchange = None
        self.assertEqual(self.screen(),2)
        for key,value in (("mint","other"),("request","old"),("method","GET"),
                          ("url","other"),("status",201)):
            self.ai_exchange = dict(saved,**{key:value})
            self.pin_ai()
            self.assertEqual(self.screen(),2)
        self.ai_exchange = deepcopy(saved)
        self.pin_ai()
        self.ai_exchange["payload"]["input"][1]["content"] = "replacement"
        self.assertEqual(self.screen(),2)
        self.pin_ai()
        self.assertEqual(self.screen(),2)
        self.ai_exchange = deepcopy(saved)
        self.ai_exchange["payload"]["text"]["format"]["schema"]["required"] = []
        self.pin_ai()
        self.assertEqual(self.screen(),2)
        self.ai_exchange = saved
        self.items["ai"]["observed_ns"] -= 1
        self.pin_ai()
        self.assertEqual(self.screen(repin=True),2)

    def test_ai_ambiguous_or_partial_output(self):
        body = self.ai_exchange["body"]
        for change in (dict(status="incomplete"),dict(error="private-text"),
                       dict(output_text=json.dumps(self.review)),dict(output=body["output"]*2),
                       dict(output=[])):
            self.ai_exchange["body"] = dict(body,**change)
            self.pin_ai()
            self.assertEqual(self.screen(),2)
        self.ai_exchange["body"] = body
        self.row["ai_confirmation_detail"]["confidence"] = 88
        self.items["ai"]["inputs"] = input_digest("ai",self.row,self.regime,self.rankings)
        self.pin_ai()
        self.assertEqual(self.screen(repin=True),2)

    def load_ranks(self,*,fail=None):
        from types import SimpleNamespace
        self.rank_exchanges = []
        def get(url,*,headers,params,timeout):
            key = params["sort_by"]
            status = 503 if key==fail else 200
            body = dict(success=status==200,data=deepcopy(self.rankings[key]))
            self.rank_exchanges.append(dict(request=self.items[key]["request"],method="GET",
                url=url,chain=headers["x-chain"],params=params,status=status,body=deepcopy(body)))
            return SimpleNamespace(ok=status==200,status_code=status,json=lambda:body,text="fixture")
        env = dict(os=SimpleNamespace(getenv=lambda key:"fixture" if key=="BIRDEYE_API_KEY" else None),
                   requests=SimpleNamespace(get=get),time=SimpleNamespace(time=lambda:96),
                   _BIRDEYE_SMART_CACHE=self.rank_cache,_warn_api_once=lambda *args:None)
        exec(self.rank_source,env)
        merged = env["load_birdeye_smart_money"]({"BIRDEYE_SMART_MONEY_REFRESH_SECONDS":30})
        self.pin_ranks()
        return env["candidate_birdeye_smart_score"](self.row,merged,{})

    def pin_ranks(self):
        self.expected["rank_pair"] = digest([
            self.expected["config"],[self.items[k] for k in RANKS],self.rank_exchanges])

    def test_rank_cache_and_failed_refresh_return_identical_scores(self):
        self.assertEqual(self.screen(),8)
        original = self.row["birdeye_smart_bonus"],self.row["birdeye_smart_detail"]
        self.assertEqual(self.load_ranks(),original)
        self.assertEqual(self.rank_exchanges,[])
        self.assertEqual(self.screen(),1)
        self.rank_cache["fetched_at"] = 0
        for n,key in enumerate(RANKS,1):
            self.assertEqual(self.load_ranks(fail=key),original)
            self.assertEqual(len(self.rank_exchanges),n)
            self.assertEqual(self.screen(),1)

    def test_rank_pages_bound_to_query_and_receipt(self):
        saved = deepcopy(self.rank_exchanges)
        self.rank_exchanges.reverse()
        self.pin_ranks()
        self.assertEqual(self.screen(),1)
        for field,value in (("chain","wrong"),("request","previous"),("status",201),
                            ("method","POST"),("url","other")):
            self.rank_exchanges = deepcopy(saved)
            self.rank_exchanges[1][field] = value
            self.pin_ranks()
            self.assertEqual(self.screen(),1)
        for key,value in (("limit",19),("offset",False),("sort_by","net_flow"),("sort_type","asc"),
                          ("interval","1h"),("trader_style","other")):
            self.rank_exchanges = deepcopy(saved)
            self.rank_exchanges[0]["params"][key] = value
            self.pin_ranks()
            self.assertEqual(self.screen(),1)
        self.rank_exchanges = saved
        self.items[RANKS[1]]["observed_ns"] -= 1
        self.pin_ranks()
        self.assertEqual(self.screen(repin=True),1)

    def test_rank_fallback_and_body_substitution(self):
        old = self.rank_exchanges[0]["body"]
        self.rank_exchanges[0]["body"] = dict(old,extra="private-text")
        self.assertEqual(self.screen(),1)
        for body in ({},{"data":[]},dict(old,success=False),dict(old,error="private-text"),
                     dict(old,data=self.rankings[RANKS[1]])):
            self.rank_exchanges[0]["body"] = body
            self.pin_ranks()
            self.assertEqual(self.screen(),1)

    def test_rank_boundary_and_order(self):
        key = RANKS[0]
        page = [dict(token="asset-"+str(i),smart_traders_no=20-i) for i in range(20)]
        for rows,remaining in ((page,8),(page[::-1],1),(page+[dict(token="extra",smart_traders_no=0)],1),
                               ([dict(token="missing")],1),([dict(token="bad",smart_traders_no=True)],1)):
            self.rankings[key] = rows
            self.rank_exchanges[0]["body"]["data"] = deepcopy(rows)
            self.items[key]["inputs"] = input_digest(key,self.row,self.regime,self.rankings)
            self.pin_ranks()
            self.assertEqual(self.screen(repin=True),remaining)

    def pin_social(self):
        self.expected["social_exchange"] = digest([
            self.expected["config"],self.items["social"],self.exchange])

    def render_social(self,body):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        import re
        requests = []
        def get(url,*,headers,params,timeout):
            requests.append(dict(request=self.items["social"]["request"],method="GET",
                url=url,params=params,status=200,body=deepcopy(body)))
            return SimpleNamespace(ok=True,status_code=200,json=lambda:deepcopy(body))
        env = dict(os=SimpleNamespace(getenv=lambda name:"fixture"),
                   requests=SimpleNamespace(get=get),time=SimpleNamespace(time=lambda:98),
                   _TOKEN_SOCIAL_CACHE={},timezone=timezone,re=re,
                   datetime=SimpleNamespace(now=lambda zone:datetime.fromtimestamp(98,tz=zone),
                                            fromisoformat=datetime.fromisoformat),
                   log_x_api_usage=lambda *args,**kwargs:None)
        exec(self.social_source,env)
        signal = env["token_social_signal"]
        result = signal(self.row,{})
        self.assertEqual(result["status"],"OK")
        self.assertEqual(len(requests),1)
        self.exchange = requests.pop()
        self.assertEqual(signal(self.row,{}),result)
        self.assertFalse(requests)
        self.row.update(token_social_detail=result,token_social_bonus=result["bonus"])
        self.items["social"]["inputs"] = input_digest("social",self.row,self.regime,self.rankings)
        self.pin_social()

    def test_cache_hit_and_missing_result_count(self):
        self.render_social({"meta":{"result_count":0}})
        self.assertEqual(self.screen(repin=True),8)
        self.exchange = None
        self.assertEqual(self.screen(repin=True),2)
        # The producer reports OK and zero even for an incomplete body.
        for body in ({},{"data":[]},{"meta":{"result_count":True}},
                     {"meta":{"result_count":1}},{"meta":{"result_count":0},"errors":["failure"]}):
            self.render_social(body)
            self.assertEqual(self.screen(repin=True),2)

    def test_original_response_binding(self):
        self.row["symbol"] = "TEST"
        post = dict(id="fixture-1",created_at="1970-01-01T00:01:37Z",
                    text="private-text",author_id="private-text",public_metrics={})
        self.render_social(dict(data=[post],meta=dict(result_count=1)))
        self.assertEqual(self.screen(repin=True),2)
        self.render_ai(self.review)
        self.assertEqual(self.screen(repin=True),8)
        original = deepcopy(self.exchange)
        self.exchange["body"]["data"][0]["text"] = "different"
        self.assertEqual(self.screen(repin=True),2)
        for field,value in (("status",201),("method","POST"),("request","previous"),
                            ("url","other"),("params",{})):
            self.exchange = dict(original,**{field:value})
            self.pin_social()
            self.assertEqual(self.screen(repin=True),2)
        self.exchange = original
        self.exchange["params"]["query"] = "unrelated"
        self.pin_social()
        self.assertEqual(self.screen(repin=True),2)

    def test_future_or_duplicate_posts_and_stale_request(self):
        post = dict(id="p",created_at="1970-01-01T00:01:38.000001Z",text="fixture")
        self.render_social(dict(data=[post],meta=dict(result_count=1)))
        self.assertEqual(self.screen(repin=True),2)
        post["created_at"] = "1970-01-01T00:01:37Z"
        self.render_social(dict(data=[post,post],meta=dict(result_count=2)))
        self.assertEqual(self.screen(repin=True),2)
        self.render_social(dict(data=[post],meta=dict(result_count=1)))
        self.items["social"]["observed_ns"] -= 1
        self.pin_social()
        self.assertEqual(self.screen(repin=True),2)

    def test_campaign_time_before_producer_normalization(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from test_scan_evidence import compile_scan
        clock = datetime.fromtimestamp(95,tz=timezone.utc)
        raw = dict(campaign_id="sample",token_mint="fixture",chain="solana",
                   largest_buy_usd=500,confidence="verified-existing-watch",
                   last_buy_utc=clock.isoformat())
        env = dict(datetime=SimpleNamespace(now=lambda zone:clock,fromisoformat=datetime.fromisoformat),
                   timezone=timezone,active_smart_money_campaigns_file=lambda:"local",
                   active_smart_money_events_file=lambda:"events",
                   _csv_rows=lambda path:[raw] if path=="local" else [])
        exec(compile_scan(original=True,functions=("safe_number","_parse_utc",
             "load_recent_smart_money")),env)
        for stamp,expected in (("1970-01-01T00:01:10Z",8),
                               ("1970-01-01T00:01:09.999999+00:00",1),
                               ("1970-01-01T00:01:35+00:00",8),
                               ("1970-01-01T00:01:35.000001+00:00",1),
                               ("1970-01-01T00:01:35",1),("",1)):
            with self.subTest(stamp=stamp):
                raw["last_signal_utc"] = stamp
                activity, = env["load_recent_smart_money"]({})
                if expected==1 and "01:09" not in stamp:
                    self.assertEqual(activity["age_minutes"],0)
                activity["points"] = 20
                self.row["whale_activity"] = [activity]
                self.items["campaigns"].update(signal_times={"sample":stamp},
                    inputs=input_digest("campaigns",self.row,self.regime,self.rankings))
                self.assertEqual(self.screen(repin=True),expected)

    def test_campaign_age_identity_and_membership(self):
        receipt = self.items["campaigns"]
        for bad in ({},{"other":"1970-01-01T00:01:29Z"},{"sample":"1970-01-01T00:01:28Z"},
                    {"sample":"invalid"},{"sample":"1970-01-01T00:01:29.0000009Z"}):
            receipt["signal_times"] = bad
            self.assertEqual(self.screen(repin=True),1)
        receipt["signal_times"] = {"sample":"1970-01-01T00:01:29Z"}
        self.row["whale_activity"][0]["age_minutes"] = 0
        receipt["inputs"] = input_digest("campaigns",self.row,self.regime,self.rankings)
        self.assertEqual(self.screen(repin=True),1)
        self.row["whale_activity"][0]["age_minutes"] = 0.1
        self.row["whale_activity"] *= 2
        receipt["inputs"] = input_digest("campaigns",self.row,self.regime,self.rankings)
        self.assertEqual(self.screen(repin=True),1)

    def test_social_cache_preserves_ok_while_ai_marks_cached(self):
        from types import SimpleNamespace
        from test_scan_evidence import compile_scan
        mint = self.row["token_address"]
        def cached(detail):
            return {mint:dict(fetched_at=35,result=deepcopy(detail))}
        env = dict(os=SimpleNamespace(getenv=lambda name:"fixture"),
                   time=SimpleNamespace(time=lambda:98),
                   _TOKEN_SOCIAL_CACHE=cached(self.row["token_social_detail"]),
                   _AI_CONFIRMATION_CACHE=cached(self.row["ai_confirmation_detail"]))
        exec(compile_scan(original=True,functions=("token_social_signal",
             "luna_candidate_review","safe_number")),env)
        social = env["token_social_signal"](self.row,{})
        ai = env["luna_candidate_review"](self.row,{})
        self.assertEqual(social,self.row["token_social_detail"])
        self.assertEqual(social["status"],"OK")
        self.assertEqual(ai["status"],"CACHED")
        self.items["social"]["cached"] = True
        self.assertEqual(self.screen(repin=True),2)
        self.row["ai_confirmation_detail"] = ai
        self.items["ai"]["inputs"] = input_digest("ai",self.row,self.regime,self.rankings)
        self.assertEqual(self.screen(repin=True),0)

    def test_pins_and_exact_boundary(self):
        before = deepcopy(self.row)
        self.assertEqual(self.screen(),8)
        self.assertEqual(self.row,before)
        self.assertRaises(ValueError,self.screen,delay=1)
        for bad in (True,0,-1,LIMIT_NS+1,float(LIMIT_NS)):
            self.assertRaises(ValueError,self.screen,ttl=bad)
        self.items["ai"]["received_ns"] += 1
        self.assertRaises(ValueError,self.screen)
        self.assertEqual(self.screen(repin=True),2)
        self.pin_ai()
        self.assertEqual(self.screen(repin=True),8)

    def test_unavailable_sources_do_not_become_zero(self):
        for feed,remaining in zip(FEEDS,(0,1,1,1,2,2)):
            original = self.items[feed]
            for replacement in (None,dict(original,cached=True),
                                dict(original,observed_ns=self.now-LIMIT_NS-1)):
                if replacement is None:
                    del self.items[feed]
                else:
                    self.items[feed] = replacement
                if feed=="market":
                    self.assertRaises(ValueError,self.screen,repin=True)
                else:
                    self.assertEqual(self.screen(repin=True),remaining)
                self.items[feed] = original
        self.items["social"]["cached"] = True
        self.items["ai"]["cached"] = True
        self.assertEqual(self.screen(repin=True),0)

    def test_stale_signal_and_disguised_cache(self):
        self.row["whale_activity"][0]["age_minutes"] = 0.5
        self.items["campaigns"]["inputs"] = input_digest("campaigns",self.row,self.regime,self.rankings)
        self.assertEqual(self.screen(repin=True),1)
        self.row["ai_confirmation_detail"]["status"] = "CACHED"
        self.items["ai"]["inputs"] = input_digest("ai",self.row,self.regime,self.rankings)
        self.assertEqual(self.screen(repin=True),0)

    def test_reject_mixed_generations_even_with_new_bundle_hash(self):
        old = self.items["ai"]
        other = self.items["social"]
        for field,value in (("cycle","wrong"),("source",other["source"]),("request",other["request"]),
                            ("feed","social"),("mint","other"),("cached",0),("queried_ns",True),
                            ("queried_ns",other["queried_ns"]),("observed_ns",self.now),
                            ("received_ns",self.now+1),("received_ns",old["queried_ns"]-1)):
            self.items["ai"] = dict(old,**{field:value})
            self.assertRaises(ValueError,self.screen,repin=True)
        self.items["ai"] = old
        for field,value in (("config",digest("other")),("cycle","other"),("mint","other"),
                            ("decision_ns",self.now+1),("started_ns",self.now)):
            original = self.evidence[field]
            self.evidence[field] = value
            self.assertRaises(ValueError,self.screen,repin=True)
            self.evidence[field] = original

    def test_inputs_and_controls_bound_before_scoring(self):
        for obj,key in ((self.row,"price_usd"),(self.regime,"breadth"),
                        (self.row,"momentum_score"),(self.row,"whale_score_bonus"),
                        (self.row,"birdeye_smart_bonus"),(self.row,"token_social_bonus"),
                        (self.row["ai_confirmation_detail"],"confidence"),
                        (self.rankings["net_flow"][0],"smart_traders_no")):
            original = obj.pop(key)
            self.assertRaises(ValueError,self.screen)
            obj[key] = original
        self.rankings["net_flow"],self.rankings["smart_traders_no"] = [],self.rankings["net_flow"]
        self.assertRaises(ValueError,self.screen)
