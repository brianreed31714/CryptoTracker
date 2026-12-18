import json
import os
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from contextlib import ExitStack, closing
import test_cycle_inputs as base
from analysis.cryp13.paper_hook import run_cycle
from analysis.cryp13.coverage_binding import coverage_manifest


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
                               lab=lab,pilot_db=db,freshness_ns=30000000000,integrity_lookup=lookup)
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
            producer = "a"*64
            self.assertIs(configured_run(tmp,run,producer,base.lab),run)
            manifest = folder/"activation.json"
            manifest.write_text(json.dumps(coverage_manifest(producer,base.lab,{})))
            self.assertRaises(ValueError,configured_run,tmp,run,producer,base.lab)
            path = folder/"regime.sqlite3"
            db = sqlite3.connect(path)
            db.execute("PRAGMA application_id=0x43523133")
            db.close()
            self.assertRaises(ValueError,configured_run,tmp,run,"other",base.lab)
            bound = configured_run(tmp,run,producer,base.lab)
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

    def test_binding_drift_never_replays_or_suppresses_controls(self):
        from analysis.cryp13.paper_hook import configured_run
        from analysis.cryp13.regime_inputs import ARMS
        producer = "a"*64
        settings = dict(LIVE_TRADING=False,NORMAL_TRADE_SIZE_USDC=1)
        lab = base.lab
        calls = Mock(return_value="control")
        with tempfile.TemporaryDirectory() as tmp, patch("builtins.print"), \
                patch("analysis.cryp13.paper_hook.run_cycle") as capture:
            folder = Path(tmp)/"data"/"cryp13"
            folder.mkdir(parents=True)
            manifest = folder/"activation.json"
            manifest.write_text(json.dumps(coverage_manifest(producer,lab,settings)))
            path = folder/"regime.sqlite3"
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA application_id=0x43523133")
            bound = configured_run(tmp,calls,producer,lab)

            def controls_only(config=settings):
                calls.reset_mock()
                self.assertEqual(bound([],config,strategy16_observer=object()),"control")
                calls.assert_called_once()
                capture.assert_not_called()

            controls_only(dict(settings,NORMAL_TRADE_SIZE_USDC=2))
            controls_only(dict(settings,EXEC_ROUNDTRIP_SAMPLES=1))
            controls_only(dict(settings,EXECUTION_INTEGRITY_ENABLED=0))
            with patch.dict(os.environ,PAPER_EXIT_CONFIRMATIONS="changed"):
                controls_only()
            with patch.object(lab,"_model_score",lambda *_:0):
                controls_only()
            with patch.dict(lab.MODEL_SPECS,regime_filtered=replace(
                    lab.MODEL_SPECS["regime_filtered"],threshold=0)):
                controls_only()
            with patch.dict(next(iter(ARMS.values()))["definition"],change={}):
                controls_only()
            with patch.object(lab,"_STRATEGY16_LAB_SOURCE_SHA256","0"*64):
                controls_only()
            saved = path.with_suffix(".original")
            path.rename(saved)
            path.write_bytes(saved.read_bytes())
            controls_only()

    def test_post_callback_config_change_discards_coverage_only(self):
        from analysis.cryp13.paper_hook import configured_run
        producer = "a"*64
        settings = dict(LIVE_TRADING=False,NORMAL_TRADE_SIZE_USDC=1)
        fixture = base.Inputs()
        fixture.setUp()
        def change(rows,config,**kwargs):
            config["NORMAL_TRADE_SIZE_USDC"] = 2
            return "control"
        run = Mock(side_effect=change)
        with tempfile.TemporaryDirectory() as tmp, patch("builtins.print") as warning:
            folder = Path(tmp)/"data"/"cryp13"
            folder.mkdir(parents=True)
            (folder/"activation.json").write_text(json.dumps(coverage_manifest(producer,base.lab,settings)))
            path = folder/"regime.sqlite3"
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA application_id=0x43523133")
            bound = configured_run(tmp,run,producer,base.lab)
            self.assertEqual(bound([fixture.c],settings,strategy16_observer=object()),"control")
            run.assert_called_once()
            warning.assert_called_once_with("CRYP13 paper cycle unavailable")
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(),[])
