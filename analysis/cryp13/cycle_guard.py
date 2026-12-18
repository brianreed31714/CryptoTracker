"""Offline whole-cycle stop on interruption. No automatic clearing or replay.

Each disposable lab owns one pre-created local journal. An unfinished claim
survives process exit and requires reconciliation of every ledger, state,
observer and signal audit. The journal does not make these writes atomic.
"""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3


def _identity(lab):
    source = sha256(Path(lab.__file__).read_bytes()).hexdigest()
    if source != lab._STRATEGY16_LAB_SOURCE_SHA256:
        raise ValueError("Lab changed")
    return source


def _path(lab):
    directory = lab.DATA_DIR
    if directory.resolve(strict=True) != directory.absolute():
        raise ValueError("Unexpected directory")
    return directory / "fixture_cycles.sqlite3"


def prepare_trial(lab):
    """One-time setup on a new test directory only."""
    path = _path(lab)
    path.touch(exist_ok=False)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE cycle (slot INTEGER PRIMARY KEY CHECK(slot=1), "
                   "source TEXT NOT NULL, sequence INTEGER NOT NULL, phase TEXT NOT NULL)")
        db.execute("INSERT INTO cycle VALUES(1, ?, 0, 'complete')", (_identity(lab),))


def run_trial(lab, sequence, candidates, settings, **callbacks):
    """Use a stable caller sequence. An ambiguous outcome blocks later work."""
    if type(sequence) is not int or sequence < 1:
        raise ValueError("Invalid cycle sequence")
    path = _path(lab)
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Missing or redirected journal")
    source = _identity(lab)
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=0)) as db:
        db.execute("PRAGMA synchronous=FULL")
        with db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("UPDATE cycle SET sequence=?, phase='pending' WHERE "
                                 "slot=1 AND source=? AND sequence=? AND phase='complete'",
                                 (sequence,source,sequence-1))
            if changed.rowcount != 1:
                raise ValueError("Incomplete, duplicate or out-of-order cycle")
        # Commit before entering the lab, including its independent observer.
        result = lab.run_paper_research(candidates,settings,**callbacks)
        if (set(result.get("models",{})) != set(lab.MODEL_SPECS) or
                result.get("strategy16",{}).get("status") == "OBSERVER_FAILED" or
                lab._pending or source != _identity(lab)):
            raise ValueError("Incomplete lab result")
        with db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("UPDATE cycle SET phase='complete' WHERE "
                                 "slot=1 AND source=? AND sequence=? AND phase='pending'",
                                 (source,sequence))
            if changed.rowcount != 1:
                raise ValueError("Lost cycle claim")
        return result
