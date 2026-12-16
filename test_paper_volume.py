from datetime import date
import unittest
import csv
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from paper_volume import decision_snapshot, interval_decisions
from paper_volume import daily_history, observed_events, volume_summary, book_volume, decision_counts


class Volume(unittest.TestCase):
    def test_snapshot_hash_excludes_unfinished_tail(self):
        header = b"model,timestamp,date,action,reason,token_address\r\n"
        line = b"a,2026-12-15T12:34:00,2026-12-15,HOLD,open,\r\n"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "decisions.csv"
            path.write_bytes(header + line + b"a,unfinished")
            rows, digest = decision_snapshot(path, "2026-12-14", "2026-12-15")
            self.assertEqual(digest, hashlib.sha256(header + line).hexdigest())
            self.assertEqual(len(rows), 1)
            for malformed in (header + line.replace(b"HOLD,", b""), header + line.replace(
                    b"15T12", b"14T12"), header.replace(b"model,", b"model,model,") + line):
                path.write_bytes(malformed)
                with self.assertRaises(csv.Error):
                    decision_snapshot(path, "2026-12-14", "2026-12-15")

    def test_interval_requires_matching_entry(self):
        model = dict(model="a", paper_volume=[dict(observed={})], reconciled=True,
                     beginning_timestamp=self.a["timestamp"], ending_timestamp=self.b["timestamp"])
        row = dict(self.sale, action="ENTER")
        args = (model, [self.a,self.b], [row])
        self.assertIsNone(interval_decisions(*args, [])["cycles"])
        result = interval_decisions(*args, [dict(row, action="BUY")])
        self.assertEqual(result["cycles"]["entries"], 1)

    def test_cycle_denominator_is_not_candidate_count(self):
        rows = [dict(model="a", timestamp=str(i), action=a, reason=r, token_address="mint")
                for i, (a,r) in enumerate([("HOLD",""), ("ENTER","qualified"),
                                            ("REJECT","no_eligible_candidate"), ("REJECT","floor")])]
        keys = [("a", str(i)) for i in range(4)]
        buys = [("a","1","mint")]
        report = decision_counts(rows, keys, buys)
        self.assertIsNone(report["candidate_rejection_pct"])
        self.assertEqual(report["cycles"]["entry_decisions"], 3)
        self.assertAlmostEqual(report["cycles"]["rejected_pct"], 200/3)
        self.assertIsNone(decision_counts(rows, keys, [])["cycles"])
        self.assertIsNone(decision_counts(rows+rows[:1], keys, buys)["cycles"])
        self.assertIsNone(decision_counts(rows[:1], keys[:1], [])["cycles"]["rejected_pct"])

    a = dict(timestamp="2026-12-14T15:59:00", model="a", completed="2")
    b = dict(timestamp="2026-12-15T15:58:00", model="a", completed="3")
    sale = dict(model="a", timestamp=b["timestamp"], action="SELL",
                token_address="So11111111111111111111111111111111111111112", symbol="SOL",
                entry_time="2026-12-14T16:01:00")

    def test_boundaries_and_grouping(self):
        events = [self.sale, dict(self.sale, action="BUY", timestamp=self.sale["entry_time"]),
                  dict(self.sale, action="PARTIAL_SELL", timestamp="2026-12-15T10:00:00"),
                  dict(self.sale, timestamp=self.a["timestamp"]), dict(self.sale, model="b")]
        self.assertEqual(observed_events(self.a, self.b, events),
                         dict(buys=1, final_sells=1, partial_sells=1, mints=1, entry_groups=1))

    def test_unavailable(self):
        for events in ([], [self.sale]*2, [dict(self.sale, token_address="")],
                       [dict(self.sale, project="StockTracker")], [dict(self.sale, asset_class="stock")]):
            self.assertIsNone(observed_events(self.a, self.b, events))

    def test_shared_entries_count_once_across_models(self):
        groups, models = set(), []
        for name in ("a", "b"):
            row = observed_events(dict(self.a,model=name), dict(self.b,model=name),
                                  [dict(self.sale,model=name)], combined=groups)
            models.append(dict(model=name, reconciled=True, paper_volume=[dict(observed=row)]))
        self.assertEqual(book_volume(models, ("a","b"), groups),
                         dict(buys=0, final_sells=2, partial_sells=0, mints=1, entry_groups=1, coverage="OBSERVED_ONLY"))
        models[0]["reconciled"] = False
        self.assertIsNone(book_volume(models, ("a","b"), groups))

    def test_history_preserves_gaps(self):
        records = {(r["timestamp"][:10], "a"): r for r in (self.a, self.b)}
        rows = daily_history(date(2026, 12, 15), "a", records, [self.sale])
        self.assertEqual(len(rows), 30)
        self.assertEqual(rows[0]["observed"]["partial_sells"], 0)
        self.assertTrue(all(r["observed"] is None for r in rows[1:]))
        self.assertIn("N/A (1/7 intervals available)", volume_summary(rows))
        self.assertIn("N/A (1/30 intervals available)", volume_summary(rows))

    def test_missing_buy_or_partial_can_preserve_final_count(self):
        records = {(r["timestamp"][:10], "a"): r for r in (self.a, self.b)}
        buy = dict(self.sale, action="BUY", timestamp=self.sale["entry_time"])
        partial = dict(self.sale, action="PARTIAL_SELL", timestamp="2026-12-15T10:00:00")
        for omitted, key in ((buy, "buys"), (partial, "partial_sells")):
            events = [r for r in (buy, partial, self.sale) if r != omitted]
            rows = daily_history(date(2026, 12, 15), "a", records, events)
            self.assertEqual(rows[0]["observed"]["final_sells"], 1)
            self.assertEqual(rows[0]["observed"][key], 0)
            self.assertEqual(rows[0]["coverage"], "OBSERVED_ONLY")
            self.assertIn("Observed counts only", volume_summary(rows))

    def test_cutoff_freshness_and_activity(self):
        for stamp, active, valid in [("15:50:00", True, True), ("15:49:59", True, False),
                                     ("16:00:01", True, False), ("15:59:00", False, False)]:
            with self.subTest(stamp=stamp, active=active):
                records = {("2026-12-14", "a"): dict(self.a, timestamp="2026-12-14T"+stamp, active=active),
                           ("2026-12-15", "a"): self.b}
                row = daily_history(date(2026, 12, 15), "a", records, [self.sale])[0]
                self.assertEqual(row["observed"] is not None, valid)

    def test_full_window_counts_are_separate(self):
        history = [{"observed":observed_events(self.a,self.b,[self.sale])} for _ in range(30)]
        self.assertIn("0/7/0 (7/7", volume_summary(history))
        history[-1]["observed"] = None
        self.assertIn("0/7/0 (7/7", volume_summary(history))
        self.assertIn("N/A (29/30", volume_summary(history))
