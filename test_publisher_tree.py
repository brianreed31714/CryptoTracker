"""Isolated publisher exercise. All remote operations are intercepted."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import publish_daily_evidence as publisher
import review_delivery as delivery
import proposal_registry as registry
from evidence_integrity import verify_tree

DAY = "2026-12-16"


class PublisherTree(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.daily = self.root/"published"/"daily"
        self.data = self.root/"data"
        self.paper = self.data/"paper_research"
        self.raw = self.daily/DAY/"raw"
        self.pushes = []
        self.remotes = []
        self.fault = ""
        self.run = publisher._run
        self.environment = patch.dict(os.environ, {"GIT_CONFIG_GLOBAL":os.devnull,
            "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_COUNT":"0","EVIDENCE_PUBLISH_ENABLED":"1",
            "LIVE_TRADING":"false","GIT_ALLOW_PROTOCOL":"file"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        for name in ("GIT_DIR","GIT_WORK_TREE","GIT_INDEX_FILE","GIT_COMMON_DIR",
                     "GIT_OBJECT_DIRECTORY","GIT_ALTERNATE_OBJECT_DIRECTORIES"):
            os.environ.pop(name,None)
        self.git("init","-q","-b","main")
        for field,value in (("core.autocrlf","true"),("user.name","Offline Fixture"),
                            ("user.email","fixture@example.invalid"),("core.hooksPath","no-hooks")):
            self.git("config","--local",field,value)
        (self.root/".gitignore").write_bytes((Path(__file__).parent/".gitignore").read_bytes())
        self.git("add","--",".gitignore")
        self.git("commit","-qm","Seed synthetic fixture")
        self.start = self.git("rev-parse","HEAD")
        self.paper.mkdir(parents=True)
        for name,header,values in (
            ("paper_trades","action,reason","BUY,ENTRY"),
            ("model_equity","timestamp,equity",f"{DAY}T01:00:00,15"),
            ("model_decisions","timestamp,decision",f"{DAY}T01:00:00,SKIP"),
        ):
            (self.paper/(name+".csv")).write_bytes(
                f"date,model,{header}\n{DAY},regime_filtered,{values}\n".encode())
        (self.data/"confirmation_feed_log.csv").write_bytes(
            f"date,detail\n{DAY},LOCAL_ONLY_FIXTURE\n".encode())

    def git(self,*args):
        return subprocess.check_output(["git",*args],cwd=self.root,stderr=subprocess.PIPE).decode().strip()

    def intercept(self,*args,check=True):
        self.assertEqual(args[0],"git")
        if args[1]=="push":
            self.assertEqual(args[2],"origin")
            self.pushes.append(args[3])
            return subprocess.CompletedProcess(args,0,"","")
        if args[1]=="ls-remote":
            self.remotes.append(args)
            head = self.start if self.fault=="remote" else self.git("rev-parse","HEAD")
            return subprocess.CompletedProcess(args,0,head+"\trefs/heads/main\n","")
        self.assertIn(args[1],("status","rev-parse","add","write-tree","diff","commit","show","branch"))
        if args[1]=="diff" and self.fault in ("unchanged","diff_error"):
            return subprocess.CompletedProcess(args,0 if self.fault=="unchanged" else 2,"","")
        if args[1]=="commit" and self.fault=="commit_failed":
            return subprocess.CompletedProcess(args,1,"","fixture failure")
        if args[1]=="commit" and self.fault=="worktree":
            with (self.raw/"model_equity.csv").open("ab") as out:
                out.write(b"extra data\n")
        return self.run(*args,check=check)

    def publish(self):
        with patch.multiple(publisher,ROOT=self.root,DATA_DIR=self.data,PAPER_DIR=self.paper,
                            PUBLISHED_ROOT=self.daily,_run=self.intercept):
            return publisher.publish_daily_evidence(DAY)

    def test_publisher_checked_inventory(self):
        self.assertEqual(self.publish()["status"],"PUBLISHED")
        head = self.git("rev-parse","HEAD")
        self.assertNotEqual(head,self.start)
        self.assertEqual(self.pushes,[head+":refs/heads/main"])
        self.assertEqual(len(self.remotes),1)
        evidence = verify_tree(self.root,head,DAY)
        self.assertEqual(evidence["local_only_counts"],{"confirmation_feed_log.csv":1})
        self.assertNotIn("confirmation_feed_log.csv",self.git("ls-tree","-r","--name-only",head))
        self.assertNotIn("LOCAL_ONLY_FIXTURE",json.dumps(evidence))
        self.assertEqual(evidence["source_commit"],self.start)

    def test_worktree_drift_at_commit_never_reaches_push(self):
        self.fault = "worktree"
        with self.assertRaises(ValueError):
            self.publish()
        self.assertNotEqual(self.git("rev-parse","HEAD"),self.start)
        self.assertEqual(self.pushes,[])

    def test_changed_remote_refuses_success(self):
        self.fault = "remote"
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(len(self.pushes),1)
        self.assertEqual(len(self.remotes),1)

    def test_missing_summary_source_does_not_republish_prior_content(self):
        dest = self.daily/DAY
        dest.mkdir(parents=True)
        stale = dest/"campaign_summary.json"
        stale.write_bytes(b'{"old":"stale"}')
        self.git("add","--","published")
        self.git("commit","-qm","Seed stale fixture summary")
        before = self.git("rev-parse","HEAD")
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(self.pushes,[])
        self.assertEqual(self.git("rev-parse","HEAD"),before)
        self.assertEqual(stale.read_bytes(),b'{"old":"stale"}')

    def test_missing_required_book_is_held(self):
        (self.paper/"model_decisions.csv").write_bytes(b"date,model\n")
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(self.pushes,[])
        self.assertEqual(self.git("rev-parse","HEAD"),self.start)

    def test_false_no_changes(self):
        self.fault = "unchanged"
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(self.pushes,[])
        self.assertEqual(self.remotes,[])

    def test_diff_error_is_not_a_change(self):
        self.fault = "diff_error"
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(self.git("rev-parse","HEAD"),self.start)
        self.assertEqual(self.pushes,[])

    def test_commit_error_preserves_staged_evidence(self):
        self.fault = "commit_failed"
        self.assertEqual(self.publish()["status"],"GIT_COMMIT_FAILED")
        self.assertEqual(self.pushes,[])
        self.assertEqual(self.git("rev-parse","HEAD"),self.start)
        verify_tree(self.root,self.git("write-tree"),DAY)

    def bind_local_origin(self):
        # An independent, local-only copy permits real ls-remote readback.
        # No remote push, fetch, credential helper or external endpoint.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        origin = Path(tmp.name)/"fixture.git"
        self.git("clone","-q","--bare","--no-local",str(self.root),str(origin))
        self.git("remote","add","origin",str(origin))
        self.assertEqual(self.git("remote","get-url","origin"),str(origin))

    def prepare_delivery(self):
        self.assertEqual(self.publish()["status"],"PUBLISHED")
        self.proposal = dict(proposal_id="fixture-1",title="Fixture",confidence="LOW",
                             recommended_mode="SHADOW")
        self.review = self.data/DAY/"daily_model_review.json"
        self.review.parent.mkdir()
        self.review.write_text(json.dumps(dict(review_date=DAY,proposals=[self.proposal],
                                               executive_summary=["Local synthetic excerpt"])))
        with patch.object(registry,"DAILY_DIR",self.data), patch.object(
                registry,"PROPOSAL_DIR",self.root/"analysis"/"proposals"):
            registry.publish_review(DAY)
        self.git("add","--","analysis/proposals")
        self.git("commit","-qm","Synthetic proposal snapshot")
        self.assertNotIn("Local synthetic excerpt",self.git("show","HEAD:analysis/proposals/current.json"))
        self.state = self.data/"receipts"
        self.proof = self.state/(DAY+".publication.json")
        self.notice = self.state/(DAY+".notification.json")
        self.sender = Mock(return_value="API_ACCEPTED")

    def record(self):
        delivery.record_publication(self.root,self.state,"CryptoTracker",DAY,self.review)

    def notify(self):
        with patch.object(delivery,"__file__",str(self.root/"review_delivery.py")):
            return delivery.deliver_once(self.state,"CryptoTracker",DAY,self.review,self.sender)

    def test_local_origin_and_exactly_one_mock_callback(self):
        self.prepare_delivery()
        self.bind_local_origin()
        self.record()
        self.assertEqual(delivery.read_object(self.proof)["source_commit"],self.git("rev-parse","HEAD"))
        self.assertEqual(self.notify(),"API_ACCEPTED")
        self.assertEqual(self.notify(),"API_ACCEPTED")
        self.sender.assert_called_once_with(delivery.read_object(self.review))
        self.assertFalse(delivery.read_object(self.notice)["device_delivery_verified"])

    def test_matching_origin_does_not_excuse_changed_inventory(self):
        self.prepare_delivery()
        with (self.raw/"model_equity.csv").open("ab") as stream:
            stream.write(b"extra row\n")
        self.git("add","--","published")
        self.git("commit","-qm","Mismatched synthetic inventory")
        self.bind_local_origin()
        with self.assertRaises(ValueError):
            self.record()
        self.assertFalse(self.proof.exists())
        self.sender.assert_not_called()

    def test_mismatched_publication_and_changed_remote_block_dispatch(self):
        self.prepare_delivery()
        self.bind_local_origin()
        self.record()
        good = self.proof.read_bytes()
        for key,value in (("review_date","2026-12-15"),("source_commit",self.start)):
            delivery.write_object(self.proof,dict(json.loads(good),**{key:value}))
            with self.assertRaises(ValueError):
                self.notify()
        self.proof.write_bytes(good)
        self.git("commit","--allow-empty","-qm","Local drift after proof")
        with self.assertRaises(RuntimeError):
            self.notify()
        self.assertFalse(self.notice.exists())
        self.sender.assert_not_called()

    def test_summary_change_with_identical_proposals_cannot_be_bound(self):
        self.prepare_delivery()
        self.bind_local_origin()
        original = self.review.read_bytes()
        changed = dict(json.loads(original), executive_summary=["Different local excerpt"])
        for content in (json.dumps(changed).encode(), original+b" "):
            self.review.write_bytes(content)
            self.assertRaises(ValueError,self.record)
            self.assertFalse(self.proof.exists())
        self.sender.assert_not_called()

    def test_different_review_same_date_cannot_be_bound(self):
        self.prepare_delivery()
        self.bind_local_origin()
        self.review.write_text(json.dumps(dict(review_date=DAY,proposals=[dict(self.proposal,title="Changed")])))
        with self.assertRaises(ValueError):
            self.record()
        self.assertFalse(self.proof.exists())
