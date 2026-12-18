"""Read-only checks on quiescent Strategy16 copies. No activation or switching."""
from datetime import datetime
import json

from research.strategy16_paper import BOOKS, PaperStudy, digest
from analysis.cryp13.fixture_evidence import require


def flat_snapshot(path, policy, lab_hash, config_hash):
    """Bind the last completed cycle and all book states to one study identity."""
    require(path.is_file() and path.resolve() == path.absolute() and path.stat().st_nlink == 1)
    study = PaperStudy(path,policy,read_only=True)
    with study.connect() as db:
        db.execute("BEGIN")
        meta = dict(db.execute("SELECT key,value FROM metadata"))
        require(meta["identity"] == study.identity and "fault" not in meta)
        require(meta["source_identity"] == digest([lab_hash,config_hash]))
        first, last, count = db.execute("SELECT min(stamp),max(stamp),count(*) FROM cycles").fetchone()
        require(count > 0 and last == meta["last_stamp"])
        rows = db.execute("SELECT id,sha,payload FROM cycles WHERE stamp=?",(last,)).fetchall()
        require(len(rows) == 1)
        cycle, fingerprint, payload = rows[0]
        record = json.loads(payload)
        require(fingerprint == digest(record))
        initial = db.execute("SELECT sha,payload FROM cycles WHERE stamp=?",(first,)).fetchall()
        require(len(initial)==1)
        earliest = json.loads(initial[0][1])
        require(digest(earliest)==initial[0][0] and earliest["observed_at"]==first)
        require(earliest["source_sha256"]==lab_hash and earliest["configuration_sha256"]==config_hash)
        captured = earliest["captured_at"]
        require(datetime.fromisoformat(captured) <= datetime.fromisoformat(first))
        require(record["source_sha256"] == lab_hash and record["configuration_sha256"] == config_hash)
        require(record["cycle_id"] == cycle and record["observed_at"] == last)
        states = dict(db.execute("SELECT name,state FROM books"))
        snapshots = dict(db.execute("SELECT book,state FROM book_snapshots WHERE cycle=? AND stamp=?",
                                    (cycle,last)))
        require(set(states) == set(BOOKS) and states == snapshots)
        require(all(json.loads(v)["position"] is None for v in states.values()))
        return dict(first=captured,last=last,cycles=count,source=meta["source_identity"],
                    head=digest([cycle,fingerprint,states]))


def review_boundary(old, new, policy, old_hash, new_hash, config_hash, frozen):
    """Check chronology and the frozen prior head, without authorizing a release."""
    require(old_hash != new_hash and not old.samefile(new))
    before = flat_snapshot(old,policy,old_hash,config_hash)
    require(before == frozen)
    after = flat_snapshot(new,policy,new_hash,config_hash)
    require(datetime.fromisoformat(before["last"]) < datetime.fromisoformat(after["first"]))
    return dict(prior=before, prospective=after, activation_allowed=False)
