from decimal import Decimal
from copy import deepcopy
import unittest
import test_fixture_evidence as fixtures
from snapshot_join import NAMES, join_snapshot


class JoinTests(unittest.TestCase):
    def setUp(self):
        f = fixtures.EvidenceTests()
        f.setUp()
        self.pins = f.pins()
        self.header = deepcopy(f.b)
        self.universe = self.header.pop("universe")
        votes = self.header.pop("votes")
        self.rows = [dict(votes[name],model=model) for model,name in NAMES.items()]
        self.quotes = {"mint|1.00000000":self.header.pop("quote")}

    def call(self,size="1"):
        return join_snapshot(self.header,self.universe,self.rows,self.quotes,
                             Decimal(size),self.pins,201,3)

    def test_read_only(self):
        before=deepcopy(vars(self)["rows"])
        result=self.call()
        self.assertEqual(result["votes"],3)
        self.assertFalse(result["order_allowed"])
        self.assertFalse(result["producer_authenticated"])
        self.assertEqual(self.rows,before)

    def test_missing_or_substituted_control(self):
        self.rows[-1]["model"]="extended_probe"
        self.assertRaises(ValueError,self.call)

    def test_duplicate_or_stale(self):
        self.rows.append(self.rows[-1])
        self.assertRaises(ValueError,self.call)
        self.rows.pop()
        self.rows[-1]["cycle"]="old"
        self.assertRaises(ValueError,self.call)

    def test_no_fallback(self):
        self.assertRaises(ValueError,self.call,"2")
        self.assertRaises(ValueError,self.call,"1.000000001")
        self.quotes.clear()
        self.assertRaises(ValueError,self.call)

    def test_provider_error(self):
        self.quotes["mint|1.00000000"]["error"]="unavailable"
        self.assertRaises(ValueError,self.call)
