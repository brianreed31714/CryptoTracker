import json
from datetime import datetime
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import strategy_chart as panel


class Views(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)/"db"
        self.end = datetime(2026,12,27,16)
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        db.executescript("create table config(start,version);create table pairs(t,evidence)")
        db.execute("insert into config values('2026-12-26T19:29:00',?)",(panel.VERSION,))
        for stamp,seen in [("15:32","15:44"), ("15:59","16:01"), ("16:00","16:01")]:
            t="2026-12-27T"+stamp+":00"
            pair=dict(control=dict(open_symbol="",timestamp=t),observed="2026-12-27T"+seen+":00",
                      events=[dict(action="SELL",realized_pnl_usd=-.03)],book=dict(position=None),
                      matched=dict(events=[],book={}),control_trades=[dict(action="SELL",realized_pnl_usd=.02)],
                      capped=False,scores=[dict(hits={"x":1})],interval_seconds=300)
            db.execute("insert into pairs values(?,?)",(t,json.dumps(pair)))
        db.commit()

    def test_no_future_or_late_fills(self):
        data=panel.snapshot(self.end,True,self.path)
        self.assertEqual(data["cycles"],1)
        self.assertEqual([r["pnl"] for r in data["rows"]],[.02,-.03,0])
        self.assertIn("Partial day",data["status"])
        for view in (panel.strip(data),panel.appendix(data),panel.appendix(data,True),panel.brief(data)):
            self.assertIn("Control",view)
            self.assertIn("Dynamic",view)
            self.assertIn("-0.03",view)
            self.assertNotIn("16:01",view)

    def test_delay_and_reset(self):
        self.assertIn("Delayed",panel.snapshot(datetime(2026,12,27,18),False,self.path)["status"])
        self.assertNotIn("rows",panel.snapshot(datetime(2026,12,28,1),False,self.path))

    def test_missing(self):
        path=self.path.with_name("absent")
        self.assertIn("unavailable",panel.strip(panel.snapshot(self.end,False,path)))
        self.assertFalse(path.exists())
