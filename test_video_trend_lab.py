"""Causal signals, modeled accounting and durable paper-only observation."""
import concurrent.futures
import copy
import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch
from research.video_trend_lab import ASSETS, MODELS, H, DAY, WEEK, Bar, Policy, Market, PaperLab, candidates, empty_book, step, retest, week_start
from research.video_trend_data import parse_rows, fetch, output_path, timestamp
MONDAY = 1767571200

def market_fixture(n=400):
    start = MONDAY - 100 * DAY
    rows = [Bar(start + i * H, 100 + i * 0.1, 101 + i * 0.1, 99 + i * 0.1, 100.05 + i * 0.1, 10) for i in range(n)]
    return Market({a: list(rows) for a in ASSETS}, rows[-1].end)

def pending_book(policy, t):
    b = empty_book(policy, t)
    b['pending'] = dict(side='BUY', asset='BTC-USD', target_start=t - H, stop=90.0, close=100.0, atr=10.0, signal_end=t - 2 * H)
    return b

class Candles(unittest.TestCase):

    def test_ohlc_rejects_nonfinite_boolean_inconsistent_and_unaligned(self):
        for changes in (dict(close=float('nan')), dict(close=True), dict(high=99), dict(start=1), dict(volume=-1)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(Bar(MONDAY, 100, 101, 99, 100, 1), **changes)

    def test_policy_rejects_invalid_costs_and_live_version(self):
        for kw in (dict(seed=-1), dict(notional=2000), dict(fee_bps=-1), dict(slippage_bps=10000), dict(version='LIVE')):
            with self.assertRaises(ValueError):
                Policy(**kw)

    def test_duplicate_unclosed_and_universe_fail_closed(self):
        m = market_fixture(1)
        rows = m.data['BTC-USD']
        for data, asof in (({a: rows * 2 for a in ASSETS}, rows[0].end), (m.data, rows[0].start), ({'BTC-USD': rows}, rows[0].end)):
            with self.assertRaises(ValueError):
                Market(data, asof)

    def test_missing_bucket_is_never_interpolated(self):
        m = market_fixture()
        t = m.ends['BTC-USD'][-1]
        m.by_start['BTC-USD'].pop(t - 2 * H)
        self.assertEqual(m.daily('BTC-USD', t), [])
        self.assertFalse(m.trend('BTC-USD', t))

    def test_monday_high_uses_completed_monday_only(self):
        m = market_fixture(420)
        self.assertIsNone(m.monday_high('BTC-USD', MONDAY + H))
        self.assertIsNotNone(m.monday_high('BTC-USD', MONDAY + DAY))
        self.assertEqual(week_start(MONDAY + DAY), MONDAY)

    def test_append_future_does_not_change_past_decision(self):
        full = market_fixture(420)
        t = MONDAY + 2 * DAY
        early = Market({a: [b for b in q if b.end <= t] for a, q in full.data.items()}, t)
        for model in MODELS:
            self.assertEqual(candidates(model, early, t, empty_book(Policy(), t)), candidates(model, full, t, empty_book(Policy(), t)))
        self.assertEqual(full.prefix(t), early.prefix(t))

    def test_parser_filters_unclosed_and_out_of_requested_range(self):
        rows = [[MONDAY + i * H, 99, 101, 100, 100, 1] for i in range(3)]
        got = parse_rows(rows, MONDAY, MONDAY + 3 * H, MONDAY + 2 * H + 60)
        self.assertEqual(list(got), [MONDAY, MONDAY + H])
        self.assertEqual(parse_rows(rows, MONDAY + H, MONDAY + 2 * H, MONDAY + 3 * H), {MONDAY + H: Bar(MONDAY + H, 100, 101, 99, 100, 1)})

    def test_parser_rejects_conflicting_duplicate(self):
        row = [MONDAY, 99, 101, 100, 100, 1]
        with self.assertRaises(ValueError):
            parse_rows([row, row[:4] + [100.5, 1]], MONDAY, MONDAY + H, MONDAY + H + 60)

    def test_public_cache_is_not_polled_before_next_closed_bar(self):
        m = market_fixture(1)
        now = m.ends['BTC-USD'][-1] + 60
        with tempfile.TemporaryDirectory() as d, patch('research.video_trend_data.urlopen') as http:
            root = Path(d)
            (root / 'candles.json').write_text(json.dumps({a: [asdict(b) for b in q] for a, q in m.data.items()}))
            _, count = fetch(root, now)
            self.assertEqual(count, 0)
            http.assert_not_called()

    def test_output_boundary_and_utc_are_explicit(self):
        with tempfile.TemporaryDirectory() as d, patch('research.video_trend_data.WORKSPACE', Path(d)):
            with self.assertRaises(ValueError):
                output_path(d)
            self.assertTrue(output_path(Path(d) / 'outputs' / 'lab').is_dir())
        with self.assertRaises(ValueError):
            timestamp('2026-01-05T00:00:00')
        self.assertEqual(timestamp('2026-01-05T00:00:00Z'), MONDAY)

class Signals(unittest.TestCase):

    def test_reclaim_positive_signal_from_real_closed_candles(self):
        full = market_fixture(407)
        t = MONDAY + DAY + 3 * H
        rows = copy.deepcopy(full.data)
        monday = [b for b in rows['BTC-USD'] if MONDAY <= b.start < MONDAY + DAY]
        level = max((b.high for b in monday))
        for asset in ASSETS:
            rows[asset] = [replace(b, open=level - 0.3, high=level + 0.6, low=level - 0.5, close=level + 0.3) if b.end == t else b for b in rows[asset]]
        m = Market(rows, t)
        found, _ = candidates(MODELS[0], m, t, empty_book(Policy(), t))
        self.assertTrue(found)
        self.assertEqual(found[0]['reason'], 'COMPLETED_MONDAY_HIGH_RECLAIM')

    def test_breakout_and_retest_are_separate_bars(self):
        breakout = Bar(MONDAY, 100, 103, 99.5, 102, 1)
        armed, hit = retest(None, breakout, 101, 2, True)
        self.assertIsNone(hit)
        self.assertIsNotNone(armed)
        next_bar = Bar(MONDAY + H, 101, 102, 100.9, 101.8, 1)
        armed, hit = retest(armed, next_bar, 103, 2, True)
        self.assertIsNone(armed)
        self.assertEqual(hit['level'], 101)

    def test_retest_expires_and_trend_loss_disarms(self):
        armed = dict(level=100, end=MONDAY)
        b = Bar(MONDAY + 4 * H, 99, 100, 98, 99, 1)
        self.assertIsNone(retest(armed, b, 110, 2, True)[0])
        self.assertEqual(retest(armed, b, 110, 2, False), (None, None))

    def test_weekly_strength_positive_and_current_week_cannot_leak(self):
        base = market_fixture(420)
        rows = {}
        for asset, bars in base.data.items():
            rows[asset] = [replace(b, open=b.open * (1 + i * 0.001), high=b.high * (1 + i * 0.001), low=b.low * (1 + i * 0.001), close=b.close * (1 + i * 0.001)) if asset != 'BTC-USD' else b for i, b in enumerate(bars)]
        m = Market(rows, base.ends['BTC-USD'][-1])
        t = MONDAY + 2 * DAY
        book = empty_book(Policy(), t)
        book['rotation_week'] = MONDAY - WEEK
        found, _ = candidates(MODELS[2], m, t, book)
        self.assertTrue(found)
        self.assertNotEqual(found[0]['asset'], 'BTC-USD')
        self.assertEqual(m.strength('ETH-USD', t), m.strength('ETH-USD', MONDAY))

    def test_missing_week_disqualifies_rotation(self):
        m = market_fixture(420)
        m.by_start['ETH-USD'].pop(MONDAY - H)
        self.assertIsNone(m.strength('ETH-USD', MONDAY + DAY))

    def test_no_btc_trend_means_cash(self):
        m = market_fixture(1)
        t = m.ends['BTC-USD'][-1]
        for model in MODELS:
            found, reason = candidates(model, m, t, empty_book(Policy(), t))
            self.assertEqual(found, [])
            self.assertEqual(reason, 'BTC_TREND_NOT_CONFIRMED')

    def test_breakout_retest_positive_signal_through_candidate_engine(self):
        full = market_fixture(420)
        t = MONDAY + 2 * DAY
        rows = copy.deepcopy(full.data)
        q = full.window('BTC-USD', t, 21)
        level = max((b.high for b in q[:-1]))
        for asset in ASSETS:
            rows[asset] = [replace(b, open=level - 0.3, low=level - 0.5, high=level + 2, close=level + 1) if b.end == t else replace(b, open=level + 0.1, low=level + 0.05, high=level + 1, close=level + 0.6) if b.end == t + H else b for b in rows[asset]]
        m = Market(rows, full.ends['BTC-USD'][-1])
        book = empty_book(Policy(), t)
        self.assertEqual(candidates(MODELS[1], m, t, book)[0], [])
        found, _ = candidates(MODELS[1], m, t + H, book)
        self.assertTrue(found)
        self.assertEqual(found[0]['reason'], 'PRIOR_BREAKOUT_RETEST_HELD')

class Accounting(unittest.TestCase):

    def setUp(self):
        self.policy = Policy(seed=25, notional=10, fee_bps=100, slippage_bps=100)
        self.t = MONDAY + H
        self.market = Market({a: [Bar(MONDAY, 100, 105, 95, 102, 1)] for a in ASSETS}, self.t)

    def test_intent_waits_one_full_bar_then_models_open_plus_costs(self):
        book = pending_book(self.policy, self.t + H)
        events = step(MODELS[0], book, self.market, self.t, self.policy, self.t + 60, False)
        self.assertEqual(events, [])
        self.assertEqual(book['cash'], 25)
        book = pending_book(self.policy, self.t)
        events = step(MODELS[0], book, self.market, self.t, self.policy, self.t + 60, False)
        self.assertEqual(events[0]['kind'], 'BUY')
        self.assertAlmostEqual(book['cash'], 14.9)
        self.assertAlmostEqual(book['position']['entry'], 101)
        self.assertEqual(events[0]['basis'], 'OHLC_MODELED_NOT_EXECUTED')
        self.assertGreater(events[0]['effective_bar'], events[0]['signal_end'])

    def test_stop_before_target_if_both_touched(self):
        m = Market({a: [Bar(MONDAY, 100, 130, 80, 102, 1)] for a in ASSETS}, self.t)
        book = pending_book(self.policy, self.t)
        events = step(MODELS[0], book, m, self.t, self.policy, self.t + 60, False)
        self.assertEqual([e['kind'] for e in events], ['BUY', 'SELL'])
        self.assertEqual(events[-1]['reason'], 'STOP_FIRST_IF_AMBIGUOUS')
        self.assertAlmostEqual(book['cash'], 14.9 + 10 / 101 * 90 * 0.99 * 0.99)
        self.assertIsNone(book['position'])

    def test_gap_below_stop_cancels_entry(self):
        m = Market({a: [Bar(MONDAY, 80, 85, 75, 81, 1)] for a in ASSETS}, self.t)
        book = pending_book(self.policy, self.t)
        events = step(MODELS[0], book, m, self.t, self.policy, self.t + 60, False)
        self.assertEqual(events[0]['kind'], 'CANCEL')
        self.assertEqual(book['cash'], 25)

    def test_held_position_gap_uses_worse_open(self):
        book = pending_book(self.policy, self.t)
        step(MODELS[0], book, self.market, self.t, self.policy, self.t + 60, False)
        m = Market({a: [Bar(MONDAY + H, 80, 85, 75, 81, 1)] for a in ASSETS}, self.t + H)
        events = step(MODELS[0], book, m, self.t + H, self.policy, self.t + H + 60, False)
        self.assertEqual(events[0]['model_price'], 80)
        self.assertEqual(events[0]['reason'], 'STOP_GAP')

    def test_missing_target_cancels_and_missing_mark_fails_closed(self):
        book = pending_book(self.policy, self.t - H)
        self.assertEqual(step(MODELS[0], book, self.market, self.t, self.policy, self.t + 60, False)[0]['kind'], 'CANCEL')
        book = pending_book(self.policy, self.t)
        step(MODELS[0], book, self.market, self.t, self.policy, self.t + 60, False)
        with self.assertRaises(ValueError):
            step(MODELS[0], book, self.market, self.t + H, self.policy, self.t + H + 60, False)

    def test_breakeven_is_effective_next_bar(self):
        m = Market({a: [Bar(MONDAY, 100, 113, 95, 111, 1)] for a in ASSETS}, self.t)
        book = pending_book(self.policy, self.t)
        events = step(MODELS[0], book, m, self.t, self.policy, self.t + 60, False)
        self.assertEqual([e['kind'] for e in events], ['BUY'])
        self.assertEqual(book['position']['stop'], 101)

class Persistence(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'lab.sqlite3'
        self.m = market_fixture(400)
        self.t = self.m.ends['BTC-USD'][-1]

    def tearDown(self):
        self.tmp.cleanup()

    def test_bootstrap_never_invents_historical_paper_trades(self):
        lab = PaperLab(self.path)
        s = lab.advance(self.m, self.t + 60)
        self.assertEqual(s['watermark'], self.t)
        with lab.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM events').fetchone()[0], 0)
        self.assertTrue(lab.report()['paper_only'])
        self.assertFalse(lab.report()['live_orders_possible'])

    def test_duplicate_observation_is_idempotent(self):
        lab = PaperLab(self.path)
        first = lab.advance(self.m, self.t + 60)
        self.assertEqual(lab.advance(self.m, self.t + 60), first)

    def test_concurrent_observers_acquire_one_atomic_watermark(self):
        PaperLab(self.path).advance(self.m, self.t + 60)
        m = market_fixture(401)
        t = self.t + H

        def run(_):
            return PaperLab(self.path).advance(m, t + 60)['watermark']
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(run, range(2))), [t, t])
        with PaperLab(self.path).connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0], 3)

    def test_crash_rolls_back_book_events_and_watermark(self):
        lab = PaperLab(self.path)
        old = lab.advance(self.m, self.t + 60)
        with self.assertRaises(RuntimeError):
            lab.advance(market_fixture(401), self.t + H + 60, inject_failure=True)
        with lab.connect() as c:
            self.assertEqual(json.loads(c.execute('SELECT body FROM state').fetchone()[0]), old)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0], 0)

    def test_policy_or_implementation_changes_require_new_study(self):
        lab = PaperLab(self.path)
        lab.advance(self.m, self.t + 60)
        with self.assertRaises(ValueError):
            PaperLab(self.path, Policy(fee_bps=10)).advance(self.m, self.t + 60)
        with patch('research.video_trend_lab.implementation_hash', return_value='different'), self.assertRaises(ValueError):
            lab.advance(self.m, self.t + 60)

    def test_revised_history_and_stale_inputs_fail_closed(self):
        lab = PaperLab(self.path)
        lab.advance(self.m, self.t + 60)
        rows = copy.deepcopy(self.m.data)
        rows['BTC-USD'][0] = replace(rows['BTC-USD'][0], volume=11)
        with self.assertRaises(ValueError):
            lab.advance(Market(rows, self.t), self.t + 60)
        with self.assertRaises(ValueError):
            lab.advance(self.m, self.t + H + 60)

    def test_no_live_mode(self):
        with self.assertRaises(ValueError):
            PaperLab(self.path, mode='LIVE')

    def test_backlogged_observer_does_not_invent_old_entry_intents(self):
        lab = PaperLab(self.path)
        lab.advance(self.m, self.t + 60)
        lab.advance(market_fixture(408), self.t + 8 * H + 60)
        with lab.connect() as c:
            rows = c.execute("SELECT bar_end FROM events WHERE kind='ENTRY_INTENT'").fetchall()
            self.assertTrue(all((t == self.t + 8 * H for t, in rows)))
    def test_report_rejects_wrong_policy_and_replay_start(self):
        lab=PaperLab(self.path);lab.advance(self.m,self.t+60)
        with self.assertRaises(ValueError):PaperLab(self.path,Policy(seed=2000)).report()
        replay=PaperLab(Path(self.tmp.name)/"replay.sqlite3",mode="REPLAY")
        replay.advance(self.m,self.t+60,start=self.t-H)
        with self.assertRaises(ValueError):replay.advance(self.m,self.t+60,start=self.t-2*H)

    def test_future_observation_and_empty_inputs_fail_closed(self):
        lab=PaperLab(self.path)
        with self.assertRaises(ValueError):lab.advance(self.m,self.t-1)
        with self.assertRaises(ValueError):lab.advance(Market({a:[] for a in ASSETS},self.t),self.t+60)

    def test_engine_has_no_network_signer_or_process_capability(self):
        import ast
        import research.video_trend_lab as engine
        tree=ast.parse(Path(engine.__file__).read_text())
        names={n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n,ast.Import)}
        names|={n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)}
        self.assertTrue(names<={"__future__","dataclasses","datetime","bisect","pathlib","hashlib","json","math","sqlite3","contextlib"})

if __name__ == '__main__':
    unittest.main()
