import unittest
from analysis.cryp7_funnel import MAIN_BOOKS, bucket, reconcile


class Funnel(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(model=m, timestamp="t", action="HOLD") for m in MAIN_BOOKS]
        self.rows[0].update(action="ENTER", token_address="mint")
        self.trade = dict(self.rows[0], action="BUY")

    def test_hold_and_entry(self):
        result = reconcile(self.rows, self.rows, [self.trade])
        self.assertEqual(result[MAIN_BOOKS[0]], {"ENTER": 1})
        self.assertEqual(result[MAIN_BOOKS[1]], {"HOLD": 1})

    def test_bad_roster(self):
        for rows in ([], self.rows[:-1], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                reconcile(rows, rows, [self.trade])

    def test_entry_mismatch(self):
        for trades in ([], [self.trade]*2, [dict(self.trade, token_address="other")]):
            with self.assertRaises(ValueError):
                reconcile(self.rows, self.rows, trades)

    def test_first_reason_only(self):
        self.assertEqual(bucket(dict(action="REJECT", reason="DEX/Gecko divergence;round-trip")),
                         "DEX/Gecko")
        with self.assertRaises(ValueError):
            bucket(dict(action="REJECT", reason=""))
