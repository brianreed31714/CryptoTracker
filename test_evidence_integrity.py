import hashlib
import os
import unittest
from evidence_integrity import GENERATED, REQUIRED, STOP, validate

DAY = "2026-12-16"


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.b = {n: b"{}" for n in GENERATED}
        self.b.update({"raw/"+n: b"date\r\n2026-12-16\r\n" for n in REQUIRED})
        self.b["raw/.gitattributes"] = b"/model_equity.csv -text\n/paper_trades.csv -text\n"
        self.b["raw/model_decisions.csv"] = b"date\n2026-12-16\n"
        hashes = {p: hashlib.sha256(b).hexdigest() for p,b in self.b.items()}
        self.m = dict(report_date=DAY, files={**dict.fromkeys(GENERATED,"generated"),
                      **dict.fromkeys(REQUIRED,1)}, published_sha256=hashes,
                      local_only_counts={"confirmation_feed_log.csv":200},
                      stop_extracts={n:dict(rows=1,source=n,report_date=DAY,
                      sanitized_sha256=hashes["raw/"+n]) for n in STOP})

    def test_clean(self):
        validate(DAY,self.m,self.b)

    def test_omit_required_even_if_undeclared(self):
        del self.m["files"]["model_decisions.csv"]
        del self.b["raw/model_decisions.csv"]
        del self.m["published_sha256"]["raw/model_decisions.csv"]
        self.assertRaises(ValueError,validate,DAY,self.m,self.b)

    def test_bad_inventory(self):
        for path in ("raw/confirmation_feed_log.csv","extra"):
            self.assertRaises(ValueError,validate,DAY,self.m,{**self.b,path:b"private"})

    def test_receipt(self):
        self.m["stop_extracts"]["paper_trades.csv"]["sanitized_sha256"]="0"*64
        self.assertRaises(ValueError,validate,DAY,self.m,self.b)

    def test_mutation(self):
        self.b["raw/model_equity.csv"]=b"date\n2026-12-16\n"
        self.assertRaises(ValueError,validate,DAY,self.m,self.b)

    def test_bad_classification(self):
        self.m["local_only_counts"]["paper_trades.csv"]=1
        self.assertRaises(ValueError,validate,DAY,self.m,self.b)

    def test_index_and_later_tree(self):
        import json
        import subprocess
        import tempfile
        from pathlib import Path
        from evidence_integrity import verify_tree

        with tempfile.TemporaryDirectory() as root:
            def git(*args):
                return subprocess.check_output(["git", "-c", "core.autocrlf=true", *args],
                                               cwd=root, env=os.environ.copy()).decode().strip()
            git("init", "-q")
            dest = Path(root, "published", "daily", DAY)
            (dest / "raw").mkdir(parents=True)
            Path(root, ".gitignore").write_text("confirmation_feed_log*.csv\n")
            (dest / "raw/confirmation_feed_log.csv").write_bytes(b"private")
            for name, data in self.b.items():
                (dest / name).write_bytes(data)
            (dest / "manifest.json").write_text(json.dumps(self.m))
            git("add", "--", "published")
            snapshot = git("write-tree")
            verify_tree(root, snapshot, DAY, self.m)
            (dest / "raw/model_equity.csv").write_bytes(b"date\n2026-12-16\n")
            git("add", "--", "published")
            self.assertRaises(ValueError, verify_tree, root, git("write-tree"), DAY, self.m)
