import unittest
from copy import deepcopy
from itertools import permutations
from unittest.mock import patch

from analysis.cryp13.grouped_pairs import compare_frozen


def pool(mint, name, usd, volume=30000):
    return dict(chainId="solana",baseToken={"address":mint},quoteToken={"address":"quote"},
                pairAddress=name,liquidity={"usd":usd},marketCap=500000,
                priceUsd="1",volume={"h24":volume},priceChange={"m5":3},txns={})


class Grouped(unittest.TestCase):
    def setUp(self):
        transport = patch("market_scanner_2.requests.get",side_effect=AssertionError)
        self.http = transport.start()
        self.addCleanup(transport.stop)
        self.addCleanup(self.http.assert_not_called)
        self.rows = [pool("a","high",40000),pool("b","filtered",24999),pool("a","low",30000)]
        self.individual = {"a":[self.rows[0],self.rows[2]],"b":[self.rows[1]]}

    def compare(self,rows):
        return compare_frozen(["b","a"],self.individual,[rows])

    def test_all_response_orders_keep_existing_selection(self):
        original = deepcopy(self.rows)
        for order in permutations(self.rows):
            item = self.compare(list(order))
            self.assertTrue(item["sample_equal"])
            self.assertFalse(item["activation_allowed"])
            self.assertEqual(item["passed"],1)
        self.assertEqual(original,self.rows)

    def test_removed_competitor_is_detected_even_if_winner_matches(self):
        missing_high = self.compare(self.rows[1:])
        self.assertEqual(missing_high["selected_changes"],1)
        missing_low = self.compare(self.rows[:2])
        self.assertEqual(missing_low["selected_changes"],0)
        self.assertEqual(missing_low["inventory_changes"],1)
        self.assertFalse(missing_low["sample_equal"])
        extra = self.compare(self.rows+[pool("a","other",50000)])
        self.assertEqual(extra["selected_changes"],1)
        changed = self.compare([dict(self.rows[0],priceUsd="0.9")]+self.rows[1:])
        self.assertFalse(changed["sample_equal"])

    def test_ambiguous_pair_and_bad_inventory(self):
        for rows in ([],self.rows[::2],self.rows+self.rows[:1],
                     self.rows+[pool("a","tie",40000)],self.rows+[pool("unknown","other",1)],
                     self.rows+[dict(pool("a","x",2),chainId="other")],
                     self.rows+[dict(pool("a","x",2),quoteToken={"address":"b"})],
                     self.rows+[pool("a","x",float("nan"))]):
            self.assertRaises(ValueError,self.compare,rows)
        self.assertRaises(ValueError,compare_frozen,["a","a"],self.individual,[self.rows])

    def test_no_group_can_cover_a_missing_request_in_another_group(self):
        order = [str(i) for i in range(61)]
        pairs = [pool(k,"p"+k,25000) for k in order]
        old = {k:[p] for k,p in zip(order,pairs)}
        groups = [pairs[:30],pairs[30:60],pairs[60:]]
        item = compare_frozen(order,old,groups)
        self.assertEqual((item["groups"],item["passed"]),(3,61))
        self.assertRaises(ValueError,compare_frozen,order,old,groups[:-1])
        self.assertRaises(ValueError,compare_frozen,order,old,groups[::-1])

    def test_roster_wide_pool_and_quote_ambiguity_on_either_side(self):
        keys = [str(i) for i in range(31)]
        pairs = [pool(k,"p"+k,30000) for k in keys]
        for change in (dict(quoteToken={"address":"0"}),dict(pairAddress="p0")):
            for side in ("individual","grouped"):
                with self.subTest(change=change,side=side):
                    individual = {k:[p] for k,p in zip(keys,pairs)}
                    grouped = [pairs[:30],pairs[30:]]
                    last = individual["30"] if side=="individual" else grouped[1]
                    last[0] = dict(last[0],**change)
                    self.assertRaises(ValueError,compare_frozen,keys,individual,grouped)

    def test_incomplete_captures_are_distinct_and_never_comparable(self):
        def blocked(reason,old,groups):
            self.assertRaisesRegex(ValueError,reason,compare_frozen,["a","b"],old,groups)
        blocked("missing individual",{"a":self.individual["a"]},[self.rows])
        blocked("missing grouped",self.individual,[])
        blocked("absent from nonempty",self.individual,[self.rows[::2]])
        for response,reason in ((None,"failed request"),([],"empty response")):
            blocked(reason,dict(self.individual,b=response),[self.rows])
            blocked(reason,self.individual,[response])
