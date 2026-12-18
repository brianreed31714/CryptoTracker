"""Disposable batched lab with the configured paper observer and synthetic quotes."""
from contextlib import closing, ExitStack
import csv
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from test_cycle_parity import isolated, run, seed_files, SETTINGS
import test_cycle_inputs
from test_strategy16_runtime import policy, response
from analysis.cryp13.cycle_guard import prepare_trial, run_trial
from research.strategy16_runtime import PRODUCER, configured_observer, release_identity
from research.strategy16_paper import PaperStudy, digest


class ObservedTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = {}
        with TemporaryDirectory() as tmp, isolated(Path(tmp).resolve(),False) as lab:
            run(lab)
            for path in lab.DATA_DIR.glob("*.csv"):
                with path.open(newline="",encoding="utf-8") as stream:
                    cls.template[path.name] = next(csv.reader(stream))

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.lab = stack.enter_context(isolated(root,True))
        (root/PRODUCER).write_bytes(b"# disposable producer placeholder")
        self.policy = policy()
        release = release_identity(root)
        folder = root/"data"/"strategy16"
        folder.mkdir(parents=True)
        manifest = dict(mode="PAPER_ONLY",release=release,policy=asdict(self.policy))
        (folder/"activation.json").write_text(json.dumps(manifest),encoding="utf-8")
        self.path = folder/"study.sqlite3"
        self.quote = Mock(side_effect=lambda a,b,n:response(a,b,n,10000))
        self.observer = configured_observer(root,self.quote,"USDC",live_trading=False,
            loaded_lab_sha256=self.lab._STRATEGY16_LAB_SOURCE_SHA256,
            loaded_producer_sha256=release["producer_sha256"])
        self.enrollment = prepare_trial(self.lab,SETTINGS,
            lambda:seed_files(self.lab,self.template,0,True),policy=self.policy)

    def invoke(self,sequence,observer=None):
        fixture = test_cycle_inputs.Inputs()
        fixture.setUp()
        return run_trial(self.lab,sequence,[fixture.c],SETTINGS,enrollment=self.enrollment,
            policy=self.policy,strategy16_observer=observer or self.observer,
            integrity_lookup=lambda row,size:next(iter(fixture.cache.values())),
            exit_value_lookup=lambda pos:0.91,data_quality={"helius_status":"AVAILABLE","flags":""})

    def phase(self):
        with closing(sqlite3.connect(self.lab.DATA_DIR/"fixture_cycles.sqlite3")) as db:
            return db.execute("SELECT sequence,phase FROM cycle").fetchone()

    def test_configured_observer_and_reopened_study(self):
        for sequence in (1,2):
            result = self.invoke(sequence)
            report = PaperStudy(self.path,self.policy,read_only=True).report()
            self.assertEqual(report,result["strategy16"])
            self.assertEqual(report["cycles"],sequence)
            self.assertEqual(len(report["books"]),6)
            self.assertEqual(len(result["models"]),15)
            self.assertEqual(self.phase(),(sequence,"complete"))
        self.assertTrue(self.quote.called)

    def held(self,alter):
        def interrupted(**inputs):
            result = self.observer(**inputs)
            with closing(sqlite3.connect(self.path)) as db, db:
                alter(db)
            return result
        with self.assertRaisesRegex(ValueError,"Unverified pilot evidence"):
            self.invoke(1,interrupted)
        self.assertEqual(self.phase(),(1,"pending"))
        blocked = Mock()
        for sequence in (1,2):
            self.assertRaises(ValueError,self.invoke,sequence,blocked)
        blocked.assert_not_called()

    def test_missing_snapshot_despite_positive_report(self):
        self.held(lambda db:db.execute("DELETE FROM book_snapshots WHERE book='strategy16'"))

    def test_rewritten_votes_with_matching_payload_hash(self):
        def rewrite(db):
            record = json.loads(db.execute("SELECT payload FROM cycles").fetchone()[0])
            record["observations"][0]["rows"][0]["action"] = "ALTERED"
            db.execute("UPDATE cycles SET payload=?,sha=?",(json.dumps(record),digest(record)))
        self.held(rewrite)

    def test_missing_observation_index(self):
        self.held(lambda db:db.execute("DELETE FROM observations"))

    def test_failed_view_readback_blocks_completion(self):
        self.held(lambda db:self.path.with_name("latest.json").write_bytes(b"{}"))

    def test_changed_view_between_cycles_stops_before_observer(self):
        self.invoke(1)
        self.path.with_name("latest.json").write_bytes(b"{}")
        blocked = Mock()
        self.assertRaises(ValueError,self.invoke,2,blocked)
        blocked.assert_not_called()
        self.assertEqual(self.phase(),(1,"complete"))
