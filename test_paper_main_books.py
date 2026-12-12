import copy
import unittest

from research.paper_main_books import MAIN_BOOKS, normalize_books


class Books(unittest.TestCase):
    def setUp(self):
        self.models = {k: dict(starting_equity=15, realized_pnl=1, position=None)
                       for k in MAIN_BOOKS}
        self.pos = dict(token_address="mint", entry_token_raw=101, size_usdc=2,
                        remaining_fraction=.5, staged_realized_pnl=.25)

    def test_coverage(self):
        self.assertEqual(len(normalize_books(self.models)), 15)
        for bad in (dict(self.models, extra={}), {}, dict(self.models, whale_luna={})):
            with self.assertRaises(ValueError):
                normalize_books(bad)

    def test_stage_cash_and_final_close(self):
        model = self.models["staged_runner"]
        model["position"] = self.pos
        before = copy.deepcopy(self.models)
        row = normalize_books(self.models)["staged_runner"]
        self.assertEqual(self.models, before)
        self.assertEqual(row["position"]["entry_token_raw"], 50)
        self.assertEqual(15 + row["realized_pnl"] - row["position"]["size_usdc"], 15.25)
        model.update(position=None, realized_pnl=1.25)
        self.assertEqual(normalize_books(self.models)["staged_runner"]["realized_pnl"], 1.25)

    def test_bad_stage(self):
        for change in (dict(remaining_fraction=True), dict(remaining_fraction=1),
                       dict(remaining_fraction=0), dict(entry_token_raw=1),
                       dict(staged_realized_pnl=float("nan")), dict(entry_token_raw=2**54)):
            self.models["staged_runner"]["position"] = dict(self.pos, **change)
            with self.assertRaises(ValueError):
                normalize_books(self.models)
        self.models["staged_runner"]["position"] = None
        self.models["balanced_ev"]["position"] = self.pos
        with self.assertRaises(ValueError):
            normalize_books(self.models)
