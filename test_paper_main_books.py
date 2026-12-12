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

    def test_archive_accounting(self):
        from datetime import date, datetime, timezone
        from research.paper_liquidation_mtm import QUOTE_STATUS, capture_id
        from research.paper_main_books import assess_capture

        now = datetime(2026, 12, 11, 17, tzinfo=timezone.utc)
        day = date(2026, 12, 11)
        cycle = "2026-12-11T08:59:40"
        mint = "So11111111111111111111111111111111111111112"
        self.models["staged_runner"]["position"] = dict(self.pos, token_address=mint)
        row = dict(model="staged_runner", token_address=mint, entry_token_raw=50,
                   exit_value_usdc=.75, observed_at_utc=now.isoformat(), status=QUOTE_STATUS)
        doc = dict(schema="PAPER_MAIN_BOOKS_V1", capture_id=capture_id(now),
                   captured_at_utc=now.isoformat(), boundary="point", state_last_cycle_at=cycle,
                   state=dict(last_cycle_at=cycle, models=normalize_books(self.models)), quotes=[row])
        result = assess_capture(doc, day, "point", now)
        self.assertNotIn(mint, str(result))
        self.assertEqual(len(result["books"]), 15)
        amounts = result["books"]["staged_runner"]
        self.assertEqual(amounts["cash"], 15.25)
        self.assertEqual(amounts["unrealized"], -.25)
        self.assertEqual(amounts["equity"], 16)
        for changes in (dict(quotes=[]), dict(quotes=[row, row]), dict(boundary="close"),
                        dict(quotes=[dict(row, entry_token_raw=101)]),
                        dict(quotes=[dict(row, observed_at_utc="2026-12-11T16:59:39Z")]),
                        dict(quotes=[dict(row, observed_at_utc="2026-12-11T17:00:01Z")]),
                        dict(state_last_cycle_at="wrong"), dict(capture_id="wrong")):
            with self.assertRaises(ValueError):
                assess_capture(dict(doc, **changes), day, "point", now)

    def test_pacific_daily_pair(self):
        import json
        import tempfile
        from datetime import date, datetime, timedelta, timezone
        from pathlib import Path
        from research.paper_liquidation_mtm import PACIFIC, capture_id
        from research.paper_main_books import reconcile_day

        for day, hours in [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)]:
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp) / "main_books" / "liquidation_captures" / day.isoformat()
                start = datetime(day.year, day.month, day.day, tzinfo=PACIFIC).astimezone(timezone.utc)
                end = start + timedelta(hours=hours)

                def write(boundary, when, gain):
                    models = copy.deepcopy(self.models)
                    models["balanced_ev"]["realized_pnl"] += gain
                    cycle = when.astimezone(PACIFIC).replace(tzinfo=None).isoformat()
                    doc = dict(schema="PAPER_MAIN_BOOKS_V1", capture_id=capture_id(when),
                               captured_at_utc=when.isoformat(), boundary=boundary,
                               state_last_cycle_at=cycle, quotes=[],
                               state=dict(last_cycle_at=cycle, models=models))
                    path = base / boundary / (capture_id(when) + ".json")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(doc))
                    return path

                write("open", start + timedelta(seconds=30), 0)
                with self.assertRaisesRegex(ValueError, "MISSING_CLOSE"):
                    reconcile_day(tmp, day, end)
                write("close", end - timedelta(minutes=6), 7)
                with self.assertRaisesRegex(ValueError, "OFF_BOUNDARY_CLOSE"):
                    reconcile_day(tmp, day, end)
                path = write("close", end - timedelta(seconds=45), 2.4)
                with self.assertRaisesRegex(ValueError, "DAY_NOT_COMPLETE"):
                    reconcile_day(tmp, day, end - timedelta(seconds=1))
                report = reconcile_day(tmp, day, end)
                self.assertEqual(report["day_seconds"], hours * 3600)
                self.assertAlmostEqual(report["portfolio"]["daily_pct"], 1)
                self.assertAlmostEqual(report["portfolio"]["target_gap_pp"], 0)
                self.assertEqual(report["lineage"]["close"]["gap_seconds"], 45)
                self.assertIsNone(report["drawdown_pct"])
                path.write_text("{}")
                with self.assertRaisesRegex(ValueError, "INVALID_SCHEMA"):
                    reconcile_day(tmp, day, end)
