"""Synthetic paper invariants. No trader startup or provider access."""
import csv
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import paper_research_lab_v11_10 as lab
from test_paper_signal_actions import TEST_MINT, with_test_mark
from test_requested_pair import isolated, PRODUCER


class Cash(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.enterContext(patch.dict(os.environ, {
            "PAPER_RESEARCH_ENABLED": "1", "PAPER_SHADOW_EXPERIMENTS_ENABLED": "0",
            "PAPER_PROBE_TRADE_SIZE_USDC": "0.75"}, clear=True))
        self.enterContext(patch.multiple(lab, DATA_DIR=root,
            **{k: root / getattr(lab, k).name for k in (
               "STATE_FILE", "TRADE_FILE", "DECISION_FILE", "OBS_FILE",
               "EQUITY_FILE", "SHADOW_TRADE_FILE")}))
        self.specs = {"balanced_ev": lab.MODEL_SPECS["balanced_ev"]}
        self.enterContext(patch.object(lab, "MODEL_SPECS", self.specs))
        self.quote = Mock(return_value=dict(passed=True, worst_roundtrip_pct=99.8,
                                      samples=[dict(return_pct=99.8, token_raw=100)]))
        self.sale = Mock(return_value=1.2)

    def cycle(self, price=1, size=1.5):
        c = with_test_mark(dict(token_address=TEST_MINT, symbol="SYNTHETIC", price_usd=price,
                           momentum_state="SURGING", liquidity=50000, buys_5m=100, sells_5m=20,
                           volume_5m=25000, volume_acceleration=5, buy_sell_ratio_5m=5,
                           score_delta=90, price_5m=6, price_1h=12, quant_score_raw=110))
        lab._run_paper_research([c], {"NORMAL_TRADE_SIZE_USDC": size},
                                integrity_lookup=self.quote, exit_value_lookup=self.sale)
        return json.loads(lab.STATE_FILE.read_bytes())["models"]

    def read(self, path):
        with path.open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_invalid_and_exact_usdc(self):
        cash = lab._entry_cash_error
        book = dict(starting_equity=15, realized_pnl=-14.25)
        self.assertIsNone(cash(book, .75))
        self.assertEqual(cash(book, .750001), "insufficient_paper_cash")
        for size in (0, -.75, .0000001, None, True, "abc", float("inf"), float("nan")):
            self.assertIsNotNone(cash(book, size))
        for pnl in (None, True, "missing", float("nan"), float("inf")):
            self.assertIsNotNone(cash(dict(book, realized_pnl=pnl), .75))
        for held in ({}, {"remaining_fraction": .5}):
            self.assertEqual(cash(dict(book, position=held), .75), "paper_inventory_reserved")

    def test_persisted_exit_allows_no_unfunded_reentry(self):
        lab._save_state(lab._load_state(1.50))
        self.cycle()
        self.cycle(.8)
        model = self.cycle()["balanced_ev"]
        self.sale.assert_called_once()
        self.quote.assert_called_once()
        self.assertIsNone(model["position"])
        self.assertAlmostEqual(model["realized_pnl"], -.3)
        self.assertEqual([r["action"] for r in self.read(lab.TRADE_FILE)], ["BUY", "SELL"])
        self.assertEqual(self.read(lab.DECISION_FILE)[-1]["reason"], "insufficient_paper_cash")

    def test_shared_quote_does_not_fund_another_book(self):
        self.specs["fast_exit"] = lab.ModelSpec(58, 98.5, -4, 3, 6, 5, 30)
        state = lab._load_state(15)
        state["models"]["balanced_ev"]["realized_pnl"] = -14.9
        lab._save_state(state)
        models = self.cycle()
        self.quote.assert_called_once()
        self.assertIsNone(models["balanced_ev"]["position"])
        self.assertEqual(models["fast_exit"]["position"]["size_usdc"], 1.50)
        self.assertEqual([t["model"] for t in self.read(lab.TRADE_FILE)], ["fast_exit"])

    def test_cash_rechecked_after_lookup(self):
        state = lab._load_state(15)
        def quote(*_):
            state["models"]["balanced_ev"]["realized_pnl"] = -14.8
            return self.quote.return_value
        self.quote.side_effect = quote
        with patch.object(lab, "_load_state", return_value=state):
            self.cycle()
        self.assertFalse(lab.TRADE_FILE.exists())
        self.assertEqual(self.read(lab.DECISION_FILE)[-1]["reason"], "insufficient_paper_cash")

    def test_invalid_size_does_not_fall_back_or_call_provider(self):
        self.cycle(size="invalid")
        self.quote.assert_not_called()
        self.assertFalse(lab.TRADE_FILE.exists())

    def test_missing_inventory_cannot_receive_default_cash(self):
        for models in ({}, {"balanced_ev": {"starting_equity": 15, "realized_pnl": 0}}):
            lab._save_state({"models": models})
            before = lab.STATE_FILE.read_bytes()
            with self.assertRaisesRegex(ValueError, "Incomplete paper inventory"):
                self.cycle()
            self.assertEqual(before, lab.STATE_FILE.read_bytes())
            self.quote.assert_not_called()

    def test_no_automatic_reseed(self):
        lab.EQUITY_FILE.write_text("prior", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.cycle()
        lab.STATE_FILE.write_text("corrupt", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.cycle()
        self.quote.assert_not_called()


class RetiredFeeds(unittest.TestCase):
    def test_inherited_values_cannot_drift_observer_settings(self):
        # Stop at the credential boundary, testing only the actual settings logic.
        import ast
        src = Path(__file__).with_name(PRODUCER).read_text(encoding="utf-8")
        fn = next(x for x in ast.parse(src).body if getattr(x, "name", "") == "load_settings")
        index = next(i for i, x in enumerate(fn.body) if isinstance(x, ast.Assign)
                     and getattr(x.targets[0], "id", "") == "api_key")
        fn.body[index:] = [ast.parse("return settings").body[0]]
        env = dict(load_dotenv=lambda *_: None, ENV_FILE=None, env_bool=lambda _, value: value,
                   DEFAULTS=dict(TOKEN_SOCIAL_ENABLED=1, BIRDEYE_SMART_MONEY_ENABLED=1),
                   env_int=lambda *_: 1)
        exec(compile(ast.Module(body=[fn], type_ignores=[]), PRODUCER, "exec"), env)
        cfg = env["load_settings"]()
        self.assertEqual(cfg["TOKEN_SOCIAL_ENABLED"], 0)
        self.assertEqual(cfg["BIRDEYE_SMART_MONEY_ENABLED"], 0)
        self.assertIs(cfg["LIVE_TRADING"], False)

    def test_no_x_or_birdeye_even_with_legacy_settings(self):
        source = Path(__file__).with_name(PRODUCER).read_text(encoding="utf-8")
        for item in ("api.x.com", "api.twitter.com", "birdeye.so", "X_BEARER_TOKEN", "BIRDEYE_API_KEY"):
            self.assertNotIn(item, source)
        log = Mock()
        env = isolated(PRODUCER, "clear_retired_feeds", "apply_social_scores",
                       "log_confirmation_feeds", safe_number=lambda x: float(x or 0),
                       _confirmation_entry_context=lambda *args: (True, "NORMAL"),
                       _append_confirmation_feed=log)
        rows = [dict(momentum_state="SURGING", momentum_score=77, whale_score_bonus=2,
                     token_social_bonus=5, birdeye_smart_bonus=10, social_score_bonus=30)]
        config = dict(TOKEN_SOCIAL_ENABLED=1, BIRDEYE_SMART_MONEY_ENABLED=1, SOCIAL_SENTIMENT_ENABLED=1)
        with patch.dict(os.environ, X_BEARER_TOKEN="fixture", BIRDEYE_API_KEY="fixture"), \
                patch("requests.get", side_effect=AssertionError("provider access")):
            env["apply_social_scores"](rows, config)
            env["clear_retired_feeds"](rows)
            env["log_confirmation_feeds"](rows, config)
        self.assertEqual(rows[0]["composite_score"], 77)
        self.assertEqual(rows[0]["whale_score_bonus"], 2)
        self.assertEqual(rows[0]["birdeye_smart_bonus"], 0)
        self.assertEqual(rows[0]["token_social_bonus"], 0)
        events = {c.args[1]: c.args[2] for c in log.call_args_list}
        for source in ("MACRO_SOCIAL", "BIRDEYE", "TOKEN_X"):
            self.assertEqual(events[source], "DISABLED")
        self.assertIn("LOCAL_WHALE", events)
