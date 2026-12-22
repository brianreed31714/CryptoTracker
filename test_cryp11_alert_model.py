import tempfile
import unittest
from pathlib import Path
from cryp11_alert_model import IncidentStore


class Alerts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fixture.db"
        self.store = self.open_store()

    def open_store(self):
        store = IncidentStore(self.path)
        self.addCleanup(store.db.close)
        return store

    def test_legacy_restart(self):
        payload = '{"A":{"attempt":1.5,"receipt":"ok"},"B":{"attempt":2},"C":{"attempt":3,"receipt":"unverified"}}'
        for owner in (self.store, self.open_store()):
            owner.seed_legacy(payload, {"A": "ok"})
            self.assertEqual(owner.pending(), [("B", 1, "OUTCOME_UNCERTAIN"),
                                               ("C", 1, "OUTCOME_UNCERTAIN")])
            for key in "ABC":
                self.assertIsNone(owner.claim(key, 9999))

    def test_legacy_rollback(self):
        for raw in ('{"A":{"attempt":1},"B":{"attempt":false}}',
                    '{"A":{"attempt":1},"B":{"attempt":NaN}}',
                    '{"A":{"attempt":1},"A":{"attempt":2}}',
                    '{"A":{"attempt":1},"B":{"attempt":2,"receipt":"wrong"}}'):
            with self.assertRaises(ValueError):
                self.store.seed_legacy(raw, {"B":"ok"})
            self.assertEqual(self.store.pending(), [])

    def test_existing_claim_preserved(self):
        self.store.claim("B", 4)
        with self.assertRaises(ValueError):
            self.store.seed_legacy('{"A":{"attempt":1},"B":{"attempt":2}}', {})
        self.assertEqual(self.store.pending(), [("B", 1, "OUTCOME_UNCERTAIN")])

    def test_response_lost(self):
        calls = []
        for now in (1, 301, 3601):
            if self.open_store().claim("A", now):
                calls.append("provider accepted without response")
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.store.pending(), [("A", 1, "OUTCOME_UNCERTAIN")])

    def test_crash_before_receipt(self):
        self.assertEqual(self.store.claim("A", 1), 1)
        self.store.db.close()
        resumed = self.open_store()
        self.assertIsNone(resumed.claim("A", 7200))
        self.assertTrue(resumed.pending())
        resumed.reconcile("A", 1, "ACCEPTED", "confirmed-receipt", 7201)
        self.assertFalse(resumed.pending())

    def test_rejection(self):
        self.store.claim("A", 0)
        self.store.reconcile("A", 1, "REJECTED", "definitive-rejection", 10)
        self.assertIsNone(self.store.claim("A", 309))
        self.assertEqual(self.open_store().claim("A", 310), 2)
        with self.assertRaises(ValueError):
            self.store.reconcile("A", 1, "ACCEPTED", "stale", 311)

    def test_acceptance(self):
        self.store.claim("A", 1)
        self.store.reconcile("A", 1, "ACCEPTED", "provider-receipt", 2)
        self.assertIsNone(self.open_store().claim("A", 4000))
        self.assertFalse(self.store.pending())

    def test_unknown_cannot_authorize_retry(self):
        self.store.claim("A", 0)
        for state, evidence in [("TIMEOUT","unknown"), ("REJECTED"," ")]:
            with self.assertRaises(ValueError):
                self.store.reconcile("A", 1, state, evidence, 301)
        self.assertIsNone(self.store.claim("A", 600))

    def test_concurrent_claim_and_retry(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        def contend(now):
            gate = Barrier(8, timeout=10)

            def claim(_):
                store = IncidentStore(self.path)
                try:
                    gate.wait()
                    return store.claim("shared", now)
                finally:
                    store.db.close()

            with ThreadPoolExecutor(max_workers=8) as pool:
                return list(pool.map(claim, range(8)))

        self.assertCountEqual(contend(1), [1] + [None]*7)
        self.store.reconcile("shared", 1, "REJECTED", "confirmed", 10)
        self.assertCountEqual(contend(310), [2] + [None]*7)
        self.assertEqual(contend(10000), [None]*8)

    def test_independent_escalation_after_restart(self):
        for name in ("private-a", "private-b", "private-c"):
            self.store.claim(name, 1)
        self.store.reconcile("private-b", 1, "REJECTED", "refused", 10)
        self.store.reconcile("private-c", 1, "ACCEPTED", "receipt", 10)
        report = self.open_store().escalation_report(309)
        self.assertNotIn("private", repr(report))
        self.assertNotIn("receipt", repr(report))
        self.assertEqual(report, self.open_store().escalation_report(309))
        self.assertEqual([r["action"] for r in report], ["MANUAL_RECONCILIATION", "BACKOFF"])
        later = self.open_store().escalation_report(310)
        self.assertEqual(later[0], report[0])
        self.assertEqual(later[1]["action"], "RETRY_ELIGIBLE")
        self.assertIsNone(self.store.claim("private-a", 10000))
