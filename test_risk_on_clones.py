"""CRYP-26 per-parent gate, ledger and reporting contracts; offline fixtures only."""
from contextlib import ExitStack
from dataclasses import asdict
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import paper_research_lab_v11_10 as lab
from research import regime_floor55 as wrapper
from analysis import cryp22_paper_eod as report
import test_paper_signal_actions as fixtures


class GateChecks:
    variant = wrapper.ID
    setUp = fixtures.RegimeFloor55Test.setUp
    cycle = fixtures.RegimeFloor55Test.cycle
    rows = fixtures.RegimeFloor55Test.rows

    def run_new(self, **kwargs):
        with patch.dict(os.environ, {wrapper.RISK_ON_BOOKS[self.clone][1]: "1"}):
            return self.cycle(**kwargs)

    def state(self):
        return json.loads((self.root / self.clone / "state.json").read_bytes())

    def test_exact_parent_spec_score_and_regime_safety(self):
        self.cycle()
        self.assertFalse((self.root / self.clone).exists())
        book = wrapper._book(self.root / self.clone)
        parent, gated = lab.MODEL_SPECS[self.parent], book.MODEL_SPECS[self.clone]
        self.assertEqual(asdict(gated), dict(asdict(parent), requires_risk_on=True))
        self.assertEqual(report.CRYP26[self.clone][2], asdict(gated))
        for quant in (0, 40, 80, 110, 150):
            for price5 in (-5, .5, 6, 25, 30):
                c = dict(momentum_state="SURGING", liquidity=50000, buys_5m=100,
                    sells_5m=20, price_usd=1, price_5m=price5, price_1h=12,
                    quant_score_raw=quant, volume_acceleration=5, score_delta=90,
                    buy_sell_ratio_5m=5, volume_5m=25000)
                for name in ("RISK_ON", "RISK_OFF", "NEUTRAL", "NO_DATA"):
                    regime = {"name": name}
                    score = lab._model_score(c, parent, regime)
                    self.assertEqual(score, book._model_score(c, gated, regime))
                    expected = lab._model_safety_pass(self.parent, c, parent, regime, score)[0]
                    actual = book._model_safety_pass(self.clone, c, gated, regime, score)[0]
                    self.assertEqual(actual, expected and name == "RISK_ON")
        self.assertNotIn(self.clone, lab.MODEL_SPECS)

    def test_single_opt_in_shared_quotes_independent_seed_and_other_books_off(self):
        result = self.run_new(sequence=1)
        self.assertEqual(result[self.clone]["status"], "EVALUATED")
        state = self.state()
        self.assertEqual(set(state["models"]), {self.clone})
        self.assertEqual(state["models"][self.clone]["starting_equity"], 15)
        self.assertIsNotNone(state["models"][self.clone]["position"])
        self.assertEqual(self.calls.count(("entry", fixtures.TEST_MINT, 1.5)), 1)
        self.assertNotIn(self.clone, lab.STATE_FILE.read_text())
        for other in report.CRYP26:
            if other != self.clone:
                self.assertFalse((self.root / other).exists())

    def test_neutral_gate_and_quote_failure_never_manufacture_fill(self):
        peers = [dict(token_address=f"peer{i}", liquidity=50000, momentum_state="COOLING",
            price_5m=1, quant_score_raw=60) for i in range(20)]
        result = self.run_new(peers=peers)
        self.assertEqual(self.state()["last_regime"]["name"], "NEUTRAL")
        self.assertIsNone(self.state()["models"][self.clone]["position"])
        self.assertIsNotNone(result["models"][self.parent]["position"])
        self.assertGreater(self.state()["paired_comparison"]["models"][self.clone]["gate_rejected"], 0)
        self.run_new(passed=False)
        self.assertIsNone(self.state()["models"][self.clone]["position"])

    def test_restart_retains_distinct_stop_and_exits_in_risk_off(self):
        self.run_new(sequence=1)
        wrapper._book.cache_clear()
        self.run_new(sequence=2, price=.955, price_5m=-3)
        state = self.state()
        should_stop = self.parent != "balanced_ev"
        self.assertEqual(state["models"][self.clone]["completed"], int(should_stop))
        if not should_stop:
            self.assertIsNotNone(state["models"][self.clone]["position"])
            self.run_new(sequence=3, price=.94, price_5m=-3)
        state = self.state()
        self.assertIsNone(state["models"][self.clone]["position"])
        self.assertEqual(state["models"][self.clone]["completed"], 1)
        trades = self.rows(self.root / self.clone / "paper_trades.csv")
        self.assertEqual([r["action"] for r in trades], ["BUY", "SELL"])
        self.assertEqual(trades[-1]["reason"], "STOP")
        self.assertEqual(trades[-1]["exit_quote_status"], "EXECUTABLE_JUPITER")

    def test_live_disabled_wrong_identity_and_missing_baseline_fail_closed(self):
        self.run_new(live=True)
        self.assertFalse((self.root / self.clone).exists())
        self.run_new()
        folder = self.root / self.clone
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.cycle()
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})
        state = self.state()
        del state["paired_comparison"]
        path = folder / "state.json"
        path.write_text(json.dumps(state))
        self.assertEqual(self.run_new()[self.clone]["status"], "FAILED")
        self.assertEqual(json.loads(path.read_bytes()), state)

    def test_report_common_seed_parent_carry_in_counts_and_cutoff(self):
        book = wrapper._book(self.root / self.clone)
        class Clock(datetime):
            value = datetime(2026, 12, 20, 15, 59)
            @classmethod
            def now(cls, tz=None):
                return cls.value if tz is None else cls.value.astimezone(tz)
        # A retained parent balance differs; comparison must use the common $15 seed reference.
        seed = lab._load_state(15)
        seed["models"][self.parent]["realized_pnl"] = 2
        lab.STATE_FILE.write_text(json.dumps(seed))
        with patch.object(lab, "datetime", Clock), patch.object(book, "datetime", Clock):
            self.run_new(sequence=1)
            Clock.value = datetime(2026, 12, 21, 15, 59)
            self.run_new(sequence=2, price=.9, price_5m=-3)
        host = self.root / "report-host"
        target = host / "data/paper_research" / self.clone
        target.parent.mkdir(parents=True)
        shutil.copytree(self.root / self.clone, target)
        with patch.object(report, "HELPER", wrapper.SOURCE), patch.object(report, "LAB", lab._STRATEGY16_LAB_SOURCE_SHA256):
            data = report._cryp24_snapshot(host, datetime(2026, 12, 21, 16), variant=self.clone,
                parent=self.parent, specification=report.CRYP26[self.clone][2])
            for name in (self.parent, self.clone):
                row = data["books"][name]
                self.assertAlmostEqual(row["paired_return_pct"], -1.2)
                self.assertEqual(row["entries"], 1)
                self.assertEqual(row["observed_cycles"], 2)
            self.assertEqual(data["books"][self.parent]["actual_opening_balance"], 17)
            for html in (False, True):
                body = report._cryp26_appendix({self.clone: data}, html)
                self.assertIn(self.clone, body)
                self.assertIn("common $15 seed-reference", body)
                self.assertIn("RISK_ON:", body)
            early = report._cryp24_snapshot(host, datetime(2026, 12, 20, 16), variant=self.clone,
                parent=self.parent, specification=report.CRYP26[self.clone][2])
            self.assertEqual(early["books"][self.clone]["paired_closes"], 0)
            self.assertIsNone(early["books"][self.clone]["daily_pct"])
            with self.assertRaises(ValueError):
                report._cryp24_snapshot(host, datetime(2026, 12, 21, 16, 15), variant=self.clone,
                    parent=self.parent, specification=report.CRYP26[self.clone][2])

    def test_original_controls_legacy_and_whale_gate_outputs_unchanged(self):
        class Clock(datetime):
            value = datetime(2026, 12, 20, 15, 59)
            @classmethod
            def now(cls, tz=None):
                return cls.value if tz is None else cls.value.astimezone(tz)
        outputs = []
        for enabled in (False, True):
            with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
                root = Path(temp)
                paths = {k: root / getattr(lab, k).name for k in (
                    "STATE_FILE", "TRADE_FILE", "DECISION_FILE", "EQUITY_FILE", "SHADOW_TRADE_FILE", "OBS_FILE")}
                stack.enter_context(patch.multiple(lab, DATA_DIR=root, **paths))
                stack.enter_context(patch.object(lab, "datetime", Clock))
                for name in (wrapper.ID, wrapper.WHALE_REGIME_ID, self.clone):
                    stack.enter_context(patch.object(wrapper._book(root / name), "datetime", Clock))
                stack.enter_context(patch.dict(os.environ, {wrapper.WHALE_REGIME_FLAG: "1",
                    wrapper.RISK_ON_BOOKS[self.clone][1]: "1" if enabled else "0"}))
                self.calls = []
                Clock.value = datetime(2026, 12, 20, 15, 59)
                self.cycle(sequence=1)
                Clock.value = datetime(2026, 12, 20, 16)
                self.cycle(sequence=2, price=.9)
                outputs.append(({p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
                    if p.is_file() and self.clone not in p.parts}, list(self.calls)))
        self.assertEqual(outputs[0], outputs[1])


class BalancedGate(GateChecks, unittest.TestCase):
    parent, clone = "balanced_ev", "balanced_ev_risk_on_v1"


class FlowGate(GateChecks, unittest.TestCase):
    parent, clone = "flow_breakout", "flow_breakout_risk_on_v1"


class FastGate(GateChecks, unittest.TestCase):
    parent, clone = "fast_exit", "fast_exit_risk_on_v1"


if __name__ == "__main__":
    unittest.main()
