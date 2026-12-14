import unittest
from datetime import date, timedelta

from research.paper_forward_clock import MAIN_BOOKS, check_cycle, day_bounds, utc_stamp


class ForwardClockTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 11, 1)
        self.rows = [(book, 4, "2026-11-01T08:00:00Z") for book in MAIN_BOOKS]

    def check(self, rows, observed="2026-11-01T08:02:00Z", previous=None):
        return check_cycle(rows, observed_utc=observed, day=self.day, previous=previous)

    def test_elapsed(self):
        for day, hours in [(self.day, 25), (date(2026, 3, 8), 23), (date(2026, 12, 13), 24)]:
            start, stop = day_bounds(day)
            self.assertEqual(stop - start, timedelta(hours=hours))

    def test_utc_only(self):
        for label in ["2026-11-01T01:00:00", "2026-03-08T02:30:00", "2026-11-01",
                      "2026-11-01T01:00:00-07:00", "2026-11-01T08:00:00.0000001Z"]:
            self.assertRaises(ValueError, utc_stamp, label)
        self.assertEqual(utc_stamp("2026-11-01T08:00:00+00:00"), self.check(self.rows)[1])

    def test_freshness(self):
        for stamp in ["2026-11-01T08:02:00.000001Z", "2026-11-01T07:59:59Z",
                      "2026-11-01T09:00:00Z"]:
            self.assertRaises(ValueError, self.check, self.rows, stamp)

    def test_membership(self):
        first = self.rows[0]
        for rows in [[], self.rows[1:], self.rows + [first], [("other", *first[1:])] + self.rows[1:]]:
            self.assertRaises(ValueError, self.check, rows)

    def test_fold_and_sequence(self):
        previous = self.check(self.rows)
        later = "2026-11-01T09:00:00Z"
        rows = [(book, 5, later) for book in MAIN_BOOKS]
        self.assertEqual(self.check(rows, later, previous)[0], 5)
        self.assertRaises(ValueError, self.check, rows, later, (3, previous[1]))
        self.assertRaises(ValueError, self.check, rows, later, (4, utc_stamp(later)))
        self.assertRaises(ValueError, self.check, self.rows[:7] + rows[7:], later)
        mixed = [(book, 4, later) for book in MAIN_BOOKS]
        self.assertRaises(ValueError, self.check, self.rows[:7] + mixed[7:], later)
