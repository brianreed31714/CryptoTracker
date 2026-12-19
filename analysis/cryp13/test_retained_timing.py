from datetime import datetime, timedelta, timezone
import unittest

from analysis.cryp13.retained_timing import bounds, discovery_alignment


class DiscoveryTimingTests(unittest.TestCase):
    day = datetime(2026,12,10)
    models = tuple(str(i) for i in range(15))

    def logs(self,*times):
        return [dict(source="GECKO_NEW_POOL",logged_at=self.day+timedelta(microseconds=t))
                for t in times]

    def cohorts(self,*times):
        return [dict(timestamp=self.day+timedelta(microseconds=t),model=m)
                for t in times for m in self.models]

    def test_clock_edges_and_duplicate_token_rows(self):
        logs = self.logs(0,0,359_999_999,720_000_001)
        labs = self.cohorts(10,30_000_000,30_000_001,360_000_000,720_000_000)
        result = discovery_alignment(self.day,logs,labs,self.models)
        self.assertEqual(result,dict(gecko_rows=4,lab_starts=5,preceding=5,closest_us=1,
            within_30s=3,log_slots=2,lab_slots=3,paired_slots=1,refresh_verified=False,
            order_allowed=False,producer_authenticated=False))

    def test_no_future_or_other_source_credit(self):
        rows = self.logs(0,11)
        rows[0]["source"] = "WHALE"
        result = discovery_alignment(self.day,rows,self.cohorts(10),self.models)
        self.assertIsNone(result["closest_us"])
        self.assertEqual(result["preceding"],0)
        self.assertEqual(result["paired_slots"],0)

    def test_source_day_order_and_integrity(self):
        good = self.cohorts(10)
        for bad in (good[:-1], good[:-1]+good[:1], good+good, self.cohorts(12,10),
                    self.cohorts(-1), self.cohorts(86_400_000_000)):
            self.assertRaises(ValueError,discovery_alignment,self.day,self.logs(1),bad,self.models)
        for logs in (self.logs(-1),self.logs(2,1),
                     [dict(source="GECKO_NEW_POOL",logged_at=self.day.replace(tzinfo=timezone.utc))]):
            self.assertRaises(ValueError,discovery_alignment,self.day,logs,good,self.models)
        self.assertRaises(ValueError,discovery_alignment,self.day,self.logs(1),good,self.models[:-1])

    def test_retained_days_have_no_timely_logged_pair(self):
        import csv
        import json
        from pathlib import Path
        from paper_research_lab_v11_10 import MODEL_SPECS
        root = Path(__file__).resolve().parents[2]/"published"/"daily"
        for day,rows,starts,preceding,closest,logs,labs in (
                (10,4277,442,442,51785898,33,37), (11,4454,465,465,50164969,18,35),
                (12,4329,455,454,52730798,17,37), (13,4279,441,441,51450037,14,41),
                (14,4015,411,410,49432658,13,29), (16,3713,354,354,51602470,15,29)):
            with self.subTest(day=day):
                folder = root/f"2026-12-{day}"
                manifest = json.loads((folder/"manifest.json").read_bytes())
                self.assertEqual(manifest["report_date"],folder.name)
                def read(name):
                    with (folder/"raw"/name).open(encoding="utf-8-sig",newline="") as stream:
                        records = list(csv.DictReader(stream))
                    self.assertEqual(len(records),manifest["files"][name])
                    return records
                result = discovery_alignment(folder.name,read("discovery_source_log.csv"),
                                             read("model_decisions.csv"),MODEL_SPECS)
                self.assertEqual(result,dict(gecko_rows=rows,lab_starts=starts,preceding=preceding,
                    closest_us=closest,within_30s=0,log_slots=logs,lab_slots=labs,paired_slots=0,
                    refresh_verified=False,order_allowed=False,producer_authenticated=False))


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
