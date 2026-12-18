"""Read-only stop review for the isolated paper trial. No process or file changes."""
from contextlib import closing
from dataclasses import asdict
import json
import sqlite3

from analysis.cryp13.cycle_guard import _effect_head, _pin, _study
from analysis.cryp13.fixture_evidence import digest, require
from analysis.cryp13.pilot import identity
from analysis.cryp13.regime_inputs import ARMS
from analysis.cryp13.study_boundary import _history, flat_snapshot


def _read(path):
    db = sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=0)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def _flat_controls(state, names):
    models = state["models"]
    require(len(models)==15 and set(models)==set(names))
    books = list(models.values())+list(state.get("experiments",{}).values())
    require(all(m["position"] is None for m in models.values()))
    require(all(not m.get("shadow_positions") and not m.get("position") and
                not m.get("pending_reason") for m in books))
    # Retain the entire original state, including non-position confirmation history.
    return digest(state)


def trial_stop_snapshot(lab, settings, policy, enrollment, binding, config_hash):
    """After stopping writers, compare the three final heads before rollback review."""
    require(settings["LIVE_TRADING"] is False and binding["mode"]=="PAPER_ONLY")
    require(_pin(lab,settings,policy)==enrollment[0])
    require(binding["lab_sha256"]==lab._STRATEGY16_LAB_SOURCE_SHA256)
    journal = lab.DATA_DIR/"fixture_cycles.sqlite3"
    ledger = lab.DATA_DIR.parent/"cryp13"/"regime.sqlite3"
    study = _study(lab)
    paths = (journal,ledger,study)
    initial = [_history(p) for p in paths]
    with closing(_read(journal)) as db:
        require(db.execute("PRAGMA quick_check").fetchall()==[("ok",)])
        row, = db.execute("SELECT binding,cohort,sequence,phase,effects FROM cycle").fetchall()
        require(row[:2]==tuple(enrollment) and row[2]>0 and row[3]=="complete")
        sequence,effects = row[2],row[4]
    require(effects==_effect_head(lab,policy))
    state = json.loads(lab.STATE_FILE.read_bytes())
    controls = _flat_controls(state,lab.MODEL_SPECS)
    observer = flat_snapshot(study,policy,binding["lab_sha256"],config_hash)
    require(observer["cycles"]==sequence)
    terms = {key:identity(value) for key,value in ARMS.items()}
    require(len(terms)==7 and digest(terms)==binding["terms_sha256"])
    trial = digest([enrollment,asdict(policy)])
    from analysis.cryp13.trial_commit import verify_commits
    with closing(_read(ledger)) as db:
        require(db.execute("PRAGMA application_id").fetchone()==(0x43523133,))
        require(db.execute("PRAGMA quick_check").fetchall()==[("ok",)])
        require(db.execute("SELECT count(*),count(DISTINCT cycle) FROM cryp13_quote_coverage").fetchone()
                ==(sequence,sequence))
        verify_commits(db,lab,sequence)
        for n,(idx,cycle,payload) in enumerate(db.execute(
                "SELECT rowid,cycle,payload FROM cryp13_quote_coverage ORDER BY rowid"),1):
            report = json.loads(payload)
            caller = dict(kind="disposable_trial",sequence=n,trial_sha256=trial)
            require(report.get("evidence_scope")=="disposable_fixture")
            require(idx==n and report["binding"]==dict(binding,caller=caller))
            require(report["order_allowed"] is False and report["paper_execution_eligible"] is False)
            books = report["fixture_trial"]
            require(cycle==report["cycle"]==books["cycle"] and digest(books)==report["fixture_sha256"])
            require(books["terms"]==terms and set(books["models"])==set(terms))
            require(books["source"]=="synthetic_callbacks" and books["lab_sha256"]==binding["lab_sha256"])
        require(books["control_effects"]==effects)
        require(books["states"]==dict.fromkeys(terms,"flat"))
        require(all(m["position"] is None and not m.get("pending_reason") and
                    not m.get("shadow_positions") for m in books["models"].values()))
    require(_pin(lab,settings,policy)==enrollment[0] and _effect_head(lab,policy)==effects)
    require([_history(p) for p in paths]==initial)
    return dict(sequence=sequence,controls=controls,effects=effects,observer=observer,
                history=initial,trial=trial,activation_allowed=False,rollback_allowed=False)
