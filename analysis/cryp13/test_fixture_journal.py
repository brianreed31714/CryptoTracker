import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from fixture_journal import replay
from pilot import evaluate
from test_pilot import sample


class JournalTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name)/"fixture.sqlite"
        self.key = "dec13.early_breakout.stop_loss_pct.3"
        self.req = dict(arm=self.key,decision=evaluate(sample())[self.key],second=1,
                        cap="1",size="1",quote=dict(bid="9.99",ask="10",fee=".001",
                        mint="m",id="test",second=1,cycle="c",fixture=True,risk_checked=True))

    def run_book(self, req=None, source="a"*64):
        db = sqlite3.connect(self.path)
        try:
            return replay(db,Decimal(10),source,"b"*64,req)
        finally:
            db.close()

    def test_reopen_close(self):
        start = self.run_book(self.req)
        self.assertEqual(start.positions,self.run_book().positions)
        self.req.update(second=1801)
        self.req["quote"].update(second=1801,cycle="next",id="new")
        self.req["decision"]["cycle"]="next"
        end = self.run_book(self.req)
        self.assertFalse(end.positions)
        self.assertEqual(end.cash,self.run_book().cash)
        self.assertEqual(len(self.run_book().events[self.key]),2)

    def test_duplicate_rollback(self):
        self.run_book(self.req)
        self.req["second"]=2
        self.req["quote"]["second"]=2
        self.assertRaises(sqlite3.IntegrityError,self.run_book,self.req)
        self.assertEqual(len(self.run_book().events[self.key]),1)

    def test_source_or_payload_change(self):
        self.run_book(self.req)
        self.assertRaises(ValueError,self.run_book,None,"f"*64)
        db=sqlite3.connect(self.path)
        with db:
            db.execute("UPDATE fixture_log SET digest='invalid'")
        db.close()
        self.assertRaises(ValueError,self.run_book)
