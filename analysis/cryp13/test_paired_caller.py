"""Exercise the patched paper call site only. Never load the trader or send alerts."""
from contextlib import ExitStack, closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import tempfile
from textwrap import dedent
import unittest
from unittest.mock import Mock, patch
import test_cycle_inputs as base
from research.strategy16_runtime import PRODUCER, release_identity
from test_strategy16_runtime import policy, response
from analysis.cryp13.coverage_binding import coverage_manifest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


class PairedCaller(unittest.TestCase):
    def exercise(self, enabled, stale=False):
        fixture = base.Inputs()
        fixture.setUp()
        lab = base.lab
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            caller = root / PRODUCER
            caller.write_bytes((ROOT/PRODUCER).read_bytes())
            lab_path = Path(lab.__file__)
            (root/lab_path.name).write_bytes(lab_path.read_bytes())
            lines = (HERE/"disabled-caller.patch").read_bytes().splitlines()[3:]
            raw = caller.read_bytes()
            newline = b"\r\n" if b"\r\n" in raw else b"\n"
            before = newline.join(line[1:] for line in lines if line[:1] in (b" ",b"-"))
            after = newline.join(line[1:] for line in lines if line[:1] in (b" ",b"+"))
            self.assertEqual(raw.count(before),1)
            caller.write_bytes(raw.replace(before,after))
            release = release_identity(root)
            text = caller.read_text(encoding="utf-8-sig")
            start = text.index("            strategy16_observer = None")
            stop = text.index('            if paper_result.get("strategy16"',start)
            code = compile(dedent(text[start:stop]),PRODUCER,"exec")
            study = root/"data"/"strategy16"
            study.mkdir(parents=True)
            (study/"activation.json").write_text(json.dumps(dict(
                mode="PAPER_ONLY",release=release,policy=asdict(policy()))))
            pilot = root/"data"/"cryp13"
            ledger = pilot/"regime.sqlite3"
            if enabled:
                pilot.mkdir()
                with closing(sqlite3.connect(ledger)) as db:
                    db.execute("PRAGMA application_id=0x43523133")
                manifest = coverage_manifest(release["producer_sha256"],lab,{"NORMAL_TRADE_SIZE_USDC":1})
                (pilot/"activation.json").write_text(json.dumps(manifest))
            folder = root/"controls"
            stack.enter_context(patch.object(lab,"DATA_DIR",folder))
            for key in ("STATE_FILE","OBS_FILE","DECISION_FILE","TRADE_FILE",
                        "SHADOW_TRADE_FILE","EQUITY_FILE","SUMMARY_DIR"):
                stack.enter_context(patch.object(lab,key,folder/getattr(lab,key).name))
            calls = []
            def quote(key,source,target,amount,timeout_seconds):
                calls.append((source,target,amount))
                return response(source,target,amount)
            def integrity(row,key,size,settings):
                calls.append((row["token_address"],size))
                return next(iter(fixture.cache.values())) if size == 1 else {}
            env = dict(ROOT=root,paper_lab=lab,api_key=None,USDC_MINT="USDC",
                       _STRATEGY16_PRODUCER_SHA256=release["producer_sha256"],
                       candidates=[fixture.c],settings=dict(LIVE_TRADING=False,NORMAL_TRADE_SIZE_USDC=1),
                       jupiter_order=quote,execution_integrity_check=integrity,
                       direct_token_market_snapshot=Mock(return_value={}),
                       jupiter_liquidation_value_usdc=Mock(return_value=None),
                       helius_data_quality=lambda:"AVAILABLE")
            if stale:
                from time import monotonic_ns
                first = monotonic_ns()-31_000_000_000
                ticks = iter([first])
                stack.enter_context(patch("analysis.cryp13.producer_capture.monotonic_ns",
                                          side_effect=lambda:next(ticks,monotonic_ns())))
            exec(code,env)
            result = env["paper_result"]
            self.assertTrue((study/"latest.json").is_file())
            self.assertNotEqual(result["strategy16"].get("status"),"OBSERVER_FAILED")
            self.assertEqual(set(result["models"]),set(lab.MODEL_SPECS))
            if enabled:
                with closing(sqlite3.connect(ledger)) as db:
                    data = json.loads(db.execute("SELECT payload FROM cryp13_quote_coverage").fetchone()[0])
                    self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
                                     [("cryp13_quote_coverage",)])
                    self.assertEqual(len(data["decisions"]),7)
                    self.assertEqual(data["evidence_scope"],"paper_callback_only")
                    self.assertEqual(data["binding"],dict(manifest,caller={"kind":"paper_lab"}))
                    self.assertFalse(data["paper_execution_eligible"])
                    self.assertEqual(data["data_quality"]["helius_status"],"AVAILABLE")
                    statuses = [e["at_receipt"]["status"] for e in data["timings"]
                                if e["kind"] == "roundtrip"]
                    self.assertIn("stale_snapshot" if stale else "matched",statuses)
                    self.assertEqual(data["decisions"]["dec13.regime_filtered.score_floor.1"]["status"],
                                     "stale" if stale else "matched")
            else:
                self.assertFalse(ledger.exists())
            return calls,[(e["model"],e["action"]) for e in result["trade_events"]]

    def test_paired_activation(self):
        control = self.exercise(False)
        self.assertTrue(control[0])
        self.assertEqual(self.exercise(True),control)
        self.assertEqual(self.exercise(True,stale=True),control)
