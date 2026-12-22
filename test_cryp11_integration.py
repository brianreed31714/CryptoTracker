import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from cryp11_integration import Coordinator, Evidence, legacy_plan, operator_readback


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        self.lookup = Mock(return_value=None)
        self.jira = Mock()
        self.jira.preflight.return_value = True
        self.jira.find_exact.return_value = False
        self.c = self.open()
        self.assertEqual(self.c.reserve("A", 0), 1)

    def open(self):
        owner = Coordinator(self.path, self.lookup)
        self.addCleanup(owner.db.close)
        return owner

    def test_readback_is_local_redacted_and_non_mutating(self):
        missing = self.path.with_name("missing.db")
        with self.assertRaises(FileNotFoundError):
            operator_readback(missing)
        self.assertFalse(missing.exists())
        self.lookup.side_effect = [Evidence("A", 1, "ACCEPTED", "private-one"),
                                   Evidence("A", 1, "REJECTED", "private-two")]
        self.c.verify("A", 1, 1)
        self.c.verify("A", 1, 2)
        self.c.reserve("private-other", 3)
        expected = self.c.manual_review()
        ordinary = self.c._store.escalation_report(3)
        self.c.db.close()
        before = self.path.read_bytes()
        result = operator_readback(self.path)
        self.assertEqual(result, dict(scope="LOCAL_ONLY", unresolved=1, holds=ordinary, manual_review=expected))
        self.assertEqual(result["manual_review"][0]["status"], "CONFLICT")
        self.assertNotIn("private", str(result))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIsNone(self.open().reserve("A", 900))

    def test_multiple_holds_include_current_attempt_and_prior_conflict(self):
        self.lookup.return_value = Evidence("A", 1, "REJECTED", "private")
        self.assertTrue(self.c.verify("A", 1, 1))
        self.assertEqual(self.c.reserve("A", 301), 2)
        self.c.reserve("B", 302)
        self.lookup.return_value = Evidence("A", 1, "ACCEPTED", "other")
        self.assertEqual(self.c.verify("A", 1, 303).value, "CONFLICT")
        snapshot = operator_readback(self.path)
        self.assertEqual(snapshot["unresolved"], 2)
        a, b = snapshot["holds"]
        self.assertEqual((a["key"], a["attempt"], a["action"]),
                         (snapshot["manual_review"][0]["key"], 2, "MANUAL_REVIEW"))
        self.assertEqual(snapshot["manual_review"][0]["attempt"], 1)
        self.assertEqual([b], self.c._store.escalation_report(304))
        self.assertNotEqual(a["key"], b["key"])
        self.assertIsNone(self.open().reserve("A", 900))
        self.assertIsNone(self.open().reserve("B", 900))

    def test_missing_authority_or_malformed_receipt_keeps_hold(self):
        for receipt in (" secret", "secret\n", "secret\x00"):
            self.lookup.return_value = Evidence("A", 1, "REJECTED", receipt)
            self.assertEqual(self.c.verify("A", 1, 3).value, "UNVERIFIED")
        self.c.lookup = None
        self.assertEqual(self.c.verify("A", 1, 4).value, "UNVERIFIED")
        self.assertIsNone(self.open().reserve("A", 900))

    def test_exact_authority_only(self):
        for proof in (None, "ACCEPTED", Evidence("B", 1, "ACCEPTED", "r"),
                      Evidence("A", 2, "REJECTED", "r"), Evidence("A", 1, "UNKNOWN", "r"),
                      Evidence("A", True, "ACCEPTED", "r"), Evidence("A", 1, "ACCEPTED", "")):
            self.lookup.return_value = proof
            self.assertFalse(self.c.verify("A", 1, 3))
        self.lookup.side_effect = TimeoutError
        self.assertFalse(self.c.verify("A", 1, 4))
        self.assertIsNone(self.open().reserve("A", 500))

    def test_repeat_conflict_and_continue(self):
        self.c.reserve("B", 0)
        self.c.reserve("C", 0)
        accepted = Evidence("A", 1, "ACCEPTED", "r")
        self.lookup.side_effect = [accepted, accepted, Evidence("A", 1, "REJECTED", "x"),
                                   Evidence("A", 1, "ACCEPTED", "other"),
                                   Evidence("B", 1, "ACCEPTED", "b")]
        self.assertTrue(self.c.verify("A", 1, 2))
        results, rows = self.open().poll_callback(10, self.jira, [("A", 1)]*3 + [("B", 1)])
        self.assertEqual(results, ["ALREADY_RESOLVED", "CONFLICT", "CONFLICT", "APPLIED"])
        self.assertEqual([row["action"] for row in rows], ["MANUAL_RECONCILIATION", "MANUAL_REVIEW"])
        self.assertEqual(rows[1:], self.open().manual_review())
        self.assertEqual(self.c.db.execute("SELECT changed,evidence FROM incidents WHERE incident='A'").fetchone(), (2, "r"))
        self.jira.post.assert_called_once()
        for key in "ABC":
            self.assertIsNone(self.c.reserve(key, 900))

    def test_stale_after_rejection(self):
        self.lookup.return_value = Evidence("A", 1, "REJECTED", "r")
        self.assertTrue(self.c.verify("A", 1, 1))
        self.assertEqual(self.c.verify("A", 1, 25).value, "ALREADY_RESOLVED")
        self.assertEqual(self.c.reserve("A", 301), 2)
        self.assertEqual(self.c.verify("A", 1, 400).value, "STALE")
        self.assertIsNone(self.c.reserve("A", 1000))

    def test_late_acceptance_after_retry(self):
        self.lookup.return_value = Evidence("A", 1, "REJECTED", "r1")
        self.assertTrue(self.c.verify("A", 1, 1))
        self.assertEqual(self.c.reserve("A", 301), 2)
        self.c.db.close()
        owner = self.open()
        self.lookup.return_value = Evidence("A", 1, "ACCEPTED", "late")
        for _ in range(2):
            self.assertEqual(owner.verify("A", 1, 302).value, "CONFLICT")
        self.assertEqual(owner._store.pending(), [("A", 2, "OUTCOME_UNCERTAIN")])
        owner.db.close()
        owner = self.open()
        rows = owner.callback(303, self.jira)
        self.assertEqual([(r["attempt"], r["action"]) for r in rows], [(1, "MANUAL_REVIEW")])
        self.lookup.return_value = Evidence("A", 2, "REJECTED", "r2")
        self.assertTrue(owner.verify("A", 2, 304))
        owner.db.close()
        owner = self.open()
        self.assertIsNone(owner.reserve("A", 604))
        self.assertEqual(rows[0]["current_status"], "OUTCOME_UNCERTAIN")
        self.assertEqual(owner.callback(604, self.jira),
                         [dict(rows[0], current_attempt=2, current_status="REJECTED")])
        self.assertEqual(owner.db.execute("SELECT * FROM disputed_proofs").fetchall(),
                         [("A", 1, "ACCEPTED", "late")])
        self.assertEqual(owner.db.execute("SELECT attempt,evidence FROM definitive_history ORDER BY attempt").fetchall(),
                         [(1, "r1"), (2, "r2")])
        self.jira.post.assert_not_called()

    def test_pre_upgrade_gap(self):
        with self.c.db:
            self.c.db.execute("UPDATE incidents SET attempt=3,status='REJECTED',evidence='r3'")
        for _ in range(2):
            owner = self.open()
            self.assertIsNone(owner.reserve("A", 900))
            row, = owner.callback(900, self.jira)
            self.assertEqual((row["status"], row["attempt"], row["current_attempt"]),
                             ("HISTORY_GAP", 1, 3))
            self.assertEqual(owner.db.execute("SELECT attempt FROM definitive_history").fetchall(), [(3,)])
            owner.db.close()
        self.jira.post.assert_not_called()

    def test_migration_contradictions(self):
        for project in ("CRYP", "STOCK"):
            for case, prior, current, receipt, disputed in (
                    ("current", "REJECTED", "ACCEPTED", "a2", 2),
                    ("prior", "ACCEPTED", "REJECTED", "r2", 1),
                    ("receipt", "REJECTED", "REJECTED", "other", 2)):
                with self.subTest(project=project, case=case):
                    self.path = self.path.with_name(project + case + ".db")
                    seed = self.open()
                    with seed.db:
                        seed.db.execute("INSERT INTO incidents VALUES (?,2,'REJECTED',100,'r2')", (project,))
                        seed.db.executemany("INSERT INTO definitive_history VALUES (?,?,?,?)",
                                            [(project, 1, prior, "r1"), (project, 2, current, receipt)])
                    seed.db.close()
                    for now in (400, 900):
                        owner = self.open()
                        self.assertIsNone(owner.reserve(project, now))
                        row, = owner.callback(now, self.jira)
                        self.assertEqual((row["status"], row["attempt"]), ("CONFLICT", disputed))
                        self.assertEqual(owner.db.execute("SELECT attempt,status,evidence FROM incidents").fetchone(),
                                         (2, "REJECTED", "r2"))
                        self.assertEqual(owner.db.execute("SELECT status,evidence FROM definitive_history ORDER BY attempt").fetchall(),
                                         [(prior, "r1"), (current, receipt)])
                        owner.db.close()
        self.jira.post.assert_not_called()

    def test_resolution_during_lookup(self):
        other = self.open()
        def race(key, attempt):
            other._store.reconcile(key, attempt, "ACCEPTED", "r", 2)
            return Evidence(key, attempt, "REJECTED", "x")
        self.lookup.side_effect = race
        dispositions, rows = self.c.poll_callback(3, self.jira, [("A", 1)])
        self.assertEqual(dispositions, ["CONFLICT"])
        self.assertEqual(rows[0]["delivery"], "LOCAL_ONLY")
        self.assertEqual(rows, self.open().callback(999, self.jira))
        self.jira.post.assert_not_called()
        self.assertIsNone(self.c.reserve("A", 999))

    def test_disputed_rejection_hold(self):
        self.lookup.return_value = Evidence("A", 1, "REJECTED", "r")
        self.assertTrue(self.c.verify("A", 1, 2))
        self.lookup.return_value = Evidence("A", 1, "ACCEPTED", "private-receipt")
        for owner in (self.c, self.open()):
            self.assertEqual(owner.verify("A", 1, 3).value, "CONFLICT")
        owner = self.open()
        self.assertIsNone(owner.reserve("A", 999))
        rows = owner.callback(999, self.jira)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "CONFLICT")
        self.assertNotIn("private-receipt", str(rows))
        self.jira.find_exact.assert_not_called()
        self.jira.post.assert_not_called()

    def test_verified_outcomes(self):
        self.lookup.return_value = Evidence("A", 1, "REJECTED", "r1")
        self.assertTrue(self.c.verify("A", 1, 10))
        self.assertIsNone(self.c.reserve("A", 309))
        self.assertEqual(self.c.reserve("A", 310), 2)
        self.assertFalse(self.c.verify("A", 2, 311))
        self.lookup.return_value = Evidence("A", 2, "ACCEPTED", "r2")
        self.assertTrue(self.c.verify("A", 2, 312))
        self.assertFalse(self.open().callback(800, self.jira))

    def test_lost_post_response_and_restart(self):
        self.jira.post.side_effect = TimeoutError
        for owner in (self.c, self.open()):
            row = owner.callback(20, self.jira)[0]
            self.assertEqual(row["delivery"], "CHECK_REQUIRED")
        self.jira.find_exact.return_value = True
        self.assertEqual(self.open().callback(22, self.jira)[0]["delivery"], "VISIBLE")
        self.jira.post.assert_called_once()

    def test_read_failure_then_recovery(self):
        self.jira.find_exact.side_effect = [OSError(), False, True, True]
        self.assertEqual(self.c.callback(10, self.jira)[0]["delivery"], "CHECK_REQUIRED")
        self.jira.post.assert_not_called()
        for owner in (self.open(), self.open()):
            self.assertEqual(owner.callback(11, self.jira)[0]["delivery"], "VISIBLE")
        self.jira.post.assert_called_once()

    def test_dry_run_no_change(self):
        raw = b'{"A":{"attempt":2,"receipt":"r"},"B":{"attempt":3}}'
        self.lookup.side_effect = [Evidence("A", 1, "ACCEPTED", "r"), TimeoutError()]
        before = self.path.read_bytes()
        plan = legacy_plan(raw, self.lookup)
        self.assertEqual(plan["total"], 2)
        self.assertEqual(len(plan["unresolved"]), 1)
        self.assertEqual(before, self.path.read_bytes())
        self.assertIsNone(self.c.reserve("A", 400))
