"""Commit-return evidence for disposable trials only. No execution authority."""
import json
from pathlib import Path
from time import monotonic_ns, time_ns

from analysis.cryp13.cycle_guard import _file_id
from analysis.cryp13.fixture_evidence import digest, require
from analysis.cryp13.quote_coverage import check_write_window


def ledger_identity(db, lab):
    """Require the expected main database and no alternate table namespaces."""
    path = lab.DATA_DIR.parent/"cryp13"/"regime.sqlite3"
    databases = db.execute("PRAGMA database_list").fetchall()
    require(databases and databases[0][:2]==(0,"main"))
    # A read-only integrity check can open an empty temp database.
    if len(databases)>1:
        require(len(databases)==2 and databases[1][:2]==(1,"temp"))
        require(db.execute("SELECT 1 FROM sqlite_temp_master LIMIT 1").fetchone() is None)
    require(Path(databases[0][2])==path.absolute())
    return _file_id(path)


def _timing(scan, ttl, before, after, tick, tock):
    start, checked = scan["started"], scan["checked_ns"]
    origin = scan["monotonic_started"]
    require(all(type(x) is int for x in (start,checked,origin,ttl,before,after,tick,tock)))
    require(0 < ttl <= 30_000_000_000)
    require(0 < start <= checked <= before <= after <= start+ttl)
    require(0 < origin <= tick <= tock <= origin+ttl)


def verify_commits(db, lab, count):
    """Reconcile every row under a single snapshot, including after a restart."""
    require(db.in_transaction and count > 0)
    identity = ledger_identity(db,lab)
    require(db.execute("SELECT type FROM sqlite_master WHERE name='cryp13_commit_receipts'").fetchall()
            ==[("table",)])
    require(db.execute("SELECT count(*) FROM cryp13_commit_receipts").fetchone()==(count,))
    rows = db.execute(
        "SELECT c.rowid,c.cycle,c.payload,r.before_utc,r.after_utc,r.tick,r.tock,r.proof "
        "FROM cryp13_quote_coverage c LEFT JOIN cryp13_commit_receipts r "
        "ON r.sequence=c.rowid ORDER BY c.rowid")
    seen = previous = 0
    for idx,cycle,payload,before,after,tick,tock,proof in rows:
        seen += 1
        require(idx==seen and proof==digest([identity,idx,cycle,payload,before,after,tick,tock]))
        row = json.loads(payload)
        caller = row["binding"]["caller"]
        require(caller["kind"]=="disposable_trial" and type(caller["sequence"]) is int)
        require(row["cycle"]==cycle and caller["sequence"]==idx)
        require(row["evidence_scope"]=="disposable_fixture" and "fixture_trial" in row)
        require(row["order_allowed"] is False and row["paper_execution_eligible"] is False)
        _timing(row["scan"],row["freshness_ns"],before,after,tick,tock)
        require(previous <= row["scan"]["started"])
        previous = after
    require(seen==count)
    return previous


def commit_trial(db, lab, sequence, staged, recheck):
    """A committed row stays unconfirmed until a separate receipt is durable."""
    window, cycle, payload = staged
    row = json.loads(payload)
    scan = row["scan"]
    identity = ledger_identity(db,lab)
    tick = monotonic_ns()
    before,_ = check_write_window(window)
    _timing(scan,row["freshness_ns"],before,before,tick,tick)
    db.commit()
    after = time_ns()
    tock = monotonic_ns()
    # A crash, slow commit, lock loss or changed payload leaves a gap. Never
    # backfill the missing sample, replay the control or undo a committed row.
    _timing(scan,row["freshness_ns"],before,after,tick,tock)
    db.execute("BEGIN IMMEDIATE")
    recheck()
    require(identity==ledger_identity(db,lab))
    if sequence==1:
        db.execute("CREATE TABLE cryp13_commit_receipts (sequence INTEGER PRIMARY KEY,"
                   "before_utc INTEGER NOT NULL,after_utc INTEGER NOT NULL,"
                   "tick INTEGER NOT NULL,tock INTEGER NOT NULL,proof TEXT NOT NULL)")
    proof = digest([identity,sequence,cycle,payload,before,after,tick,tock])
    db.execute("INSERT INTO cryp13_commit_receipts VALUES (?,?,?,?,?,?)",
               (sequence,before,after,tick,tock,proof))
    verify_commits(db,lab,sequence)
    db.commit()
