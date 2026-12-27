from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest

from strategy_chart import news_cache,news_ticker


class Cache(unittest.TestCase):
    def test_useful_counts_distinct_articles_with_evidence(self):
        from analysis.cryp31.panel import article_id, useful_indices
        rows=[(1,title,"A") for title in ("Coin launches","Price falls","Quiet mention","Other")]
        mentions=[dict(id=article_id(title),tone=tone,events=events)
                  for title,tone,events in [("COIN launches!","neutral",["launch"]),
                                            ("Price falls","negative",[]),("Quiet mention","neutral",[])]]
        pair=dict(news_window=dict(active=["A"]),scores=[dict(news=dict(mentions=mentions))]*2)
        self.assertEqual(useful_indices(rows,[pair,pair]),[0,1])
        self.assertEqual(useful_indices(rows[2:],[pair]),[])
        self.assertIsNone(useful_indices(rows,[]))

    def test_freshness_and_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"cache"
            now=datetime(2026,12,27,10)
            self.assertIsNone(news_cache(path,now))
            t=now.timestamp()
            path.write_text(json.dumps(dict(last=t-30,active=["A","A","B"],total_sources=9,
                trends={"launch":4}, rows=[[t-60,"<script>","A"],[t-86400,"old","B"],
                                          [t+10,"future","A"]])))
            news=news_cache(path,now)
            self.assertEqual(len(news[1]),1)
            self.assertEqual(news[2]["sources"],"2/9")
            self.assertEqual(news[2]["useful"],"—")
            data=json.loads(path.read_text())
            path.write_text(json.dumps(dict(data,useful=[0,0,1,2])))
            self.assertEqual(news_cache(path,now)[2]["useful"],1)
            self.assertEqual(news[2]["trends"],"launch")
            self.assertIn("&lt;script&gt;",news_ticker(news))
            self.assertNotIn("<script>",news_ticker(news))
            self.assertIsNone(news_cache(path,now+timedelta(minutes=16)))
