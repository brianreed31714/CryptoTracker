"""Only manage held positions with identity-bound indicative marks."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
from datetime import datetime, timedelta
import unittest
from unittest.mock import Mock, patch
import paper_research_lab_v11_10 as lab
from test_requested_pair import BASE, QUOTE, pool


class Positions(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026,12,16,12)
        self.position = dict(token_address=BASE, symbol="fixture", entry_price=1.0,
                             entry_token_raw=100, entry_time=(self.now-timedelta(minutes=2)).isoformat(),
                             size_usdc=1.0, peak_return_pct=0.0)
        self.spec = lab.MODEL_SPECS["regime_filtered"]
        self.fetch = Mock()
        self.value = Mock(return_value=0.85)
        self.log = Mock()
        guard = patch.object(lab,"_append_csv",self.log)
        guard.start()
        self.addCleanup(guard.stop)

    def drive(self, book, candidates):
        model = dict(position=deepcopy(self.position),shadow_positions=[deepcopy(self.position)])
        args = model,self.spec,candidates,self.fetch
        if book=="staged_runner":
            lab._manage_staged_position(*args,self.value,self.now)
        elif book=="regime_filtered":
            lab._manage_position(book,*args,self.value,self.now)
        else:
            lab._manage_shadow_positions(book,*args,self.now)
        return model

    def test_enriched_roster_rejects_drift_and_duplicate_mints(self):
        from research.paper_mark_identity import require_indicative_roster
        row = dict(self.snapshot("1.00"),token_address=BASE)
        require_indicative_roster([])
        require_indicative_roster([row])
        for rows in ([row,row], [dict(row,token_address=QUOTE)], [dict(row,price_usd=9)],
                     [dict(row,pair_address=BASE)], [None], [{}]):
            self.assertRaisesRegex(ValueError,"UNAVAILABLE",require_indicative_roster,rows)

    def test_unbound_shape_or_callback_failure_keeps_mark_unavailable(self):
        for value in ({}, {"price_usd":9.0}, None, dict(self.snapshot("1"),base_mint=QUOTE)):
            self.fetch.return_value = value
            self.assertEqual(lab._current_price(self.position,{},self.fetch),(None,None))
        self.fetch.side_effect = TimeoutError
        self.assertEqual(lab._current_price(self.position,{},self.fetch),(None,None))

    def test_rejects_unqualified_marks_before_mutation(self):
        mark = self.snapshot("9")
        for changes in ({"base_mint":QUOTE},{"quote_mint":BASE},{"chain":"other"},
                        {"pair_address":None},{"price_usd":float("inf")},{"price_usd":False},
                        {"price_usd":"NaN"},{"price_usd":0},{"price_unit":"NATIVE"},
                        {"mark_status":"UNAVAILABLE"},{"price_usd":1.2}):
            bad = dict(mark,**changes)
            for use_row in (True,False):
                self.fetch.reset_mock()
                self.fetch.return_value = bad
                candidates = {BASE:dict(bad,token_address=BASE)} if use_row else {}
                self.assertEqual(lab._current_price(self.position,candidates,self.fetch),(None,None))
                for book in ("regime_filtered","staged_runner","shadow","xp_shadow"):
                    model = self.drive(book,candidates)
                    self.assertEqual(model,dict(position=self.position,shadow_positions=[self.position]))
                if use_row:
                    self.fetch.assert_not_called()
        self.value.assert_not_called()
        self.assertTrue(self.log.called)
        self.assertTrue(all(c.args[1]["action"]=="HOLD_NO_PRICE" for c in self.log.call_args_list))

    def snapshot(self, usd):
        with patch("market_scanner_2.get_token_pairs",return_value=[pool(usd=usd)]):
            return self.lookup(BASE)

    @classmethod
    def setUpClass(cls):
        from test_requested_pair import isolated, PRODUCER
        import market_scanner_2 as ms
        cls.lookup = staticmethod(isolated(PRODUCER,"direct_token_market_snapshot",
            ms=ms,scanner_safe_number=ms.safe_number)["direct_token_market_snapshot"])

    def test_mark_drives_stop_but_sized_sell_supplies_value(self):
        self.fetch.return_value = self.snapshot("0.60")
        with patch.object(lab,"_close_position") as close:
            self.drive("regime_filtered",{})
            close.assert_called_once()
            self.assertEqual(close.call_args.args[3:5],(0.60,"STOP"))
            self.assertEqual(close.call_args.kwargs["exit_value_usdc"],0.85)
            self.assertEqual(close.call_args.kwargs["exit_quote_status"],"EXECUTABLE_JUPITER")
        self.value.assert_called_once()

    def test_indicative_stop_never_creates_a_sized_exit_receipt(self):
        self.fetch.return_value = self.snapshot("0.60")
        self.value.return_value = None
        with patch.object(lab,"_close_position") as close:
            self.drive("regime_filtered",{})
            close.assert_called_once()
            self.assertEqual(close.call_args.kwargs["exit_quote_status"],"EXIT_QUOTE_EMPTY")
            self.assertIsNone(close.call_args.kwargs["exit_value_usdc"])

    def handoff(self, rows, paper, live=False):
        import ast
        from test_requested_pair import PRODUCER
        source = Path(__file__).with_name(PRODUCER).read_text(encoding="utf-8-sig")
        cycle, = [n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name == "run_cycle"]
        node, = [n for n in cycle.body if isinstance(n,ast.If)
                 and "PAPER_RESEARCH_ENABLED" in ast.unparse(n.test)]
        # Include the producer's actual exception handler and a sentinel at
        # the next call boundary. Do not run startup, network or alert code.
        tree = ast.parse("def handoff():\n    followup()")
        tree.body[0].body.insert(0,node)
        followup = Mock()
        env = dict(os=os,candidates=rows,settings={"PAPER_RESEARCH_ENABLED":1,"LIVE_TRADING":live},
                   paper_lab=paper,followup=followup,print=Mock(),ROOT=None,USDC_MINT="USDC",
                   _STRATEGY16_PRODUCER_SHA256="synthetic",surge_entry_path=Mock(return_value="NORMAL"),
                   direct_token_market_snapshot=Mock(),helius_data_quality=lambda:"AVAILABLE")
        exec(compile(tree,PRODUCER,"exec"),env)
        with patch.dict(os.environ, {"PAPER_REGIME_FLOOR55_ENABLED": "0"}), \
                patch("research.strategy16_runtime.configured_observer",return_value=None) as observer:
            env["handoff"]()
            if not followup.called:
                observer.assert_not_called()
                env["direct_token_market_snapshot"].assert_not_called()
                env["surge_entry_path"].assert_not_called()
        return followup.call_count

    def test_unavailable_roster_stops_before_followup_callbacks(self):
        for valid in (False,True):
            row = dict(self.snapshot("1"),token_address=BASE)
            if not valid:
                row["price_usd"] = 9
            paper = Mock()
            paper.run_paper_research.return_value = {}
            self.assertEqual(self.handoff([row],paper),int(valid))
            self.assertEqual(paper.run_paper_research.call_count,int(valid))
            self.assertEqual(paper.manage_held_from_roster.call_count,int(not valid))
            if not valid:
                self.assertIn("unavailable",row["paper_actions"][0]["reason"])
                paper.reset_mock()
                self.assertEqual(self.handoff([row],paper,live=True),0)
                paper.manage_held_from_roster.assert_not_called()

    def test_all_books_record_unavailable_on_ambiguous_mint(self):
        valid = dict(self.snapshot("0.60"),token_address=BASE)
        state = {"models":{name:{"position":self.position} for name in lab.MODEL_SPECS}}
        file = Mock()
        file.read_text.return_value = json.dumps(state)
        with patch.object(lab,"STATE_FILE",file), patch.object(lab,"_save_state") as save, \
                patch.dict(os.environ,PAPER_RESEARCH_ENABLED="1"):
            self.assertEqual(self.handoff([valid,dict(valid)],lab),0)
            save.assert_called_once_with(state)
        self.assertCountEqual([c.args[1]["model"] for c in self.log.call_args_list],lab.MODEL_SPECS.keys())
        self.assertTrue(all(c.args[1]["action"]=="HOLD_NO_PRICE" for c in self.log.call_args_list))

    def test_mixed_roster_manages_held_only_without_lookups(self):
        from research.paper_shadow_experiments import VARIANTS
        valid = dict(self.snapshot("0.60"), token_address=BASE)
        invalid = dict(valid, token_address=QUOTE)
        bad_held = dict(self.position, token_address=QUOTE)
        xp = VARIANTS[0].name
        state = {"last_cycle_at":"prior", "last_regime":"prior", "models":{
            "regime_filtered":{"position":self.position},
            "staged_runner":{"position":bad_held},
            "whale_luna":{"position":bad_held,"shadow_positions":[bad_held,self.position]},
        }, "experiments":{xp:{"shadow_positions":[bad_held]}}}
        with TemporaryDirectory() as root, patch.object(lab,"DATA_DIR",Path(root)), \
                patch.object(lab,"STATE_FILE",Path(root)/"book.json"), \
                patch.dict(os.environ, PAPER_RESEARCH_ENABLED="1", PAPER_SHADOW_EXPERIMENTS_ENABLED="1"), \
                patch.object(lab,"_current_price",wraps=lab._current_price) as prices:
            lab.STATE_FILE.write_text(json.dumps(state),encoding="utf-8")
            self.assertEqual(self.handoff([invalid,valid],lab),0)
            saved = json.loads(lab.STATE_FILE.read_text(encoding="utf-8"))
            self.assertTrue(all(c.args[2] is None for c in prices.call_args_list))
        self.assertEqual(saved["last_cycle_at"],"prior")
        self.assertEqual(saved["last_regime"],"prior")
        self.assertEqual(saved["experiments"],state["experiments"])
        self.assertIsNone(saved["models"]["regime_filtered"]["position"])
        self.assertEqual(saved["models"]["staged_runner"]["position"],bad_held)
        self.assertEqual(saved["models"]["whale_luna"],dict(position=bad_held,shadow_positions=[bad_held]))
        rows = [c.args for c in self.log.call_args_list]
        trade, = [r for path,r in rows if path==lab.TRADE_FILE]
        self.assertEqual((trade["reason"],trade["exit_quote_status"],trade["exit_value_usdc"]),
                         ("STOP","MARK_FALLBACK",""))
        shadow, = [r for path,r in rows if path==lab.SHADOW_TRADE_FILE]
        self.assertEqual(shadow["token_address"],BASE)
        holds = [r for path,r in rows if path==lab.DECISION_FILE]
        self.assertEqual(len(holds),4)
        self.assertTrue(all(r["action"]=="HOLD_NO_PRICE" and r["token_address"]==QUOTE for r in holds))

    def test_missing_or_ambiguous_mark_cannot_close_even_overdue(self):
        valid = dict(self.snapshot("0.60"),token_address=BASE)
        invalid = dict(valid,price_usd=9)
        for rows in ([valid,invalid],[invalid,valid],[valid,valid],[invalid],[None],[]):
            self.log.reset_mock()
            state = {"models":{"regime_filtered":{"position":self.position}}}
            file = Mock()
            file.read_text.return_value = json.dumps(state)
            with patch.object(lab,"STATE_FILE",file), patch.object(lab,"_save_state") as save, \
                    patch.dict(os.environ, PAPER_RESEARCH_ENABLED="1"):
                lab.manage_held_from_roster(rows)
                save.assert_called_once_with(state)
            self.log.assert_called_once()
            self.assertEqual(self.log.call_args.args[1]["action"],"HOLD_NO_PRICE")

    def test_valid_candidate_drives_stage_and_shadow(self):
        high = {BASE:dict(self.snapshot("1.80"),token_address=BASE)}
        staged = self.drive("staged_runner",high)
        self.assertTrue(staged["position"]["stage1_done"])
        self.assertLess(staged["position"]["remaining_fraction"],1)
        low = {BASE:dict(self.snapshot("0.60"),token_address=BASE)}
        for book in ("shadow","xp_shadow"):
            self.assertEqual(self.drive(book,low)["shadow_positions"],[])
        self.fetch.assert_not_called()
