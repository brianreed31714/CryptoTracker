import json
import sqlite3
import unittest
from unittest.mock import Mock,patch
from datetime import datetime
from pathlib import Path
import sys
import chain,run

MINT="A"*32
AT=1800000000
POLICY=dict(HELIUS_MODE="holders_only",HOLDER_METRICS_MAX_PAGES=2,HELIUS_CREDITS_PER_HOUR=1000,
            HELIUS_CREDITS_PER_DAY=20000,HELIUS_CREDITS_PER_31_DAYS=600000)


class TestPaper(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        chain.setup(self.db)
        self.usage=Mock()
        self.usage.policy.return_value=POLICY

    def put(self,t,b,status="complete"):
        self.db.execute("insert into samples values (?,?,?,?,?)",(t,MINT,t,status,json.dumps(b)))
        self.db.commit()

    def growth(self):
        a={str(i):100 for i in range(120)}
        a.update({"0":250,"1":250})
        b=dict(a)
        b.update({"0":300,"1":300,"98":20,"99":20,"120":20,"121":20,"122":20})
        self.put(AT-900,a)
        self.put(AT-30,b)

    def test_confirm(self):
        self.growth()
        self.assertEqual(chain.confirm(self.db,MINT,AT)["status"],"confirmed")
        self.assertEqual(chain.confirm(self.db,MINT,AT-30)["status"],"baseline_pending")
        self.assertEqual(chain.confirm(self.db,MINT,AT+3600)["status"],"missing_or_stale")

    def test_capped(self):
        self.growth()
        self.put(AT-1,None,"capped")
        self.assertEqual(chain.confirm(self.db,MINT,AT)["status"],"incomplete_capped")

    def test_concentration(self):
        b={str(i):10 for i in range(120)}
        b["1"]=5000
        self.put(AT-1000,b)
        self.put(AT-5,b)
        self.assertEqual(set(chain.confirm(self.db,MINT,AT)["reasons"]),
                         {"concentration","holder_growth","large_owner_change"})

    def test_no_call_if_denied(self):
        self.usage.reserve.side_effect=ValueError
        fetch=Mock()
        with self.assertRaises(ValueError):
            chain.sample(self.db,self.usage,1,MINT,"fake",fetch)
        fetch.assert_not_called()

    def test_reserve_and_aggregate(self):
        def fetch(*args):
            self.usage.reserve.assert_called_once_with("getTokenAccounts")
            return "ok",[dict(mint=MINT,address=c*32,owner="B"*32,amount=3) for c in "CD"]
        status,balances=chain.sample(self.db,self.usage,1,MINT,"fake",fetch)
        self.assertEqual((status,list(balances.values())),("complete",[6]))
        self.assertNotIn("B"*32,balances)

    def test_cap(self):
        for slot in range(12):
            for page in [1,2]:
                chain.reserve(self.db,self.usage,slot,page)
        with self.assertRaises(ValueError):
            chain.reserve(self.db,self.usage,12,1)
        self.assertEqual(self.usage.reserve.call_count,24)

    def test_repeated_slot_or_outage(self):
        chain.reserve(self.db,self.usage,3,1)
        with self.assertRaises(sqlite3.IntegrityError):
            chain.reserve(self.db,self.usage,3,1)
        self.db.execute("insert into pauses values(?)",(chain.time.time()+1000,))
        self.db.commit()
        with self.assertRaises(ValueError):
            chain.reserve(self.db,self.usage,4,1)
        self.assertEqual(self.usage.reserve.call_count,1)

    def test_api_error_not_evidence(self):
        status,owners=chain.sample(self.db,self.usage,1,MINT,"fake",lambda *args:("HTTP_429",[]))
        self.assertEqual((status,owners),("HTTP_429",{}))
        self.assertEqual(self.usage.reserve.call_count,1)

    def test_unexpected_policy(self):
        self.usage.policy.return_value=dict(POLICY,HELIUS_MODE="bounded")
        with self.assertRaises(ValueError):
            chain.reserve(self.db,self.usage,4,1)
        self.usage.reserve.assert_not_called()

    def test_isolated_buy(self):
        # Load the same frozen scoring library without credentials or a host budget.
        sys.path[:0]=[str(chain.STUDY),str(chain.LAB)]
        import probe
        from test_legacy import row
        now=datetime.fromtimestamp(AT)
        c=dict(row("x"),token_address=MINT)
        _,s=probe.candidate(c,{})
        s.update(eligible=True,score=79,novelty=61)
        pair=dict(scores=[s],control=dict(timestamp=now.isoformat()),news_window=dict(at=AT),
                  control_trades=[],events=[],book={})
        fills=[dict(action="BUY",token_address=MINT,timestamp=now.isoformat(),size_usdc=.75,
                    entry_price=c["price_usd"],roundtrip_preflight_pct=99)]
        book=dict(starting_equity=15,realized_pnl=0,peak_equity=15)
        frozen=json.dumps(pair)
        self.assertFalse(run.compare(probe,self.db,book,now,[c],pair,fills)["scores"][0]["eligible"])
        self.growth()
        passed=run.compare(probe,self.db,book,now,[c],pair,[])
        self.assertEqual(passed["events"][0]["reason"],"no_matching_quote")
        self.assertEqual(run.compare(probe,self.db,book,now,[c],pair,fills)["events"][0]["action"],"BUY")
        self.assertEqual(frozen,json.dumps(pair))
        with self.assertRaises(ValueError):
            run.compare(probe,self.db,book,now,[],pair,fills)
