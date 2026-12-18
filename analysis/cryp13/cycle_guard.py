"""Offline journal for a disposable lab. No automatic clearing or replay.

The fixture owner holds the enrollment outside the working directory. The
claim is durable before entering the lab. A pending cycle requires inspection
of all effects. This is neither an atomic multi-file commit nor OS custody.
"""
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import csv
import io
import json
import os
import sqlite3
from uuid import uuid4


def _digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,allow_nan=False).encode()).hexdigest()


def _identity(lab, settings):
    source = sha256(Path(lab.__file__).read_bytes()).hexdigest()
    if source != lab._STRATEGY16_LAB_SOURCE_SHA256:
        raise ValueError("Lab changed")
    controls = {name:asdict(spec) for name,spec in lab.MODEL_SPECS.items()}
    env = {k:v for k,v in os.environ.items() if k.startswith("PAPER_")}
    return _digest([source,settings,controls,env])


def _file_id(path):
    if path.resolve(strict=True) != path.absolute() or path.is_symlink():
        raise ValueError("Redirected file")
    info = path.stat()
    if not info.st_ino or not path.is_file() or info.st_nlink != 1:
        raise ValueError("Missing or linked file")
    return info.st_dev, info.st_ino


def _ledgers(lab):
    return (lab.OBS_FILE,lab.DECISION_FILE,lab.TRADE_FILE,lab.SHADOW_TRADE_FILE,
            lab.EQUITY_FILE,lab.DATA_DIR/"signal_actions.csv")


def _study(lab):
    return lab.DATA_DIR.parent/"strategy16"/"study.sqlite3"


def _pin(lab, settings, policy=None):
    directory = lab.DATA_DIR
    path = directory/"fixture_cycles.sqlite3"
    files = list(_ledgers(lab))
    files += [p.with_suffix(".csv.head.sqlite3") for p in files[:-1]]
    ids = [(p.name,_file_id(p)) for p in files+[path]]
    if policy is not None:
        from research.strategy16_runtime import release_identity
        study = _study(lab)
        manifest = study.with_name("activation.json")
        expected = dict(mode="PAPER_ONLY",release=release_identity(directory.parent.parent),
                        policy=asdict(policy))
        if _digest(json.loads(manifest.read_bytes())) != _digest(expected):
            raise ValueError("Observer manifest changed")
        ids.append((_file_id(study),_file_id(manifest),expected))
    return _digest([str(directory),directory.stat().st_dev,directory.stat().st_ino,
                    ids,_identity(lab,settings)])


def _effect_head(lab,policy=None):
    # Test copies only. Full scans here are not a production latency claim.
    paths = list(_ledgers(lab))
    paths += [p.with_suffix(".csv.head.sqlite3") for p in paths[:-1]]
    paths.extend(sorted(lab.DATA_DIR.glob("observer-*.receipt")))
    if lab.STATE_FILE.exists():
        paths.append(lab.STATE_FILE)
    effects = [(p.name,_file_id(p),sha256(p.read_bytes()).hexdigest()) for p in paths]
    if policy is not None:
        from analysis.cryp13.study_boundary import _history
        study = _study(lab)
        effects.append(_history(study))
        view = study.with_name("latest.json")
        if os.path.lexists(view):
            effects.append((_file_id(view),sha256(view.read_bytes()).hexdigest()))
    return _digest(effects)


def prepare_trial(lab,settings,seed,*,policy=None):
    """Claim a new directory. Never bootstrap beside existing evidence."""
    directory = lab.DATA_DIR
    if directory.resolve() != directory.absolute():
        raise ValueError("Redirected directory")
    directory.mkdir(parents=True,exist_ok=False)
    path = directory/"fixture_cycles.sqlite3"
    path.touch(exist_ok=False)
    seed()
    if lab.STATE_FILE.exists():
        raise ValueError("Existing state")
    if policy is not None:
        from research.strategy16_paper import PaperStudy
        study = _study(lab)
        if (os.path.lexists(study.with_name("latest.json")) or
                PaperStudy(study,policy,read_only=True).report()["status"] != "NO_OBSERVATIONS"):
            raise ValueError("Existing observer evidence")
    enrollment = (_pin(lab,settings,policy), uuid4().hex)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE cycle (slot INTEGER PRIMARY KEY CHECK(slot=1), "
                   "binding TEXT NOT NULL, cohort TEXT NOT NULL, sequence INTEGER NOT NULL, "
                   "phase TEXT NOT NULL, effects TEXT NOT NULL)")
        db.execute("INSERT INTO cycle VALUES(1, ?, ?, 0, 'complete', ?)",
                   (*enrollment,_effect_head(lab,policy)))
    return enrollment


def _verify_rows(lab,before,candidates):
    for path in _ledgers(lab):
        with path.open("rb") as stream:
            fields = next(csv.reader([stream.readline().decode("utf-8")],strict=True))
            stream.seek(before[path])
            data = stream.read()
        if path.name == "signal_actions.csv":
            actual = list(csv.DictReader(io.StringIO(data.decode("utf-8"),newline=""),
                                         fieldnames=fields,strict=True))
            actions = [a for c in candidates for a in c["paper_actions"]]
            if not actions or len(actual) != len(actions):
                raise ValueError("Missing signal audit")
            for row,expected in zip(actual,actions):
                if not row["timestamp"] or any(row[k] != str(expected.get(k,""))
                                               for k in fields if k != "timestamp"):
                    raise ValueError("Audit drift")
        else:
            block = io.StringIO(newline="")
            csv.DictWriter(block,fieldnames=fields).writerows(lab._written.get(path,[]))
            if data != block.getvalue().encode("utf-8"):
                raise ValueError("Appended bytes do not match the cycle")
    if len(lab._written.get(lab.EQUITY_FILE,[])) != len(lab.MODEL_SPECS):
        raise ValueError("Missing equity evidence")


def trial_receipt(lab, sequence):
    """Read the durable result only after the control caller has returned."""
    path = lab.DATA_DIR/"fixture_cycles.sqlite3"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=0)) as db:
        current,phase,effects = db.execute("SELECT sequence,phase,effects FROM cycle WHERE slot=1").fetchone()
    if phase!="complete" or current!=sequence:
        raise ValueError("Control receipt unavailable")
    return effects


def run_trial(lab, sequence, candidates, settings, *, enrollment, policy=None, **callbacks):
    if type(sequence) is not int or sequence < 1:
        raise ValueError("Invalid cycle sequence")
    path = lab.DATA_DIR/"fixture_cycles.sqlite3"
    if not path.is_file() or _pin(lab,settings,policy) != enrollment[0]:
        raise ValueError("Missing or changed journal, ledger or configuration")
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=0)) as db:
        db.execute("PRAGMA synchronous=FULL")
        with db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("UPDATE cycle SET sequence=?, phase='pending' WHERE "
                                 "slot=1 AND binding=? AND cohort=? AND sequence=? "
                                 "AND phase='complete' AND effects=?",
                                 (sequence,*enrollment,sequence-1,_effect_head(lab,policy)))
            if changed.rowcount != 1:
                raise ValueError("Incomplete, duplicate or out-of-order cycle")
        # Commit before entering the lab, including its independent observer.
        before = {p:p.stat().st_size for p in _ledgers(lab)}
        receipt = lab.DATA_DIR/f"observer-{sequence}.receipt"
        if receipt.exists():
            raise ValueError("Unexpected prior observer receipt")
        if policy is not None:
            observer = callbacks["strategy16_observer"]
            captures = []

            def record(**inputs):
                captures.append(deepcopy(inputs))
                return observer(**inputs)

            callbacks["strategy16_observer"] = record
        result = lab.run_paper_research(candidates,settings,**callbacks)
        status = "FIXTURE" if policy is None else "PAPER_STUDY_COLLECTING"
        if (set(result.get("models",{})) != set(lab.MODEL_SPECS) or
                result.get("strategy16",{}).get("status") != status or
                lab._pending or _pin(lab,settings,policy) != enrollment[0]):
            raise ValueError("Incomplete lab result")
        if policy is None:
            if not receipt.is_file() or receipt.is_symlink() or receipt.stat().st_nlink != 1:
                raise ValueError("Missing observer receipt")
            evidence = json.loads(receipt.read_bytes())
            if (evidence != dict(sequence=sequence,source=lab._STRATEGY16_LAB_SOURCE_SHA256,
                                 cohort=enrollment[1],status="FIXTURE",
                                 tokens=[c["token_address"] for c in candidates])):
                raise ValueError("Mismatched observer receipt")
        state = json.loads(lab.STATE_FILE.read_bytes())
        if state["models"] != result["models"] or state["last_regime"] != result["regime"]:
            raise ValueError("State readback mismatch")
        _verify_rows(lab,before,candidates)
        if lab._written.get(lab.TRADE_FILE,[]) != result.get("trade_events"):
            raise ValueError("Missing trades")
        effects = _effect_head(lab,policy)
        if policy is not None:
            from analysis.cryp13.study_boundary import verify_observation
            verify_observation(_study(lab),policy,lab._STRATEGY16_LAB_SOURCE_SHA256,
                               sequence,captures,result["strategy16"])
            if effects != _effect_head(lab,policy):
                raise ValueError("Observer effects changed during verification")
        with db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("UPDATE cycle SET phase='complete',effects=? WHERE "
                                 "slot=1 AND binding=? AND cohort=? AND sequence=? AND phase='pending'",
                                 (effects,*enrollment,sequence))
            if changed.rowcount != 1:
                raise ValueError("Lost cycle claim")
        return result
