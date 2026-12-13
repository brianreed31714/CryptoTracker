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
        doc = dict(capture_source_sha256="a"*64, state_sha256="b"*64, schema="PAPER_MAIN_BOOKS_V2", capture_id=capture_id(now),
                   captured_at_utc=now.isoformat(), boundary="point", state_last_cycle_at=cycle,
                   state=dict(last_cycle_at=cycle, models=normalize_books(self.models)), quotes=[row])
        doc["ledger_cash"] = dict(dict.fromkeys(MAIN_BOOKS, 16), staged_runner=15.25)
        doc["ledger_sha256"] = "d" * 64
        result = assess_capture(doc, day, "point", now)
        self.assertNotIn(mint, str(result))
        self.assertEqual(len(result["books"]), 15)
        amounts = result["books"]["staged_runner"]
        self.assertEqual(amounts["cash"], 15.25)
        self.assertEqual(amounts["unrealized"], -.25)
        self.assertEqual(amounts["equity"], 16)
        for changes in (dict(ledger_cash=dict.fromkeys(MAIN_BOOKS, 16)), dict(quotes=[]), dict(quotes=[row, row]), dict(boundary="close"),
                        dict(quotes=[dict(row, entry_token_raw=101)]),
                        dict(quotes=[dict(row, observed_at_utc="2026-12-11T16:59:39Z")]),
                        dict(quotes=[dict(row, observed_at_utc="2026-12-11T17:00:01Z")]),
                        dict(state_last_cycle_at="wrong"), dict(capture_id="wrong"),
                        dict(state_sha256="private"), dict(capture_source_sha256=None)):
            with self.assertRaises(ValueError):
                assess_capture(dict(doc, **changes), day, "point", now)

    def test_pacific_daily_pair(self):
        import json
        import tempfile
        from datetime import date, datetime, timedelta, timezone
        from pathlib import Path
        from research.paper_liquidation_mtm import PACIFIC, QUOTE_STATUS, capture_id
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
                    doc = dict(capture_source_sha256="a"*64, state_sha256="b"*64, schema="PAPER_MAIN_BOOKS_V2", capture_id=capture_id(when),
                               captured_at_utc=when.isoformat(), boundary=boundary,
                               state_last_cycle_at=cycle, quotes=[],
                               state=dict(last_cycle_at=cycle, models=models))
                    doc["ledger_cash"] = dict(dict.fromkeys(MAIN_BOOKS, 16), balanced_ev=16+gain)
                    doc["ledger_sha256"] = "d" * 64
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
                path = write("close", end - timedelta(seconds=299), 0)
                doc = json.loads(path.read_text())
                cycle = (end - timedelta(seconds=315)).astimezone(PACIFIC).replace(tzinfo=None)
                doc["state"]["last_cycle_at"] = doc["state_last_cycle_at"] = cycle.isoformat()
                pos = dict(token_address="So11111111111111111111111111111111111111112",
                           entry_token_raw=100, size_usdc=1)
                doc["state"]["models"]["balanced_ev"]["position"] = pos
                doc["ledger_cash"]["balanced_ev"] -= 1
                doc["quotes"] = [dict(model="balanced_ev", token_address=pos["token_address"],
                                      entry_token_raw=100, exit_value_usdc=1, status=QUOTE_STATUS,
                                      observed_at_utc=(end - timedelta(seconds=301)).isoformat())]
                path.write_text(json.dumps(doc))
                with self.assertRaisesRegex(ValueError, "OFF_BOUNDARY_CLOSE"):
                    reconcile_day(tmp, day, end)
                stamp = (end - timedelta(seconds=300)).isoformat()
                doc["quotes"][0]["observed_at_utc"] = stamp
                path.write_text(json.dumps(doc))
                # Capture and quote qualify but stale state must still reject this boundary.
                with self.assertRaisesRegex(ValueError, "OFF_BOUNDARY_CLOSE"):
                    reconcile_day(tmp, day, end)
                cycle = (end - timedelta(seconds=300)).astimezone(PACIFIC).replace(tzinfo=None)
                doc["state"]["last_cycle_at"] = doc["state_last_cycle_at"] = cycle.isoformat()
                path.write_text(json.dumps(doc))
                close = reconcile_day(tmp, day, end)["lineage"]["close"]
                self.assertEqual(close["earliest_quote_utc"], stamp)
                self.assertEqual(close["latest_quote_utc"], stamp)
                self.assertEqual(close["state_age_seconds"], 1)
                self.assertEqual(close["uncovered_seconds"], 300)
                self.assertEqual(close["quote_utc_by_book"]["balanced_ev"], stamp)
                from research.paper_main_books import publication_summary
                coverage = publication_summary(tmp, day, end)["coverage"]["paired_days_by_tolerance_seconds"]
                self.assertEqual([r["paired_days"] for r in coverage.values()], [0, 0, 1])
                self.assertEqual(coverage["300"]["missing_days"], 6)
                path = write("close", end - timedelta(seconds=45), 2.4)
                with self.assertRaisesRegex(ValueError, "DAY_NOT_COMPLETE"):
                    reconcile_day(tmp, day, end - timedelta(seconds=1))
                report = reconcile_day(tmp, day, end)
                self.assertEqual(report["day_seconds"], hours * 3600)
                self.assertAlmostEqual(report["portfolio"]["daily_pct"], 1)
                self.assertAlmostEqual(report["portfolio"]["target_gap_pp"], 0)
                self.assertEqual(report["lineage"]["close"]["gap_seconds"], 45)
                self.assertIsNone(report["drawdown_pct"])
                changed = json.loads(path.read_text())
                changed["capture_source_sha256"] = "c" * 64
                path.write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError, "CAPTURE_SOURCE_CHANGED"):
                    reconcile_day(tmp, day, end)
                path.write_text("{}")
                with self.assertRaisesRegex(ValueError, "INVALID_SCHEMA"):
                    reconcile_day(tmp, day, end)

    def test_boundary_window(self):
        from datetime import date, datetime, timezone
        from unittest.mock import patch
        from research.paper_main_books import reconcile_window

        first, last = date(2026, 12, 1), date(2026, 12, 2)
        now = datetime(2026, 12, 3, 9, tzinfo=timezone.utc)

        def fixture(day, a, b, seed=100):
            row = dict(opening=dict(seed=seed, equity=a), closing=dict(seed=seed, equity=b),
                       daily_pct=100 * (b / a - 1) if a else None)
            return dict(uncovered_seconds=10, date=day.isoformat(), portfolio=row, lineage={"open": {"capture_source_sha256": "a"*64}},
                        books={name: row for name in MAIN_BOOKS})

        def run(second):
            with patch("research.paper_main_books.reconcile_day",
                       side_effect=[fixture(first, 100, 120), second]):
                return reconcile_window(".", first, last, now)

        result = run(fixture(last, 90, 99))
        self.assertEqual(result["books"]["balanced_ev"], result["portfolio"])
        p = result["portfolio"]
        self.assertEqual(p["boundary_count"], 4)
        self.assertAlmostEqual(p["max_observed_boundary_drawdown_pct"], 25)
        self.assertAlmostEqual(p["window_return_pct"], -1)
        self.assertAlmostEqual(p["mean_daily_pct"], 15)
        self.assertAlmostEqual(p["geometric_daily_pct_including_gaps"], 100 * (.99**.5 - 1))
        self.assertAlmostEqual(p["target_gap_pp"], 1 - 100 * (.99**.5 - 1))
        self.assertAlmostEqual(p["window_target_gap_pp"], 3.01)
        self.assertEqual(result["uncovered_seconds"], 20)
        with patch("research.paper_main_books.reconcile_day",
                   side_effect=[fixture(first, 0, 0), fixture(last, 0, 0)]):
            zero = reconcile_window(".", first, last, now)["portfolio"]
            self.assertIsNone(zero["target_gap_pp"])
            self.assertIsNone(zero["geometric_daily_pct_including_gaps"])
        self.assertAlmostEqual(p["between_day_pnl"], -30)
        self.assertIsNone(run(fixture(last, 0, 0))["portfolio"]["mean_daily_pct"])
        with self.assertRaisesRegex(ValueError, "SEED_CHANGED"):
            run(fixture(last, 90, 99, 110))
        with self.assertRaisesRegex(ValueError, "MISSING_OPEN"):
            run(ValueError("MISSING_OPEN"))
        with self.assertRaisesRegex(ValueError, "INVALID_DATE_RANGE"):
            reconcile_window(".", last, first, now)

    def test_publication_missing_and_private_error(self):
        from datetime import date, datetime, timezone
        from unittest.mock import patch
        from research.paper_main_books import publication_summary

        args = (".", date(2026, 12, 1), datetime(2026, 12, 3, tzinfo=timezone.utc))
        with patch("research.paper_main_books.reconcile_day", side_effect=ValueError("MISSING_OPEN")):
            report = publication_summary(*args)
            self.assertEqual(report["reason"], "MISSING_OPEN")
            self.assertIsNone(report["daily"])
        with patch("research.paper_main_books.reconcile_day", side_effect=OSError("PRIVATE_PATH")):
            report = publication_summary(*args)
            self.assertNotIn("PRIVATE_PATH", str(report))
            self.assertEqual(report["status"], "UNAVAILABLE")
        pair = {"date": args[1].isoformat(), "lineage": {"close": {"uncovered_seconds": 85}}}
        with patch("research.paper_main_books.reconcile_day",
                   side_effect=[ValueError("MISSING_CLOSE")] * 6 + [pair]):
            report = publication_summary(*args)
            self.assertFalse(report["verified"])
            self.assertEqual(report["status"], "ESTIMATED")
            self.assertIsNone(report["trailing_seven_days"])
            self.assertEqual(report["window_unavailable_reason"], "MISSING_CLOSE")
            sensitivity = report["coverage"]["paired_days_by_tolerance_seconds"]
            self.assertEqual([r["paired_days"] for r in sensitivity.values()], [0, 1, 1])

    def test_actual_staged_producer_replay_and_substitution(self):
        import tempfile
        from datetime import datetime
        from pathlib import Path
        from unittest.mock import patch
        import paper_research_lab_v11_10 as producer
        from research.paper_main_books import replay_cash

        for model in self.models.values():
            model.update(realized_pnl=0, completed=0)
        model = self.models["staged_runner"]
        now = datetime(2026, 12, 12, 10)
        pos = dict(size_usdc=2, entry_time=now.isoformat(), entry_price=10,
                   token_address="mint", entry_token_raw=100, roundtrip_pct=100)
        model["position"] = pos

        with tempfile.TemporaryDirectory() as tmp, patch.object(
                producer, "TRADE_FILE", Path(tmp) / "paper_trades.csv"):
            producer._append_csv(producer.TRADE_FILE, dict(
                timestamp=now.isoformat(), model="staged_runner", action="BUY",
                entry_time=now.isoformat(), token_address="mint", size_usdc=2,
                equity_after=15, realized_pnl_usd=""))
            producer._record_staged_partial(model, pos, 12, now, "stage_one", .50)
            producer._record_staged_partial(model, pos, 14, now, "stage_two", .25)
            raw = producer.TRADE_FILE.read_bytes()
            self.assertAlmostEqual(replay_cash(raw, self.models, normalize_books(self.models))
                                   ["staged_runner"], 14.9)
            producer._close_staged_position(model, pos, 8, "STOP", now, exit_value_usdc=.40)
            raw = producer.TRADE_FILE.read_bytes()
            normalized = normalize_books(self.models)
            self.assertAlmostEqual(replay_cash(raw, self.models, normalized)["staged_runner"], 15.3)
            for bad in [raw.replace(b"PARTIAL_SELL", b"SELL", 1),
                        raw.replace(b"mint", b"other", 1),
                        raw.replace(b"15.3", b"15.7")]:
                with self.assertRaisesRegex(ValueError, "LEDGER_MISMATCH"):
                    replay_cash(bad, self.models, normalized)
            model["realized_pnl"] += .4
            with self.assertRaisesRegex(ValueError, "LEDGER_MISMATCH"):
                replay_cash(raw, self.models, normalize_books(self.models))

    def test_seven_prospective_synthetic_pairs_before_report_cutoff(self):
        import json
        import tempfile
        from datetime import datetime, timedelta, timezone
        from pathlib import Path
        from research.paper_jupiter_quote_capture import capture
        from research.paper_liquidation_mtm import PACIFIC
        from research.paper_main_books import publication_summary

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "paper_trades.csv").write_text(
                "model,timestamp,action,entry_time,token_address,size_usdc,realized_pnl_usd,equity_after\n")
            for model in self.models.values():
                model.update(realized_pnl=0, completed=0)
            start = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
            for i in range(7):
                for edge, offset in [("open", 30), ("close", 86400-60)]:
                    now = start + timedelta(days=i, seconds=offset)
                    cycle = now.astimezone(PACIFIC).replace(tzinfo=None).isoformat()
                    state = root / "state.json"
                    state.write_text(json.dumps(dict(last_cycle_at=cycle, models=self.models)))
                    capture(state, root / "quotes.json", api_key="offline", enabled=True,
                            http_get=lambda *_: self.fail("unexpected quote"),
                            clock=lambda: now, archive=True, main_books=True, boundary=edge)
            cutoff = start + timedelta(days=7, hours=16)
            (root / "model_equity.csv").write_text(
                "timestamp,model\n" + "".join(f"{cycle},{name}\n" for name in MAIN_BOOKS))
            report = publication_summary(root, cutoff.astimezone(PACIFIC).date(), cutoff)
            self.assertEqual(report["reason"], "DAY_NOT_COMPLETE")
            self.assertIsNone(report["daily"])
            self.assertEqual(report["latest_completed_daily"]["date"], "2026-12-07")
            opportunity = report["coverage"]["source_cycles"]["dates"]["2026-12-07"]
            self.assertEqual(opportunity["last_cycle_seconds_before_close"], 60)
            window = report["trailing_seven_days"]
            self.assertEqual(window["last"], "2026-12-07")
            self.assertEqual(window["portfolio"]["target_gap_pp"], 1)
            self.assertAlmostEqual(window["portfolio"]["window_target_gap_pp"], 7.21353521)
            self.assertEqual(window["uncovered_seconds"], 630)
            self.assertEqual(len(window["books"]), 15)
            for coverage in report["coverage"]["paired_days_by_tolerance_seconds"].values():
                self.assertEqual(coverage["paired_days"], 7)
