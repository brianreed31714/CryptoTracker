import unittest
from copy import deepcopy
from fixture_evidence import validate,digest,VOTERS


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        base = dict(cycle="cycle",mint="mint",observed=199)
        self.b = dict(base,stamp=200,paper_only=True,live_orders_possible=False,
                      source="a"*64,config="b"*64,
                      quote=dict(base,id="quote",bid=1,ask=2,fee=.01,size=1,executable=True),
                      universe=dict(base,eligible=20,positive=2,missing=0),
                      votes={n:dict(base,name=n,eligible=True,quote_id="quote",
                                    stage="before_allocation") for n in VOTERS})

    def pins(self):
        return dict(source="a"*64,config="b"*64,bundle=digest(self.b))

    def test_complete_is_still_offline(self):
        self.assertEqual(validate(self.b,self.pins(),201,3),
                         dict(breadth_pct=10,votes=3,order_allowed=False,producer_authenticated=False))

    def test_pins(self):
        pins = self.pins()
        self.b["quote"]["size"]=2
        self.assertRaises(ValueError,validate,self.b,pins,201,3)
        self.b["config"]="d"*64
        self.assertRaises(ValueError,validate,self.b,self.pins(),201,3)

    def test_vote(self):
        orig=deepcopy(self.b)
        for field,value in (("cycle","old"),("eligible",1),("mint","other"),("stage","after"),
                            ("quote_id","other"),("observed",201)):
            self.b=deepcopy(orig)
            self.b["votes"]["Whale Luna"][field]=value
            self.assertRaises(ValueError,validate,self.b,self.pins(),201,3)
        del self.b["votes"]["Whale Luna"]
        self.assertRaises(ValueError,validate,self.b,self.pins(),201,3)

    def test_quote_universe_clock(self):
        orig=deepcopy(self.b)
        for kind,key,value in (("quote","bid",3),("quote","fee",None),("quote","observed",190),
                               ("quote","executable",False),("universe","missing",1),
                               ("universe","positive",21),("universe","eligible",False)):
            self.b=deepcopy(orig)
            self.b[kind][key]=value
            self.assertRaises(ValueError,validate,self.b,self.pins(),201,3)
        self.b=orig
        self.assertRaises(ValueError,validate,self.b,self.pins(),204,3)
        self.b["live_orders_possible"]=True
        self.assertRaises(ValueError,validate,self.b,self.pins(),201,3)
