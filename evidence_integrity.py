"""Check daily evidence directly from immutable Git trees, including index snapshots."""
import csv
import hashlib
import io
import json
import os
import subprocess
from datetime import date

STOP = {"model_equity.csv", "paper_trades.csv"}
REQUIRED = STOP | {"model_decisions.csv"}
GENERATED = {"main_book_equity.json", "quality_audit.json"} | {
    stem + ext for stem in ("stop_forensics", "shadow_experiments",
                            "improvement_diagnostics", "liquidation_mtm_readiness")
    for ext in (".json", ".md")
}


def local_names(day):
    return {"confirmation_feed_log.csv", "reacceleration_watch_log.csv",
            "surge_followup_log.csv", "ai_confirmation_log.csv",
            f"trades_{day}.csv", f"missed_opportunities_{day}.csv"}


def check(condition):
    if not condition:
        raise ValueError("Daily evidence integrity check failed")


def validate(day, manifest, blobs):
    check(date.fromisoformat(day).isoformat() == day and manifest["report_date"] == day)
    files = manifest["files"]
    private = manifest["local_only_counts"]
    check(set(private) <= local_names(day))
    check(all(type(v) is int and v >= 0 for v in private.values()))
    optional = {"candidate_observations.csv", "shadow_trades.csv", "surge_followup_audit.csv",
                "discovery_source_log.csv", "x_api_usage_log.csv", "missed_opportunity_audit.csv",
                f"luna_outcomes_{day}.csv"}
    check(REQUIRED | GENERATED <= set(files) <= REQUIRED | GENERATED | optional)
    paths = {("raw/" if n.endswith(".csv") else "") + n: n for n in files}
    allowed = set(paths) | {"raw/.gitattributes"}
    allowed.update(set(blobs) & {"campaign_summary.json", "paper_summary.json", "paper_summary.md"})
    check(set(blobs) == allowed)
    check(manifest["published_sha256"] ==
          {p: hashlib.sha256(b).hexdigest() for p, b in blobs.items()})
    check(blobs["raw/.gitattributes"] == b"/model_equity.csv -text\n/paper_trades.csv -text\n")
    check(set(manifest["stop_extracts"]) == STOP)
    for path, name in paths.items():
        if name in GENERATED:
            check(files[name] == "generated")
            continue
        reader = csv.DictReader(io.StringIO(blobs[path].decode("utf-8-sig"), newline=""), strict=True)
        check(reader.fieldnames and len(reader.fieldnames) == len(set(reader.fieldnames)))
        count = 0
        for row in reader:
            check(None not in row and None not in row.values())
            if name in REQUIRED:
                check(row.get("date") == day)
            count += 1
        check(type(files[name]) is int and files[name] == count)
        if name in STOP:
            receipt = manifest["stop_extracts"][name]
            check(receipt["report_date"] == day and receipt["source"] == name and
                  type(receipt["rows"]) is int and receipt["rows"] == count and
                  receipt["sanitized_sha256"] == manifest["published_sha256"][path])


def tree_bytes(root, tree, day):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, timeout=60, env=os.environ.copy())
    check(date.fromisoformat(day).isoformat() == day)
    entries = git("ls-tree", "-rz", tree + ":published/daily/" + day)
    blobs = {}
    for entry in entries.rstrip(b"\0").split(b"\0"):
        meta, path = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        check(mode == b"100644" and kind == b"blob")
        blobs[path.decode()] = git("cat-file", "blob", oid.decode())
    return blobs


def verify_tree(root, tree, day, expected=None):
    blobs = tree_bytes(root, tree, day)
    manifest = json.loads(blobs.pop("manifest.json"))
    if expected is not None:
        check(manifest == expected)
    validate(day, manifest, blobs)
    return manifest
