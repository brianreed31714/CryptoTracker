import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

from report_artifacts import claim, prepare_artifacts


class ArtifactOwnership(unittest.TestCase):
    day = "2026-12-15"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.eod = self.root / "eod"
        self.eod.mkdir()
        folder = self.root / "crypto_performance"
        folder.mkdir()
        self.files = (folder / (self.day+"-all15-report.html"),
                      self.eod / (self.day+"-all15-report.json"),
                      self.eod / (self.day+"-all15-report.md"))
        self.lock = self.eod / (self.day+"-email-send.lock")
        self.receipt = self.eod / (self.day+"-email-delivery.json")
        self.sender = Mock()

    def write(self, path, value):
        path.write_text(json.dumps(value), encoding="utf-8")

    def run_attempt(self, partial=False):
        def acquire(eod, day, digest):
            return claim(eod, day, dict(date=day, report_html_sha256=digest), self.write)

        def write(path, value):
            if partial and path == self.files[1]:
                path.write_bytes(b"{")
                raise OSError("interrupted JSON write")
            self.write(path, value)

        def verify(html, data, md, *args):
            return {k: sha256(p.read_bytes()).hexdigest()
                    for k, p in zip(("html","json","markdown"), (html,data,md))}

        facts = dict(date=self.day, html_sha256=sha256(b"body").hexdigest())
        attempt = prepare_artifacts(self.root, self.day, "body", facts, "notes",
                                    acquire=acquire, write=write, verify=verify)
        self.sender(attempt)

    def test_loser_preserves_all_files(self):
        for path in self.files:
            path.write_bytes(b"winner")
        self.lock.touch()
        with self.assertRaises(RuntimeError):
            self.run_attempt()
        self.assertEqual([p.read_bytes() for p in self.files], [b"winner"] * 3)
        self.sender.assert_not_called()

    def test_interrupted_json_is_not_acceptance(self):
        with self.assertRaises(OSError):
            self.run_attempt(partial=True)
        record = json.loads(self.receipt.read_bytes())
        self.assertEqual(record["status"], "PREPARATION_FAILED")
        self.assertFalse(record["email_accepted"])
        self.assertTrue(self.lock.exists())
        with self.assertRaises(RuntimeError):
            self.run_attempt()
        self.assertEqual(self.files[1].read_bytes(), b"{")
        self.assertFalse(self.files[2].exists())
        self.sender.assert_not_called()

    def test_unknown_or_accepted_receipt_blocks_repeat(self):
        self.run_attempt()
        record = json.loads(self.receipt.read_bytes())
        self.assertEqual(record["status"], "ATTEMPTING")
        self.assertFalse(record["email_accepted"])
        with self.assertRaises(RuntimeError):
            self.run_attempt()
        self.write(self.receipt, dict(record, status="EMAIL_API_ACCEPTED", email_accepted=True))
        with self.assertRaises(RuntimeError):
            self.run_attempt()
        self.sender.assert_called_once()

class DeliveryRecovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.day = "2026-12-15"
        self.receipt = self.root / (self.day + "-email-delivery.json")
        self.lock = self.root / (self.day + "-email-send.lock")
        owner = dict(date=self.day, subject="report", recipient="fixture", attempt_id="one",
                     attempted_at_utc="2026-12-16T00:00:00Z", report_html_sha256="a"*64)
        claim(self.root, self.day, owner, self.write)
        self.prior = dict(owner, status="OUTCOME_UNCERTAIN", gmail_id="id",
                          prepared_artifact_sha256=dict.fromkeys(("html", "json", "markdown"), "a"*64))
        self.write(self.receipt, self.prior)
        self.match = dict(id="id", subject="report", to=["fixture"], labels=["SENT"])
        self.lookup = Mock(return_value=[self.match])

    def write(self, path, record):
        path.write_text(json.dumps(record), encoding="utf-8")

    def recover(self):
        from datetime import datetime, timezone
        from report_artifacts import recover_delivery
        return recover_delivery(self.root, self.day, "report", "fixture", self.lookup,
                                self.write, lambda: datetime.now(timezone.utc))

    def blocked(self):
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        with self.assertRaises(RuntimeError):
            self.recover()
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})

    def test_invalid_or_unbound_never_queries(self):
        for raw in ("{", "[]", '{"a":1,"a":2}', '{"x":NaN}'):
            self.receipt.write_text(raw)
            self.blocked()
        for changes in (dict(status="UNKNOWN"), dict(status="PREPARING"),
                        dict(status="PREPARATION_FAILED"), dict(status="ATTEMPTING"),
                        dict(gmail_id=None), dict(email_accepted="false"),
                        dict(attempt_id="other"), dict(prepared_artifact_sha256={})):
            self.write(self.receipt, dict(self.prior, **changes))
            self.blocked()
        self.receipt.unlink()
        self.blocked()
        self.lookup.assert_not_called()

    def test_only_one_bound_sent_result_can_confirm(self):
        for results in ([], [self.match]*2, [dict(self.match, id="other")],
                        [dict(self.match, subject="other")], [dict(self.match, labels=[])],
                        [dict(self.match, to=["fixture", "other"])]):
            self.lookup.return_value = results
            self.blocked()
        self.lookup.return_value = [self.match]
        self.assertTrue(self.recover()["no_resend"])
        self.lookup.reset_mock()
        self.assertEqual(self.recover()["status"], "ALREADY_ACCEPTED")
        self.lookup.assert_not_called()

    def test_unowned_sent_match_never_creates_receipt(self):
        self.receipt.unlink()
        self.lock.unlink()
        self.blocked()
        self.lookup.return_value = []
        self.assertIsNone(self.recover())
