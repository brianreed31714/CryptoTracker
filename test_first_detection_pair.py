"""Offline paired-sale and prospective enrollment checks."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from research import first_detection_pair as pair

MINT="So11111111111111111111111111111111111111112"
ENTRY=dict(key="lot",mint=MINT,units=101,size=750000)
BUY=dict(key="lot",entry=ENTRY)
HELD=dict(key="lot")
EXIT=dict(key=None,exit=dict(key="lot",units=101,value=.7))
MARK=dict(key="lot",units=101,value=1.5,stamp=100)
NOW=1800000000


class Pair(unittest.TestCase):
    def test_half_at_double_and_odd_remainder(self):
        quote=Mock(side_effect=[768000,300000])
        s,notes=pair.observe_pair(pair.initial(),BUY,100,quote,mark=MARK)
        self.assertIn("HALF_QUOTED",notes)
        self.assertEqual(s["lot"]["sold"],50)
        self.assertEqual(s["cash"],15013000)
        s,_=pair.observe_pair(json.loads(json.dumps(s)),HELD,105,quote,mark=MARK)
        self.assertEqual(quote.call_count,1)
        s,_=pair.observe_pair(s,EXIT,110,quote)
        self.assertEqual([x.args[1] for x in quote.call_args_list],[50,51])
        self.assertEqual(s["completed"],1)
        self.assertEqual(s["cash"],15313000)
        self.assertEqual(s["control_cash"],14950000)
        self.assertEqual(s["net_extra_costs"],5000)

    def test_unpriced_and_wrong_quantity_exit_is_not_flat(self):
        for close in (dict(EXIT["exit"],value=None),dict(EXIT["exit"],units=50)):
            s,_=pair.observe_pair(pair.initial(),BUY,100,Mock())
            s,_=pair.observe_pair(s,dict(exit=close),101,Mock())
            self.assertTrue(s["locked"])
            self.assertIsNotNone(s["lot"])
            self.assertEqual(s["completed"],0)

    def test_simultaneous_exit_precedes_partial(self):
        quote=Mock()
        s,_=pair.observe_pair(pair.initial(),BUY,100,quote)
        s,_=pair.observe_pair(s,EXIT,105,quote,mark=MARK)
        self.assertEqual(s["control_cash"],s["cash"])
        self.assertFalse(s["lot"])
        quote.assert_not_called()

    def test_no_trigger_when_under_threshold_wrong_lot_stale_or_future(self):
        for change in (dict(value=1.499999),dict(stamp=9),dict(stamp=101),dict(units=100),dict(key="other")):
            quote=Mock()
            s,_=pair.observe_pair(pair.initial(),BUY,100,quote,mark=dict(MARK,**change))
            self.assertEqual(s["partials"],0)
            quote.assert_not_called()

    def test_failed_sale_keeps_units_and_missing_remainder_never_credited(self):
        price=Mock(side_effect=[None,700000,None])
        s,_=pair.observe_pair(pair.initial(),BUY,100,price,mark=MARK)
        self.assertEqual(s["lot"]["sold"],0)
        s,_=pair.observe_pair(s,HELD,105,price,mark=MARK)
        s,_=pair.observe_pair(s,EXIT,106,price)
        self.assertEqual(s["locked"],"UNPRICED_REMAINDER")
        self.assertEqual(s["completed"],0)

    def test_no_overdraw_or_replay(self):
        s,_=pair.observe_pair(dict(pair.initial(),cash=749999),BUY,100,Mock(),mark=MARK)
        self.assertEqual(s["entered"],0)
        self.assertIsNone(s["lot"])
        s,_=pair.observe_pair(pair.initial(),BUY,100,Mock())
        with self.assertRaises(ValueError):pair.observe_pair(s,BUY,100,Mock())

    def test_enrollment_no_backfill_duplicate_and_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/"data/paper_research"/pair.FIRST
            folder.mkdir(parents=True)
            path=folder/"study.sqlite3"
            audit=dict(mode="PAPER_ONLY",implementation_sha256=pair.POLICY["parent_impl"],
                       policy_sha256=pair.POLICY["parent_policy"],lab_sha256=pair.POLICY["lab"],
                       state={"models":{pair.FIRST:dict(position=None)}})
            with sqlite3.connect(path) as db:
                db.executescript("CREATE TABLE cycles(id,stamp,audit);CREATE TABLE events(id INTEGER PRIMARY KEY,cycle,stream,payload);")
                db.execute("INSERT INTO cycles VALUES(?,?,?)",("a",pair.utc(NOW-10),json.dumps(audit)))
            db.close()
            dest=root/"out.sqlite3"
            before=path.read_bytes()
            fetch=Mock()
            self.assertEqual(pair.drive(root,dest,clock=lambda:NOW,fetch=fetch),"ENROLLED_NO_REPLAY")
            self.assertEqual(pair.drive(root,dest,clock=lambda:NOW+5,fetch=fetch),"UNCHANGED")
            fetch.assert_not_called()
            self.assertEqual(path.read_bytes(),before)
            with sqlite3.connect(path) as db:
                db.execute("INSERT INTO cycles VALUES(?,?,?)",("b",pair.utc(NOW+10),json.dumps(audit)))
            db.close()
            self.assertEqual(pair.drive(root,dest,clock=lambda:NOW+15),["FLAT"])
            self.assertEqual(pair.drive(root,dest,clock=lambda:NOW+20),"UNCHANGED")
            with sqlite3.connect(path) as db:
                for i in (30,40):
                    db.execute("INSERT INTO cycles VALUES(?,?,?)",(str(i),pair.utc(NOW+i),json.dumps(audit)))
            db.close()
            self.assertEqual(pair.drive(root,dest,clock=lambda:NOW+45),["FLAT"])
            with sqlite3.connect(path) as db:
                for i in (50,60):
                    db.execute("INSERT INTO cycles VALUES(?,?,?)",(str(i),pair.utc(NOW+i),json.dumps(audit)))
                db.execute("INSERT INTO events(cycle,stream,payload) VALUES('50','paper_trades.csv','{}')")
            db.close()
            self.assertEqual(pair.drive(root,dest,clock=lambda:NOW+65),"STALE_OR_MISSING")
            self.assertEqual(pair.drive(root,dest,clock=lambda:NOW+66),"LOCKED")

    def test_results_require_a_settlement(self):
        self.assertIsNone(pair.results(pair.initial())["paired_return_pct"])
        s,_=pair.observe_pair(pair.initial(),BUY,100,Mock(return_value=800000),mark=MARK)
        self.assertIsNone(pair.results(s)["paired_return_pct"])
        s,_=pair.observe_pair(s,EXIT,105,Mock(return_value=100000))
        self.assertAlmostEqual(pair.results(s)["paired_return_pct"],100*.145/15)
        self.assertAlmostEqual(pair.results(s)["control_return_pct"],-100*.05/15)
