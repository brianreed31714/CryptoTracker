"""CRYP-24: synthetic/offline parity, isolation and prospective accounting."""
from contextlib import ExitStack
from dataclasses import asdict, replace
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
import test_paper_signal_actions as fixtures
from analysis import cryp22_paper_eod as report


class WhaleRegimeGate(unittest.TestCase):
    variant = wrapper.ID
    setUp = fixtures.RegimeFloor55Test.setUp
    cycle = fixtures.RegimeFloor55Test.cycle
    rows = fixtures.RegimeFloor55Test.rows

    def run_new(self, **kwargs):
        with patch.dict(os.environ, {wrapper.WHALE_REGIME_FLAG: "1"}):
            return self.cycle(**kwargs)

    def new_state(self):
        return json.loads((self.root / wrapper.WHALE_REGIME_ID / "state.json").read_bytes())

    def test_one_flag_one_book_and_exact_parent_spec(self):
        self.cycle()
        self.assertFalse((self.root / wrapper.WHALE_REGIME_ID).exists())
        self.run_new()
        state = self.new_state()
        parent = asdict(lab.MODEL_SPECS["whale_luna"])
        self.assertEqual(state["spec"], dict(parent, requires_risk_on=True))
        self.assertEqual(set(state["models"]), {wrapper.WHALE_REGIME_ID})
        self.assertEqual(state["models"][wrapper.WHALE_REGIME_ID]["starting_equity"], 15)
        self.assertNotIn(wrapper.WHALE_REGIME_ID, lab.MODEL_SPECS)
        self.assertNotIn(wrapper.WHALE_REGIME_ID, lab.STATE_FILE.read_text())

    def test_parent_score_and_safety_match_only_in_risk_on(self):
        book = wrapper._book(self.root / wrapper.WHALE_REGIME_ID)
        original = lab.MODEL_SPECS["whale_luna"]
        gated = book.MODEL_SPECS[wrapper.WHALE_REGIME_ID]
        for quant in (0, 30, 60, 110, 200):
            for change in (-10, 0, 1, 6, 30):
                c = dict(momentum_state="SURGING", liquidity=50000, buys_5m=100,
                    sells_5m=20, price_usd=1, price_5m=change, price_1h=10,
                    quant_score_raw=quant, volume_acceleration=4, score_delta=50,
                    buy_sell_ratio_5m=4, volume_5m=25000)
                for regime in ("RISK_ON", "NEUTRAL", "RISK_OFF", "NO_DATA"):
                    r = {"name": regime}
                    score = lab._model_score(c, original, r)
                    self.assertEqual(score, book._model_score(c, gated, r))
                    safe, _ = lab._model_safety_pass("whale_luna", c, original, r, score)
                    allowed, _ = book._model_safety_pass(wrapper.WHALE_REGIME_ID, c, gated, r, score)
                    self.assertEqual(allowed, safe and regime == "RISK_ON")
        self.assertEqual(asdict(original), asdict(replace(gated, requires_risk_on=False)))
        for candidates in ([], [c], [dict(c, price_5m=-3)], [dict(c, liquidity=1)]):
            self.assertEqual(book._regime(candidates), lab._regime(candidates))

    def test_shared_quote_buy_restart_and_risk_off_stop(self):
        result = self.run_new(sequence=1)
        self.assertEqual(result[wrapper.WHALE_REGIME_ID]["status"], "EVALUATED")
        self.assertEqual(self.calls.count(("entry", fixtures.TEST_MINT, 1.5)), 1)
        self.assertIsNotNone(self.new_state()["models"][wrapper.WHALE_REGIME_ID]["position"])
        wrapper._book.cache_clear()
        self.run_new(sequence=2, price=.9, price_5m=-3)
        state = self.new_state()
        model = state["models"][wrapper.WHALE_REGIME_ID]
        self.assertEqual(model["completed"], 1)
        self.assertIsNone(model["position"])
        trades = self.rows(self.root / wrapper.WHALE_REGIME_ID / "paper_trades.csv")
        self.assertEqual([r["action"] for r in trades], ["BUY", "SELL"])
        self.assertEqual(trades[-1]["reason"], "STOP")
        self.assertEqual(trades[-1]["exit_quote_status"], "EXECUTABLE_JUPITER")
        paired = self.rows(self.root / wrapper.WHALE_REGIME_ID / "paired_cycles.csv")
        self.assertEqual(len(paired), 6)
        self.assertEqual({r["enrolled_at"] for r in paired}, {state["paired_comparison"]["enrolled_at"]})
        new = paired[-1]
        self.assertAlmostEqual(float(new["paired_pnl_usd"]), -.18)
        self.assertGreater(float(new["costs_usd"]), 0)
        self.assertEqual(int(new["paired_closes"]), 1)

    def test_gate_blocks_whale_eligible_neutral_and_missing_quote_is_not_a_fill(self):
        # High whale/AI/social inputs make Whale Luna eligible despite neutral market breadth.
        peers = [dict(token_address=f"peer{i}", liquidity=50000, momentum_state="COOLING",
                      price_5m=1, quant_score_raw=60) for i in range(20)]
        self.run_new(peers=peers, whale_score_bonus=25,
                     ai_confirmation_detail={"assessment": "POSITIVE", "confidence": 100}, token_social_bonus=10)
        state = self.new_state()
        self.assertEqual(state["last_regime"]["name"], "NEUTRAL")
        self.assertIsNone(state["models"][wrapper.WHALE_REGIME_ID]["position"])
        self.assertGreater(state["paired_comparison"]["models"][wrapper.WHALE_REGIME_ID]["gate_rejected"], 0)
        self.run_new(passed=False)
        self.assertIsNone(self.new_state()["models"][wrapper.WHALE_REGIME_ID]["position"])

    def test_fail_closed_identity_live_and_rollback(self):
        self.run_new(live=True)
        self.assertFalse((self.root / wrapper.WHALE_REGIME_ID).exists())
        self.run_new()
        folder = self.root / wrapper.WHALE_REGIME_ID
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.cycle()
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})
        state = self.new_state()
        state["spec"]["threshold"] = 0
        (folder / "state.json").write_text(json.dumps(state))
        result = self.run_new()
        self.assertEqual(result[wrapper.WHALE_REGIME_ID]["status"], "FAILED")
        self.assertEqual(result[self.variant]["status"], "EVALUATED")

    def test_missing_paired_baseline_never_reenrolls_existing_book(self):
        self.run_new()
        path = self.root / wrapper.WHALE_REGIME_ID / "state.json"
        state = self.new_state()
        del state["paired_comparison"]
        path.write_text(json.dumps(state))
        before = {p.name: p.read_bytes() for p in path.parent.iterdir()}
        self.assertEqual(self.run_new()[wrapper.WHALE_REGIME_ID]["status"], "FAILED")
        self.assertEqual(before, {p.name: p.read_bytes() for p in path.parent.iterdir()})

    def test_paired_reporting_cutoff_daily_baseline_and_stale_evidence(self):
        book = wrapper._book(self.root / wrapper.WHALE_REGIME_ID)
        class Clock(datetime):
            value = datetime(2026, 12, 20, 15, 59)
            @classmethod
            def now(cls, tz=None):
                return cls.value if tz is None else cls.value.astimezone(tz)
        with patch.object(lab, "datetime", Clock), patch.object(book, "datetime", Clock):
            self.run_new(sequence=1)
            Clock.value = datetime(2026, 12, 21, 15, 59)
            self.run_new(sequence=2, price=.9, price_5m=-3)
        host = self.root / "report-host"
        target = host / "data/paper_research" / wrapper.WHALE_REGIME_ID
        target.parent.mkdir(parents=True)
        shutil.copytree(self.root / wrapper.WHALE_REGIME_ID, target)
        with patch.object(report, "HELPER", wrapper.SOURCE), patch.object(report, "LAB", lab._STRATEGY16_LAB_SOURCE_SHA256):
            data = report._cryp24_snapshot(host, datetime(2026, 12, 21, 16))
            row = data["books"][wrapper.WHALE_REGIME_ID]
            self.assertAlmostEqual(row["daily_pct"], -1.2)
            self.assertEqual(row["paired_closes"], 1)
            self.assertAlmostEqual(row["paired_pnl_usd"], -.18)
            for html in (False, True):
                rendered = report._cryp24_appendix(data, html)
                self.assertIn(wrapper.WHALE_REGIME_ID, rendered)
                self.assertIn("-1.2000%", rendered)
                self.assertIn("Carry-in", rendered)
            earlier = report._cryp24_snapshot(host, datetime(2026, 12, 20, 16))
            self.assertIsNone(earlier["books"][wrapper.WHALE_REGIME_ID]["daily_pct"])
            self.assertEqual(earlier["books"][wrapper.WHALE_REGIME_ID]["paired_closes"], 0)
            with self.assertRaises(ValueError):
                report._cryp24_snapshot(host, datetime(2026, 12, 21, 16, 15))
            paired = target / "paired_cycles.csv"
            paired.write_text(paired.read_text().replace(",whale_luna,", ",wrong-control,"))
            with self.assertRaises(ValueError):
                report._cryp24_snapshot(host, datetime(2026, 12, 21, 16))

    def test_enrollment_does_not_copy_parent_balance_and_flags_carry_in(self):
        self.cycle(sequence=1)
        controls = json.loads(lab.STATE_FILE.read_bytes())
        controls["models"]["whale_luna"]["realized_pnl"] = 2
        lab.STATE_FILE.write_text(json.dumps(controls))
        self.run_new(sequence=2)
        audit = self.new_state()["paired_comparison"]["models"]
        self.assertEqual(audit["whale_luna"]["baseline_balance"], 17)
        self.assertTrue(audit["whale_luna"]["carry_in"])
        self.assertEqual(audit[wrapper.WHALE_REGIME_ID]["baseline_balance"], 15)
        self.assertFalse(audit[wrapper.WHALE_REGIME_ID]["carry_in"])

    def test_enabling_new_book_preserves_control_and_existing_arm_outputs(self):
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
                for name in (wrapper.ID, wrapper.WHALE_REGIME_ID):
                    stack.enter_context(patch.object(wrapper._book(root / name), "datetime", Clock))
                stack.enter_context(patch.dict(os.environ, {wrapper.WHALE_REGIME_FLAG: "1" if enabled else "0"}))
                self.calls = []
                Clock.value = datetime(2026, 12, 20, 15, 59)
                self.cycle(sequence=1)
                Clock.value = datetime(2026, 12, 20, 16)
                self.cycle(sequence=2, price=.9)
                outputs.append(({p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
                    if p.is_file() and wrapper.WHALE_REGIME_ID not in p.parts}, list(self.calls)))
        self.assertEqual(outputs[0], outputs[1])


if __name__ == "__main__":
    unittest.main()
