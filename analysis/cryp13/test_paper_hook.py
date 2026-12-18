import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from contextlib import ExitStack
import test_cycle_inputs as base
from analysis.cryp13.paper_hook import run_cycle


class Hook(unittest.TestCase):
    def exercise(self, db):
        f = base.Inputs()
        f.setUp()
        del f.c["ai_confirmation_detail"], f.c["whale_score_bonus"]
        lab = base.lab
        calls = []
        def lookup(row,size):
            calls.append((row["token_address"],size))
            return next(iter(f.cache.values())) if size == 1 else {}
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stack.enter_context(patch.object(lab,"DATA_DIR",Path(tmp)))
            for attr in ("STATE_FILE","OBS_FILE","DECISION_FILE","TRADE_FILE",
                         "SHADOW_TRADE_FILE","EQUITY_FILE","SUMMARY_DIR"):
                stack.enter_context(patch.object(lab,attr,Path(tmp)/getattr(lab,attr).name))
            real = Mock(wraps=lab.run_paper_research)
            result = run_cycle(real,[f.c],{"NORMAL_TRADE_SIZE_USDC":1},
                               pilot_db=db,freshness_ns=30000000000,integrity_lookup=lookup)
            real.assert_called_once()
            self.assertEqual(set(result["models"]),set(lab.MODEL_SPECS))
            return calls,[(e["model"],e["action"]) for e in result["trade_events"]]

    def test_control_parity(self):
        control = self.exercise(None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"pilot.db"
            db = sqlite3.connect(path)
            try:
                self.assertEqual(self.exercise(db),control)
            finally:
                db.close()
            db = sqlite3.connect(path)
            try:
                rows = db.execute("SELECT payload FROM cryp13_quote_coverage").fetchall()
                self.assertEqual(len(rows),1)
                models = json.loads(rows[0][0])["decisions"]
                self.assertEqual(len(models),7)
                self.assertEqual(models["dec13.regime_filtered.score_floor.1"]["status"],"matched")
            finally:
                db.close()

    def test_closed_ledger(self):
        db = sqlite3.connect(":memory:")
        db.close()
        with patch("builtins.print") as warning:
            self.assertEqual(self.exercise(db),self.exercise(None))
            warning.assert_any_call("CRYP13 paper cycle unavailable")

    def test_opt_in(self):
        from analysis.cryp13.paper_hook import configured_run
        run = Mock(return_value={})
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"data"/"cryp13"
            folder.mkdir(parents=True)
            self.assertIs(configured_run(tmp,run,"p","l"),run)
            manifest = folder/"activation.json"
            manifest.write_text(json.dumps(dict(mode="PAPER_ONLY",batch="regime-seven-coverage-v1",
                                                producer_sha256="p",lab_sha256="l")))
            self.assertRaises(ValueError,configured_run,tmp,run,"p","l")
            path = folder/"regime.sqlite3"
            db = sqlite3.connect(path)
            db.execute("PRAGMA application_id=0x43523133")
            db.close()
            self.assertRaises(ValueError,configured_run,tmp,run,"other","l")
            bound = configured_run(tmp,run,"p","l")
            with patch("analysis.cryp13.paper_hook.run_cycle") as capture:
                for settings in ({},{"LIVE_TRADING":True},{"LIVE_TRADING":0}):
                    bound([],settings,strategy16_observer=object())
                bound([],{"LIVE_TRADING":False})
                capture.assert_not_called()
                bound([],{"LIVE_TRADING":False},strategy16_observer=object())
                capture.assert_called_once()
                self.assertEqual(capture.call_args.kwargs["freshness_ns"],30000000000)
                self.assertEqual(run.call_count,4)
                path.unlink()
                bound([],{"LIVE_TRADING":False},strategy16_observer=object())
                self.assertFalse(path.exists())
                capture.assert_called_once()
                self.assertEqual(run.call_count,5)
