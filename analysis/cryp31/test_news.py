from contextlib import closing
import sqlite3
import unittest
from unittest.mock import patch
import feeds, signals, probe

T=1800000000
TOKEN=dict(name="Orchid Falcon",symbol="OFC")
def article(title="Orchid Falcon launches on Solana",ts=T-1,source="Decrypt"):
    return ("key",ts,title,source)
def news(*items):
    return dict(at=T,active=["Decrypt","CoinDesk"],rows=items,trends={"orchid":3})


class News(unittest.TestCase):
    def test_time(self):
        with closing(sqlite3.connect(":memory:")) as db:
            feeds.collect(db,{})
            db.execute("insert into scans values(1,'Decrypt',?,'ok',5)",(T-1,))
            for i,(pub,seen) in enumerate([(T-10,T-9),(T-5,T),(T,T-1),(T-86400,T-1)]):
                db.execute("insert into news values(?,?,?,?,?)",(str(i),pub,"Orchid listing","Decrypt",seen))
            self.assertEqual(len(signals.window(db,T)["rows"]),1)
            self.assertFalse(signals.window(db,T+1000)["active"])

    def test_dedup(self):
        from email.utils import formatdate
        def parse(title):
            return feeds.parse(f"<rss><channel><item><title>{title}</title><pubDate>{formatdate(T-10,usegmt=True)}</pubDate></item></channel></rss>".encode(),"Decrypt",T)
        self.assertEqual(parse("Orchid Coin Launches!")[0][0],parse("ORCHID coin launches")[0][0])
        with self.assertRaises(ValueError):
            feeds.parse(b"<!DOCTYPE rss><rss/>","Decrypt",T)

    def test_exact(self):
        for text in ("Orchid launches","$OFCOIN lists","Falcon market rises","OFC launches"):
            self.assertFalse(signals.score(TOKEN,news(article(text)))["mentions"])
        self.assertEqual(signals.score(TOKEN,news(article("$OFC launches")))["bonus"],9)
        self.assertEqual(signals.score(TOKEN,news(article(),article(source="CoinDesk")))["bonus"],18)
        self.assertEqual(signals.score(TOKEN,news(article(),article()))["bonus"],9)

    def test_negative_stale(self):
        result=signals.score(TOKEN,news(article(),article("Orchid Falcon hack")))
        self.assertEqual(result["bonus"],0)
        self.assertEqual(result["tone"],"negative")
        self.assertIn("security",result["catalysts"])
        for a in [article(ts=T-7201),article(source="offline")]:
            self.assertEqual(signals.score(TOKEN,news(a))["bonus"],0)

    def test_schedule(self):
        with closing(sqlite3.connect(":memory:")) as db,patch.object(feeds,"fetch",return_value=("A","ok",[article(),article()])) as fetch:
            for _ in range(2):
                feeds.collect(db,{"A":"unused"})
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(db.execute("select count(*) from news").fetchone()[0],1)

    def test_control(self):
        from test_legacy import row
        r=row("x")
        old=probe.candidate(r,{})[1]
        extra=probe.candidate(r,{},news(article()))[1]
        self.assertEqual(old["static"],extra["static"])
        self.assertAlmostEqual(extra["score"]-old["score"],.45*9)
        self.assertEqual(old,probe.candidate(r,{})[1])
        self.assertNotIn(probe.NEW,probe.lab["MODEL_SPECS"])
