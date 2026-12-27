"""Offline mint and unit checks for the current paper paths, without trader startup."""
import ast
from pathlib import Path
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import market_scanner_2 as scanner


ROOT = Path(__file__).resolve().parent
PRODUCER = "auto_trader_with_alerts_v11_10_research_fairness.py"
BASE, QUOTE, POOL, SECOND = ("1"*31 + c for c in "2345")


def isolated(source, *names, **namespace):
    tree = ast.parse((ROOT/source).read_text(encoding="utf-8-sig"))
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert len(nodes) == len(names)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), source, "exec"), namespace)
    return namespace


def pool(base=BASE, quote=QUOTE, address=POOL, usd="1", liquidity=50000):
    return dict(chainId="solana", pairAddress=address, dexId="synthetic",
                baseToken=dict(address=base), quoteToken=dict(address=quote),
                priceUsd=usd, priceNative="900", marketCap=500000, liquidity=dict(usd=liquidity))


class PairIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.caller = isolated(PRODUCER, "direct_token_market_snapshot", "held_token_momentum",
                              ms=scanner, scanner_safe_number=scanner.safe_number,
                              load_previous_snapshots=dict)
        cls.lab = isolated("paper_research_lab_v11_10.py", "_current_price", "_num")

    def mark(self, rows, requested=BASE):
        with patch.object(scanner, "get_token_pairs", return_value=rows) as fetch:
            value = self.caller["direct_token_market_snapshot"](requested)
            fetch.assert_called_once_with(requested)
        return value

    def test_absent_candidate_uses_requested_base_usd(self):
        reversed_pair = pool(QUOTE, BASE, SECOND, "9", 900000)
        lookup = self.caller["direct_token_market_snapshot"]
        with patch.object(scanner, "get_token_pairs", return_value=[pool(), reversed_pair]) as fetch:
            mark = self.lab["_current_price"](dict(token_address=BASE), {}, lookup)
            self.assertEqual(mark, (1.0, None))
            fetch.assert_called_once_with(BASE)

    def test_wrong_orientation_unrelated_or_unproven(self):
        for row in (pool(QUOTE, BASE), pool(SECOND, QUOTE), pool(BASE, BASE),
                    dict(pool(), baseToken={}), dict(pool(), quoteToken=None),
                    dict(pool(), chainId="ethereum"), dict(pool(), pairAddress=""),
                    pool(address=BASE), pool(quote="O"*32), dict(pool(), priceUsd=None)):
            with self.subTest(row=row):
                self.assertEqual(self.mark([row]), dict(mark_status="UNAVAILABLE", reason="NO_QUALIFIED_PAIR",
                                                    price_usd=None, market_cap=None))

    def test_usd_inputs_are_positive_and_finite(self):
        for bad in (0, -1, True, None, "NaN", "inf", "-1", "1_0", " 1", "1e600", [], {}):
            for row in (pool(usd=bad), pool(liquidity=bad)):
                self.assertEqual(self.mark([row])["price_usd"], None)

    def test_unavailable_price_never_becomes_a_zero_quote(self):
        caller = isolated(PRODUCER,"direct_token_market_snapshot","direct_token_price",
                          ms=scanner,scanner_safe_number=scanner.safe_number)
        with patch.object(scanner, "get_token_pairs", side_effect=TimeoutError):
            snap = caller["direct_token_market_snapshot"](BASE)
            self.assertEqual((snap["mark_status"],snap["reason"]),("UNAVAILABLE","LOOKUP_FAILED"))
            self.assertIsNone(caller["direct_token_price"](BASE))
        with patch.object(scanner,"get_token_pairs",return_value=[pool(QUOTE,BASE)]):
            self.assertIsNone(caller["direct_token_price"](BASE))

    def test_invalid_request_does_not_fetch(self):
        for bad in (None, 5, "", " "+BASE, "1"*31, "1"*33, "z"*44, "O"*32):
            with patch.object(scanner, "get_token_pairs", return_value=[pool()]) as fetch:
                self.assertEqual(self.caller["direct_token_market_snapshot"](bad)["price_usd"],None)
                fetch.assert_not_called()

    def test_malformed_envelopes_and_conflicting_pool(self):
        for rows in (None, {}, "error", [None], [pool(), pool(quote=SECOND)],
                     [pool(), pool(usd="7")], [dict(pool(), liquidity=None)]):
            self.assertEqual(self.mark(rows)["price_usd"], None)

    def test_best_valid_pool_and_provenance(self):
        winner = pool(address=SECOND, usd="2.5", liquidity=70000)
        rows = [pool(), winner]
        for rowset in (rows, list(reversed(rows))):
            mark = self.mark(rowset)
            self.assertEqual(mark["mark_status"], "INDICATIVE")
            self.assertEqual(mark["price_usd"], 2.5)
            self.assertEqual(mark["pair_address"], SECOND)
            self.assertEqual(mark["base_mint"], BASE)
            self.assertEqual(mark["quote_mint"], QUOTE)
            self.assertEqual(mark["price_unit"], "USD_PER_BASE_TOKEN")
            self.assertEqual(mark["chain"], "solana")
        self.assertEqual(self.mark([pool(),pool(address=SECOND,usd="2")])["pair_address"], POOL)

    def test_surge_followups_reject_bad_marks_without_inventing_returns(self):
        from datetime import timedelta

        class Clock(datetime):
            @classmethod
            def now(cls):
                return cls(2026,1,2,12,30)

        reverse = pool(QUOTE, BASE, SECOND, "9", 900000)
        for elapsed, pairs, status in ((30,[reverse],None), (33,[reverse],"MISSED"),
                                       (30,[reverse,pool(usd="1.25")],"OK")):
            with self.subTest(elapsed=elapsed,status=status):
                signal = dict(token_address=BASE,signal_price_usd=1,
                              signal_time=(Clock.now()-timedelta(minutes=elapsed)).isoformat())
                state = dict(signals={"fixture":signal})
                logged = []
                save = Mock()
                output = Mock()
                caller = isolated(PRODUCER,"update_surge_followups","safe_number",
                    datetime=Clock,timedelta=timedelta,print=output,time=Mock(),
                    direct_token_market_snapshot=self.caller["direct_token_market_snapshot"],
                    SURGE_SAMPLE_MINUTES=[30],surge_sample_tolerance_minutes=lambda _:2,
                    load_json=lambda *_:{},HOLDER_METRICS_LATEST_FILE=None,
                    load_surge_state=lambda:state,save_surge_state=save,
                    surge_research_enabled=lambda _:True,scanner_request_delay=lambda:0,
                    surge_signal_base_row=lambda _:{},append_surge_log=logged.append,
                    append_surge_audit=Mock())
                with patch.object(scanner,"get_token_pairs",return_value=pairs) as fetch:
                    caller["update_surge_followups"]([],{})
                fetch.assert_called_once_with(BASE)
                save.assert_called_once_with(state)
                self.assertNotIn("warning",str(output.call_args_list).lower())
                self.assertEqual(bool(signal.get("complete")),status is not None)
                self.assertNotIn("mae_pct",signal)
                if status=="OK":
                    self.assertEqual(signal["mfe_pct"],25)
                else:
                    self.assertNotIn("mfe_pct",signal)
                if status is None:
                    self.assertEqual(logged,[])
                else:
                    row, = logged
                    self.assertEqual(row["sample_status"],status)
                    self.assertEqual(row["sample_price_usd"],1.25 if status=="OK" else "")
                    self.assertEqual(row["return_pct"],25 if status=="OK" else "")

    def test_momentum_abstains_before_calculating(self):
        with patch.object(scanner, "get_token_pairs",return_value=[pool(QUOTE,BASE)]), \
                patch.object(scanner, "calculate_metrics") as metrics:
            self.assertIsNone(self.caller["held_token_momentum"](BASE))
            metrics.assert_not_called()

    def test_both_scanners_keep_requested_mint_and_pair(self):
        good = dict(pool(), volume=dict(h24=90000))
        wrong = dict(pool(QUOTE, BASE, SECOND, "9", 900000), volume=dict(h24=90000))
        for standalone in (True, False):
            for response in ([wrong, good], [wrong]):
                save = Mock()
                env = isolated(PRODUCER, "scan_candidates", ms=scanner, datetime=datetime,
                               load_previous_snapshots=dict, external_discovery_tokens=lambda _: {},
                               parse_iso_datetime=datetime.fromisoformat, scanner_max_tokens=lambda:100,
                               scanner_safe_number=scanner.safe_number, scanner_request_delay=lambda:0,
                               calculate_cross_scan=scanner.calculate_cross_scan,
                               classify_state=scanner.classify_state, append_auto_snapshot=save,
                               time=SimpleNamespace(sleep=Mock()))
                with patch.multiple(scanner, ensure_directories=Mock(), load_previous_snapshots=dict,
                                    load_universe=dict, discover_tokens=lambda:[BASE], save_universe=Mock(),
                                    time=SimpleNamespace(sleep=Mock()), show_candidates=Mock(),
                                    append_snapshot=save), patch("builtins.print"), patch.object(
                                        scanner,"get_token_pairs",return_value=response) as fetch:
                    if standalone:
                        scanner.scan_market()
                    else:
                        env["scan_candidates"](dict(UNIVERSE_RETENTION_HOURS=24,
                                                     PERSISTENT_WATCH_HOURS=2))
                fetch.assert_called_once_with(BASE)
                if len(response)==1:
                    save.assert_not_called()
                else:
                    save.assert_called_once()
                    row = save.call_args.args[0]
                    self.assertEqual((row["token_address"],row["pair_address"],row["price_usd"]),
                                     (BASE,POOL,1.0))

    def test_momentum_uses_the_matching_pool(self):
        with patch.object(scanner, "get_token_pairs",return_value=[pool(),pool(QUOTE,BASE,SECOND,"9",900000)]):
            mark = self.caller["held_token_momentum"](BASE)
        self.assertEqual((mark["price_usd"],mark["pair_address"],mark["base_mint"]),(1.0,POOL,BASE))

    def test_momentum_and_liquidation_have_separate_roles(self):
        from copy import deepcopy
        from datetime import timedelta

        class Clock(datetime):
            @classmethod
            def now(cls):
                return cls(2026,1,2,12,1)

        caller = isolated(PRODUCER,"update_market_cap_tracking","choose_exit","safe_number",
                          datetime=Clock,timedelta=timedelta)
        settings = dict(RUNNER_ACTIVATE_PCT=10,STOP_LOSS_PCT=-5,EMERGENCY_STOP_PCT=-15,
                        MAX_HOLD_MINUTES=45,STOP_CONFIRMATIONS_REQUIRED=2,MOMENTUM_EXIT_GRACE_MINUTES=5)
        reverse = dict(pool(QUOTE,BASE,SECOND,"9",900000),priceChange={"m5":-30},marketCap=900000)
        valid = dict(pool(usd="1.25"),priceChange={"m5":2})
        falling = dict(valid,priceChange={"m5":-2})
        for pairs,prior_weak,expected in (([reverse],False,None),
                                          ([reverse,valid],False,None),
                                          ([reverse,falling],False,"STOP_LOSS_CONFIRMED"),
                                          ([reverse],True,"STOP_LOSS_CONFIRMED")):
            with self.subTest(pairs=len(pairs),prior_weak=prior_weak,expected=expected):
                position = dict(entry_time="2026-01-02T12:00:00",entry_usdc=1.0)
                if prior_weak:
                    # Characterize unchanged behavior. No new sample is available.
                    position.update(current_market_cap=400000,mc_rolling_avg_5m=500000,
                                    mc_rolling_avg_change_pct=-3)
                before = deepcopy(position)
                with patch.object(scanner,"get_token_pairs",return_value=pairs) as fetch:
                    momentum = self.caller["held_token_momentum"](BASE)
                    fetch.assert_called_once_with(BASE)
                tracked = caller["update_market_cap_tracking"](position,momentum,settings)
                if len(pairs)==1:
                    self.assertIsNone(momentum)
                    self.assertEqual(tracked,before)
                else:
                    self.assertEqual(momentum["pair_address"],POOL)
                    self.assertEqual(tracked["current_market_cap"],500000)
                    self.assertEqual(len(tracked["mc_samples"]),1)
                reason,pnl,_,_ = caller["choose_exit"](tracked,0.94,momentum,settings)
                self.assertAlmostEqual(pnl,-6)
                self.assertEqual(reason,expected)
                self.assertEqual(tracked["stop_loss_breach_count"],1)

    def test_active_scans_use_one_guarded_lookup(self):
        for source, name in (("market_scanner_2.py","scan_market"), (PRODUCER,"scan_candidates")):
            tree = ast.parse((ROOT/source).read_text(encoding="utf-8-sig"))
            node, = [fn for fn in tree.body if isinstance(fn,ast.FunctionDef) and fn.name==name]
            calls = [ast.unparse(c) for c in ast.walk(node) if isinstance(c,ast.Call)]
            self.assertEqual(sum(c.endswith("get_requested_pair(token_address)") for c in calls),1)
            self.assertFalse(any("choose_best_pair(" in c or "get_token_pairs(" in c for c in calls))
