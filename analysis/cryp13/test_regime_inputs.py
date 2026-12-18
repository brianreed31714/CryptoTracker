import unittest
from copy import deepcopy
from decimal import Decimal
import test_cycle_inputs as fixtures
from regime_inputs import screen_candidate


class RegimeTests(unittest.TestCase):
    def setUp(self):
        f = fixtures.Inputs()
        f.setUp()
        self.row,self.cache=f.c,f.cache

    def screen(self):
        return screen_candidate(fixtures.lab,[self.row],"fixture",Decimal(1),self.cache)

    def test_parent_preserved_and_liquidity_applied(self):
        before=deepcopy((self.row,self.cache,fixtures.lab.MODEL_SPECS))
        rows=self.screen()
        self.assertEqual(len(rows),7)
        self.assertTrue(all(v["order_allowed"] is False for v in rows.values()))
        self.assertEqual(rows["dec13.regime_filtered.liquidity_usd.3"]["status"],"REJECT")
        self.assertEqual(rows["dec13.regime_filtered.score_floor.1"]["status"],"QUOTE_PRESENT")
        self.assertEqual(before,(self.row,self.cache,fixtures.lab.MODEL_SPECS))

    def test_risk_off(self):
        self.row["momentum_state"]="FLAT"
        self.assertTrue(all(x["status"]=="REJECT" for x in self.screen().values()))

    def test_missing_cached_quote_never_fetches(self):
        self.cache.clear()
        self.assertEqual(self.screen()["dec13.regime_filtered.score_floor.1"]["status"],"UNAVAILABLE")

    def test_liquidity_contract(self):
        for bad in (None,True,"NaN","inf","bad",-1):
            self.row["liquidity"]=bad
            self.assertTrue(all(x["status"]=="UNAVAILABLE" for x in self.screen().values()))
        self.row["liquidity"]="19999.99"
        self.assertTrue(all(x["status"]=="REJECT" for x in self.screen().values()))
        self.row["liquidity"]="20000"
        self.assertEqual(self.screen()["dec13.regime_filtered.liquidity_usd.1"]["status"],"QUOTE_PRESENT")
