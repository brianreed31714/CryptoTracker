import unittest
from unittest.mock import patch
import sync_proposals_to_git as publisher


class Confirmation(unittest.TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = patch.object(publisher, "ROOT", Path(tmp.name))
        root.start()
        self.addCleanup(root.stop)

    def test_sanitized_diagnostics(self):
        import subprocess
        import json
        ok = lambda value: subprocess.CompletedProcess([], 0, value)
        failed = subprocess.CompletedProcess([], 128, "", "Authentication failed PRIVATE")
        replies = [ok("child"), ok("parent"), ok("file"), ok("parent refs/heads/main"),
                   failed, subprocess.TimeoutExpired(["git"], 25), ok("child refs/heads/main")]
        with patch("subprocess.run", side_effect=replies), patch("time.sleep"):
            publisher.publish_commit("parent", {"file"})
        raw = (publisher.ROOT / "deploy/state/proposal_git.jsonl").read_text()
        self.assertNotIn("PRIVATE", raw)
        events = [(x["operation"], x["category"]) for x in map(json.loads, raw.splitlines())]
        self.assertIn(("push", "authentication"), events)
        self.assertIn(("ls-remote", "timeout"), events)
        self.assertEqual(events[-1], ("readback", "confirmed"))

    def exercise(self, replies, count, allowed="file"):
        def git(argv, **kwargs):
            import subprocess
            reply = next(values)
            return subprocess.CompletedProcess(argv, int(reply is None), reply or "")
        values = iter(["child", "parent", "file", *replies])
        with patch("subprocess.run", side_effect=git) as run, patch("time.sleep"):
            try:
                publisher.publish_commit("parent", {allowed})
            finally:
                pushes = [c.args[0] for c in run.call_args_list if c.args[0][1] == "push"]
                self.assertEqual(pushes, [["git", "push", "origin", "child:refs/heads/main"]] * count)

    def test_lost_ack(self):
        self.exercise(["parent refs/heads/main", None, "child refs/heads/main"], 1)

    def test_retry(self):
        self.exercise(["parent refs/heads/main", None, "parent refs/heads/main", "", "child refs/heads/main"], 2)

    def test_diverged_or_offline(self):
        for responses in [["other refs/heads/main"], [None]*4]:
            with self.assertRaises(RuntimeError):
                self.exercise(responses, 0)

    def test_unexpected_file(self):
        with self.assertRaises(RuntimeError):
            self.exercise([], 0, "other")
