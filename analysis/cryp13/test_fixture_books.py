import unittest
from decimal import Decimal as D
from fixture_books import FixtureBooks,limits
from test_pilot import sample
from pilot import evaluate


class BooksTests(unittest.TestCase):
    def setUp(self):
        self.books=FixtureBooks(D(10))
        self.dec=evaluate(sample())
        self.k="dec13.early_breakout.stop_loss_pct.3"

    def mark(self,key,t,**changes):
        q=dict(cycle="c",mint="m",id=str(t),second=t,bid=D("9.99"),ask=D(10),
               fee=D(".001"),fixture=True,risk_checked=True)
        q.update(changes)
        return self.books.mark(key,self.dec[key],q,size=D(1),cap=D(1),second=t)

    def test_all_isolated(self):
        for k in self.dec:
            self.assertEqual(self.mark(k,1),"SIM_OPEN")
        self.assertEqual(self.mark(self.k,2,bid=D("9.59")),"SIM_CLOSE")
        self.assertEqual(len(self.books.positions),38)
        self.assertEqual(self.books.cash[self.k],D(9)+D(".0999")*D("9.59")*D(".999"))
        self.assertEqual(sum(len(x) for x in self.books.events.values()),40)

    def test_tighter_hold(self):
        for k,row in self.books.rows.items():
            if ".early_breakout." in k:
                self.assertEqual(limits(row),(4,30))
                self.mark(k,1)
                self.assertEqual(self.mark(k,1800),"NO_FILL")
                self.assertEqual(self.mark(k,1801),"SIM_CLOSE")

    def test_bad_quotes_and_replay(self):
        for changes in (dict(second=0),dict(mint="other"),dict(cycle="stale"),dict(bid=D("NaN")),dict(risk_checked=False),dict(fee=None)):
            self.assertRaises(ValueError,self.mark,self.k,1,**changes)
        self.assertFalse(self.books.positions)
        self.mark(self.k,1)
        self.assertRaises(ValueError,self.mark,self.k,1)
        self.assertRaises(ValueError,self.mark,self.k,2,mint="other")
