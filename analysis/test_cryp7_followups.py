import unittest
from analysis.cryp7_followups import audit, holder_timing


class Coverage(unittest.TestCase):
    cohort = [("s", "m")]
    signal = dict(record_type="SIGNAL", signal_id="s", token_address="m", signal_time="2026-12-10T00:00:00",
                  signal_price_usd="1", signal_score="50", local_entry_pass="0")
    sample = dict(signal, record_type="SAMPLE", horizon_minutes="30", actual_elapsed_minutes="31",
                  sample_price_usd="2", return_pct="100", sample_status="OK", logged_at="2026-12-10T00:31:00")

    def test_no_substitution(self):
        result = audit(self.cohort, [self.signal, self.sample])
        self.assertEqual(result["horizons"][30]["valid"], 1)
        self.assertEqual(result["horizons"][60]["unavailable"], 1)
        self.assertIsNone(result["executable_outcomes"])

    def test_holder_age_is_separate_from_price_coverage(self):
        for stamp, expected in [
            ("2026-12-10T08:00:00Z", (False, False)),
            ("2026-12-10T08:00:01Z", (True, False)),
            ("2026-12-10T02:31:00Z", (False, False)),
            ("2026-12-10T02:30:59Z", (False, True)),
            ("2026-12-10T08:31:01Z", None),
            ("2026-12-10T08:00:00", None),
        ]:
            row = dict(self.sample, sample_holder_observed_at=stamp)
            self.assertEqual(holder_timing(row), expected)
            result = audit(self.cohort, [self.signal, row])["horizons"][30]
            self.assertEqual(result["valid"], 1)
            self.assertEqual(result["holder_assuming_pacific"]["unknown"], int(expected is None))

    def test_fail_closed(self):
        for field, value in (("sample_status","MISSED"), ("return_pct","NaN"),
                             ("signal_score","51"), ("actual_elapsed_minutes","29.99"),
                             ("sample_price_usd","0"), ("token_address","other"),
                             ("logged_at","2026-12-10T00:29:59"), ("actual_elapsed_minutes","32")):
            rows = [self.signal, dict(self.sample, **{field:value})]
            self.assertEqual(audit(self.cohort, rows)["horizons"][30]["valid"], 0)

    def test_duplicate_or_missing(self):
        for rows in ([self.sample], [self.signal, self.sample, self.sample],
                     [self.signal, self.signal, self.sample]):
            self.assertEqual(audit(self.cohort, rows)["horizons"][30]["valid"], 0)
        with self.assertRaises(ValueError):
            audit(self.cohort * 2, [])

    def test_mint_hour_is_not_signal_count(self):
        rows = [self.signal, dict(self.signal, signal_id="b", signal_time="2026-12-10T00:59:00")]
        self.assertEqual(audit(self.cohort + [("b","m")], rows)["distinct_mint_source_hours"], 1)
