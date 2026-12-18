"""Synthetic cycles. Never import or run a provider client."""
from copy import deepcopy
import json
from unittest import TestCase

import test_cycle_inputs as base
from analysis.cryp13.fixture_evidence import digest
from analysis.cryp13.whale_evidence import FEEDS, LIMIT_NS, input_digest, screen_fixture


class WhaleReceipts(TestCase):
    def setUp(self):
        example = base.WhaleInputs()
        example.setUp()
        self.row = example.row
        self.row["whale_activity"][0].update(age_minutes=0.1,trader_name="private-text")
        self.row["ai_confirmation_detail"]["summary"] = "private-text"
        self.regime = base.lab._regime([self.row])
        self.rankings = dict(smart_traders_no=[],net_flow=[self.row["birdeye_smart_detail"].copy()])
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
        self.expected["evidence"] = digest(self.evidence)

    def screen(self,*,repin=False,ttl=LIMIT_NS,delay=0):
        pins = self.expected.copy()
        if repin:
            pins["evidence"] = digest(self.evidence)
        result = screen_fixture(base.lab,self.row,self.regime,self.rankings,self.evidence,pins,
                                now_ns=self.now+delay,ttl_ns=ttl)
        for flag in ("order_allowed","paper_execution_eligible","producer_authenticated","freshness_verified"):
            self.assertIs(result[flag],False)
        self.assertNotIn("private-text",json.dumps(result,allow_nan=False))
        return sum(x["score"] is not None for x in result["decisions"].values())

    def test_pins_and_exact_boundary(self):
        before = deepcopy(self.row)
        self.assertEqual(self.screen(),8)
        self.assertEqual(self.row,before)
        self.assertRaises(ValueError,self.screen,delay=1)
        for bad in (True,0,-1,LIMIT_NS+1,float(LIMIT_NS)):
            self.assertRaises(ValueError,self.screen,ttl=bad)
        self.items["ai"]["received_ns"] += 1
        self.assertRaises(ValueError,self.screen)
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
