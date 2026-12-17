import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from cryp11_normal import handle, Coordinator


class Normal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "offline.db"
        self.route = Mock(return_value=(200, b'{"status":1,"request":"req-123"}'))
        self.jira = Mock()
        self.jira.find_exact.return_value = False
        self.jira.preflight.return_value = True

    def call(self, t=0, key="private"):
        return handle(self.path, key, "secret", t, self.route, self.jira)

    def test_success_bound_before_return(self):
        def reply(message, *, timeout):
            other = Coordinator(self.path, None)
            try:
                self.assertEqual(other._store.pending(), [("private", 1, "OUTCOME_UNCERTAIN")])
            finally:
                other.db.close()
            return self.route.return_value
        self.route.side_effect = reply
        self.assertEqual(self.call(), ("API_ACCEPTED", []))
        self.assertEqual(self.call(900), ("SUPPRESSED", []))
        self.route.assert_called_once_with("secret", timeout=10)
        self.jira.post.assert_not_called()

    def test_ambiguous_and_lost_jira_reply(self):
        self.route.side_effect = TimeoutError
        self.jira.post.side_effect = TimeoutError
        self.assertEqual(self.call()[0], "OUTCOME_UNCERTAIN")
        self.assertEqual(self.call(900)[1][0]["delivery"], "CHECK_REQUIRED")
        self.jira.find_exact.return_value = True
        self.assertEqual(self.call(901)[1][0]["delivery"], "VISIBLE")
        self.route.assert_called_once()
        self.jira.post.assert_called_once()
        self.assertNotIn("private", str(self.jira.post.call_args))
        self.assertNotIn("secret", str(self.jira.post.call_args))

    def test_client_failure_and_continue(self):
        class ClientError(Exception):
            pass
        self.route.side_effect = [RuntimeError("secret"), ClientError(), self.route.return_value]
        with self.assertLogs("cryp11_normal") as logs:
            for key in ("A", "B"):
                self.assertEqual(self.call(key=key)[0], "OUTCOME_UNCERTAIN")
                self.assertEqual(self.call(901, key)[0], "SUPPRESSED")
        self.assertNotIn("secret", str(logs.output))
        self.assertEqual(self.call(key="C")[0], "API_ACCEPTED")
        self.assertEqual(self.route.call_count, 3)
        self.assertEqual(self.jira.post.call_count, 2)

    def test_decode_failure(self):
        with patch("cryp11_normal.json.loads", side_effect=RuntimeError()):
            self.assertEqual(self.call()[0], "OUTCOME_UNCERTAIN")
        self.assertEqual(self.call(901)[0], "SUPPRESSED")
        self.jira.post.assert_called_once()
        self.route.assert_called_once()

    def test_deadline(self):
        with patch("cryp11_normal.monotonic", side_effect=[0, 10]):
            self.assertEqual(self.call()[0], "OUTCOME_UNCERTAIN")
        self.jira.post.assert_called_once()

    def test_invariant_visible(self):
        with patch("cryp11_alert_model.IncidentStore.reconcile", side_effect=RuntimeError("invariant")):
            with self.assertRaisesRegex(RuntimeError, "invariant"):
                self.call()
        self.jira.post.assert_called_once()
        self.assertEqual(self.call(901)[0], "SUPPRESSED")
        self.route.assert_called_once()

    def test_invalid_replies(self):
        for i, response in enumerate([(500, self.route.return_value[1]), (200, b'{}'),
                (200, b'{"status":true,"request":"x"}'), (200, b'{"status":1,"request":" "}'),
                (200, b'{"status":0,"status":1,"request":"x"}'), (200, b'bad')]):
            self.route.return_value = response
            self.assertEqual(self.call(key=str(i))[0], "OUTCOME_UNCERTAIN")
            self.assertEqual(self.call(999, str(i))[0], "SUPPRESSED")
        self.assertEqual(self.route.call_count, 6)
        self.assertEqual(self.jira.post.call_count, 6)
