import hashlib
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from analysis import cryp22_paper_eod as report


class SourcePins(unittest.TestCase):
    def test_real_windows_runtime_files_match_eod(self):
        root = Path(__file__).resolve().parent
        for name, pin in (("research/regime_floor55.py", report.HELPER),
                          ("paper_research_lab_v11_10.py", report.LAB)):
            with self.subTest(name=name):
                lf = (root / name).read_bytes().replace(b"\r\n", b"\n")
                self.assertEqual(hashlib.sha256(lf.replace(b"\n", b"\r\n")).hexdigest(), pin)


class PaperAppendix(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.host = Path(tmp.name)
        self.name = "dec13.regime_filtered.score_floor.1"
        self.folder = self.host / "data/paper_research" / self.name
        self.folder.mkdir(parents=True)
        self.env = self.host / ".env"
        self.env.write_text("ARM=1\nPRIVATE=secret\n")
        (self.host / ".env.config").write_text("LIVE_TRADING=false\nPAPER_RESEARCH_ENABLED=1\n")
        (self.host / "research").mkdir()
        (self.host / "research/regime_floor55.py").write_bytes(b"helper")
        (self.host / "paper_research_lab_v11_10.py").write_bytes(b"lab")
        helper, lab = [hashlib.sha256(v).hexdigest() for v in (b"helper", b"lab")]
        self.stamp = "2026-12-19T15:59:00"
        self.model = dict(starting_equity=15, completed=0, realized_pnl=0, position=None)
        self.state = dict(models={self.name: self.model}, spec={"threshold": 55},
                          last_cycle_at=self.stamp, helper_sha256=helper, lab_sha256=lab)
        books = {self.name: ("ARM", report.fingerprint(self.state)),
                 "dec13.early_breakout.volume_ratio_floor.1": None}
        p = patch.multiple(report, HELPER=helper, LAB=lab, BOOKS=books)
        p.start()
        self.addCleanup(p.stop)
        self.eq = self.folder / "model_equity.csv"
        self.dec = self.folder / "model_decisions.csv"
        self.trades = self.folder / "paper_trades.csv"
        self.header = "timestamp,model,equity,realized_pnl,completed,open_symbol,data_quality_flags\n"
        self.line = f"{self.stamp},{self.name},15,0,0,,\n"
        self.eq.write_text(self.header + self.line)
        self.dec.write_text(f"timestamp,model,action,data_quality_flags\n{self.stamp},{self.name},REJECT,\n")

    def read(self, time="16:05"):
        (self.folder / "state.json").write_text(json.dumps(self.state))
        return report.snapshot(self.host, "2026-12-19", datetime.fromisoformat("2026-12-19T" + time))

    def test_zero_is_observed_without_a_daily_baseline(self):
        facts = self.read()
        self.assertEqual(facts["active"], 1)
        row = facts["books"][self.name]
        self.assertEqual(row["closed"], 0)
        self.assertIsNone(row["change_pct"])
        for html in (True, False):
            body = report.appendix(facts, html)
            self.assertIn("1/2", body)
            self.assertIn("awaiting completed bars", body)
            self.assertNotIn("secret", body)
            self.assertEqual(body.count(self.name), 1)
            self.assertIn("evidence pending", report.appendix(None, html))

    def test_fresh_prior_close_and_no_future_leakage(self):
        self.eq.write_text(self.header + self.line.replace("12-19", "12-18") + self.line +
                           self.line.replace("15:59", "16:01").replace(",15,0,", ",30,15,"))
        self.state["last_cycle_at"] = "2026-12-19T16:01:00"
        self.model["realized_pnl"] = 15
        row = self.read()["books"][self.name]
        self.assertEqual(row["change_pct"], 0)
        self.assertEqual(row["equity"], 15)
        self.assertEqual(self.read("15:58")["active"], 0)

    def test_realized_close_and_quote_quality_require_attributed_history(self):
        self.model.update(completed=1, realized_pnl=-1)
        self.eq.write_text(self.header + f"{self.stamp},{self.name},14,-1,1,,\n")
        self.assertEqual(self.read()["active"], 0)
        trades = ("timestamp,model,action,realized_pnl_usd,exit_quote_status\n"
                  f"2026-12-19T15:40:00,{self.name},BUY,,\n"
                  f"{self.stamp},{self.name},SELL,-1,MARK_FALLBACK\n")
        self.trades.write_text(trades)
        row = self.read()["books"][self.name]
        self.assertEqual((row["closed"], row["non_executable_exits"], row["realized"]), (1, 1, -1))
        self.trades.write_text(trades.replace("MARK_FALLBACK", "EXECUTABLE_JUPITER"))
        self.assertEqual(self.read()["books"][self.name]["non_executable_exits"], 0)
        self.trades.write_text(trades.replace(self.name, "another", 1))
        self.assertEqual(self.read()["active"], 0)

    def test_open_position_is_not_realized(self):
        self.model["position"] = {"symbol": "TEST"}
        self.eq.write_text(self.header + f"{self.stamp},{self.name},15,0,0,TEST,\n")
        self.trades.write_text(f"timestamp,model,action\n{self.stamp},{self.name},BUY\n")
        row = self.read()["books"][self.name]
        self.assertEqual((row["open"], row["closed"], row["realized"]), (True, 0, 0))

    def test_stale_missing_or_unmatched_scan(self):
        self.eq.write_text(self.header + self.line.replace("15:59", "15:40"))
        self.state["last_cycle_at"] = "2026-12-19T15:40:00"
        self.dec.write_text(self.dec.read_text().replace("15:59", "15:40"))
        self.assertEqual(self.read()["active"], 0)
        self.state["last_cycle_at"] = self.stamp
        self.eq.write_text(self.header + self.line)
        self.assertEqual(self.read()["active"], 0)
        self.dec.unlink()
        self.assertEqual(self.read()["active"], 0)

    def test_state_spec_and_provenance(self):
        self.state["spec"]["threshold"] = 62
        self.assertEqual(self.read()["active"], 0)
        self.state["spec"]["threshold"] = 55
        self.state["lab_sha256"] = "different"
        self.assertEqual(self.read()["active"], 0)
        (self.host / "research/regime_floor55.py").write_bytes(b"new")
        with self.assertRaises(ValueError):
            self.read()

    def test_config_overrides_and_disable(self):
        self.env.write_text("ARM=0\n")
        self.assertEqual(self.read()["active"], 0)
        self.env.write_text("ARM=1\nLIVE_TRADING=true\n")
        with self.assertRaises(ValueError):
            self.read()


class FrozenRoster(unittest.TestCase):
    def test_completed_bar_release_identity(self):
        helper = Path(__file__).parent / "research/regime_floor55.py"
        windows = helper.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.assertEqual(hashlib.sha256(windows).hexdigest(), report.HELPER)
        from research import regime_floor55 as variants
        name = variants.EARLY_VOLUME_ID
        flag, signature = report.BOOKS[name]
        self.assertEqual(flag, "PAPER_EARLY_VOLUME15_ENABLED")
        spec = variants.asdict(variants.main.MODEL_SPECS["early_breakout"])
        self.assertEqual(report.fingerprint(dict(spec=spec, volume_ratio_floor=1.5)), signature)
        flag, signature = report.BOOKS[variants.EARLY_PULLBACK_ID]
        self.assertEqual(flag, "PAPER_EARLY_REACCEL_ENABLED")
        self.assertEqual(report.fingerprint(dict(spec=spec, pullback_reacceleration=True)), signature)

    def test_registry_and_unique_enablement(self):
        # SHA-256 of newline-joined arm IDs at 67b2f9b, kept outside main.
        digest = hashlib.sha256("\n".join(report.BOOKS).encode()).hexdigest()
        self.assertEqual(digest, "4ae57d867ca5e2e0e725db84a9041b0ac0a8c571f40dc898ec264b9a20b77b8d")
        self.assertEqual(len(report.BOOKS), 39)
        enabled = [spec for spec in report.BOOKS.values() if spec]
        self.assertEqual(len({spec[0] for spec in enabled}), 39)
        self.assertTrue(all(report.BOOKS.values()))
        # Three baseline arms share the original Early Breakout parameters.
        by_signature = {}
        for name, spec in report.BOOKS.items():
            if spec:
                by_signature.setdefault(spec[1], set()).add(name)
        self.assertEqual([names for names in by_signature.values() if len(names) > 1], [{
            "dec13.early_breakout.score_floor.1", "dec13.early_breakout.stop_loss_pct.1",
            "dec13.early_breakout.max_hold_minutes.1",
        }])
