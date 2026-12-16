import unittest
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch
import sync_proposals_to_git as publisher


class Confirmation(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows batch integration")
    def test_isolated_review_batch(self):
        """Execute the batch in an empty temp root with no live Git or delivery."""
        tmp = publisher.ROOT
        source = Path(__file__).resolve().parent
        batch = "run_daily_model_review.bat"
        (tmp / batch).write_bytes((source / batch).read_bytes())
        (tmp / "review_delivery.py").write_text("def require_completed_crypto_day(day): pass")
        for script in ("proposal_registry.py", "build_daily_review_bundle.py"):
            (tmp / script).write_text("pass")
        (tmp / "infrastructure").mkdir()
        (tmp / "infrastructure/__init__.py").touch()
        (tmp / "infrastructure/windows_activation_attestation.py").write_text("pass")
        (tmp / "isolated_sync.py").write_bytes((source / "sync_proposals_to_git.py").read_bytes())
        (tmp / "sync_proposals_to_git.py").write_text("""
import os, subprocess
def fake(cmd, **kwargs):
    assert cmd[0] == 'git'
    answers = {'rev-parse':'local', 'diff':'', 'add':'', 'branch':'main',
               'ls-remote':os.environ['TEST_REMOTE'] + ' refs/heads/main'}
    return subprocess.CompletedProcess(cmd, 0, answers[cmd[1]], '')
subprocess.run = fake
import isolated_sync
isolated_sync.main()
""")
        stub = """
import sys, os
from pathlib import Path
phase = 'evidence' if sys.argv[0].endswith('publish_daily_evidence.py') else sys.argv[-1]
with Path('trace').open('a') as log:
    print(phase, file=log)
if phase == os.environ['TEST_FAILURE']:
    sys.exit(1)
"""
        for script in ("publish_daily_evidence.py", "daily_model_review.py"):
            (tmp / script).write_text(stub)
        for remote, failure, expected, phases in [
            ("parent", "", 1, []),
            ("diverged", "", 1, []),
            ("local", "evidence", 1, ["evidence"]),
            ("local", "--record-publication", 4, ["evidence", "--record-publication"]),
            ("local", "--notify-only", 4, ["evidence", "--record-publication", "--notify-only"]),
            ("local", "", 0, ["evidence", "--record-publication", "--notify-only"]),
        ]:
            with self.subTest(remote=remote, failure=failure):
                trace = tmp / "trace"
                trace.write_text("")
                env = dict(os.environ, TEST_REMOTE=remote, TEST_FAILURE=failure,
                           PYTHONPATH="", PYTHONNOUSERSITE="1", PATH=str(Path(sys.executable).parent))
                result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", batch, "2026-12-14"],
                                        cwd=tmp, env=env, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual(trace.read_text().splitlines(), ["--defer-notification", *phases])

    def test_clean_proposal_gate_before_dated_evidence(self):
        import subprocess
        from pathlib import Path
        batch = Path(__file__).with_name("run_daily_model_review.bat").read_text()
        steps = [line.strip() for line in batch.splitlines()
                 if line.strip().startswith(("python ", "if errorlevel"))]
        sync = next(i for i, line in enumerate(steps) if line.startswith("python sync_proposals"))
        self.assertEqual(steps[sync + 1], "if errorlevel 1 goto :fail")
        self.assertTrue(steps[sync + 2].startswith("python publish_daily_evidence.py"))
        self.assertEqual(steps[sync + 3], "if errorlevel 1 goto :fail")
        self.assertIn("--record-publication", steps[sync + 4])
        self.assertIn("--notify-only", steps[sync + 6])
        for remote, code, aligned in [
            ("local refs/heads/main", 0, True),
            ("parent refs/heads/main", 0, False),
            ("other refs/heads/main", 0, False),
            ("local refs/heads/main", 128, False),
            ("", 0, False),
        ]:
            with self.subTest(remote=remote, code=code):
                def git(cmd, **kwargs):
                    if cmd[1] == "ls-remote":
                        self.assertEqual(kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
                        return subprocess.CompletedProcess(cmd, code, remote, "")
                    self.assertIn(cmd[1], ("rev-parse", "add", "diff", "branch"))
                    return subprocess.CompletedProcess(cmd, 0, {"branch":"main", "rev-parse":"local"}.get(cmd[1], ""))
                with patch("sys.argv", ["sync"]), patch("subprocess.run", side_effect=git):
                    if aligned:
                        publisher.main()
                    else:
                        with self.assertRaises(RuntimeError):
                            publisher.main()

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
