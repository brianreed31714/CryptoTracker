"""Strategy16 continuity checks with two temporary, separately hashed lab roots."""
from contextlib import ExitStack
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from test_cycle_parity import isolated
from test_strategy16_runtime import policy, response
from research.strategy16_paper import SIGNALS, digest
from research.strategy16_runtime import PRODUCER, configured_observer, release_identity
from analysis.cryp13.study_boundary import flat_snapshot, review_boundary


class Boundary(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.policy = policy()
        self.config = "c"*64
        self.studies = []
        for i in range(2):
            folder = root/str(i)
            folder.mkdir()
            lab = stack.enter_context(isolated(folder,bool(i)))
            (folder/PRODUCER).write_text("# temporary paper source")
            release = release_identity(folder)
            directory = folder/"data"/"strategy16"
            directory.mkdir(parents=True)
            manifest = dict(mode="PAPER_ONLY",release=release,policy=asdict(self.policy))
            (directory/"activation.json").write_text(json.dumps(manifest),encoding="utf-8")
            get = Mock(side_effect=lambda a,b,n:response(a,b,n,10000))
            observer = configured_observer(folder,get,"USDC",live_trading=False,
                loaded_lab_sha256=lab._STRATEGY16_LAB_SOURCE_SHA256,
                loaded_producer_sha256=release["producer_sha256"])
            self.studies.append((directory/"study.sqlite3",release["lab_sha256"],observer,get))
        self.old,self.a,_,_ = self.studies[0]
        self.new,self.b,_,_ = self.studies[1]
        self.assertNotEqual(self.a,self.b)

    def collect(self,index,occupied=False,expected_cycles=1):
        _,source,observer,get = self.studies[index]
        candidates = [{"token_address":"fixture","votes":{k:True for k in SIGNALS}}] if occupied else []
        result = observer(candidates=candidates,observed_at=datetime.now(timezone.utc).isoformat(),
                          source_sha256=source,configuration_sha256=self.config)
        self.assertEqual(result["cycles"],expected_cycles)
        self.assertEqual(get.call_count,int(occupied))
        self.assertEqual(any(b["position"] is not None for b in result["books"]),occupied)

    def freeze(self):
        manifest = flat_snapshot(self.old,self.policy,self.a,self.config)
        self.held_digest = digest(manifest)
        return json.loads(json.dumps(manifest))

    def review(self,frozen):
        return review_boundary(self.old,self.new,self.policy,self.a,self.b,self.config,frozen,
                               expected_digest=self.held_digest)

    def test_distinct_cohorts_and_read_only_rollback_check(self):
        self.collect(0)
        original = self.old.read_bytes()
        frozen = self.freeze()
        self.collect(1)
        candidate = self.new.read_bytes()
        result = self.review(frozen)
        self.assertFalse(result["activation_allowed"])
        self.assertEqual(result["prior"],frozen)
        self.assertNotEqual(result["prior"]["source"],result["prospective"]["source"])
        self.assertEqual(flat_snapshot(self.old,self.policy,self.a,self.config),frozen)
        self.assertEqual(self.old.read_bytes(),original)
        self.assertEqual(self.new.read_bytes(),candidate)
        self.assertRaises(ValueError,self.review,dict(frozen,head="changed"))
        self.assertRaises(ValueError,flat_snapshot,self.new,self.policy,self.a,self.config)

    def test_occupied_prior_or_prospective_blocks(self):
        self.collect(0,True)
        self.assertRaises(ValueError,flat_snapshot,self.old,self.policy,self.a,self.config)
        self.collect(1,True)
        self.assertRaises(ValueError,flat_snapshot,self.new,self.policy,self.b,self.config)

    def test_occupied_prospective_blocks_rollback(self):
        self.collect(0)
        frozen = self.freeze()
        self.collect(1,True)
        self.assertRaises(ValueError,self.review,frozen)
        self.assertEqual(flat_snapshot(self.old,self.policy,self.a,self.config),frozen)

    def test_overlapping_history_refused(self):
        self.collect(1)
        self.collect(0)
        frozen = self.freeze()
        self.assertRaises(ValueError,self.review,frozen)

    def test_incomplete_snapshot_refused(self):
        self.collect(0)
        with sqlite3.connect(self.old) as db:
            db.execute("DELETE FROM book_snapshots WHERE book='strategy16'")
        db.close()
        self.assertRaises(ValueError,flat_snapshot,self.old,self.policy,self.a,self.config)

    def test_middle_cycle_rewritten_with_matching_row_digest(self):
        for count in (1,2,3):
            self.collect(0,expected_cycles=count)
        frozen = self.freeze()
        self.collect(1)
        self.review(frozen)
        with sqlite3.connect(self.old) as db:
            key,payload = db.execute("SELECT id,payload FROM cycles ORDER BY stamp LIMIT 1 OFFSET 1").fetchone()
            changed = json.loads(payload)
            changed["fixture_change"] = True
            db.execute("UPDATE cycles SET payload=?,sha=? WHERE id=?",
                       (json.dumps(changed),digest(changed),key))
        db.close()
        substituted = flat_snapshot(self.old,self.policy,self.a,self.config)
        for key in ("head","first","last","cycles"):
            self.assertEqual(substituted[key],frozen[key])
        self.assertNotEqual(substituted["history"]["sha256"],frozen["history"]["sha256"])
        self.assertRaises(ValueError,self.review,frozen)
        self.assertRaises(ValueError,self.review,substituted)

    def test_identical_file_replacement_rejected(self):
        self.collect(0)
        frozen = self.freeze()
        self.collect(1)
        original = self.old.with_suffix(".original")
        self.old.rename(original)
        self.old.write_bytes(original.read_bytes())
        self.assertRaises(ValueError,self.review,frozen)

    def test_unresolved_sidecar_refused_and_preserved(self):
        self.collect(0)
        frozen = self.freeze()
        self.collect(1)
        sidecar = self.old.with_name(self.old.name+"-journal")
        sidecar.write_bytes(b"pending")
        self.assertRaises(ValueError,self.review,frozen)
        self.assertEqual(sidecar.read_bytes(),b"pending")
