"""Read-only checks on quiescent Strategy16 copies. No activation or switching."""
from datetime import datetime
from hashlib import sha256
import json
import os
import stat

from research.strategy16_paper import BOOKS, PaperStudy, canonical, capture_cycle, digest
from analysis.cryp13.fixture_evidence import require


def _no_sidecars(path):
    for suffix in ("-wal","-shm","-journal"):
        sidecar = path.with_name(path.name+suffix)
        require(not sidecar.is_symlink() and not sidecar.exists())


def _stamp(info):
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_ino)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _history(path):
    """Hash only a standalone, stopped copy. No checkpointing or recovery."""
    require(path.resolve(strict=True) == path.absolute())
    _no_sidecars(path)
    with path.open("rb") as stream:
        initial = _stamp(os.fstat(stream.fileno()))
        require(initial == _stamp(path.stat()))
        header = stream.read(100)
        # Reject WAL mode even if no sidecar is visible.
        require(header[:16] == b"SQLite format 3\x00" and header[18:20] == b"\x01\x01")
        fingerprint = sha256(header)
        for block in iter(lambda:stream.read(1024*1024),b""):
            fingerprint.update(block)
        require(stream.tell() == initial[2])
        require(_stamp(os.fstat(stream.fileno())) == initial == _stamp(path.stat()))
    _no_sidecars(path)
    return dict(device=str(initial[0]),file_id=str(initial[1]),length=initial[2],
                modified_ns=initial[3],sha256=fingerprint.hexdigest())


def verify_observation(path, policy, lab_hash, sequence, captures, report):
    """Reopen a disposable study and compare its last cycle to actual lab inputs.

    Occupied books are allowed during collection only. This is not a cutover.
    """
    require(len(captures) == 1 and captures[0]["source_sha256"] == lab_hash)
    inputs = captures[0]
    cycle = inputs["observed_at"]
    expected = capture_cycle(cycle_id=cycle,**inputs)
    study = PaperStudy(path,policy,read_only=True)
    with study.connect() as db:
        db.execute("BEGIN")
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        persisted = study._report(db)
        require(persisted["cycles"] == sequence and persisted["status"] == "PAPER_STUDY_COLLECTING")
        require(persisted["source_identity_sha256"] == digest([lab_hash,inputs["configuration_sha256"]]))
        view = json.loads(path.with_name("latest.json").read_bytes())
        require(digest(persisted) == digest(report) == digest(view))
        last = persisted["as_of_utc"]
        rows = db.execute("SELECT id,sha,payload FROM cycles WHERE stamp=?",(last,)).fetchall()
        require(len(rows) == 1 and rows[0][0] == cycle)
        record = json.loads(rows[0][2])
        require(rows[0][1] == digest(record) and record["capture_sha256"] == digest(expected))
        require(record["captured_at"] == expected["observed_at"])
        require(datetime.fromisoformat(record["captured_at"]) <= datetime.fromisoformat(last))
        expected["observed_at"] = last
        ballots = {}
        for observation in expected["observations"]:
            observation["evaluated_at"] = last
            observation["rows"].sort(key=canonical)
        expected["observations"].sort(key=canonical)
        for observation in expected["observations"]:
            key = observation["observation_id"], observation["token_address"]
            ballots.setdefault(key,[]).append(observation)
        for key,group in ballots.items():
            require(db.execute("SELECT sha FROM observations WHERE id=? AND token=?",key)
                    .fetchall() == [(digest(group),)])
        for field in expected.keys() - {"entry_quotes","liquidation_quotes"}:
            require(digest(record[field]) == digest(expected[field]))
        states = dict(db.execute("SELECT name,state FROM books"))
        snapshots = dict(db.execute("SELECT book,state FROM book_snapshots WHERE cycle=? AND stamp=?",
                                    (cycle,last)))
        require(set(states) == set(BOOKS) and states == snapshots)


def flat_snapshot(path, policy, lab_hash, config_hash):
    """Bind the last completed cycle and all book states to one study identity."""
    history = _history(path)
    study = PaperStudy(path,policy,read_only=True)
    with study.connect() as db:
        db.execute("BEGIN")
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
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
        require(_history(path) == history)
        return dict(history=history,policy=study.identity,first=captured,last=last,
                    cycles=count,source=meta["source_identity"],
                    head=digest([cycle,fingerprint,states]))


def review_boundary(old, new, policy, old_hash, new_hash, config_hash, frozen, *, expected_digest):
    """Check chronology and the frozen prior head, without authorizing a release."""
    # The reviewer holds this digest separately from the supplied manifest.
    # Neither the checker nor file equality can establish owner custody.
    require(digest(frozen) == expected_digest)
    require(old_hash != new_hash and not old.samefile(new))
    before = flat_snapshot(old,policy,old_hash,config_hash)
    require(before == frozen and digest(before) == expected_digest)
    after = flat_snapshot(new,policy,new_hash,config_hash)
    require(datetime.fromisoformat(before["last"]) < datetime.fromisoformat(after["first"]))
    require(_history(old) == before["history"] and _history(new) == after["history"])
    return dict(prior=before, prospective=after, activation_allowed=False)
