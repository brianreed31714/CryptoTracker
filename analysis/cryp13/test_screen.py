import unittest
from collections import Counter
from screen import inputs, screen


class Checks(unittest.TestCase):
    def test_roster(self):
        result = screen(*inputs())
        self.assertFalse(result["execution_enabled"])
        rows = result["arms"]
        self.assertFalse(any(x["enabled"] for x in rows.values()))
        self.assertEqual(Counter(k.split(".")[1] for k in rows),
                         dict(regime_filtered=14, whale_luna=8, early_breakout=13, consensus=4))
        self.assertEqual(Counter(x["reason"] for x in rows.values()),
                         dict(control_equivalent=4, widens_control_exit=4, balanced_not_quant=8,
                              same_mint_cycle_votes_unverified=4, requires_input_and_policy_validation=19))

    def test_drift(self):
        r,e,b = inputs()
        for args in ((r+b" ",e,b),(r,e+b" ",b)):
            self.assertRaises(ValueError,screen,*args)

    def test_changed_coverage_cannot_enable(self):
        r,e,b = inputs()
        b["coverage"]["paired_days_by_tolerance_seconds"]["120"]["paired_days"]=7
        self.assertRaises(ValueError,screen,r,e,b)
