from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest

from strategy_chart import news_cache,news_ticker


class Cache(unittest.TestCase):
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
            self.assertEqual(news[2]["trends"],"launch")
            self.assertIn("&lt;script&gt;",news_ticker(news))
            self.assertNotIn("<script>",news_ticker(news))
            self.assertIsNone(news_cache(path,now+timedelta(minutes=16)))
