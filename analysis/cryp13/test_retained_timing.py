from datetime import datetime, timedelta, timezone
import unittest

from analysis.cryp13.retained_timing import bounds


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 1, 2)
        self.previous = self.start - timedelta(minutes=2)
        self.following = self.start + timedelta(minutes=2)

        def row(mint, offset):
            return dict(token_address=mint, price_usd="1.00",
                        timestamp=(self.start + timedelta(seconds=offset)).isoformat())

        self.scans = [row("a", -45), row("b", -20)]
        self.logged = [row("b", 1), row("a", 16)]
        self.logged[0]["price_usd"] = "1e0"

    def measure(self):
        return bounds(self.previous, self.start, self.following,
                      self.scans, self.logged)

    def test_reordered_mints_and_disjoint_windows(self):
        result = self.measure()
        self.assertEqual(result["rows"], 2)
        for key, expected in (("scan_span", 25), ("tail", 20), ("lab_to_first", 1),
                              ("observation_span", 15), ("age_at_start", 45),
                              ("age_at_last", 61), ("minimum_reduction", 31)):
            self.assertEqual(result[key + "_us"], expected * 1_000_000)
        for stage in ("span", "tail", "lab"):
            self.assertTrue(result["stale_without_" + stage])

    def test_exact_boundary_never_grants_eligibility(self):
        self.scans = self.scans[1:]
        self.logged = self.logged[:1]
        for delta in (0, 1):
            self.logged[0]["timestamp"] = self.start + timedelta(seconds=10, microseconds=delta)
            result = self.measure()
            self.assertEqual(result["minimum_reduction_us"], delta)
            self.assertEqual(result["stale_without_span"], bool(delta))
            self.assertFalse(result["stale_without_lab"])
            self.assertFalse(result["order_allowed"])
            self.assertFalse(result["producer_authenticated"])

    def test_ambiguous_rosters(self):
        for rows in (self.logged, self.scans):
            for change in ([], rows[:1], rows[::-1], [rows[0], rows[0]]):
                with self.assertRaises(ValueError):
                    bounds(self.previous, self.start, self.following,
                           change if rows is self.scans else self.scans,
                           change if rows is self.logged else self.logged)

    def test_missing_or_invalid_prices_and_wrong_identity(self):
        for bad in ("NaN", "Infinity", "0", "-1", None, True, "2", "bad"):
            self.logged[0]["price_usd"] = bad
            with self.assertRaises(ValueError):
                self.measure()
        self.logged[0]["price_usd"] = "1"
        self.logged[0]["token_address"] = "missing"
        with self.assertRaises(ValueError):
            self.measure()

    def test_adjacent_rows_cannot_be_reused(self):
        self.logged[-1]["timestamp"] = self.following
        with self.assertRaises(ValueError):
            self.measure()
        self.logged[-1]["timestamp"] = self.start + timedelta(seconds=2)
        self.scans[0]["timestamp"] = self.previous
        with self.assertRaises(ValueError):
            self.measure()

    def test_reject_mixed_clocks_and_bad_boundaries(self):
        self.following = self.start.replace(tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            self.measure()
        self.following = self.start
        with self.assertRaises(ValueError):
            self.measure()
