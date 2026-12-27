import csv
import json
from datetime import datetime, timedelta
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import paper_research_lab_v11_10 as lab
from research import regime_floor55

class SignalActionsTest(unittest.TestCase):
    def run_cycle(self, rows=(), position=None, safe=False):
        candidate = {'token_address': 'token', 'symbol': 'TEST', 'paper_model_scores': {'strict_baseline': 10}}
        def cycle(*args, **kwargs):
            lab._CYCLE_ROWS.get().extend(rows)
            return {'models': {'strict_baseline': {'position': position}}, 'regime': {'name': 'NEUTRAL'}}
        with tempfile.TemporaryDirectory() as temp, patch.object(lab, 'DATA_DIR', Path(temp)), patch.object(lab, 'MODEL_SPECS', {'strict_baseline': lab.MODEL_SPECS['strict_baseline']}), patch.object(lab, '_run_paper_research', side_effect=cycle), patch.object(lab, '_model_safety_pass', return_value=(safe, ['score_below_threshold'])), patch.object(lab, '_append_csv'):
            result = lab.run_paper_research([candidate], {})
        return candidate['paper_actions'], result

    def test_specific_safety_reason_replaces_generic(self):
        rows=[(lab.DECISION_FILE, {'model':'strict_baseline','token_address':'token','reason':'no_eligible_candidate'})]
        actions,_=self.run_cycle(rows)
        self.assertIn('score_below_threshold',actions[0]['reason'])
        self.assertIn('score 10.0 <',actions[0]['reason'])

    def test_occupied(self):
        actions,_=self.run_cycle(position={'token_address':'other','symbol':'OTHER'})
        self.assertEqual(actions[0]['reason'],'position_occupied:OTHER')

    def test_ranking(self):
        actions,_=self.run_cycle(safe=True)
        self.assertEqual(actions[0]['reason'],'higher_ranked_candidate_selected')

    def test_quote_failure(self):
        rows=[(lab.DECISION_FILE, {'model':'strict_baseline','token_address':'token','reason':'no_executable_quote','integrity_detail':'quote timed out'})]
        actions,_=self.run_cycle(rows)
        self.assertEqual(actions[0]['reason'],'no_executable_quote:quote timed out')

    def test_actual_buy_and_sell_are_preserved(self):
        events=[{'model':'strict_baseline','token_address':'token','action':a,'reason':'MODEL_ENTRY' if a=='BUY' else 'STOP'} for a in ['SELL','BUY']]
        actions,result=self.run_cycle([(lab.TRADE_FILE,e) for e in events])
        self.assertEqual(actions,events)
        self.assertEqual(result['trade_events'],events)
        self.assertIsNone(lab._CYCLE_ROWS.get())

    def test_pages_preserve_all_text(self):
        lines=['x'*1200,'last reason']
        pages=lab.alert_pages(lines)
        self.assertTrue(all(len(p)<=1000 for p in pages))
        self.assertEqual(''.join(pages).replace('\n',''),''.join(lines))

class StrategySentenceTests(unittest.TestCase):
    def test_every_strategy_has_buy_description(self):
        self.assertEqual(set(lab.MODEL_SPECS), set(lab.STRATEGY_DESCRIPTIONS))
        for name in lab.MODEL_SPECS:
            with self.subTest(model=name):
                text = lab.trade_alert_sentence({'model': name, 'action': 'BUY', 'reason': 'MODEL_ENTRY'},
                    {'paper_model_scores': {name: 75}})
                self.assertIn('entry rules and execution checks passed', text)
                self.assertIn('score 75.0, minimum', text)
                self.assertLess(len(text), 800)

    def test_sells_follow_actual_reason(self):
        cases = {'STOP': 'before trading costs', 'MAX_HOLD': 'holding-time limit',
                 'FAILED_MOMENTUM': 'down at least 2%', 'RUNNER_TRAIL': 'pulled back',
                 'STAGED_PROFIT_FLOOR:5.0': 'profit-protection floor',
                 'STAGE1_DONE': 'keeping the remainder open', 'STAGE2_DONE': 'keeping the remainder open',
                 'MOMENTUM_DECAY:not_surging,sell_pressure': 'token stopped surging, selling pressure increased'}
        for reason, expected in cases.items():
            with self.subTest(reason=reason):
                text = lab.trade_alert_sentence({'model': 'fast_exit', 'action': 'SELL', 'reason': reason})
                self.assertIn(expected, text)
                self.assertNotIn('execution checks passed', text)

    def test_old_events_and_unknown_reasons_do_not_invent_details(self):
        text = lab.trade_alert_sentence({'model': 'future_model', 'action': 'SELL', 'reason': 'NEW_EXIT'})
        self.assertIn('NEW_EXIT', text)
        text = lab.trade_alert_sentence({'model': 'balanced_ev', 'action': 'BUY'})
        self.assertNotIn('score', text)


TEST_MINT = "1"*31 + "2"
EARLY_MINT = "1"*31 + "3"


def with_test_mark(row):
    """Carry the same USD base, quote and pool fields as the scanner."""
    return dict(row, mark_status="INDICATIVE", chain="solana", price_unit="USD_PER_BASE_TOKEN",
                source_price_usd=row["price_usd"], base_mint=row["token_address"],
                quote_mint="1"*31+"7", pair_address=row.get("pair_address", "1"*31+"8"))


class RegimeFloor55Test(unittest.TestCase):
    variant = "dec13.regime_filtered.score_floor.1"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.book = self.root / self.variant
        files = {key: self.root / getattr(lab, key).name for key in (
            "STATE_FILE", "TRADE_FILE", "DECISION_FILE", "EQUITY_FILE",
            "SHADOW_TRADE_FILE", "OBS_FILE")}
        paths = patch.multiple(lab, DATA_DIR=self.root, **files)
        paths.start()
        self.addCleanup(paths.stop)
        env = patch.dict("os.environ", {"PAPER_RESEARCH_ENABLED": "1",
                         "PAPER_SHADOW_EXPERIMENTS_ENABLED": "0",
                         "PAPER_STARTING_EQUITY_USDC": "15"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.calls = []

    def cycle(self, price=1, enabled=True, live=False, passed=True, peers=(), sequence=None, quality=None, **changes):
        candidate = dict(token_address=TEST_MINT, symbol="TEST", price_usd=price,
                         momentum_state="SURGING" if price == 1 else "COOLING",
                         liquidity=50000, buys_5m=100, sells_5m=20, volume_5m=25000,
                         volume_acceleration=5, buy_sell_ratio_5m=5, score_delta=90,
                         price_5m=6, price_1h=12, quant_score_raw=110)
        candidate.update(changes)
        candidate = with_test_mark(candidate)

        def quote(c, size):
            self.calls.append(("entry", c["token_address"], size))
            return dict(passed=passed, worst_roundtrip_pct=99.6, reasons=[] if passed else ["fail"],
                        samples=[dict(return_pct=99.6, token_raw=100)])

        def sell(pos):
            self.calls.append(("exit", pos["token_address"], pos["entry_token_raw"]))
            return 1.32

        opt_in = {"PAPER_REGIME_FLOOR55_ENABLED": "1"} if enabled else {}
        with patch.dict("os.environ", opt_in):
            return regime_floor55.run_with_floor55(
                [candidate, *peers], {"LIVE_TRADING": live}, integrity_lookup=quote, exit_value_lookup=sell,
                scan_sequence=sequence, data_quality=quality)

    def rows(self, path):
        with path.open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_floor60_is_opt_in_and_changes_only_the_threshold(self):
        second = "dec13.regime_filtered.score_floor.2"
        other = self.root / second
        with patch.dict("os.environ", {"PAPER_REGIME_FLOOR60_ENABLED": "1"}):
            self.cycle(live=True, passed=False)
            self.assertFalse(other.exists())
            result = self.cycle(volume_acceleration=1, buy_sell_ratio_5m=1, score_delta=12)
        self.assertNotIn(second, result["models"])
        self.assertEqual(result[second]["status"], "EVALUATED")
        first, = self.rows(self.book / lab.DECISION_FILE.name)
        later, = self.rows(other / lab.DECISION_FILE.name)
        self.assertEqual(first["score"], later["score"])
        self.assertTrue(55 <= float(first["score"]) < 60)
        self.assertEqual((first["action"], later["action"]), ("ENTER", "REJECT"))
        a, b = [json.loads((d / lab.STATE_FILE.name).read_bytes()) for d in (self.book, other)]
        self.assertEqual(b["spec"], dict(a["spec"], threshold=60))
        self.assertEqual(set(b["models"]), {second})
        self.assertIsNone(b["models"][second]["position"])
        before = {p.name: p.read_bytes() for p in other.iterdir()}
        self.cycle()
        self.assertEqual(before, {p.name: p.read_bytes() for p in other.iterdir()})

    def test_floor60_uses_shared_quotes_and_persists_separate_stop(self):
        second = "dec13.regime_filtered.score_floor.2"
        other = self.root / second
        with patch.dict("os.environ", {"PAPER_REGIME_FLOOR60_ENABLED": "1"}):
            self.cycle()
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            regime_floor55._book.cache_clear()
            result = self.cycle(price=.9)
        self.assertEqual(sum(e["action"] == "SELL" for e in result["trade_events"]),
                         sum(c[0] == "exit" for c in self.calls))
        for name, directory in ((self.variant, self.book), (second, other)):
            buy, sell = self.rows(directory / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (name, name, "STOP"))
            self.assertEqual(self.rows(directory / lab.EQUITY_FILE.name)[-1]["equity"], "14.82")
            self.assertNotIn(name, lab.STATE_FILE.read_text())

    def test_floor60_identity_failure_preserves_other_books(self):
        second = "dec13.regime_filtered.score_floor.2"
        directory = self.root / second
        directory.mkdir()
        path = directory / lab.STATE_FILE.name
        path.write_text('{"models":{}}')
        with patch.dict("os.environ", {"PAPER_REGIME_FLOOR60_ENABLED": "1"}):
            result = self.cycle()
        self.assertEqual(result[second]["status"], "FAILED")
        self.assertEqual(result[self.variant]["status"], "EVALUATED")
        self.assertIsNotNone(result["models"]["regime_filtered"]["position"])
        self.assertEqual(path.read_text(), '{"models":{}}')
        self.assertFalse((directory / lab.TRADE_FILE.name).exists())

    def test_independent_entry_restart_and_stop(self):
        result = self.cycle()
        self.assertEqual(result[self.variant]["status"], "EVALUATED")
        self.assertNotIn(self.variant, result["models"])
        self.assertNotIn(self.variant, lab.MODEL_SPECS)
        self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
        path = self.book / "state.json"
        initial = json.loads(path.read_text())
        self.assertEqual(initial["spec"], lab.asdict(lab.MODEL_SPECS["regime_filtered"]))
        self.assertEqual(initial["spec"]["threshold"], 55)
        self.assertEqual(initial["models"][self.variant]["position"]["entry_token_raw"], 100)
        self.assertEqual(initial["lab_sha256"], lab._STRATEGY16_LAB_SOURCE_SHA256)
        # Each new callback reloads its book from disk. An occupied book cannot rebuy.
        self.cycle()
        self.calls.clear()
        result = self.cycle(price=.9)
        self.assertEqual(sum(call[0] == "exit" for call in self.calls),
                         sum(e["action"] == "SELL" for e in result["trade_events"]))
        self.assertTrue(all(e["model"] != self.variant for e in result["trade_events"]))
        saved = json.loads(path.read_text())["models"][self.variant]
        self.assertIsNone(saved["position"])
        self.assertEqual(saved["completed"], 1)
        self.assertAlmostEqual(saved["realized_pnl"], -.18)
        trades = self.rows(self.book / lab.TRADE_FILE.name)
        self.assertEqual([(t["model"], t["action"]) for t in trades],
                         [(self.variant, "BUY"), (self.variant, "SELL")])
        self.assertEqual(trades[-1]["exit_quote_status"], "EXECUTABLE_JUPITER")
        self.assertEqual(trades[-1]["reason"], "STOP")
        self.assertEqual(self.rows(self.book / lab.EQUITY_FILE.name)[-1]["equity"], "14.82")
        for main in (lab.TRADE_FILE, lab.EQUITY_FILE, lab.STATE_FILE, lab.DECISION_FILE):
            self.assertNotIn(self.variant, main.read_text())

    def test_disabled_and_live_never_enroll_or_inherit_parent(self):
        self.cycle(enabled=False)
        self.cycle(live=True)
        self.assertFalse(self.book.exists())
        result = self.cycle(price=.9)
        self.assertEqual(result["models"]["regime_filtered"]["completed"], 1)
        self.assertFalse((self.book / lab.TRADE_FILE.name).exists())
        self.assertEqual(self.rows(self.book / lab.EQUITY_FILE.name)[0]["equity"], "15.0")
        self.assertEqual(self.rows(self.book / lab.DECISION_FILE.name)[0]["action"], "REJECT")

    def test_failed_quote_cannot_open(self):
        self.cycle(passed=False)
        self.assertFalse((self.book / lab.TRADE_FILE.name).exists())

    def test_expired_quote_cannot_open(self):
        # Age the quote before the private decision, not after it was made.
        book = regime_floor55._book(self.book)
        run = book._run_paper_research
        clock = 0

        def slow_decision(*args, **kwargs):
            nonlocal clock
            clock += 30.01
            return run(*args, **kwargs)

        with patch.object(regime_floor55, "monotonic", side_effect=lambda: clock), \
                patch.object(book, "_run_paper_research", side_effect=slow_decision):
            result = self.cycle()
        self.assertIsNotNone(result["models"]["regime_filtered"]["position"])
        self.assertEqual(self.rows(self.book / lab.DECISION_FILE.name)[0]["action"], "REJECT")
        self.assertFalse((self.book / lab.TRADE_FILE.name).exists())

    def test_slow_control_writes_do_not_expire_an_already_evaluated_quote(self):
        save = lab._save_state
        clock = 0
        unpublished = []

        def slow_save(state):
            nonlocal clock
            clock += 62.061
            unpublished.append(not self.book.exists())
            save(state)

        with patch.object(regime_floor55, "monotonic", side_effect=lambda: clock), \
                patch.object(lab, "_save_state", side_effect=slow_save):
            result = self.cycle()
        self.assertEqual(unpublished, [True])
        self.assertIsNotNone(result["models"]["regime_filtered"]["position"])
        self.assertEqual([r["action"] for r in self.rows(self.book / lab.DECISION_FILE.name)], ["ENTER"])
        self.assertEqual([r["action"] for r in self.rows(self.book / lab.TRADE_FILE.name)], ["BUY"])
        self.assertEqual(len(self.rows(self.book / lab.EQUITY_FILE.name)), 1)
        enabled_calls = list(self.calls)
        self.calls.clear()
        with tempfile.TemporaryDirectory() as other:
            with patch.multiple(lab, **{k: Path(other) / getattr(lab, k).name for k in (
                    "STATE_FILE", "TRADE_FILE", "DECISION_FILE", "EQUITY_FILE",
                    "SHADOW_TRADE_FILE", "OBS_FILE")}, DATA_DIR=Path(other)):
                self.cycle(enabled=False)
        self.assertEqual(self.calls, enabled_calls)

    def test_floor65_isolated_threshold_and_rollback(self):
        second = "dec13.regime_filtered.score_floor.2"
        third = "dec13.regime_filtered.score_floor.3"
        other = self.root / third
        with patch.dict("os.environ", {"PAPER_REGIME_FLOOR60_ENABLED": "1",
                                       "PAPER_REGIME_FLOOR65_ENABLED": "1"}):
            self.cycle(live=True, passed=False)
            self.assertFalse(other.exists())
            result = self.cycle(volume_acceleration=1, buy_sell_ratio_5m=1, score_delta=27)
            self.assertNotIn(third, result["models"])
            self.assertEqual(result[third]["status"], "EVALUATED")
        b, = self.rows(self.root / second / lab.DECISION_FILE.name)
        c, = self.rows(other / lab.DECISION_FILE.name)
        self.assertTrue(60 <= float(c["score"]) < 65)
        self.assertEqual(b["score"], c["score"])
        self.assertEqual((b["action"], c["action"]), ("ENTER", "REJECT"))
        existing = json.loads((self.book / lab.STATE_FILE.name).read_bytes())
        new = json.loads((other / lab.STATE_FILE.name).read_bytes())
        self.assertEqual(new["spec"], dict(existing["spec"], threshold=65))
        self.assertEqual(set(new["models"]), {third})
        before = {p.name: p.read_bytes() for p in other.iterdir()}
        with patch.dict("os.environ", {"PAPER_REGIME_FLOOR60_ENABLED": "1"}):
            result = self.cycle(price=.9)
        self.assertNotIn(third, result)
        self.assertEqual(result[second]["status"], "EVALUATED")
        self.assertEqual(before, {p.name: p.read_bytes() for p in other.iterdir()})

    def test_floor70_isolated_threshold_and_rollback(self):
        third = "dec13.regime_filtered.score_floor.3"
        fourth = "dec13.regime_filtered.score_floor.4"
        directory = self.root / fourth
        with patch.dict("os.environ", {"PAPER_REGIME_FLOOR60_ENABLED": "1",
                                       "PAPER_REGIME_FLOOR65_ENABLED": "1"}):
            with patch.dict("os.environ", {"PAPER_REGIME_FLOOR70_ENABLED": "1"}):
                self.cycle(live=True, passed=False)
                self.assertFalse(directory.exists())
                result = self.cycle(volume_acceleration=1, buy_sell_ratio_5m=1, score_delta=42)
            self.assertNotIn(fourth, result["models"])
            self.assertEqual(result[fourth]["status"], "EVALUATED")
            lower, = self.rows(self.root / third / lab.DECISION_FILE.name)
            upper, = self.rows(directory / lab.DECISION_FILE.name)
            self.assertTrue(65 <= float(upper["score"]) < 70, upper["score"])
            self.assertEqual(lower["score"], upper["score"])
            self.assertEqual((lower["action"], upper["action"]), ("ENTER", "REJECT"))
            state = json.loads((directory / lab.STATE_FILE.name).read_bytes())
            parent = lab.asdict(lab.MODEL_SPECS["regime_filtered"])
            self.assertEqual(state["spec"], dict(parent, threshold=70))
            self.assertEqual(set(state["models"]), {fourth})
            self.assertIsNone(state["models"][fourth]["position"])
            before = {p.name: p.read_bytes() for p in directory.iterdir()}
            result = self.cycle(price=.9)
            self.assertNotIn(fourth, result)
            self.assertEqual(result[third]["status"], "EVALUATED")
            self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})

    def test_four_floors_share_quotes_and_persist_separate_stops(self):
        with patch.dict("os.environ", {"PAPER_REGIME_FLOOR60_ENABLED": "1",
                                       "PAPER_REGIME_FLOOR65_ENABLED": "1",
                                       "PAPER_REGIME_FLOOR70_ENABLED": "1"}):
            self.cycle()
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            regime_floor55._book.cache_clear()
            result = self.cycle(price=.9)
        self.assertEqual(sum(e["action"] == "SELL" for e in result["trade_events"]),
                         sum(c[0] == "exit" for c in self.calls))
        for i in (1, 2, 3, 4):
            variant = f"dec13.regime_filtered.score_floor.{i}"
            directory = self.root / variant
            buy, sell = self.rows(directory / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(self.rows(directory / lab.EQUITY_FILE.name)[-1]["equity"], "14.82")
            self.assertNotIn(variant, lab.STATE_FILE.read_text())

    def test_liquidity20_matches_parent_boundary_restart_stop_and_disable(self):
        variant = "dec13.regime_filtered.liquidity_usd.1"
        directory = self.root / variant
        with patch.dict("os.environ", {"PAPER_REGIME_LIQUIDITY20000_ENABLED": "1"}):
            self.cycle(live=True, passed=False)
            self.assertFalse(directory.exists())
            self.cycle(liquidity=19_999.99)
            self.calls.clear()
            result = self.cycle(liquidity=20_000)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            parent = [r for r in self.rows(lab.DECISION_FILE) if r["model"] == "regime_filtered"]
            decisions = self.rows(directory / lab.DECISION_FILE.name)
            self.assertEqual([r["action"] for r in decisions], ["REJECT", "ENTER"])
            for key in ("action", "score", "reason", "regime"):
                self.assertEqual([r[key] for r in decisions], [r[key] for r in parent[-2:]])
            state = json.loads((directory / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["liquidity_usd"], 20_000)
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["regime_filtered"]))
            self.assertEqual(set(state["models"]), {variant})
            regime_floor55._book.cache_clear()
            self.cycle(price=.9, liquidity=10_000)
            buy, sell = self.rows(directory / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(self.rows(directory / lab.EQUITY_FILE.name)[-1]["equity"], "14.82")
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        self.assertNotIn(variant, self.cycle())
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})

    def test_liquidity20_keeps_parent_safety_and_rejects_wrong_identity(self):
        variant = "dec13.regime_filtered.liquidity_usd.1"
        directory = self.root / variant
        book = regime_floor55._book(directory)
        candidate = dict(momentum_state="SURGING", buys_5m=10, price_usd=1, price_5m=5)
        for value, regime, expected in [(19999, "RISK_ON", False), (20000, "RISK_ON", True),
                                        (float("nan"), "RISK_ON", False), (50000, "NEUTRAL", False)]:
            safe, _ = book._model_safety_pass(variant, dict(candidate, liquidity=value),
                                              book.MODEL_SPECS[variant], {"name": regime}, 90)
            self.assertEqual(safe, expected)
        with patch.dict("os.environ", {"PAPER_REGIME_LIQUIDITY20000_ENABLED": "1"}):
            self.cycle(passed=False)
            path = directory / lab.STATE_FILE.name
            path.write_text(json.dumps(dict(json.loads(path.read_bytes()), liquidity_usd=50000)))
            before = {p.name: p.read_bytes() for p in directory.iterdir()}
            result = self.cycle()
            self.assertEqual(result[variant]["status"], "FAILED")
            self.assertEqual(result[self.variant]["status"], "EVALUATED")
            self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})

    def test_liquidity50_filters_entries_without_changing_market_breadth(self):
        self._check_liquidity_filter(1, 2, 49_999.99)

    def test_liquidity100_filters_entries_without_changing_market_breadth(self):
        self._check_liquidity_filter(2, 3, 99_999.99)

    def _check_liquidity_filter(self, lower_id, upper_id, liquidity):
        low = f"dec13.regime_filtered.liquidity_usd.{lower_id}"
        high = f"dec13.regime_filtered.liquidity_usd.{upper_id}"
        with patch.dict("os.environ", {"PAPER_REGIME_LIQUIDITY20000_ENABLED": "1",
                                       "PAPER_REGIME_LIQUIDITY50000_ENABLED": "1",
                                       "PAPER_REGIME_LIQUIDITY100000_ENABLED": "1"}):
            self.cycle(live=True, passed=False)
            self.assertFalse((self.root / high).exists())
            result = self.cycle(liquidity=liquidity)
        lower, = self.rows(self.root / low / lab.DECISION_FILE.name)
        upper, = self.rows(self.root / high / lab.DECISION_FILE.name)
        self.assertEqual((lower["action"], upper["action"]), ("ENTER", "REJECT"))
        self.assertEqual(upper["reason"], "no_eligible_candidate")
        self.assertEqual(upper["regime"], "RISK_ON")
        for key in ("regime", "token_address", "score", "threshold"):
            self.assertEqual(lower[key], upper[key])
        self.assertEqual(result[high]["status"], "EVALUATED")
        self.assertNotIn(high, result["models"])
        self.assertFalse((self.root / high / lab.TRADE_FILE.name).exists())

    def test_liquidity50_inclusive_entry_shared_quote_restart_stop_and_disable(self):
        self._check_liquidity_stop(2, 50_000, 35_000)

    def test_liquidity100_inclusive_entry_shared_quote_restart_stop_and_disable(self):
        self._check_liquidity_stop(3, 100_000, 75_000)

    def _check_liquidity_stop(self, index, minimum, exit_liquidity):
        variant = f"dec13.regime_filtered.liquidity_usd.{index}"
        directory = self.root / variant
        with patch.dict("os.environ", {"PAPER_REGIME_LIQUIDITY20000_ENABLED": "1",
                                       "PAPER_REGIME_LIQUIDITY50000_ENABLED": "1",
                                       "PAPER_REGIME_LIQUIDITY100000_ENABLED": "1"}):
            self.cycle(liquidity=minimum)
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            state = json.loads((directory / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["liquidity_usd"], minimum)
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["regime_filtered"]))
            self.assertEqual(set(state["models"]), {variant})
            self.assertIsNotNone(state["models"][variant]["position"])
            regime_floor55._book.cache_clear()
            self.cycle(price=.9, liquidity=exit_liquidity)
            buy, sell = self.rows(directory / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(self.rows(directory / lab.EQUITY_FILE.name)[-1]["equity"], "14.82")
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        self.assertNotIn(variant, self.cycle())
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})

    def test_breadth8_full_universe_boundary_and_missing_inputs(self):
        variant = "dec13.regime_filtered.breadth_pct.1"
        book = regime_floor55._book(self.root / variant)
        steady = dict(liquidity=20_000, momentum_state="COOLING", price_5m=1, quant_score_raw=45)
        surge = dict(steady, momentum_state="SURGING")
        rows = [surge, surge] + [steady] * 23 + [dict(surge, liquidity=19_999)]
        at_floor = book._regime(rows)
        self.assertEqual(at_floor, lab._regime(rows))
        self.assertEqual((at_floor["breadth"], at_floor["name"]), (.08, "RISK_ON"))
        self.assertEqual(book._regime(rows + [steady])["name"], "NEUTRAL")
        self.assertNotEqual(book._regime([dict(r, price_5m=0) for r in rows])["name"], "RISK_ON")
        self.assertNotEqual(book._regime([dict(r, quant_score_raw=44) for r in rows])["name"], "RISK_ON")
        snapshot = regime_floor55._breadth_snapshot
        self.assertEqual(snapshot(rows, at_floor, ""), dict(
            breadth_surging=2, breadth_eligible=25, breadth_missing=0, breadth_complete=True))
        incomplete = rows + [{}, dict(steady, momentum_state=None), dict(steady, price_5m=float("nan"))]
        audit = snapshot(incomplete, book._regime(incomplete), "")
        self.assertEqual(audit["breadth_missing"], 3)
        self.assertFalse(audit["breadth_complete"])
        self.assertFalse(snapshot([], book._regime([]), "")["breadth_complete"])
        self.assertFalse(snapshot(rows, at_floor, "STALE")["breadth_complete"])

    def test_breadth12_rejects_just_below_floor_while_parent_enters(self):
        self._check_breadth_entry((8, 12), 3, 26, "NEUTRAL", "REJECT")

    def test_breadth12_accepts_exact_floor(self):
        self._check_breadth_entry((8, 12), 3, 25, "RISK_ON", "ENTER")

    def test_breadth16_rejects_just_below_floor_while_parent_enters(self):
        self._check_breadth_entry((8, 12, 16), 4, 26, "NEUTRAL", "REJECT")

    def test_breadth16_accepts_exact_floor(self):
        self._check_breadth_entry((8, 12, 16), 4, 25, "RISK_ON", "ENTER")

    def test_breadth20_rejects_just_below_floor_while_parent_enters(self):
        self._check_breadth_entry((8, 12, 16, 20), 5, 26, "NEUTRAL", "REJECT")

    def test_breadth20_accepts_exact_floor(self):
        self._check_breadth_entry((8, 12, 16, 20), 5, 25, "RISK_ON", "ENTER")

    def _check_breadth_entry(self, thresholds, surging, eligible, regime, action):
        # Only the first candidate can trade. Other liquid names still count.
        peers = [dict(token_address=f"peer-{i}", liquidity=20_000, price_usd=1,
                      price_5m=1, quant_score_raw=45,
                      momentum_state="SURGING" if i < surging else "COOLING")
                 for i in range(1, eligible)]
        peers.append(dict(peers[0], token_address="thin", liquidity=19_999))
        variants = [f"dec13.regime_filtered.breadth_pct.{i}" for i in range(1, len(thresholds) + 1)]
        flags = {f"PAPER_REGIME_BREADTH{pct}_ENABLED": "1" for pct in thresholds}
        with patch.dict("os.environ", flags):
            self.cycle(peers=peers)
        parent, = [r for r in self.rows(lab.DECISION_FILE) if r["model"] == "regime_filtered"]
        decisions = []
        for variant in variants:
            decision, = self.rows(self.root / variant / lab.DECISION_FILE.name)
            decisions.append(decision)
        other = decisions[-1]
        for row in [parent, *decisions[:-1]]:
            self.assertEqual((row["regime"], row["action"]), ("RISK_ON", "ENTER"))
            self.assertEqual(row["token_address"], other["token_address"])
        self.assertEqual((other["regime"], other["action"]), (regime, action))
        self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
        for variant in variants:
            counts, = self.rows(self.root / variant / lab.EQUITY_FILE.name)
            self.assertEqual((counts["breadth_surging"], counts["breadth_eligible"],
                              counts["breadth_missing"], counts["breadth_complete"]),
                             (str(surging), str(eligible), "0", "True"))

    def test_breadth8_isolated_entry_audit_restart_stop_and_disable(self):
        self._check_breadth_stop(1, 8)

    def test_breadth12_isolated_entry_audit_restart_stop_and_disable(self):
        self._check_breadth_stop(2, 12)

    def test_breadth16_isolated_entry_audit_restart_stop_and_disable(self):
        self._check_breadth_stop(3, 16)

    def test_breadth20_isolated_entry_audit_restart_stop_and_disable(self):
        self._check_breadth_stop(4, 20)

    def _check_breadth_stop(self, index, pct):
        variant = f"dec13.regime_filtered.breadth_pct.{index}"
        directory = self.root / variant
        with patch.dict("os.environ", {f"PAPER_REGIME_BREADTH{pct}_ENABLED": "1"}):
            self.cycle(live=True, passed=False)
            self.assertFalse(directory.exists())
            self.calls.clear()
            result = self.cycle()
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            state = json.loads((directory / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["breadth_pct"], pct)
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["regime_filtered"]))
            self.assertEqual(set(state["models"]), {variant})
            self.assertIsNotNone(state["models"][variant]["position"])
            regime_floor55._book.cache_clear()
            self.cycle(price=.9)
            buy, sell = self.rows(directory / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            opened, closed = self.rows(directory / lab.EQUITY_FILE.name)
            self.assertEqual((opened["breadth_surging"], opened["breadth_eligible"],
                              opened["breadth_missing"], opened["breadth_complete"]), ("1", "1", "0", "True"))
            self.assertEqual((closed["breadth_surging"], closed["equity"]), ("0", "14.82"))
            self.assertNotIn("breadth_eligible", self.rows(lab.EQUITY_FILE)[-1])
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        self.assertNotIn(variant, self.cycle())
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})

    def test_samples2_waits_for_adjacent_complete_regimes_and_preserves_exits(self):
        variant = "dec13.regime_filtered.consecutive_samples.1"
        directory = self.root / variant
        with patch.dict("os.environ", {"PAPER_REGIME_SAMPLES2_ENABLED": "1"}):
            self.cycle(live=True, passed=False, sequence=1)
            self.assertFalse(directory.exists())
            self.cycle(sequence=2, passed=False)
            self.cycle(sequence=4, passed=False)
            self.calls.clear()
            result = self.cycle(sequence=5)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            state = json.loads((directory / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["consecutive_samples"], 2)
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["regime_filtered"]))
            self.assertEqual(set(state["models"]), {variant})
            self.assertIsNotNone(state["models"][variant]["position"])
            regime_floor55._book.cache_clear()
            self.cycle(price=.9, sequence=1)
            buy, sell = self.rows(directory / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            rows = self.rows(directory / lab.EQUITY_FILE.name)
            self.assertEqual([x["risk_on_run"] for x in rows], ["1", "1", "2", "0"])
            self.assertEqual([x["consecutive_scan"] for x in rows], ["False", "False", "True", "False"])
            self.assertEqual(rows[-1]["equity"], "14.82")
            self.assertNotIn("risk_on_run", self.rows(lab.EQUITY_FILE)[-1])
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        self.assertNotIn(variant, self.cycle(sequence=2))
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})

    def test_samples2_first_signal_blocks_even_with_shared_passing_quote(self):
        variant = regime_floor55.SAMPLES2_ID
        with patch.dict("os.environ", {"PAPER_REGIME_SAMPLES2_ENABLED": "1"}):
            result = self.cycle(sequence=1)
        self.assertTrue(result["models"]["regime_filtered"]["position"])
        self.assertFalse((self.root / variant / lab.TRADE_FILE.name).exists())
        decision, = self.rows(self.root / variant / lab.DECISION_FILE.name)
        self.assertEqual((decision["action"], decision["regime"]), ("REJECT", "RISK_ON"))

    def test_samples2_missing_flagged_duplicate_and_restart_break_the_run(self):
        variant = regime_floor55.SAMPLES2_ID
        with patch.dict("os.environ", {"PAPER_REGIME_SAMPLES2_ENABLED": "1"}):
            for seq, changes in [(1, {}), (2, {"quality": {"flags": "STALE"}}),
                                 (3, {}), (4, {"price_5m": None}), (5, {}), (5, {}),
                                 (6, {}), (None, {}), (8, {}), (9, {"price": .9}), (10, {})]:
                self.cycle(sequence=seq, passed=False, **changes)
            regime_floor55._book.cache_clear()
            self.cycle(sequence=11)
        rows = self.rows(self.root / variant / lab.EQUITY_FILE.name)
        self.assertEqual([int(x["risk_on_run"]) for x in rows], [1, 0] * 5 + [1, 1])
        self.assertEqual(rows[3]["breadth_missing"], "1")
        self.assertFalse((self.root / variant / lab.TRADE_FILE.name).exists())

    def test_samples2_failed_controls_do_not_publish_or_bridge_a_gap(self):
        variant = regime_floor55.SAMPLES2_ID
        with patch.dict("os.environ", {"PAPER_REGIME_SAMPLES2_ENABLED": "1"}):
            self.cycle(sequence=1, passed=False)
            with patch.object(lab, "_save_state", side_effect=OSError("control save failed")):
                with self.assertRaises(OSError):
                    self.cycle(sequence=2)
            self.cycle(sequence=3)
        rows = self.rows(self.root / variant / lab.EQUITY_FILE.name)
        self.assertEqual([x["risk_on_run"] for x in rows], ["1", "1"])
        self.assertFalse((self.root / variant / lab.TRADE_FILE.name).exists())

    def test_samples3_rejects_second_signal_while_two_sample_book_enters(self):
        two, three = regime_floor55.SAMPLES2_ID, regime_floor55.SAMPLES3_ID
        with patch.dict("os.environ", {"PAPER_REGIME_SAMPLES2_ENABLED": "1",
                                       "PAPER_REGIME_SAMPLES3_ENABLED": "1"}):
            self.cycle(sequence=1, passed=False)
            self.calls.clear()
            result = self.cycle(sequence=2)
        self.assertTrue(result["models"]["regime_filtered"]["position"])
        self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
        for variant, action in ((two, "ENTER"), (three, "REJECT")):
            self.assertEqual(result[variant]["status"], "EVALUATED")
            decision = self.rows(self.root / variant / lab.DECISION_FILE.name)[-1]
            self.assertEqual((decision["action"], decision["regime"]), (action, "RISK_ON"))
            self.assertEqual(self.rows(self.root / variant / lab.EQUITY_FILE.name)[-1]["risk_on_run"], "2")
        self.assertFalse((self.root / three / lab.TRADE_FILE.name).exists())

    def test_samples3_third_signal_entry_reload_stop_and_disable(self):
        variant = "dec13.regime_filtered.consecutive_samples.2"
        directory = self.root / variant
        with patch.dict("os.environ", {"PAPER_REGIME_SAMPLES3_ENABLED": "1"}):
            self.cycle(live=True, passed=False, sequence=1)
            self.assertFalse(directory.exists())
            self.cycle(sequence=2, passed=False)
            self.cycle(sequence=3, passed=False)
            self.calls.clear()
            result = self.cycle(sequence=4)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            state = json.loads((directory / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["consecutive_samples"], 3)
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["regime_filtered"]))
            self.assertEqual(set(state["models"]), {variant})
            self.assertTrue(state["models"][variant]["position"])
            regime_floor55._book.cache_clear()
            self.cycle(price=.9, sequence=1)
            buy, sell = self.rows(directory / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            rows = self.rows(directory / lab.EQUITY_FILE.name)
            self.assertEqual([x["risk_on_run"] for x in rows], ["1", "2", "3", "0"])
            self.assertEqual(rows[-1]["equity"], "14.82")
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        self.assertNotIn(variant, self.cycle(sequence=2))
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})

    def test_samples3_cannot_bridge_gap_incomplete_snapshot_or_restart(self):
        directory = self.root / regime_floor55.SAMPLES3_ID
        with patch.dict("os.environ", {"PAPER_REGIME_SAMPLES3_ENABLED": "1"}):
            for seq in (1, 2, 4, 5, 6, 7, 8):
                self.cycle(sequence=seq, passed=False, quality={"flags": "STALE"} if seq == 6 else {})
            regime_floor55._book.cache_clear()
            self.cycle(sequence=9)
        rows = self.rows(directory / lab.EQUITY_FILE.name)
        self.assertEqual([int(x["risk_on_run"]) for x in rows], [1, 2, 1, 2, 0, 1, 2, 1])
        self.assertFalse((directory / lab.TRADE_FILE.name).exists())

    def _rising_cycle(self, sequence, surging, eligible, **kwargs):
        peers = [dict(token_address=f"peer-{i}", liquidity=20_000, price_usd=1,
                      price_5m=1, quant_score_raw=45,
                      momentum_state="SURGING" if i < surging else "COOLING")
                 for i in range(1, eligible)]
        return self.cycle(sequence=sequence, peers=peers, **kwargs)

    def test_rising_rejects_equal_fraction_and_larger_numerator_with_lower_ratio(self):
        directory = self.root / regime_floor55.RISING_ID
        with patch.dict("os.environ", {"PAPER_REGIME_RISING_ENABLED": "1"}):
            self._rising_cycle(1, 1, 2, passed=False)
            self._rising_cycle(2, 2, 4, passed=False)
            result = self._rising_cycle(3, 3, 7)
        self.assertTrue(result["models"]["regime_filtered"]["position"])
        self.assertFalse((directory / lab.TRADE_FILE.name).exists())
        rows = self.rows(directory / lab.EQUITY_FILE.name)
        self.assertEqual([r["breadth_rising"] for r in rows], ["", "False", "False"])
        self.assertEqual([r["action"] for r in self.rows(directory / lab.DECISION_FILE.name)],
                         ["REJECT"] * 3)

    def test_rising_enters_on_smaller_numerator_higher_fraction_and_stops_after_reload(self):
        variant = "dec13.regime_filtered.strictly_rising.1"
        directory = self.root / variant
        with patch.dict("os.environ", {"PAPER_REGIME_RISING_ENABLED": "1"}):
            self.cycle(live=True, passed=False, sequence=1)
            self.assertFalse(directory.exists())
            self._rising_cycle(2, 2, 5, passed=False)
            self.calls.clear()
            result = self._rising_cycle(3, 1, 2)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            state = json.loads((directory / lab.STATE_FILE.name).read_bytes())
            self.assertIs(state["strictly_rising"], True)
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["regime_filtered"]))
            self.assertEqual(set(state["models"]), {variant})
            self.assertTrue(state["models"][variant]["position"])
            audit = state["sample"]
            self.assertEqual((audit["previous_surging"], audit["previous_eligible"],
                              audit["breadth_surging"], audit["breadth_eligible"],
                              audit["breadth_rising"]), (2, 5, 1, 2, True))
            regime_floor55._book.cache_clear()
            self.cycle(price=.9, sequence=1)
            buy, sell = self.rows(directory / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            rows = self.rows(directory / lab.EQUITY_FILE.name)
            self.assertEqual([x["breadth_rising"] for x in rows], ["", "True", ""])
            self.assertEqual(rows[-1]["equity"], "14.82")
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        self.assertNotIn(variant, self.cycle(sequence=2))
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})

    def test_rising_requires_adjacent_complete_scans_and_resets_on_restart(self):
        directory = self.root / regime_floor55.RISING_ID
        with patch.dict("os.environ", {"PAPER_REGIME_RISING_ENABLED": "1"}):
            for seq, changes in [(1, {}), (3, {}), (4, {"price_5m": None}), (5, {}),
                                 (6, {"quality": {"flags": "STALE"}}), (7, {}),
                                 (7, {}), (8, {}), (None, {}), (10, {})]:
                self._rising_cycle(seq, 1, 4, passed=False, **changes)
            regime_floor55._book.cache_clear()
            self._rising_cycle(11, 2, 4)
        rows = self.rows(directory / lab.EQUITY_FILE.name)
        self.assertEqual([r["breadth_rising"] for r in rows], [""] * 11)
        self.assertFalse((directory / lab.TRADE_FILE.name).exists())

    def test_rising_keeps_parent_median_gate_and_discards_failed_controls(self):
        directory = self.root / regime_floor55.RISING_ID
        with patch.dict("os.environ", {"PAPER_REGIME_RISING_ENABLED": "1"}):
            self._rising_cycle(1, 1, 4, passed=False)
            self.cycle(sequence=2, price_5m=-1)
            with patch.object(lab, "_save_state", side_effect=OSError("control save failed")):
                with self.assertRaises(OSError):
                    self._rising_cycle(3, 1, 3, passed=False)
            self._rising_cycle(4, 1, 2)
        rows = self.rows(directory / lab.EQUITY_FILE.name)
        self.assertEqual([r["breadth_rising"] for r in rows], ["", "True", ""])
        self.assertEqual([r["regime"] for r in self.rows(directory / lab.DECISION_FILE.name)],
                         ["RISK_ON", "NEUTRAL", "RISK_ON"])
        self.assertFalse((directory / lab.TRADE_FILE.name).exists())

    def _early_cycle(self, delta=42, price=1, roundtrip=99.6, live=False, peers=(), sequence=None,
                     quality=None, **extra):
        candidate = dict(token_address=EARLY_MINT, symbol="EARLY", price_usd=price,
                         momentum_state="SURGING" if price == 1 else "COOLING",
                         liquidity=50000, buys_5m=40, sells_5m=20, volume_5m=25000,
                         volume_acceleration=3.4, buy_sell_ratio_5m=2, score_delta=delta,
                         price_5m=4, price_1h=5, quant_score_raw=110)

        candidate.update(extra)
        candidate = with_test_mark(candidate)

        def quote(c, size):
            self.calls.append(("entry", c["token_address"], size))
            rt = roundtrip if size == .60 else 99.6
            return dict(passed=True, worst_roundtrip_pct=rt, reasons=[],
                        samples=[dict(return_pct=rt, token_raw=round(size * 100))])

        def sell(pos):
            self.calls.append(("exit", pos["token_address"], pos["entry_token_raw"]))
            return price * pos["entry_token_raw"] / 100

        with patch.dict("os.environ", {"PAPER_REGIME_FLOOR55_ENABLED": "1"}):
            return regime_floor55.run_with_floor55(
                [candidate, *peers], {"LIVE_TRADING": live, "EARLY_ACCEL_TRADE_SIZE_USDC": .60},
                integrity_lookup=quote, exit_value_lookup=sell, scan_sequence=sequence, data_quality=quality)

    @staticmethod
    def _bars(latest=15, mint=("1"*31 + "A")):
        values = [9999, latest, 0, 1, 2, 3, 4, 8, 12, 15, 16, 17, 18, 19]
        rows = [[150000 - 300 * i, 1, 2, .5, 1.25, usd] for i, usd in enumerate(values)]
        return {"meta": {"base": {"address": mint}}, "data": {"attributes": {"ohlcv_list": rows}}}

    def _volume_cycle(self, **kwargs):
        with patch.dict("os.environ", {"PAPER_EARLY_VOLUME15_ENABLED": "1"}):
            return self._early_cycle(token_address=("1"*31 + "A"), pair_address=("1"*31 + "B"), **kwargs)

    @classmethod
    def _closes(cls, closes=(1.2, 1, 1.3), volume=15, mint=("1"*31 + "A")):
        data = cls._bars(volume, mint)
        rows = data["data"]["attributes"]["ohlcv_list"]
        for i, close in zip((3, 2, 1), closes):
            rows[i][4] = close
        return data

    def _pullback_cycle(self, **kwargs):
        with patch.dict("os.environ", {"PAPER_EARLY_REACCEL_ENABLED": "1"}):
            return self._early_cycle(token_address=("1"*31 + "A"), pair_address=("1"*31 + "B"), **kwargs)

    def test_pullback_strict_three_closes_ignore_open_and_older_volume(self):
        for closes, expected in [((1.2, 1, 1.3), "pass"), ((1.2, 1.2, 1.3), "no_reacceleration"),
                                 ((1.2, 1, 1.2), "no_reacceleration"), ((1, 1.1, 1.3), "no_reacceleration"),
                                 ((1.2, 1, 1.1), "no_reacceleration")]:
            data = self._closes(closes, volume=0)
            rows = data["data"]["attributes"]["ohlcv_list"]
            rows[0][4] = 100 if expected != "pass" else 0
            data["data"]["attributes"]["ohlcv_list"] = rows[:4][::-1]
            bars = regime_floor55._completed_closes(data, ("1"*31 + "A"), 150001, 150002)
            self.assertEqual(bars["closes_usd"], list(closes))
            sample = dict(bars, received_utc=150002, bar_status="complete")
            self.assertEqual(regime_floor55._bar_status(sample, 150003), expected)
            self.assertEqual(regime_floor55._bar_status(sample, 150001), "stale")
            self.assertEqual(regime_floor55._bar_status(sample, 150300), "stale")

    def test_pullback_gaps_duplicates_bad_price_and_mint_fail_closed(self):
        def parse(rows, end=150002):
            data = self._closes()
            data["data"]["attributes"]["ohlcv_list"] = rows
            return regime_floor55._completed_closes(data, ("1"*31 + "A"), 150001, end)

        rows = self._closes()["data"]["attributes"]["ohlcv_list"]
        cases = [rows[2:], rows[:2] + rows[3:], rows[:3] + rows[4:], rows + rows[2:3],
                 [[150300, *rows[0][1:]]] + rows]
        for j, value in ((0, 149701), (4, 0), (4, float("nan")), (4, float("inf")),
                         (4, 2.1), (4, True), (4, "1.3")):
            bad = list(rows[1])
            bad[j] = value
            cases.append([bad, *rows[2:]])
        for case in cases:
            with self.assertRaises(ValueError):
                parse(case)
        for end in (150000, 150300):
            with self.assertRaises(ValueError):
                parse(rows, end)
        with self.assertRaises(ValueError):
            regime_floor55._completed_closes(self._closes(), ("1"*31 + "C"), 150001, 150002)

    def test_pullback_shared_request_no_volume_gate_restart_stop_and_disable(self):
        variant = "dec13.early_breakout.pullback_reacceleration.1"
        folder = self.root / variant
        other = self.root / regime_floor55.EARLY_VOLUME_ID
        data = self._closes()
        del data["data"]["attributes"]["ohlcv_list"][4:]
        with patch.dict("os.environ", {"PAPER_EARLY_VOLUME15_ENABLED": "1"}), patch.object(
                regime_floor55, "time", return_value=150020), patch.object(
                regime_floor55, "_pool_bars", return_value=data) as provider:
            result = self._pullback_cycle(sequence=1, delta=28)
            self.assertNotIn(variant, result["models"])
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertEqual(self.calls.count(("entry", ("1"*31 + "A"), .60)), 1)
            self.assertIsNotNone(result["models"]["early_breakout"]["position"])
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["early_breakout"]))
            self.assertIs(state["pullback_reacceleration"], True)
            self.assertNotIn("volume_ratio_floor", state)
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["models"][variant]["position"]["size_usdc"], .60)
            decision, = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual((decision["action"], float(decision["score"])), ("ENTER", 62))
            self.assertTrue(0 <= float(decision["shared_entry_age_seconds"]) <= 30)
            self.assertEqual(json.loads(decision["closes_usd"]), [1.2, 1, 1.3])
            self.assertEqual(decision["bar_status"], "pass")
            self.assertNotIn("volumes_usd", decision)
            volume, = self.rows(other / lab.DECISION_FILE.name)
            self.assertEqual((volume["bar_status"], volume["action"]), ("unavailable", "REJECT"))
            self.assertNotIn("closes_usd", volume)
            regime_floor55._book.cache_clear()
            self._pullback_cycle(price=.9, sequence=2)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.06)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.94)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
            provider.assert_called_once_with(("1"*31 + "B"))
        saved = {p.name: p.read_bytes() for p in folder.iterdir()}
        self._early_cycle()
        self.assertEqual(saved, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_pullback_does_not_change_passing_volume_or_original(self):
        flags = {"PAPER_EARLY_VOLUME15_ENABLED": "1"}
        with patch.dict("os.environ", flags), patch.object(
                regime_floor55, "time", return_value=150020), patch.object(
                regime_floor55, "_pool_bars", return_value=self._closes((1.2, 1, 1.2))) as provider:
            result = self._pullback_cycle()
        provider.assert_called_once()
        self.assertIsNotNone(result["models"]["early_breakout"]["position"])
        for variant, action in [(regime_floor55.EARLY_VOLUME_ID, "ENTER"),
                                (regime_floor55.EARLY_PULLBACK_ID, "REJECT")]:
            decision, = self.rows(self.root / variant / lab.DECISION_FILE.name)
            self.assertEqual(decision["action"], action)

    def test_pullback_live_flagged_duplicate_failed_quote_no_bypass(self):
        variant = regime_floor55.EARLY_PULLBACK_ID
        with patch.object(regime_floor55, "time", return_value=150020), patch.object(
                regime_floor55, "_pool_bars", side_effect=[TimeoutError(), self._closes()]) as provider:
            self.assertNotIn(variant, self._pullback_cycle(live=True, roundtrip=90))
            self._pullback_cycle(quality={"flags": "GAP"}, roundtrip=90)
            self._pullback_cycle(peers=[dict(token_address=("1"*31 + "A"))], roundtrip=90)
            self._pullback_cycle(delta=10, roundtrip=90)
            provider.assert_not_called()
            self._pullback_cycle(roundtrip=90)
            self._pullback_cycle(roundtrip=98)
            self.assertEqual(provider.call_count, 2)
        decisions = self.rows(self.root / variant / lab.DECISION_FILE.name)
        self.assertEqual([d["bar_status"] for d in decisions][-2:], ["unavailable", "pass"])
        self.assertTrue(all(d["action"] == "REJECT" for d in decisions))
        self.assertFalse((self.root / variant / lab.TRADE_FILE.name).exists())

    def test_pullback_independent_rank_bounded_lookups(self):
        def candidate(mint):
            return dict(token_address="1"*31 + mint, pair_address=mint * 33, price_usd=1,
                        momentum_state="SURGING", liquidity=50000, buys_5m=40, sells_5m=20,
                        volume_5m=25000, volume_acceleration=3.4, buy_sell_ratio_5m=2,
                        score_delta=42, price_5m=4, price_1h=5, quant_score_raw=110)

        a, b = regime_floor55.BAR_VARIANTS
        inputs = [candidate(m) for m in "ABC"]
        first = self._closes((1, 1, 1.5))
        second = self._closes((1.1, 1, 1.5), volume=0, mint=("1"*31 + "B"))
        with patch.object(regime_floor55, "time", return_value=150020), patch.object(
                regime_floor55, "_pool_bars", side_effect=[first, second]) as provider:
            data = regime_floor55._bar_inputs(inputs, {}, None, (a, b))
            self.assertEqual(provider.call_count, 2)
            self.assertEqual(list(data[a]), [("1"*31 + "A")])
            self.assertEqual(list(data[b]), [("1"*31 + "A"), ("1"*31 + "B")])
            self.assertEqual(regime_floor55._bar_status(data[b][("1"*31 + "B")], 150020), "pass")
        with patch.object(regime_floor55, "time", return_value=150020), patch.object(
                regime_floor55, "_pool_bars", side_effect=[
                    first, self._closes((1, 1, 1.5), mint=("1"*31 + "B"))]) as provider:
            data = regime_floor55._bar_inputs(inputs, {}, None, (a, b))
            self.assertEqual(provider.call_count, 2)
            self.assertEqual(data[b][("1"*31 + "C")]["bar_status"], "lookup_limit")

    def test_early_volume_complete_windows_and_cutoff(self):
        def parse(rows, start=150010, end=150020):
            data = self._bars()
            data["data"]["attributes"]["ohlcv_list"] = rows
            return regime_floor55._completed_volumes(data, ("1"*31 + "A"), start, end)

        rows = self._bars()["data"]["attributes"]["ohlcv_list"]
        self.assertEqual(parse(rows)["median_usd"], 10)
        self.assertEqual(parse(rows)["ratio"], 1.5)
        self.assertEqual(parse(rows[::-1]), parse(rows[1:]))
        self.assertEqual(len(parse(rows)["volumes_usd"]), 13)
        cases = [rows[2:], rows[1:9] + rows[10:], rows[:13], rows + rows[-1:],
                 [[150300, *rows[0][1:]]] + rows, [r[:-1] + [0] for r in rows]]
        for j, bad in ((0, 149699), (1, 0), (2, .99), (3, 1.1), (4, float("nan")),
                       (5, float("inf")), (5, -1), (5, False), (5, "12")):
            changed = list(rows[1])
            changed[j] = bad
            cases.append([changed, *rows[2:]])
        for case in cases:
            with self.assertRaises(ValueError):
                parse(case)
        for end in (150009, 150300):
            with self.assertRaises(ValueError):
                parse(rows, end=end)
        with self.assertRaises(ValueError):
            regime_floor55._completed_volumes(self._bars(), ("1"*31 + "C"), 150010, 150020)

    def test_early_volume_exact_floor_uses_current_shared_quote_reload_and_stop(self):
        variant = "dec13.early_breakout.volume_ratio_floor.1"
        folder = self.root / variant
        with patch.object(regime_floor55, "time", return_value=150020), patch.object(
                regime_floor55, "_pool_bars", return_value=self._bars()) as provider:
            result = self._volume_cycle(sequence=1, delta=28)
            self.assertNotIn(variant, result["models"])
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertEqual(self.calls.count(("entry", ("1"*31 + "A"), .60)), 1)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["early_breakout"]))
            self.assertEqual(state["volume_ratio_floor"], 1.5)
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["models"][variant]["position"]["size_usdc"], .60)
            decision, = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual((decision["action"], float(decision["score"])), ("ENTER", 62))
            self.assertTrue(0 <= float(decision["shared_entry_age_seconds"]) <= 30)
            self.assertEqual((decision["bar_status"], float(decision["volume_ratio"])), ("pass", 1.5))
            self.assertEqual(len(json.loads(decision["volumes_usd"])), 13)
            self.assertEqual(decision["window_end_utc"], "150000")
            regime_floor55._book.cache_clear()
            self._volume_cycle(price=.90, sequence=2)
            provider.assert_called_once_with(("1"*31 + "B"))
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.06)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.94)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
            saved = {p.name: p.read_bytes() for p in folder.iterdir()}
            self._early_cycle(token_address=("1"*31 + "A"), pair_address=("1"*31 + "B"))
            self.assertEqual(saved, {p.name: p.read_bytes() for p in folder.iterdir()})
            provider.assert_called_once()

    def test_early_volume_below_floor_preserves_original_entry(self):
        folder = self.root / regime_floor55.EARLY_VOLUME_ID
        with patch.object(regime_floor55, "time", return_value=150020), patch.object(
                regime_floor55, "_pool_bars", return_value=self._bars(14.999)):
            self._volume_cycle()
        decision, = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual((decision["bar_status"], decision["action"]), ("below_floor", "REJECT"))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())
        self.assertTrue(any(r["model"] == "early_breakout" and r["action"] == "BUY"
                            for r in self.rows(lab.TRADE_FILE)))

    def test_early_volume_live_quality_duplicate_or_unsafe_never_request(self):
        variant = regime_floor55.EARLY_VOLUME_ID
        with patch.object(regime_floor55, "_pool_bars") as provider:
            self.assertNotIn(variant, self._volume_cycle(live=True, roundtrip=90))
            self._volume_cycle(quality={"flags": "GAP"}, roundtrip=90)
            self._volume_cycle(peers=[dict(token_address=("1"*31 + "A"))], roundtrip=90)
            self._volume_cycle(delta=12, roundtrip=90)
            self._volume_cycle(price=.9, roundtrip=90)
            provider.assert_not_called()
        self.assertFalse((self.root / variant / lab.TRADE_FILE.name).exists())

    def test_early_volume_missing_bars_failed_quote_and_stale_boundary(self):
        folder = self.root / regime_floor55.EARLY_VOLUME_ID
        with patch.object(regime_floor55, "time", return_value=150020) as clock, patch.object(
                regime_floor55, "_pool_bars", side_effect=[TimeoutError(), self._bars(), self._bars()]) as provider:
            self._volume_cycle(roundtrip=90)
            self._volume_cycle(roundtrip=98)
            clock.side_effect = iter([150020, 150020, 150021] + [150300] * 100)
            self._volume_cycle()
            self.assertEqual(provider.call_count, 3)
        decisions = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([r["bar_status"] for r in decisions], ["unavailable", "pass", "stale"])
        self.assertTrue(all(r["action"] == "REJECT" for r in decisions))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_early_volume_quote_age_measured_before_storage(self):
        folder = self.root / regime_floor55.EARLY_VOLUME_ID
        book = regime_floor55._book(folder)
        run, save = book._run_paper_research, lab._save_state
        clock = 0

        def slow_decision(*args, **kwargs):
            nonlocal clock
            clock += 30.01
            return run(*args, **kwargs)

        def slow_save(state):
            nonlocal clock
            clock += 62.061
            save(state)

        with patch.object(regime_floor55, "time", return_value=150020), patch.object(
                regime_floor55, "_pool_bars", return_value=self._bars()), patch.object(
                regime_floor55, "monotonic", side_effect=lambda: clock), patch.object(
                book, "_run_paper_research", side_effect=slow_decision), patch.object(
                lab, "_save_state", side_effect=slow_save):
            result = self._volume_cycle()
        self.assertIsNotNone(result["models"]["early_breakout"]["position"])
        decision, = self.rows(folder / lab.DECISION_FILE.name)
        self.assertAlmostEqual(float(decision["shared_entry_age_seconds"]), 30.01)
        self.assertEqual(decision["action"], "REJECT")
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_early_volume_reader_is_bounded_public_and_no_retry(self):
        with patch("http.client.HTTPSConnection") as connect:
            conn = connect.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(self._bars()).encode()
            self.assertEqual(regime_floor55._pool_bars(("1"*31 + "B")), self._bars())
            connect.assert_called_once_with("api.geckoterminal.com", timeout=2)
            conn.request.assert_called_once_with(
                "GET", "/api/v2/networks/solana/pools/" + ("1"*31 + "B") +
                "/ohlcv/minute?aggregate=5&limit=15&currency=usd&token=base",
                headers={"Accept": "application/json"})
            response.read.assert_called_once_with(65537)
            response.status = 429
            with self.assertRaises(ValueError):
                regime_floor55._pool_bars(("1"*31 + "B"))
            self.assertEqual(conn.request.call_count, 2)
            self.assertEqual(conn.close.call_count, 2)

    def test_early_volume_second_candidate_and_unresolved_rank(self):
        def rank(mint, score):
            return dict(token_address="1"*31 + mint, pair_address=mint * 33, price_usd=1,
                        momentum_state="SURGING", liquidity=50000, buys_5m=40, sells_5m=20,
                        volume_5m=25000, volume_acceleration=3.4, buy_sell_ratio_5m=2,
                        score_delta=score, price_5m=4, price_1h=5, quant_score_raw=110)

        candidates = [rank("B", 28), rank("A", 42)]
        with patch.object(regime_floor55, "time", return_value=150020), patch.object(
                regime_floor55, "_pool_bars", side_effect=[
                    self._bars(10), self._bars(mint=("1"*31 + "B")), TimeoutError()]) as provider:
            variant = regime_floor55.EARLY_VOLUME_ID
            inputs = regime_floor55._bar_inputs(candidates, {}, None, [variant])[variant]
            self.assertEqual(list(inputs), [("1"*31 + "A"), ("1"*31 + "B")])
            self.assertEqual(inputs[("1"*31 + "B")]["ratio"], 1.5)
            variant = regime_floor55.EARLY_VOLUME_ID
            failed = regime_floor55._bar_inputs(candidates, {}, None, [variant])[variant]
            self.assertEqual(list(failed), [("1"*31 + "A")])
            self.assertEqual(failed[("1"*31 + "A")]["bar_status"], "unavailable")
            self.assertEqual(provider.call_count, 3)

    def test_consensus_risk_two_same_votes_across_three_regimes_restart_stop_disable(self):
        variant = regime_floor55.CONSENSUS2_RISK_ID
        folder = self.root / variant
        flags = {"PAPER_CONSENSUS_2_GATE0_ENABLED": "1", "PAPER_CONSENSUS_2_GATE1_ENABLED": "1"}
        # Only the peers change. Whale Luna and Early Breakout qualify in all
        # three scans, while the candidate misses Regime Filtered's score floor.
        signals = dict(quant_score_raw=0, score_delta=34, volume_acceleration=3.4,
                       buys_5m=40, sells_5m=20, price_5m=4, volume_5m=100,
                       buy_sell_ratio_5m=2, whale_score_bonus=25,
                       ai_confirmation_detail=dict(assessment="POSITIVE", confidence=100))
        with patch.dict("os.environ", flags):
            for sequence, change in enumerate((None, -3, 1), start=1):
                peers = [] if change is None else [
                    dict(token_address=f"peer-{i}", momentum_state="COOLING", liquidity=20000,
                         price_usd=1, price_5m=change, quant_score_raw=60) for i in range(2)]
                self.calls.clear()
                result = self.cycle(sequence=sequence, peers=peers, passed=sequence == 3, **signals)
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            obs = [r for r in self.rows(folder / lab.OBS_FILE.name) if r["token_address"] == TEST_MINT]
            self.assertEqual(["".join(r["vote_" + k] for k in regime_floor55.VOTERS) for r in obs],
                             ["011", "011", "011"])
            decisions = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual([r["regime"] for r in decisions], ["NEUTRAL", "RISK_OFF", "RISK_ON"])
            self.assertEqual([r["reason"] for r in decisions], ["no_eligible_candidate"] * 2 + ["qualified"])
            other = self.rows(self.root / regime_floor55.CONSENSUS2_ID / lab.DECISION_FILE.name)
            self.assertEqual([r["reason"] for r in other], ["no_executable_quote"] * 2 + ["qualified"])
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["spec"], dict(lab.asdict(lab.MODEL_SPECS["strict_baseline"]),
                                                 threshold=2, requires_risk_on=True, score_kind="consensus"))
            self.assertEqual((state["min_votes"], state["require_risk_on"]), (2, True))
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["models"][variant]["position"]["size_usdc"], 1.5)
            regime_floor55._book.cache_clear()
            self.cycle(sequence=4, price=.90)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(sell["exit_quote_status"], "EXECUTABLE_JUPITER")
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.18)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.82)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self.cycle(sequence=5))
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_consensus_risk_two_live_flagged_insufficient_votes_and_failed_quote(self):
        variant = regime_floor55.CONSENSUS2_RISK_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_CONSENSUS_2_GATE1_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(sequence=1, quality={"flags": "GAP"}, passed=False)
            self.cycle(sequence=2, score_delta=0, volume_acceleration=3.4, passed=False)
            self.cycle(sequence=3, quant_score_raw=100, passed=False)
        decisions = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([int(r["score"]) for r in decisions], [0, 1, 2])
        self.assertTrue(all(r["regime"] == "RISK_ON" for r in decisions))
        self.assertEqual([r["reason"] for r in decisions], ["no_eligible_candidate"] * 2 + ["no_executable_quote"])
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_consensus_risk_three_matches_unanimity_with_separate_ledger_and_switch(self):
        variant = regime_floor55.CONSENSUS3_RISK_ID
        control = regime_floor55.CONSENSUS3_ID
        folder = self.root / variant
        gate = "PAPER_CONSENSUS_3_GATE1_ENABLED"
        # Regime Filtered already requires RISK_ON. The frozen pair should
        # agree on complete votes but never share a position or trade history.
        with patch.dict("os.environ", {"PAPER_CONSENSUS_3_GATE0_ENABLED": "1", gate: "1"}):
            self.cycle(sequence=1, quant_score_raw=100, passed=False)
            self.cycle(sequence=2, quant_score_raw=40, whale_score_bonus=25, passed=False)
            self.cycle(sequence=3, score_delta=0, volume_acceleration=3.4, whale_score_bonus=25, passed=False)
            self.calls.clear()
            result = self.cycle(sequence=4)
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            for key in (control, variant):
                path = self.root / key
                obs = self.rows(path / lab.OBS_FILE.name)
                self.assertEqual(["".join(r["vote_" + k] for k in regime_floor55.VOTERS) for r in obs],
                                 ["101", "011", "110", "111"])
                self.assertEqual([r["reason"] for r in self.rows(path / lab.DECISION_FILE.name)],
                                 ["no_eligible_candidate"] * 3 + ["qualified"])
                state = json.loads((path / lab.STATE_FILE.name).read_bytes())
                self.assertEqual(state["spec"], dict(lab.asdict(lab.MODEL_SPECS["strict_baseline"]),
                                                     threshold=3, requires_risk_on=key == variant, score_kind="consensus"))
                self.assertEqual((state["min_votes"], state["require_risk_on"]), (3, key == variant))
                self.assertEqual(set(state["models"]), {key})
                self.assertEqual(state["models"][key]["position"]["size_usdc"], 1.5)
            regime_floor55._book.cache_clear()
            self.cycle(sequence=5, price=.90)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(sell["exit_quote_status"], "EXECUTABLE_JUPITER")
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.18)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.82)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
            before = {p.name: p.read_bytes() for p in folder.iterdir()}
            with patch.dict("os.environ", {gate: "0"}):
                result = self.cycle(sequence=6)
                self.assertNotIn(variant, result)
                self.assertEqual(result[control]["status"], "EVALUATED")
            self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_consensus_risk_three_live_exclusion_missing_ballot_and_quote_failure(self):
        variant = regime_floor55.CONSENSUS3_RISK_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_CONSENSUS_3_GATE1_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(sequence=1, quality={"flags": "GAP"}, passed=False)
            self.cycle(sequence=2, passed=False)
        obs = self.rows(folder / lab.OBS_FILE.name)
        self.assertEqual([r["votes_observed"] for r in obs], ["False", "True"])
        decisions = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([r["reason"] for r in decisions], ["no_eligible_candidate", "no_executable_quote"])
        self.assertEqual(int(decisions[1]["score"]), 3)
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_consensus_three_rejects_each_two_vote_pair_before_unanimous_entry(self):
        variant = regime_floor55.CONSENSUS3_ID
        folder = self.root / variant
        flags = {"PAPER_CONSENSUS_2_GATE0_ENABLED": "1", "PAPER_CONSENSUS_3_GATE0_ENABLED": "1"}
        with patch.dict("os.environ", flags):
            self.cycle(sequence=1, quant_score_raw=100, passed=False)
            self.cycle(sequence=2, quant_score_raw=40, whale_score_bonus=25, passed=False)
            self.cycle(sequence=3, score_delta=0, volume_acceleration=3.4, whale_score_bonus=25, passed=False)
            self.calls.clear()
            result = self.cycle(sequence=4)
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            decisions = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual([r["reason"] for r in decisions], ["no_eligible_candidate"] * 3 + ["qualified"])
            other = self.rows(self.root / regime_floor55.CONSENSUS2_ID / lab.DECISION_FILE.name)
            self.assertEqual([r["reason"] for r in other], ["no_executable_quote"] * 3 + ["qualified"])
            obs = self.rows(folder / lab.OBS_FILE.name)
            self.assertEqual(["".join(r["vote_" + k] for k in regime_floor55.VOTERS) for r in obs],
                             ["101", "011", "110", "111"])
            self.assertEqual([r["regime"] for r in obs], ["RISK_ON", "NEUTRAL", "RISK_ON", "RISK_ON"])
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["spec"], dict(lab.asdict(lab.MODEL_SPECS["strict_baseline"]),
                                                 threshold=3, score_kind="consensus"))
            self.assertEqual((state["min_votes"], state["require_risk_on"]), (3, False))
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["models"][variant]["position"]["size_usdc"], 1.5)
            regime_floor55._book.cache_clear()
            self.cycle(sequence=5, price=.90)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(sell["exit_quote_status"], "EXECUTABLE_JUPITER")
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.18)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.82)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self.cycle(sequence=6))
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_consensus_three_live_exclusion_missing_ballot_and_quote_failure(self):
        variant = regime_floor55.CONSENSUS3_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_CONSENSUS_3_GATE0_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(sequence=1, quality={"flags": "GAP"}, passed=False)
            self.cycle(sequence=2, passed=False)
        obs = self.rows(folder / lab.OBS_FILE.name)
        self.assertEqual([r["votes_observed"] for r in obs], ["False", "True"])
        decisions = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([r["reason"] for r in decisions], ["no_eligible_candidate", "no_executable_quote"])
        self.assertEqual(int(decisions[1]["score"]), 3)
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_consensus_two_votes_without_strict_entry_shared_quote_restart_stop_disable(self):
        variant = regime_floor55.CONSENSUS2_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_CONSENSUS_2_GATE0_ENABLED": "1"}):
            result = self.cycle(quant_score_raw=100, sequence=1)
            self.assertNotIn(variant, result["models"])
            self.assertFalse(result["models"]["strict_baseline"]["position"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["spec"], dict(lab.asdict(lab.MODEL_SPECS["strict_baseline"]),
                                                 threshold=2, score_kind="consensus"))
            self.assertEqual(state["voters"], ["regime_filtered", "whale_luna", "early_breakout"])
            self.assertEqual((state["min_votes"], state["require_risk_on"]), (2, False))
            self.assertEqual(state["models"][variant]["position"]["size_usdc"], 1.5)
            row, = self.rows(folder / lab.OBS_FILE.name)
            self.assertEqual([row["vote_" + k] for k in state["voters"]], ["1", "0", "1"])
            self.assertEqual((row["scan_sequence"], row["score_" + variant]), ("1", "2"))
            regime_floor55._book.cache_clear()
            self.cycle(price=.90, sequence=2)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(sell["exit_quote_status"], "EXECUTABLE_JUPITER")
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.18)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.82)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self.cycle(sequence=3))
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_consensus_two_neutral_votes_and_one_vote_do_not_require_risk_on(self):
        folder = self.root / regime_floor55.CONSENSUS2_ID
        with patch.dict("os.environ", {"PAPER_CONSENSUS_2_GATE0_ENABLED": "1"}):
            self.cycle(quant_score_raw=40, sequence=1, passed=False)
            self.cycle(quant_score_raw=40, sequence=2, whale_score_bonus=25)
        rows = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([(r["action"], int(r["score"]), r["regime"]) for r in rows],
                         [("REJECT", 1, "NEUTRAL"), ("ENTER", 2, "NEUTRAL")])
        row = self.rows(folder / lab.OBS_FILE.name)[1]
        self.assertEqual([row["vote_" + k] for k in regime_floor55.VOTERS], ["0", "1", "1"])

    def test_consensus_two_does_not_pool_votes_across_mints_or_cycles(self):
        variant = regime_floor55.CONSENSUS2_ID
        folder = self.root / variant
        whale = dict(token_address="other", price_usd=1, liquidity=50000, momentum_state="SURGING",
                     buys_5m=100, sells_5m=20, price_5m=6, price_1h=12, quant_score_raw=40,
                     volume_acceleration=1, volume_5m=100000, buy_sell_ratio_5m=1, score_delta=12,
                     whale_score_bonus=25, token_social_bonus=10,
                     ai_confirmation_detail=dict(assessment="POSITIVE", confidence=100))
        with patch.dict("os.environ", {"PAPER_CONSENSUS_2_GATE0_ENABLED": "1"}):
            self.cycle(quant_score_raw=40, sequence=1, peers=[whale], passed=False)
            self.cycle(sequence=2, **dict(whale, token_address=TEST_MINT))
        obs = self.rows(folder / lab.OBS_FILE.name)
        self.assertEqual([[r["vote_" + k] for k in regime_floor55.VOTERS] for r in obs],
                         [["0", "0", "1"], ["0", "1", "0"], ["0", "1", "0"]])
        self.assertEqual([r["reason"] for r in self.rows(folder / lab.DECISION_FILE.name)],
                         ["no_eligible_candidate"] * 2)
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_consensus_two_missing_duplicate_flagged_live_and_failed_quote(self):
        variant = regime_floor55.CONSENSUS2_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_CONSENSUS_2_GATE0_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(sequence=1, price_1h=None, passed=False)
            self.cycle(sequence=2, quality={"flags": "GAP"}, passed=False)
            self.cycle(sequence=3, peers=[dict(token_address=TEST_MINT)], passed=False)
            self.cycle(sequence=4, passed=False)
        obs = self.rows(folder / lab.OBS_FILE.name)
        self.assertEqual([x["votes_observed"] for x in obs], ["False"] * 4 + ["True"])
        self.assertTrue(all(x["vote_" + k] == "" for x in obs[:4] for k in regime_floor55.VOTERS))
        decisions = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([r["reason"] for r in decisions], ["no_eligible_candidate"] * 3 + ["no_executable_quote"])
        self.assertEqual(int(decisions[-1]["score"]), 3)
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_early_confirm_two_signals_at_floor_shared_quote_reload_stop_and_disable(self):
        variant = regime_floor55.EARLY_CONFIRM_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_CONFIRM2_ENABLED": "1"}):
            self._early_cycle(delta=28, roundtrip=98, sequence=1)
            self.calls.clear()
            result = self._early_cycle(delta=28, roundtrip=99, sequence=2)
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["early_breakout"]))
            self.assertEqual(state["confirmations"], 2)
            self.assertEqual(state["models"][variant]["position"]["size_usdc"], .60)
            decisions = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual([(float(r["score"]), r["action"]) for r in decisions],
                             [(62, "REJECT"), (62, "ENTER")])
            regime_floor55._book.cache_clear()
            self._early_cycle(price=.90, sequence=3)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.06)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.94)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self._early_cycle(sequence=4))
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_early_confirm_reset_mint_gap_repeat_quality_duplicate_and_restart(self):
        folder = self.root / regime_floor55.EARLY_CONFIRM_ID
        with patch.dict("os.environ", {"PAPER_EARLY_CONFIRM2_ENABLED": "1"}):
            self.cycle(passed=False, sequence=1)
            self.cycle(passed=False, sequence=2, token_address="different")
            self.cycle(passed=False, sequence=3)
            self.cycle(passed=False, sequence=5)
            self.cycle(passed=False, sequence=5)
            self.cycle(passed=False, sequence=6)
            self.cycle(passed=False, sequence=7, quality={"flags": "GAP"})
            self.cycle(passed=False, sequence=8)
            self.cycle(passed=False, sequence=9, peers=[dict(token_address=TEST_MINT)])
            self.cycle(passed=False, sequence=10)
            regime_floor55._book.cache_clear()
            self.cycle(passed=False, sequence=11)
            self.cycle(passed=False, sequence=12)
            self.cycle(passed=False, sequence=13, liquidity=19999)
            self.cycle(passed=False, sequence=14)
            self.cycle(passed=False)
        obs = self.rows(folder / lab.OBS_FILE.name)
        self.assertEqual([int(r["confirmations"]) for r in obs],
                         [1, 1, 1, 1, 0, 1, 0, 1, 0, 0, 1, 1, 2, 0, 1, 0])
        rows = self.rows(folder / lab.EQUITY_FILE.name)
        self.assertEqual([r["scan_sequence"] for r in rows if r["confirmed_mints"] == "1"], ["12"])
        self.assertEqual(self.rows(folder / lab.DECISION_FILE.name)[11]["reason"], "no_executable_quote")
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_early_confirm_no_live_or_reuse_of_previous_quote_when_parent_occupied(self):
        variant = regime_floor55.EARLY_CONFIRM_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_CONFIRM2_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, sequence=1, passed=False))
            self.assertFalse(folder.exists())
            result = self.cycle(sequence=1)
            self.assertTrue(result["models"]["early_breakout"]["position"])
            self.calls.clear()
            self.cycle(sequence=2)
            self.assertNotIn(("entry", TEST_MINT, .75), self.calls)
        self.assertEqual([r["reason"] for r in self.rows(folder / lab.DECISION_FILE.name)],
                         ["no_eligible_candidate", "no_executable_quote"])
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_early62_matches_parent_below_and_at_floor_with_independent_state(self):
        variant = "dec13.early_breakout.score_floor.1"
        folder = self.root / variant
        flags = {f"PAPER_EARLY_FLOOR{floor}_ENABLED": "1" for floor in (62, 68, 74)}
        with patch.dict("os.environ", flags):
            self._early_cycle(delta=27)
            self.calls.clear()
            result = self._early_cycle(delta=28)
        parent = [r for r in self.rows(lab.DECISION_FILE) if r["model"] == "early_breakout"]
        other = self.rows(folder / lab.DECISION_FILE.name)
        fields = ("token_address", "score", "threshold", "action", "reason", "roundtrip_pct")
        self.assertEqual([[r[k] for k in fields] for r in parent], [[r[k] for k in fields] for r in other])
        self.assertEqual([r["action"] for r in other], ["REJECT", "ENTER"])
        self.assertTrue(float(other[0]["score"]) < 62)
        self.assertEqual(float(other[1]["score"]), 62)
        self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
        self.assertNotIn(variant, result["models"])
        state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
        self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["early_breakout"]))
        self.assertEqual(set(state["models"]), {variant})
        for higher in (regime_floor55.EARLY68_ID, regime_floor55.EARLY74_ID):
            self.assertFalse((self.root / higher / lab.TRADE_FILE.name).exists())
            self.assertEqual(self.rows(self.root / higher / lab.DECISION_FILE.name)[-1]["action"], "REJECT")

    def test_early62_exact_floor_sized_quote_isolated_stop_reload_and_disable(self):
        self._check_early_entry(1, 62, 28)

    def test_early62_does_not_borrow_normal_quote_or_bypass_parent_cost_floor(self):
        self._check_early_cost(1, 62, 28)

    @staticmethod
    def _early_peers(count, move=1):
        return [dict(token_address=f"peer-{i}", price_usd=1, liquidity=20000,
                     price_5m=move, quant_score_raw=45,
                     momentum_state="SURGING" if i == 0 else "COOLING")
                for i in range(count)]

    def test_early_risk_rejects_neutral_and_off_while_controls_enter(self):
        variant = "dec13.early_breakout.risk_on_only.1"
        flags = {f"PAPER_EARLY_FLOOR{floor}_ENABLED": "1" for floor in (62, 68, 74)}
        flags["PAPER_EARLY_RISK_ON_ENABLED"] = "1"
        with patch.dict("os.environ", flags):
            result = self._early_cycle(delta=56, peers=self._early_peers(25))
            for model in regime_floor55.EARLY_FLOORS:
                row, = self.rows(self.root / model / lab.DECISION_FILE.name)
                self.assertEqual(row["action"], "ENTER")
            self.assertTrue(result["models"]["early_breakout"]["position"])
            self._early_cycle(delta=56, peers=self._early_peers(24, 0))
            self._early_cycle(delta=56, peers=self._early_peers(24, -3))
        rows = self.rows(self.root / variant / lab.DECISION_FILE.name)
        self.assertEqual([r["regime"] for r in rows], ["NEUTRAL", "NEUTRAL", "RISK_OFF"])
        self.assertTrue(all(r["action"] == "REJECT" and float(r["score"]) == 74 for r in rows))
        self.assertFalse((self.root / variant / lab.TRADE_FILE.name).exists())

    def test_early_risk_boundary_entry_restart_off_stop_and_disable(self):
        variant = "dec13.early_breakout.risk_on_only.1"
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_RISK_ON_ENABLED": "1"}):
            result = self._early_cycle(delta=28, roundtrip=99, peers=self._early_peers(24))
            self.assertEqual(result["regime"]["breadth"], .08)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            parent = lab.MODEL_SPECS["early_breakout"]
            self.assertFalse(parent.requires_risk_on)
            self.assertEqual(state["spec"], dict(lab.asdict(parent), requires_risk_on=True))
            self.assertEqual(set(state["models"]), {variant})
            pos = state["models"][variant]["position"]
            self.assertEqual((pos["size_usdc"], pos["entry_token_raw"]), (.60, 60))
            row, = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual((row["regime"], float(row["score"]), row["action"]), ("RISK_ON", 62, "ENTER"))
            regime_floor55._book.cache_clear()
            self.assertEqual(self._early_cycle(price=.90)["regime"]["name"], "RISK_OFF")
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.06)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.94)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self._early_cycle())
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_early_risk_skips_live_mode(self):
        variant = regime_floor55.EARLY_RISK_ON_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_RISK_ON_ENABLED": "1"}):
            self.assertNotIn(variant, self._early_cycle(live=True))
            self.assertFalse(folder.exists())

    def test_early_risk_keeps_cost_floor(self):
        variant = regime_floor55.EARLY_RISK_ON_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_RISK_ON_ENABLED": "1"}):
            self._early_cycle(roundtrip=98.99)
        self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
        row, = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual((row["action"], row["reason"]), ("REJECT", "roundtrip_below_model_floor"))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_early_stop6_separate_boundaries_reload_and_disable(self):
        variant = "dec13.early_breakout.stop_loss_pct.3"
        folder = self.root / variant
        flags = {"PAPER_EARLY_STOP5_ENABLED": "1", "PAPER_EARLY_STOP6_ENABLED": "1"}
        with patch.dict("os.environ", flags):
            result = self._early_cycle(roundtrip=99)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
            parent = lab.MODEL_SPECS["early_breakout"]
            self.assertEqual(parent.stop_pct, -4)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["spec"], dict(lab.asdict(parent), stop_pct=-6))
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["models"][variant]["position"]["entry_token_raw"], 60)
            self._early_cycle(price=.96)
            self._early_cycle(price=.95)
            parent_sell = [r for r in self.rows(lab.TRADE_FILE) if r["model"] == "early_breakout"][-1]
            _, five = self.rows(self.root / regime_floor55.EARLY_STOP5_ID / lab.TRADE_FILE.name)
            self.assertEqual((parent_sell["reason"], five["reason"]), ("STOP", "STOP"))
            self.assertEqual((float(parent_sell["exit_price"]), float(five["exit_price"])), (.96, .95))
            self._early_cycle(price=.9401)
            self.assertEqual(self.rows(folder / lab.DECISION_FILE.name)[-1]["action"], "HOLD")
            self.assertEqual(len(self.rows(folder / lab.TRADE_FILE.name)), 1)
            regime_floor55._book.cache_clear()
            self.calls.clear()
            self._early_cycle(price=.94)
            self.assertNotIn(("exit", EARLY_MINT, 60), self.calls)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual((sell["exit_quote_status"], sell["exit_value_usdc"]), ("MARK_FALLBACK", ""))
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.042)
            self.assertAlmostEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.958)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
            before = {p.name: p.read_bytes() for p in folder.iterdir()}
            with patch.dict("os.environ", {"PAPER_EARLY_STOP6_ENABLED": "0"}):
                result = self._early_cycle()
                self.assertNotIn(variant, result)
                self.assertEqual(result[regime_floor55.EARLY_STOP5_ID]["status"], "EVALUATED")
            self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_early_stop6_keeps_momentum_exit_before_stop(self):
        variant = regime_floor55.EARLY_STOP6_ID
        book = regime_floor55._book(self.root / variant)
        start = datetime(2026, 12, 19, 10)
        with patch.dict("os.environ", {"PAPER_EARLY_STOP6_ENABLED": "1"}), patch.object(
                lab, "datetime", wraps=datetime) as parent_clock, patch.object(book, "datetime", wraps=datetime) as clock:
            parent_clock.now.return_value = clock.now.return_value = start
            self._early_cycle()
            parent_clock.now.return_value = clock.now.return_value = start + timedelta(minutes=3)
            self._early_cycle(price=.95)
        _, sell = self.rows(self.root / variant / lab.TRADE_FILE.name)
        self.assertEqual((sell["reason"], sell["exit_quote_status"]), ("FAILED_MOMENTUM", "EXECUTABLE_JUPITER"))
        self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.03)

    def test_early_stop6_excludes_live(self):
        variant = regime_floor55.EARLY_STOP6_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_STOP6_ENABLED": "1"}):
            self.assertNotIn(variant, self._early_cycle(live=True))
            self.assertFalse(folder.exists())

    def test_early_stop6_gap_keeps_shared_proceeds(self):
        variant = regime_floor55.EARLY_STOP6_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_STOP6_ENABLED": "1"}):
            self._early_cycle()
            self._early_cycle(price=.90)
        self.assertEqual(self.calls.count(("exit", EARLY_MINT, 60)), 1)
        _, sell = self.rows(folder / lab.TRADE_FILE.name)
        self.assertEqual((sell["reason"], sell["exit_quote_status"]), ("STOP", "EXECUTABLE_JUPITER"))
        self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.06)

    def test_early_stop5_diverges_from_parent_reloads_and_labels_unmatched_exit(self):
        variant = "dec13.early_breakout.stop_loss_pct.2"
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_STOP5_ENABLED": "1"}):
            result = self._early_cycle(roundtrip=99)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
            parent = lab.MODEL_SPECS["early_breakout"]
            self.assertEqual(parent.stop_pct, -4)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["spec"], dict(lab.asdict(parent), stop_pct=-5))
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["models"][variant]["position"]["entry_token_raw"], 60)
            self._early_cycle(price=.96)
            parent_sell = [r for r in self.rows(lab.TRADE_FILE) if r["model"] == "early_breakout"][-1]
            self.assertEqual((parent_sell["reason"], parent_sell["exit_quote_status"]), ("STOP", "EXECUTABLE_JUPITER"))
            self.assertEqual(self.rows(folder / lab.DECISION_FILE.name)[-1]["action"], "HOLD")
            self._early_cycle(price=.9501)
            self.assertEqual(len(self.rows(folder / lab.TRADE_FILE.name)), 1)
            regime_floor55._book.cache_clear()
            self.calls.clear()
            self._early_cycle(price=.95)
            self.assertNotIn(("exit", EARLY_MINT, 60), self.calls)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual((sell["exit_quote_status"], sell["exit_value_usdc"]), ("MARK_FALLBACK", ""))
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.036)
            self.assertAlmostEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.964)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self._early_cycle())
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_early_stop5_excludes_live(self):
        variant = regime_floor55.EARLY_STOP5_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_STOP5_ENABLED": "1"}):
            self.assertNotIn(variant, self._early_cycle(live=True))
            self.assertFalse(folder.exists())

    def test_early_stop5_gap_keeps_shared_proceeds(self):
        variant = regime_floor55.EARLY_STOP5_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_STOP5_ENABLED": "1"}):
            self._early_cycle()
            self._early_cycle(price=.90)
        self.assertEqual(self.calls.count(("exit", EARLY_MINT, 60)), 1)
        _, sell = self.rows(folder / lab.TRADE_FILE.name)
        self.assertEqual((sell["reason"], sell["exit_quote_status"]), ("STOP", "EXECUTABLE_JUPITER"))
        self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.06)

    def test_early_stop5_keeps_failed_momentum_exit(self):
        variant = regime_floor55.EARLY_STOP5_ID
        book = regime_floor55._book(self.root / variant)
        start = datetime(2026, 12, 19, 10)
        with patch.dict("os.environ", {"PAPER_EARLY_STOP5_ENABLED": "1"}), patch.object(
                lab, "datetime", wraps=datetime) as parent_clock, patch.object(book, "datetime", wraps=datetime) as clock:
            parent_clock.now.return_value = clock.now.return_value = start
            self._early_cycle()
            parent_clock.now.return_value = clock.now.return_value = start + timedelta(minutes=3)
            self._early_cycle(price=.975)
        _, sell = self.rows(self.root / variant / lab.TRADE_FILE.name)
        self.assertEqual((sell["reason"], sell["exit_quote_status"]), ("FAILED_MOMENTUM", "EXECUTABLE_JUPITER"))

    def test_early_stop4_holds_above_boundary_then_stops_after_reload(self):
        variant = "dec13.early_breakout.stop_loss_pct.1"
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_EARLY_STOP4_ENABLED": "1"}):
            result = self._early_cycle(delta=28, roundtrip=99)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
            parent = lab.MODEL_SPECS["early_breakout"]
            self.assertEqual(parent.stop_pct, -4)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["spec"], lab.asdict(parent))
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["models"][variant]["position"]["entry_token_raw"], 60)
            self._early_cycle(price=.9601)
            self.assertEqual(self.rows(folder / lab.DECISION_FILE.name)[-1]["action"], "HOLD")
            self.assertEqual(len(self.rows(folder / lab.TRADE_FILE.name)), 1)
            regime_floor55._book.cache_clear()
            self._early_cycle(price=.96)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(sell["exit_quote_status"], "EXECUTABLE_JUPITER")
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.024)
            self.assertAlmostEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.976)
            parent_sell = [r for r in self.rows(lab.TRADE_FILE) if r["model"] == "early_breakout"][-1]
            for key in ("reason", "exit_quote_status", "realized_pnl_usd"):
                self.assertEqual(parent_sell[key], sell[key])
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self._early_cycle())
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_early_stop4_gap_keeps_actual_simulated_proceeds(self):
        variant = regime_floor55.EARLY_STOP4_ID
        with patch.dict("os.environ", {"PAPER_EARLY_STOP4_ENABLED": "1"}):
            self._early_cycle()
            self._early_cycle(price=.90)
        _, sell = self.rows(self.root / variant / lab.TRADE_FILE.name)
        self.assertEqual((sell["reason"], sell["exit_quote_status"]), ("STOP", "EXECUTABLE_JUPITER"))
        self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.06)

    def test_early_stop4_skips_live_mode(self):
        with patch.dict("os.environ", {"PAPER_EARLY_STOP4_ENABLED": "1"}):
            self.assertNotIn(regime_floor55.EARLY_STOP4_ID, self._early_cycle(live=True))
        self.assertFalse((self.root / regime_floor55.EARLY_STOP4_ID).exists())

    def _early_hold_cycle(self, at, price=1, variant=regime_floor55.EARLY_HOLD30_ID):
        book = regime_floor55._book(self.root / variant)
        with patch.object(lab, "datetime", wraps=datetime) as parent_clock, patch.object(
                book, "datetime", wraps=datetime) as clock:
            parent_clock.now.return_value = clock.now.return_value = at
            return self._early_cycle(price=price)

    def test_early_hold45_outlasts_parent_then_expires_after_reload(self):
        self._check_extended_hold("dec13.early_breakout.max_hold_minutes.2", 45)

    def test_early_hold60_outlasts_parent_then_expires_after_reload(self):
        self._check_extended_hold("dec13.early_breakout.max_hold_minutes.3", 60)

    def _check_extended_hold(self, variant, minutes):
        folder = self.root / variant
        start = datetime(2026, 12, 19, 10)
        with patch.dict("os.environ", {f"PAPER_EARLY_HOLD{minutes}_ENABLED": "1"}):
            result = self._early_hold_cycle(start, variant=variant)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            parent = lab.MODEL_SPECS["early_breakout"]
            self.assertEqual((parent.max_hold_minutes, parent.stop_pct), (30, -4))
            self.assertEqual(state["spec"], dict(lab.asdict(parent), max_hold_minutes=minutes))
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["models"][variant]["position"]["entry_token_raw"], 60)
            self._early_hold_cycle(start + timedelta(minutes=30), price=1.01, variant=variant)
            parent_sell = [r for r in self.rows(lab.TRADE_FILE) if r["model"] == "early_breakout"][-1]
            self.assertEqual((parent_sell["reason"], parent_sell["exit_quote_status"]), ("MAX_HOLD", "EXECUTABLE_JUPITER"))
            self.assertEqual(self.rows(folder / lab.DECISION_FILE.name)[-1]["action"], "HOLD")
            if minutes == 60:
                self._early_hold_cycle(start + timedelta(minutes=45), variant=variant)
                self.assertEqual(self.rows(folder / lab.DECISION_FILE.name)[-1]["action"], "HOLD")
            expiry = start + timedelta(minutes=minutes)
            self._early_hold_cycle(expiry - timedelta(seconds=1), variant=variant)
            self.assertEqual(len(self.rows(folder / lab.TRADE_FILE.name)), 1)
            regime_floor55._book.cache_clear()
            self.calls.clear()
            self._early_hold_cycle(expiry, price=1.02, variant=variant)
            self.assertNotIn(("exit", EARLY_MINT, 60), self.calls)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "MAX_HOLD"))
            self.assertEqual(datetime.fromisoformat(sell["timestamp"]), expiry)
            self.assertEqual((sell["exit_quote_status"], sell["exit_value_usdc"]), ("MARK_FALLBACK", ""))
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), .0096)
            self.assertAlmostEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 15.0096)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self._early_hold_cycle(expiry + timedelta(minutes=1), variant=variant))
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_early_hold45_keeps_confirmed_decay_exit_before_expiry(self):
        self._check_hold_keeps_confirmed_decay_exit_before_expiry(regime_floor55.EARLY_HOLD45_ID, 45)

    def test_early_hold60_keeps_confirmed_decay_exit_before_expiry(self):
        self._check_hold_keeps_confirmed_decay_exit_before_expiry(regime_floor55.EARLY_HOLD60_ID, 60)

    def _check_hold_keeps_confirmed_decay_exit_before_expiry(self, variant, minutes):
        start = datetime(2026, 12, 19, 10)
        with patch.dict("os.environ", {f"PAPER_EARLY_HOLD{minutes}_ENABLED": "1"}):
            self._early_hold_cycle(start, variant=variant)
            for minute in (30, 35):
                self._early_hold_cycle(start + timedelta(minutes=minute), price=1.01, variant=variant)
        _, sell = self.rows(self.root / variant / lab.TRADE_FILE.name)
        self.assertEqual(sell["reason"], "MOMENTUM_DECAY:not_surging")
        self.assertEqual(datetime.fromisoformat(sell["timestamp"]), start + timedelta(minutes=35))

    def test_early_hold45_stop_takes_priority_at_expiry(self):
        self._check_hold_stop_takes_priority_at_expiry(regime_floor55.EARLY_HOLD45_ID, 45)

    def test_early_hold60_stop_takes_priority_at_expiry(self):
        self._check_hold_stop_takes_priority_at_expiry(regime_floor55.EARLY_HOLD60_ID, 60)

    def _check_hold_stop_takes_priority_at_expiry(self, variant, minutes):
        start = datetime(2026, 12, 19, 10)
        with patch.dict("os.environ", {f"PAPER_EARLY_HOLD{minutes}_ENABLED": "1"}):
            self._early_hold_cycle(start, variant=variant)
            self._early_hold_cycle(start + timedelta(minutes=minutes), price=.96, variant=variant)
        _, sell = self.rows(self.root / variant / lab.TRADE_FILE.name)
        self.assertEqual((sell["reason"], sell["exit_quote_status"]), ("STOP", "EXECUTABLE_JUPITER"))
        self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.024)

    def test_early_hold45_skips_live_mode(self):
        self._check_hold_skips_live_mode(regime_floor55.EARLY_HOLD45_ID, 45)

    def test_early_hold60_skips_live_mode(self):
        self._check_hold_skips_live_mode(regime_floor55.EARLY_HOLD60_ID, 60)

    def _check_hold_skips_live_mode(self, variant, minutes):
        with patch.dict("os.environ", {f"PAPER_EARLY_HOLD{minutes}_ENABLED": "1"}):
            self.assertNotIn(variant, self._early_cycle(live=True))
        self.assertFalse((self.root / variant).exists())

    def test_early_hold30_exact_boundary_after_reload_and_disable(self):
        variant = "dec13.early_breakout.max_hold_minutes.1"
        folder = self.root / variant
        start = datetime(2026, 12, 19, 10)
        with patch.dict("os.environ", {"PAPER_EARLY_HOLD30_ENABLED": "1"}):
            result = self._early_hold_cycle(start)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["early_breakout"]))
            self.assertEqual(state["spec"]["max_hold_minutes"], 30)
            self.assertEqual(state["models"][variant]["position"]["entry_time"], start.isoformat())
            self._early_hold_cycle(start + timedelta(minutes=29, seconds=59))
            self.assertEqual(self.rows(folder / lab.DECISION_FILE.name)[-1]["action"], "HOLD")
            self.assertEqual(len(self.rows(folder / lab.TRADE_FILE.name)), 1)
            regime_floor55._book.cache_clear()
            self._early_hold_cycle(start + timedelta(minutes=30), price=1.01)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "MAX_HOLD"))
            self.assertEqual(sell["exit_quote_status"], "EXECUTABLE_JUPITER")
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), .006)
            self.assertAlmostEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 15.006)
            parent_sell = [r for r in self.rows(lab.TRADE_FILE) if r["model"] == "early_breakout"][-1]
            for key in ("timestamp", "reason", "exit_quote_status", "realized_pnl_usd"):
                self.assertEqual(parent_sell[key], sell[key])
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self._early_hold_cycle(start + timedelta(minutes=31)))
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_early_hold30_stop_takes_priority_at_expiry(self):
        start = datetime(2026, 12, 19, 10)
        with patch.dict("os.environ", {"PAPER_EARLY_HOLD30_ENABLED": "1"}):
            self._early_hold_cycle(start)
            self._early_hold_cycle(start + timedelta(minutes=30), price=.96)
        _, sell = self.rows(self.root / regime_floor55.EARLY_HOLD30_ID / lab.TRADE_FILE.name)
        self.assertEqual(sell["reason"], "STOP")
        self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.024)

    def test_early_hold30_skips_live_mode(self):
        with patch.dict("os.environ", {"PAPER_EARLY_HOLD30_ENABLED": "1"}):
            self.assertNotIn(regime_floor55.EARLY_HOLD30_ID, self._early_cycle(live=True))
        self.assertFalse((self.root / regime_floor55.EARLY_HOLD30_ID).exists())

    def test_whale_weights1_matches_parent_formula_before_reweighting(self):
        spec = lab.MODEL_SPECS["whale_luna"]
        base = dict(quant_score_raw=120, score_delta=60, volume_acceleration=4,
                    buy_sell_ratio_5m=2.5, buys_5m=80, volume_5m=100000, price_5m=6)
        cases = [
            (base, 50),
            (dict(base, whale_score_bonus=15, birdeye_smart_bonus=12), 85),
            (dict(base, ai_confirmation_detail=dict(assessment="POSITIVE", confidence=80)), 58),
            (dict(base, ai_confirmation_detail=dict(assessment="NEGATIVE", confidence=100)), 50),
            (dict(base, token_social_bonus=10), 55),
            # Zero balanced input minus 18 + 12 + 12 + 15 + 15 in penalties.
            (dict(score_delta=-90, price_5m=30, price_1h=110, whale_score_bonus=25,
                  ai_confirmation_detail=dict(assessment="POSITIVE", confidence=100)), 9),
            (dict(score_delta=-90, price_5m=30, price_1h=110), 0),
        ]
        for candidate, expected in cases:
            with self.subTest(expected=expected):
                self.assertAlmostEqual(regime_floor55._whale_score(candidate, (60, 18, 14, 8)),
                                       lab._model_score(candidate, spec, {}))
                self.assertAlmostEqual(regime_floor55._whale_score(
                    candidate, regime_floor55.WHALE_WEIGHTS[regime_floor55.WHALE1_ID]), expected)

    def test_whale_weights1_exact_floor_independent_entry_restart_stop_disable(self):
        self._check_whale_entry(1, [50, 35, 10, 5], 45.6, quant_score_raw=104,
                                score_delta=0, whale_score_bonus=25)

    def test_whale_weights2_exact_floor_independent_entry_restart_stop_disable(self):
        self._check_whale_entry(2, [50, 15, 30, 5], 47.6, quant_score_raw=120, score_delta=18,
                                ai_confirmation_detail=dict(assessment="POSITIVE", confidence=100))

    def test_whale_weights3_exact_floor_independent_entry_restart_stop_disable(self):
        self._check_whale_entry(3, [70, 22, 0, 8], 50, quant_score_raw=80, score_delta=0,
                                whale_score_bonus=25, token_social_bonus=10)

    def test_whale_weights3_ignores_ai_without_changing_other_books(self):
        flags = {f"PAPER_WHALE_WEIGHTS{i}_ENABLED": "1" for i in (1, 2, 3)}
        with patch.dict("os.environ", flags):
            for confidence in (0, 100):
                self.cycle(quant_score_raw=120, score_delta=18, volume_5m=100000,
                           volume_acceleration=1, buy_sell_ratio_5m=1, passed=False,
                           ai_confirmation_detail=dict(assessment="POSITIVE", confidence=confidence))
        for i, scores in enumerate(([28, 38], [28, 58], [39.2, 39.2]), start=1):
            folder = self.root / f"dec13.whale_luna.weights_pct.{i}"
            rows = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual([float(r["score"]) for r in rows], scores)
            self.assertFalse((folder / lab.TRADE_FILE.name).exists())
        parent = [r for r in self.rows(lab.DECISION_FILE) if r["model"] == "whale_luna"]
        self.assertEqual([float(r["score"]) for r in parent], [33.6, 47.6])

    def test_whale_weights3_skips_live_and_failed_quotes(self):
        variant = regime_floor55.WHALE3_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_WHALE_WEIGHTS3_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(whale_score_bonus=25, passed=False)
        row, = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual((row["action"], row["reason"]), ("REJECT", "no_executable_quote"))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_whale_weights4_exact_floor_independent_entry_restart_stop_disable(self):
        self._check_whale_entry(4, [60, 25, 15, 0], 50.8, quant_score_raw=120, score_delta=0,
                                whale_score_bonus=25, ai_confirmation_detail=dict(
                                    assessment="POSITIVE", confidence=20))

    def test_whale_weights4_ignores_social_without_changing_other_books(self):
        flags = {f"PAPER_WHALE_WEIGHTS{i}_ENABLED": "1" for i in (1, 2, 3, 4)}
        with patch.dict("os.environ", flags):
            for bonus in (0, 10):
                self.cycle(quant_score_raw=120, score_delta=18, volume_5m=100000,
                           volume_acceleration=1, buy_sell_ratio_5m=1, passed=False,
                           token_social_bonus=bonus)
        expected = ([28, 33], [28, 33], [39.2, 47.2], [33.6, 33.6])
        for i, scores in enumerate(expected, start=1):
            folder = self.root / f"dec13.whale_luna.weights_pct.{i}"
            rows = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual([float(r["score"]) for r in rows], scores)
            self.assertFalse((folder / lab.TRADE_FILE.name).exists())
        parent = [r for r in self.rows(lab.DECISION_FILE) if r["model"] == "whale_luna"]
        self.assertEqual([float(r["score"]) for r in parent], [33.6, 41.6])

    def test_whale_weights4_skips_live_and_failed_quotes(self):
        variant = regime_floor55.WHALE4_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_WHALE_WEIGHTS4_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(whale_score_bonus=25, passed=False)
        row, = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual((row["action"], row["reason"]), ("REJECT", "no_executable_quote"))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_whale_omit_quant_exact_floor_independent_entry_restart_stop_disable(self):
        self._check_whale_entry(1, [0, 45, 35, 20], 53.2, omitted="quant", quant_score_raw=120,
                                score_delta=0, whale_score_bonus=25, token_social_bonus=3,
                                ai_confirmation_detail=dict(assessment="POSITIVE", confidence=20))

    def test_whale_omit_quant_removes_full_balanced_signal_and_keeps_safety(self):
        variant = regime_floor55.WHALE_OMIT_QUANT_ID
        folder = self.root / variant
        flags = {"PAPER_WHALE_WEIGHTS1_ENABLED": "1", "PAPER_WHALE_OMIT_QUANT_ENABLED": "1"}
        with patch.dict("os.environ", flags):
            for quant, delta in ((0, -90), (120, 60)):
                self.cycle(quant_score_raw=quant, score_delta=delta, whale_score_bonus=10,
                           birdeye_smart_bonus=5, token_social_bonus=5, passed=False)
            self.cycle(whale_score_bonus=25, token_social_bonus=10, liquidity=19999)
        rows = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([float(r["score"]) for r in rows], [37, 37, 65])
        self.assertTrue(all(r["reason"] == "no_eligible_candidate" for r in rows))
        first = self.root / regime_floor55.WHALE1_ID
        other = self.rows(first / lab.DECISION_FILE.name)
        self.assertNotEqual(other[0]["score"], other[1]["score"])
        self.assertNotIn("omit_and_renormalize", json.loads((first / lab.STATE_FILE.name).read_bytes()))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_whale_omit_quant_live_exclusion_and_failed_quote(self):
        variant = regime_floor55.WHALE_OMIT_QUANT_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_WHALE_OMIT_QUANT_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(whale_score_bonus=25, token_social_bonus=10, passed=False)
        row, = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual((row["action"], row["reason"]), ("REJECT", "no_executable_quote"))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_whale_omit_whale_exact_floor_independent_entry_restart_stop_disable(self):
        self._check_whale_entry(2, [6000 / 82, 0, 1400 / 82, 800 / 82], 47.56, omitted="whale",
                                quant_score_raw=120, score_delta=0, token_social_bonus=4.45,
                                ai_confirmation_detail=dict(assessment="POSITIVE", confidence=100))

    def test_whale_omit_whale_ignores_both_bonuses_independently(self):
        variant = regime_floor55.WHALE_OMIT_WHALE_ID
        folder = self.root / variant
        flags = {"PAPER_WHALE_OMIT_QUANT_ENABLED": "1", "PAPER_WHALE_OMIT_WHALE_ENABLED": "1"}
        with patch.dict("os.environ", flags):
            for whale, smart in ((0, 0), (10, 0), (0, 15)):
                self.cycle(quant_score_raw=120, score_delta=0, volume_acceleration=1,
                           buy_sell_ratio_5m=1, volume_5m=100000, token_social_bonus=3.5,
                           ai_confirmation_detail=dict(assessment="POSITIVE", confidence=50),
                           whale_score_bonus=whale, birdeye_smart_bonus=smart, passed=False)
        rows = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([float(r["score"]) for r in rows], [round(39.8 / .82, 6)] * 3)
        self.assertTrue(all(r["reason"] == "no_eligible_candidate" for r in rows))
        other = self.rows(self.root / regime_floor55.WHALE_OMIT_QUANT_ID / lab.DECISION_FILE.name)
        self.assertEqual([float(r["score"]) for r in other], [24.5, 42.5, 51.5])
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_whale_omit_whale_live_exclusion_liquidity_and_failed_quote(self):
        self._check_whale_rejections(regime_floor55.WHALE_OMIT_WHALE_ID, "PAPER_WHALE_OMIT_WHALE_ENABLED")

    def test_whale_omit_ai_exact_floor_independent_entry_restart_stop_disable(self):
        self._check_whale_entry(3, [6000 / 86, 1800 / 86, 0, 800 / 86], 49.88, omitted="ai",
                                quant_score_raw=120, score_delta=0, whale_score_bonus=25,
                                token_social_bonus=2.35)

    def test_whale_omit_ai_ignores_assessment_and_confidence(self):
        variant = regime_floor55.WHALE_OMIT_AI_ID
        folder = self.root / variant
        flags = {"PAPER_WHALE_OMIT_QUANT_ENABLED": "1", "PAPER_WHALE_OMIT_AI_ENABLED": "1"}
        with patch.dict("os.environ", flags):
            for assessment, confidence in (("NEGATIVE", 100), ("POSITIVE", 50), ("POSITIVE", 100)):
                self.cycle(quant_score_raw=120, score_delta=0, volume_acceleration=1,
                           buy_sell_ratio_5m=1, volume_5m=100000, token_social_bonus=5,
                           ai_confirmation_detail=dict(assessment=assessment, confidence=confidence),
                           whale_score_bonus=10, passed=False)
        rows = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([float(r["score"]) for r in rows], [round(41.2 / .86, 6)] * 3)
        self.assertTrue(all(r["reason"] == "no_eligible_candidate" for r in rows))
        other = self.rows(self.root / regime_floor55.WHALE_OMIT_QUANT_ID / lab.DECISION_FILE.name)
        self.assertEqual([float(r["score"]) for r in other], [28, 45.5, 63])
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_whale_omit_ai_live_exclusion_liquidity_and_failed_quote(self):
        self._check_whale_rejections(regime_floor55.WHALE_OMIT_AI_ID, "PAPER_WHALE_OMIT_AI_ENABLED")

    def test_whale_omit_social_exact_floor_independent_entry_restart_stop_disable(self):
        self._check_whale_entry(4, [6000 / 92, 1800 / 92, 1400 / 92, 0], 53.36, omitted="social",
                                quant_score_raw=120, score_delta=0, whale_score_bonus=13,
                                ai_confirmation_detail=dict(assessment="POSITIVE", confidence=100))

    def test_whale_omit_social_renormalizes_differently_from_weights4(self):
        variant = regime_floor55.WHALE_OMIT_SOCIAL_ID
        folder = self.root / variant
        flags = {"PAPER_WHALE_OMIT_SOCIAL_ENABLED": "1", "PAPER_WHALE_OMIT_QUANT_ENABLED": "1",
                 "PAPER_WHALE_WEIGHTS4_ENABLED": "1"}
        with patch.dict("os.environ", flags):
            for social in (0, 5, 10):
                self.cycle(quant_score_raw=120, score_delta=0, volume_acceleration=1,
                           buy_sell_ratio_5m=1, volume_5m=100000, token_social_bonus=social,
                           ai_confirmation_detail=dict(assessment="POSITIVE", confidence=50),
                           whale_score_bonus=10, passed=False)
        rows = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual([float(r["score"]) for r in rows], [round(44.2 / .92, 6)] * 3)
        self.assertTrue(all(r["reason"] == "no_eligible_candidate" for r in rows))
        fourth = self.rows(self.root / regime_floor55.WHALE4_ID / lab.DECISION_FILE.name)
        self.assertEqual([float(r["score"]) for r in fourth], [47.5] * 3)
        other = self.rows(self.root / regime_floor55.WHALE_OMIT_QUANT_ID / lab.DECISION_FILE.name)
        self.assertEqual([float(r["score"]) for r in other], [35.5, 45.5, 55.5])
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_whale_omit_social_live_exclusion_liquidity_and_failed_quote(self):
        self._check_whale_rejections(regime_floor55.WHALE_OMIT_SOCIAL_ID, "PAPER_WHALE_OMIT_SOCIAL_ENABLED")

    def _check_whale_rejections(self, variant, flag):
        folder = self.root / variant
        with patch.dict("os.environ", {flag: "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(liquidity=19999)
            self.cycle(passed=False)
        rows = self.rows(folder / lab.DECISION_FILE.name)
        self.assertTrue(all(float(r["score"]) > 58 and r["action"] == "REJECT" for r in rows))
        self.assertEqual([r["reason"] for r in rows], ["no_eligible_candidate", "no_executable_quote"])
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def _check_whale_entry(self, index, weights, parent_score, omitted=None, **signals):
        family = "omit_and_renormalize" if omitted else "weights_pct"
        variant = f"dec13.whale_luna.{family}.{index}"
        folder = self.root / variant
        flag = f"OMIT_{omitted.upper()}" if omitted else f"WEIGHTS{index}"
        with patch.dict("os.environ", {f"PAPER_WHALE_{flag}_ENABLED": "1"}):
            result = self.cycle(volume_5m=100000, volume_acceleration=1, buy_sell_ratio_5m=1,
                                research_entry_path="NORMAL", **signals)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertNotIn(variant, result["models"])
            self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(state["spec"], lab.asdict(lab.MODEL_SPECS["whale_luna"]))
            self.assertEqual(state["weights_pct"], weights)
            self.assertEqual(state.get("omit_and_renormalize"), omitted)
            self.assertEqual(set(state["models"]), {variant})
            self.assertEqual(state["models"][variant]["position"]["size_usdc"], 1.5)
            parent, = [r for r in self.rows(lab.DECISION_FILE) if r["model"] == "whale_luna"]
            other, = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual((float(parent["score"]), parent["action"]), (parent_score, "REJECT"))
            self.assertEqual((float(other["score"]), other["action"]), (58, "ENTER"))
            regime_floor55._book.cache_clear()
            self.cycle(price=.90)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(sell["exit_quote_status"], "EXECUTABLE_JUPITER")
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.18)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.82)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self.cycle())
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_whale_weights2_only_counts_positive_ai_and_preserves_first_book(self):
        first, second = regime_floor55.WHALE1_ID, regime_floor55.WHALE2_ID
        flags = {"PAPER_WHALE_WEIGHTS1_ENABLED": "1", "PAPER_WHALE_WEIGHTS2_ENABLED": "1"}
        with patch.dict("os.environ", flags):
            for assessment, confidence in (("NEGATIVE", 100), ("POSITIVE", 99), ("POSITIVE", 100)):
                self.cycle(quant_score_raw=120, score_delta=18, volume_5m=100000,
                           volume_acceleration=1, buy_sell_ratio_5m=1, research_entry_path="NORMAL",
                           token_social_bonus=0, ai_confirmation_detail=dict(
                               assessment=assessment, confidence=confidence))
        # The controls already hold this token. Reaching 58 cannot reuse their first quote.
        self.assertEqual(self.calls.count(("entry", TEST_MINT, 1.5)), 1)
        for model, scores, reason in ((first, [28, 37.9, 38], "no_eligible_candidate"),
                                      (second, [28, 57.7, 58], "no_executable_quote")):
            rows = self.rows(self.root / model / lab.DECISION_FILE.name)
            self.assertEqual([float(r["score"]) for r in rows], scores)
            self.assertEqual([r["action"] for r in rows], ["REJECT"] * 3)
            self.assertEqual([r["reason"] for r in rows], ["no_eligible_candidate"] * 2 + [reason])
            self.assertFalse((self.root / model / lab.TRADE_FILE.name).exists())

    def test_whale_weights2_skips_live_and_failed_quotes(self):
        variant = regime_floor55.WHALE2_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_WHALE_WEIGHTS2_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(whale_score_bonus=25, passed=False)
        row, = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual((row["action"], row["reason"]), ("REJECT", "no_executable_quote"))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_whale_weights1_rejects_without_bonus_while_parent_enters(self):
        variant = regime_floor55.WHALE1_ID
        with patch.dict("os.environ", {"PAPER_WHALE_WEIGHTS1_ENABLED": "1"}):
            result = self.cycle(quant_score_raw=120, volume_5m=100000)
        self.assertTrue(result["models"]["whale_luna"]["position"])
        row, = self.rows(self.root / variant / lab.DECISION_FILE.name)
        self.assertEqual((float(row["score"]), row["action"]), (50, "REJECT"))

    def test_whale_weights1_no_live_book_or_failed_quote_entry(self):
        variant = regime_floor55.WHALE1_ID
        folder = self.root / variant
        with patch.dict("os.environ", {"PAPER_WHALE_WEIGHTS1_ENABLED": "1"}):
            self.assertNotIn(variant, self.cycle(live=True, passed=False))
            self.assertFalse(folder.exists())
            self.cycle(whale_score_bonus=25, passed=False)
        row, = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual((row["action"], row["reason"]), ("REJECT", "no_executable_quote"))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_early68_rejects_below_floor_while_parent_enters(self):
        variant = regime_floor55.EARLY68_ID
        with patch.dict("os.environ", {"PAPER_EARLY_FLOOR68_ENABLED": "1"}):
            result = self._early_cycle(delta=41)
        parent, = [r for r in self.rows(lab.DECISION_FILE) if r["model"] == "early_breakout"]
        other, = self.rows(self.root / variant / lab.DECISION_FILE.name)
        self.assertTrue(62 <= float(parent["score"]) < 68)
        self.assertEqual(other["score"], parent["score"])
        self.assertEqual((parent["action"], other["action"]), ("ENTER", "REJECT"))
        self.assertEqual(result[variant]["status"], "EVALUATED")
        self.assertFalse((self.root / variant / lab.TRADE_FILE.name).exists())

    def test_early68_exact_floor_sized_quote_isolated_stop_reload_and_disable(self):
        self._check_early_entry(2, 68, 42)

    def test_early74_exact_floor_sized_quote_isolated_stop_reload_and_disable(self):
        self._check_early_entry(3, 74, 56)

    def _check_early_entry(self, index, floor, delta):
        variant = f"dec13.early_breakout.score_floor.{index}"
        folder = self.root / variant
        with patch.dict("os.environ", {f"PAPER_EARLY_FLOOR{floor}_ENABLED": "1"}):
            result = self._early_cycle(delta=delta, roundtrip=99)
            self.assertNotIn(variant, result["models"])
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
            state = json.loads((folder / lab.STATE_FILE.name).read_bytes())
            self.assertEqual(set(state["models"]), {variant})
            parent = lab.MODEL_SPECS["early_breakout"]
            self.assertEqual(state["spec"], dict(lab.asdict(parent), threshold=floor))
            self.assertEqual(parent.threshold, 62)
            pos = state["models"][variant]["position"]
            self.assertEqual((pos["size_usdc"], pos["entry_token_raw"]), (.60, 60))
            self.assertEqual(result["models"]["early_breakout"]["position"]["entry_token_raw"], 60)
            row, = self.rows(folder / lab.DECISION_FILE.name)
            self.assertEqual((float(row["score"]), float(row["roundtrip_pct"]), row["action"]),
                             (floor, 99, "ENTER"))
            regime_floor55._book.cache_clear()
            self._early_cycle(price=.90)
            buy, sell = self.rows(folder / lab.TRADE_FILE.name)
            self.assertEqual((buy["model"], sell["model"], sell["reason"]), (variant, variant, "STOP"))
            self.assertEqual(sell["exit_quote_status"], "EXECUTABLE_JUPITER")
            self.assertAlmostEqual(float(sell["realized_pnl_usd"]), -.06)
            self.assertEqual(float(self.rows(folder / lab.EQUITY_FILE.name)[-1]["equity"]), 14.94)
            self.assertNotIn(variant, lab.STATE_FILE.read_text())
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertNotIn(variant, self._early_cycle(delta=delta))
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_early68_does_not_borrow_normal_quote_or_bypass_parent_cost_floor(self):
        self._check_early_cost(2, 68, 42)

    def test_early74_does_not_borrow_normal_quote_or_bypass_parent_cost_floor(self):
        self._check_early_cost(3, 74, 56)

    def _check_early_cost(self, index, floor, delta):
        variant = f"dec13.early_breakout.score_floor.{index}"
        folder = self.root / variant
        with patch.dict("os.environ", {f"PAPER_EARLY_FLOOR{floor}_ENABLED": "1"}):
            self._early_cycle(delta=delta, roundtrip=98.99)
        self.assertIn(("entry", EARLY_MINT, 1.5), self.calls)
        self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
        row, = self.rows(folder / lab.DECISION_FILE.name)
        self.assertEqual((row["action"], row["reason"]), ("REJECT", "roundtrip_below_model_floor"))
        self.assertFalse((folder / lab.TRADE_FILE.name).exists())

    def test_early_floors_skip_live_mode(self):
        flags = {f"PAPER_EARLY_FLOOR{floor}_ENABLED": "1" for floor in (62, 68, 74)}
        with patch.dict("os.environ", flags):
            result = self._early_cycle(delta=56, live=True)
        for variant in regime_floor55.EARLY_FLOORS:
            self.assertNotIn(variant, result)
            self.assertFalse((self.root / variant).exists())

    def test_early74_rejects_below_floor_while_parent_and_68_enter(self):
        low, high = regime_floor55.EARLY68_ID, regime_floor55.EARLY74_ID
        flags = {"PAPER_EARLY_FLOOR68_ENABLED": "1", "PAPER_EARLY_FLOOR74_ENABLED": "1"}
        with patch.dict("os.environ", flags):
            result = self._early_cycle(delta=55)
        parent, = [r for r in self.rows(lab.DECISION_FILE) if r["model"] == "early_breakout"]
        self.assertTrue(68 <= float(parent["score"]) < 74)
        self.assertEqual(parent["action"], "ENTER")
        self.assertEqual(self.calls.count(("entry", EARLY_MINT, .60)), 1)
        for variant, expected in ((low, "ENTER"), (high, "REJECT")):
            row, = self.rows(self.root / variant / lab.DECISION_FILE.name)
            self.assertEqual(result[variant]["status"], "EVALUATED")
            self.assertEqual((row["score"], row["action"]), (parent["score"], expected))
        self.assertFalse((self.root / high / lab.TRADE_FILE.name).exists())

    def test_discard_provisional_fill_when_controls_fail(self):
        with patch.object(lab, "_save_state", side_effect=OSError("control save failed")):
            with self.assertRaisesRegex(OSError, "control save failed"):
                self.cycle()
        self.assertTrue(self.calls)
        self.assertFalse(self.book.exists())

    def test_wait_for_matching_token_and_size_and_publish_once(self):
        run = lab.run_paper_research

        def unrelated_quotes(candidates, settings, **kwargs):
            quote = kwargs["integrity_lookup"]
            quote(dict(candidates[0], token_address="other"), 1.5)
            quote(candidates[0], 0.75)
            return run(candidates, settings, **kwargs)

        with patch.object(lab, "run_paper_research", side_effect=unrelated_quotes):
            self.cycle()
        trades = self.rows(self.book / lab.TRADE_FILE.name)
        self.assertEqual([(r["token_address"], float(r["size_usdc"])) for r in trades],
                         [(TEST_MINT, 1.5)])
        for path in (lab.DECISION_FILE, lab.EQUITY_FILE, lab.OBS_FILE):
            self.assertEqual(len(self.rows(self.book / path.name)), 1)

    def test_private_failure_does_not_break_control_quotes(self):
        book = regime_floor55._book(self.book)
        with patch.object(book, "_run_paper_research", side_effect=ValueError("private failure")):
            result = self.cycle()
        self.assertEqual(result[self.variant]["status"], "FAILED")
        self.assertIsNotNone(result["models"]["regime_filtered"]["position"])
        self.assertFalse(self.book.exists())

    def test_occupied_parent_shared_quotes_and_rollback(self):
        def candidate(token, price=1):
            return with_test_mark(dict(token_address=token, symbol=token, price_usd=price,
                        momentum_state="SURGING" if price == 1 else "COOLING",
                        liquidity=50000, buys_5m=100, sells_5m=20, volume_5m=25000,
                        volume_acceleration=5, buy_sell_ratio_5m=5, score_delta=90,
                        price_5m=6, price_1h=12, quant_score_raw=110))

        def cycle(*items, enabled=True, quote_ok=True, proceeds=1.32):
            def quote(c, size):
                rt = 98.8 if c["token_address"] == TEST_MINT else 99.6
                return dict(passed=quote_ok, worst_roundtrip_pct=rt if quote_ok else 0,
                            samples=[dict(return_pct=rt, token_raw=100)])
            with patch.dict("os.environ", {"PAPER_REGIME_FLOOR55_ENABLED": str(int(enabled)),
                                           "PAPER_SHADOW_EXPERIMENTS_ENABLED": "1"}):
                result = regime_floor55.run_with_floor55(
                    list(items), {"LIVE_TRADING": False}, integrity_lookup=quote,
                    exit_value_lookup=lambda p: proceeds)
            self.assertEqual(result["models"]["regime_filtered"]["position"]["token_address"], TEST_MINT)
            for item in items:
                self.assertNotIn(self.variant, item["paper_model_scores"])
            return result

        cycle(candidate(TEST_MINT), enabled=False)
        cycle(candidate(EARLY_MINT), candidate(TEST_MINT), quote_ok=False)
        trades = self.book / lab.TRADE_FILE.name
        self.assertFalse(trades.exists())
        result = cycle(candidate(EARLY_MINT), candidate(TEST_MINT))
        self.assertEqual(result["models"]["low_friction"]["position"]["token_address"], EARLY_MINT)
        self.assertEqual(self.rows(trades)[0]["token_address"], EARLY_MINT)
        cycle(candidate(TEST_MINT))
        decisions = self.book / lab.DECISION_FILE.name
        self.assertEqual(self.rows(decisions)[-1]["action"], "HOLD_NO_PRICE")
        cycle(candidate(EARLY_MINT, .9), candidate(TEST_MINT, .99), proceeds=None)
        sale = self.rows(trades)[-1]
        self.assertEqual((sale["action"], sale["reason"], sale["exit_quote_status"]),
                         ("SELL", "STOP", "MARK_FALLBACK"))
        self.assertEqual(sale["exit_value_usdc"], "")
        snapshot = {p.name: p.read_bytes() for p in self.book.iterdir()}
        cycle(candidate(TEST_MINT), enabled=False)
        self.assertEqual(snapshot, {p.name: p.read_bytes() for p in self.book.iterdir()})

    def test_variant_only_stop_and_max_hold_use_parent_mark_costs(self):
        for reason, price, age, net in (("STOP", .9, 1, -10.4), ("MAX_HOLD", 1.01, 46, .6)):
            with self.subTest(reason=reason):
                self.cycle()
                # Only the controls exit while the separate paper book is disabled.
                controls = self.cycle(price=.9, enabled=False, passed=False)
                self.assertFalse(any(m["position"] for m in controls["models"].values()))
                self.calls.clear()
                book = regime_floor55._book(self.book)
                future = datetime.now() + timedelta(minutes=age)
                with patch.object(book, "datetime", wraps=datetime) as clock:
                    clock.now.return_value = future
                    result = self.cycle(price=price, passed=False)
                self.assertEqual(result[self.variant]["status"], "EVALUATED")
                self.assertFalse(any(call[0] == "exit" for call in self.calls))
                self.assertIsNone(json.loads(book.STATE_FILE.read_text())["models"][self.variant]["position"])
                sale = self.rows(book.TRADE_FILE)[-1]
                self.assertEqual((sale["model"], sale["action"], sale["reason"]),
                                 (self.variant, "SELL", reason))
                self.assertEqual(sale["exit_quote_status"], "MARK_FALLBACK")
                self.assertEqual(sale["exit_value_usdc"], "")
                self.assertAlmostEqual(float(sale["estimated_cost_pct"]), .4)
                self.assertAlmostEqual(float(sale["net_return_pct"]), net)
                self.assertAlmostEqual(float(sale["realized_pnl_usd"]), 1.5 * net / 100)


if __name__=='__main__':
    unittest.main()
