"""Disposable cutover rehearsal. No host snapshots, transport or live Jira."""
import json
import sqlite3
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock
from cryp11_integration import Coordinator, Evidence, legacy_plan


def rollback_report(path):
    # A pre-cutover snapshot would lose new attempts. Read the latest database
    # without creating a missing file or enabling the former retry loop.
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Untrusted evidence")
        incidents = db.execute("SELECT incident,attempt,status FROM incidents ORDER BY incident")
        rows = [(sha256(k.encode()).hexdigest(), n, state) for k, n, state in incidents]
        outbox = db.execute("SELECT marker,state FROM outbox ORDER BY marker").fetchall()
        return dict(transport_enabled=False, incidents=rows, outbox=outbox)
    finally:
        db.close()


class Cutover(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.source = root / "fixture.json"
        self.raw = b'{"old":{"attempt":1,"receipt":"proof"},"lost":{"attempt":2}}'
        self.source.write_bytes(self.raw)
        self.path = root / "candidate.db"
        self.lookup = lambda k, n: Evidence("old", 1, "ACCEPTED", "proof") if k == "old" else None
        self.plan = legacy_plan(self.raw, self.lookup)

    def stage(self):
        raw = self.source.read_bytes()
        if sha256(raw).hexdigest() != self.plan["source_sha256"]:
            raise ValueError("Legacy source changed")
        self.path.touch(exist_ok=False)
        owner = Coordinator(self.path, self.lookup)
        self.addCleanup(owner.db.close)
        owner._store.seed_legacy(raw, {})
        for key, record in json.loads(raw).items():
            proof = self.lookup(key, 1)
            if (type(proof) is Evidence and proof.incident == key
                    and type(proof.attempt) is int and proof.attempt == 1
                    and proof.receipt == record.get("receipt") and proof.outcome == "ACCEPTED"):
                owner._store.reconcile(key, 1, "ACCEPTED", proof.receipt, 3)
        if owner._store.escalation_report(0) != self.plan["unresolved"]:
            raise ValueError("Preview drift")
        return owner

    def test_rollback_retains_post_cutover_claim_and_outbox(self):
        owner = self.stage()
        self.assertIsNone(owner.reserve("old", 4))
        self.assertIsNone(owner.reserve("lost", 4))
        self.assertEqual(owner.reserve("new", 4), 1)
        jira = Mock()
        jira.preflight.return_value = True
        jira.find_exact.return_value = False
        jira.post.side_effect = TimeoutError
        owner.callback(5, jira)
        owner.db.close()
        before = self.path.read_bytes()
        report = rollback_report(self.path)
        self.assertFalse(report["transport_enabled"])
        self.assertEqual([r[2] for r in report["incidents"]],
                         ["OUTCOME_UNCERTAIN", "OUTCOME_UNCERTAIN", "ACCEPTED"])
        self.assertEqual([r[1] for r in report["outbox"]], ["UNCERTAIN"] * 2)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.source.read_bytes(), self.raw)
        resumed = Coordinator(self.path, self.lookup)
        self.addCleanup(resumed.db.close)
        for key in ("new", "lost", "old"):
            self.assertIsNone(resumed.reserve(key, 3601))
        self.assertEqual(len(resumed.callback(3601, jira)), 2)
        self.assertEqual(jira.post.call_count, 2)

    def test_crash_before_post(self):
        owner = self.stage()
        jira = Mock()
        jira.find_exact.return_value = False
        jira.preflight.return_value = True
        with self.assertRaises(SystemExit):
            owner.callback(4, jira, after_claim=Mock(side_effect=SystemExit))
        owner.db.close()
        resumed = Coordinator(self.path, self.lookup)
        self.addCleanup(resumed.db.close)
        for now in (5, 3605):
            row = resumed.callback(now, jira)[0]
            self.assertEqual(row["delivery"], "CHECK_REQUIRED")
            self.assertIn("No repost", row["operator"])
        jira.post.assert_not_called()
        jira.find_exact.return_value = True
        self.assertEqual(resumed.callback(3610, jira)[0]["delivery"], "VISIBLE")
        self.assertIsNone(resumed.reserve("lost", 3611))

    def test_preflight_refused_then_ambiguous_post(self):
        owner = self.stage()
        jira = Mock()
        jira.find_exact.return_value = False
        jira.preflight.return_value = False
        self.assertIn("preflight", owner.callback(4, jira)[0]["operator"])
        jira.post.assert_not_called()
        self.assertEqual(rollback_report(self.path)["outbox"], [])
        jira.preflight.return_value = True
        jira.post.side_effect = TimeoutError
        self.assertEqual(owner.callback(5, jira)[0]["delivery"], "CHECK_REQUIRED")
        owner.db.close()
        resumed = Coordinator(self.path, self.lookup)
        self.addCleanup(resumed.db.close)
        self.assertIn("No repost", resumed.callback(700, jira)[0]["operator"])
        jira.post.assert_called_once()
        self.assertIsNone(resumed.reserve("lost", 701))

    def test_changed_source_blocks_staging(self):
        self.source.write_bytes(self.raw + b" ")
        with self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.path.exists())

    def test_no_overwrite(self):
        self.stage()
        with self.assertRaises(FileExistsError):
            self.stage()

    def test_evidence_drift_blocks_activation(self):
        self.lookup = lambda k, n: Evidence("wrong", 1, "ACCEPTED", "proof")
        with self.assertRaisesRegex(ValueError, "Preview drift"):
            self.stage()

    def test_missing_or_corrupt_state_blocks_rollback(self):
        with self.assertRaises(sqlite3.Error):
            rollback_report(self.path)
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"broken")
        with self.assertRaises(sqlite3.Error):
            rollback_report(self.path)
