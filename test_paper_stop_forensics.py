"""Stop-loss overrun is not quote age or executable fill quality."""
import csv
import hashlib
import os
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from publish_daily_evidence import _extract_stop_input
from research.paper_stop_forensics import analyze, generate, duration_minutes


class ExtractBytes(unittest.TestCase):
    def test_conflicting_rules_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            raw.mkdir()
            rules = raw / ".gitattributes"
            rules.write_bytes(b"*.csv text\n")
            source = root / "paper_trades.csv"
            source.write_bytes(b"date,model,action,reason\n2026-12-15,diy_whale,SELL,STOP\n")
            with self.assertRaisesRegex(ValueError, "Conflicting stop extract"):
                _extract_stop_input(source, raw / source.name, "2026-12-15")
            self.assertEqual(rules.read_bytes(), b"*.csv text\n")
            self.assertFalse((raw / source.name).exists())

    def test_staged_and_checked_out_receipt_bytes(self):
        day = "2026-12-15"
        for setting in ("true", "false", "input"):
            with self.subTest(autocrlf=setting), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)

                def git(*args):
                    return subprocess.check_output(
                        ["git", "-c", "core.autocrlf=" + setting, *args], cwd=root, env=os.environ.copy())

                git("init", "-q")
                raw = root / "published" / "daily" / day / "raw"
                raw.mkdir(parents=True)
                receipts = {}
                for name, data in (
                    ("model_equity.csv", "date,model,timestamp,equity\n"
                     "2026-12-15,balanced_ev,2026-12-15T12:00:00,15\n"),
                    ("paper_trades.csv", "date,model,action,reason\n"
                     "2026-12-15,diy_whale,SELL,STOP\n"),
                ):
                    source = root / name
                    source.write_bytes(data.encode())
                    receipts[name] = _extract_stop_input(source, raw / name, day)
                git("add", "--", "published/daily/" + day)
                self.assertIn("published/daily/" + day + "/raw/.gitattributes",
                              git("ls-files").decode().splitlines())
                git("checkout-index", "--prefix=export/", "--all")
                for name, receipt in receipts.items():
                    path = (raw / name).relative_to(root).as_posix()
                    for blob in (git("show", ":" + path), (root / "export" / path).read_bytes()):
                        self.assertEqual(hashlib.sha256(blob).hexdigest(), receipt["sanitized_sha256"])


def sell(model, raw, net, cost, *, reason="STOP", date="2026-10-23", symbol="TEST"):
    return {
        "date": date, "model": model, "action": "SELL",
        "reason": reason, "raw_return_pct": raw,
        "net_return_pct": net, "estimated_cost_pct": cost,
        "realized_pnl_usd": "-0.5", "symbol": symbol,
        "token_address": "PRIVATE_MINT_SHOULD_NOT_PUBLISH",
        "entry_time": date + "T18:15:49", "timestamp": date + "T18:19:52",
        "entry_regime": "RISK_OFF", "exit_quote_status": "EXECUTABLE_JUPITER",
    }


class StopForensicsTests(unittest.TestCase):
    def test_export_sanitizes_quote_errors_without_changing_source(self):
        from publish_daily_evidence import _filter_csv
        with tempfile.TemporaryDirectory() as tmp:
            source, export = Path(tmp) / "source.csv", Path(tmp) / "export.csv"
            data = ('date,exit_quote_status\n'
                    '2026-10-23,"EXIT_QUOTE_ERROR:PRIVATE_BODY,extra"\n'
                    '2026-10-23,PRIVATE_OTHER\n'
                    '2026-10-23,EXECUTABLE_JUPITER_REMAINDER\n'
                    '2026-10-23,STAGED_MARK_CONSERVATIVE_COST\n'
                    '2026-10-23,\n')
            source.write_text(data, encoding="utf-8")
            self.assertEqual(_filter_csv(source, export, "2026-10-23"), 5)
            self.assertEqual(source.read_text(encoding="utf-8"), data)
            with export.open(encoding="utf-8", newline="") as handle:
                self.assertEqual([r["exit_quote_status"] for r in csv.DictReader(handle)],
                                 ["EXIT_QUOTE_ERROR", "UNKNOWN", "EXECUTABLE_JUPITER_REMAINDER",
                                  "STAGED_MARK_CONSERVATIVE_COST", ""])

    def test_arithmetic_and_status_are_separate_from_execution_evidence(self):
        row = dict(sell("diy_whale", -39.58333333, -98.44266667, 58.85933333),
                   size_usdc=".75", exit_value_usdc=".01168", realized_pnl_usd="-.73832")
        rows = [row, dict(row, exit_value_usdc=".1"), dict(row, size_usdc=0),
                dict(row, exit_quote_status="EXIT_QUOTE_ERROR:PRIVATE_ENDPOINT"),
                dict(row, exit_quote_status="MARK_FALLBACK"), dict(row, realized_pnl_usd="nan")]
        data = analyze(rows, "2026-10-23")["models"]["diy_whale"]
        self.assertEqual(data["stop_quote_arithmetic_counts"], {
            "MATCH": 1, "MISMATCH": 1, "INCOMPLETE_OR_INVALID": 2, "NO_POSITIVE_QUOTE_LABEL": 2})
        self.assertEqual(data["stop_quote_status_counts"]["EXIT_QUOTE_ERROR"], 1)
        self.assertEqual(data["quote_timestamp_verified_count"], 0)
        self.assertNotIn("PRIVATE_ENDPOINT", json.dumps(data))

    def test_absent_or_invalid_extract_does_not_claim_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trades.csv"
            header = "date,model,action,reason\n"
            for source in (None, "", "wrong,header\n",
                           header + "2026-10-22,diy_whale,SELL,STOP\n",
                           header + "2026-10-23,diy_whale,SELL\n",
                           header + '2026-10-23,diy_whale,SELL,"STOP\n'):
                if source is not None:
                    path.write_text(source, encoding="utf-8")
                result = generate(path, "2026-10-23", tmp)
                self.assertEqual(result["models"], {})
                self.assertEqual(len(result["unobserved_models"]), 3)
                self.assertNotIn("stop_exits", (Path(tmp) / "stop_forensics.json").read_text())
            path.write_text(header + "2026-10-23,diy_whale,BUY,ENTRY\n", encoding="utf-8-sig")
            self.assertEqual(generate(path, "2026-10-23", tmp)["models"], {})

    def test_verified_trade_equity_and_missing_sleeve(self):
        date = "2026-10-23"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            raw.mkdir()
            trades = root / "paper_trades.csv"
            equity = root / "model_equity.csv"
            trades.write_text("date,model,action,reason,exit_quote_status\n"
                              "2026-10-23,diy_whale,SELL,STOP,EXIT_QUOTE_ERROR:PRIVATE\n")
            equity.write_text("date,model,timestamp,equity\n"
                              "2026-10-23,balanced_ev,2026-10-23T12:00:00,15\n")
            receipts = {p.name: _extract_stop_input(p, raw / p.name, date)
                        for p in (trades, equity)}
            path = raw / trades.name
            self.assertNotIn("PRIVATE", path.read_text())
            self.assertNotIn("PRIVATE", json.dumps(receipts))
            report = generate(path, date, root, extracts=receipts)
            self.assertEqual(report["models"]["diy_whale"]["stop_exits"], 1)
            self.assertEqual(report["models"]["balanced_ev"]["stop_exits"], 0)
            self.assertEqual(report["coverage"]["balanced_ev"], "OBSERVED_ZERO_TRADES_IN_EXTRACT")
            self.assertEqual(report["unobserved_models"], ["runner_hunter"])
            self.assertFalse(generate(path, "2026-10-24", root, extracts=receipts)["models"])
            receipt = receipts[trades.name]
            for change in ({"rows": 2}, {"focus_rows": {}}, {"source_mtime_ns": 0}):
                invalid = {trades.name: dict(receipt, **change)}
                self.assertFalse(generate(path, date, root, extracts=invalid)["models"])
            (raw / equity.name).write_bytes(b"stale")
            self.assertFalse(generate(path, date, root, extracts=receipts)["models"])
            path.write_bytes(path.read_bytes().replace(b"STOP", b"MAX_HOLD"))
            with patch("research.paper_stop_forensics.csv.DictReader",
                       side_effect=AssertionError("parsed before verification")):
                stale = generate(path, date, root, extracts=receipts)
            self.assertEqual(stale["ledger_status"], "EXTRACT_NOT_CONFIRMED")
            self.assertEqual(stale["models"], {})

    def test_separates_price_gap_and_quote_cost(self):
        data = analyze([
            sell("diy_whale", -50.06530612, -62.15573333, 12.09042721, symbol="YMBCOIN"),
            sell("runner_hunter", -11.59178568, -18.87333333, 7.28154766, symbol="SI276"),
            sell("balanced_ev", 1, -2, 3, reason="MOMENTUM_DECAY"),
        ], "2026-10-23")
        whale = data["models"]["diy_whale"]
        self.assertEqual(whale["stop_exits"], 1)
        self.assertEqual(whale["stop_net_overrun_count"], 1)
        self.assertAlmostEqual(whale["worst_stops"][0]["raw_stop_overrun_pp"], 42.065306, places=5)
        self.assertAlmostEqual(whale["worst_stops"][0]["net_stop_overrun_pp"], 54.155733, places=5)
        self.assertEqual(whale["quote_timestamp_verified_count"], 0)
        self.assertEqual(data["models"]["balanced_ev"]["stop_exits"], 0)
        self.assertEqual(data["models"]["runner_hunter"]["stop_raw_gap_count"], 1)
        self.assertAlmostEqual(whale["worst_stops"][0]["holding_minutes"], 4.05, places=1)

    def test_invalid_marks_not_treated_as_zero(self):
        report = analyze([
            sell("runner_hunter", "nan", -60, 10),
            sell("runner_hunter", -8, "-inf", 1),
            sell("runner_hunter", -9, -10, -1),
        ], "2026-10-23")
        runner = report["models"]["runner_hunter"]
        self.assertEqual(runner["stop_exits"], 3)
        self.assertEqual(runner["valid_stop_exits"], 1)
        self.assertEqual(runner["invalid_stop_marks"], 2)
        self.assertEqual(runner["negative_estimated_quote_cost_count"], 1)
        self.assertEqual(runner["quote_timestamp_verified_count"], 0)

    def test_output_sanitized_no_mint_and_no_false_quote_age(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper_trades.csv"
            rows = [sell("diy_whale", -50, -62, 12)]
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            dest = Path(tmp) / "out"
            dest.mkdir()
            receipt = _extract_stop_input(path, dest / path.name, "2026-10-23")
            report = generate(dest / path.name, "2026-10-23", dest, extracts={path.name: receipt})
            self.assertEqual(report["models"]["diy_whale"]["stop_exits"], 1)
            for name in ("stop_forensics.json", "stop_forensics.md"):
                content = (dest / name).read_text(encoding="utf-8")
                self.assertNotIn("PRIVATE_MINT_SHOULD_NOT_PUBLISH", content)
            self.assertIsNone(duration_minutes("bad", "2026-10-23T18:19:52"))
            self.assertIsNone(duration_minutes("2026-10-23T19:00:00", "2026-10-23T18:00:00"))


if __name__ == "__main__":
    unittest.main()
