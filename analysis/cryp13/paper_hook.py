"""Optional post-control capture. No database discovery or runtime enable switch."""
import json
from hashlib import sha256
from time import monotonic_ns
from analysis.cryp13.producer_capture import observe, snapshot
from analysis.cryp13.fixture_evidence import digest, require


def _trial_hold(lab, db, binding, trace, schema, entered):
    """Check only the disposable caller, under the reserved pilot writer."""
    from contextlib import closing
    import sqlite3
    caller = binding["caller"]
    traced = trace is not None
    expected = caller["sequence"]-1
    row = None
    count = 0
    if schema:
        count, = db.execute("SELECT count(*) FROM cryp13_quote_coverage").fetchone()
        row = db.execute("SELECT rowid,cycle,payload FROM cryp13_quote_coverage "
                         "ORDER BY rowid DESC LIMIT 1").fetchone()
    prior = json.loads(row[2]) if row else {}
    if not traced and "fixture_trial" not in prior:
        return None
    from analysis.cryp13.trial_commit import ledger_identity, verify_commits
    ledger_identity(db,lab)
    path = lab.DATA_DIR/"fixture_cycles.sqlite3"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=0)) as journal:
        control,phase,effects = journal.execute("SELECT sequence,phase,effects FROM cycle WHERE slot=1").fetchone()
    if phase!="complete" or control!=expected:
        return "control sequence incomplete or replayed"
    if count!=control:
        return f"control sequence {control}, pilot rows {count}"
    if not traced:
        return "missing scan trace"
    require(type(trace.get("monotonic_started")) is int and 0 < trace["monotonic_started"] <= entered)
    if expected:
        previous = dict(binding,caller=dict(caller,sequence=expected))
        if (row[0]!=expected or row[1]!=prior.get("cycle") or prior.get("binding")!=previous
                or "fixture_trial" not in prior or digest(prior["fixture_trial"])!=prior.get("fixture_sha256")
                or prior["fixture_trial"].get("control_effects")!=effects):
            return "pilot history mismatch"
        require(verify_commits(db,lab,expected) <= trace["started"])
    return None


def _control_state(lab):
    try:
        raw = lab.STATE_FILE.read_bytes()
    except FileNotFoundError:
        return "absent"
    return sha256(raw).hexdigest()


def floor55_manifest(producer, lab, settings):
    """Record the starting control once when preparing a separate replay ledger."""
    from analysis.cryp13.coverage_binding import coverage_manifest
    return dict(coverage_manifest(producer,lab,settings),floor55_start=_control_state(lab))


def _check_scope(db, binding, traced, lab):
    """Keep each configured ledger in its original scope, including on restart."""
    from analysis.cryp13.quote_coverage import evidence_scope
    scope = evidence_scope(binding,traced)
    floor = binding["caller"].get("floor55_sequence")
    # Check endpoints under the writer lock. Full trial replay belongs to stop review.
    for order in ("ASC","DESC"):
        row = db.execute("SELECT cycle,payload FROM cryp13_quote_coverage "
                         "ORDER BY rowid "+order+" LIMIT 1").fetchone()
        if row is None:
            require(floor is None)
            return
        prior = json.loads(row[1])
        require(prior["cycle"]==row[0] and prior["evidence_scope"]==scope)
        require(("fixture_trial" in prior)==(scope=="disposable_fixture"))
        require(("floor55" in prior)==(floor is not None))
        require(("scan" in prior)==traced)
        expected = binding
        if binding["caller"]["kind"]=="disposable_trial":
            expected = dict(binding,caller=dict(binding["caller"],sequence=prior["binding"]["caller"]["sequence"]))
        elif floor is not None:
            seq = 1 if order=="ASC" else floor-1
            expected = dict(binding,caller=dict(binding["caller"],floor55_sequence=seq))
            if order=="DESC":
                # A missed write can leave the control ahead even when a caller
                # reuses the expected number on the next invocation.
                require(prior["floor55"]["control_state_sha256"]==_control_state(lab))
        require(prior["binding"]==expected)


def run_cycle(run, candidates, settings, *, lab, pilot_db=None, freshness_ns=None,
              validate=None, scan_trace=None, **kwargs):
    if pilot_db is None or type(candidates) not in (list,tuple):
        return run(candidates, settings, **kwargs)
    entered = monotonic_ns()
    status = {"state":"unavailable"}
    receipts = []
    try:
        initial = digest([snapshot(row) for row in candidates])
        scan = json.dumps(scan_trace,sort_keys=True,allow_nan=False)
        config = {k:settings[k] for k in ("NORMAL_TRADE_SIZE_USDC","EXECUTION_INTEGRITY_ENABLED",
                  "EXEC_ROUNDTRIP_SAMPLES") if k in settings}
        frozen = json.dumps(config,sort_keys=True,allow_nan=False)
        binding = validate() if validate is not None else None
        # Reserve only the separate coverage database before any callback.
        # Never release or commit a transaction owned by another caller.
        require(not pilot_db.in_transaction)
        pilot_db.execute("BEGIN IMMEDIATE")
    except Exception:
        print("CRYP13 paper cycle unavailable")
        return run(candidates, settings, **kwargs)

    def recheck():
        require(pilot_db.in_transaction)
        require(json.dumps(scan_trace,sort_keys=True,allow_nan=False)==scan)
        require(digest([snapshot(row) for row in candidates]) == initial)
        if validate is not None:
            require(validate() == binding)

    def seal(event):
        recheck()
        receipts.append(digest(event))

    def save(data):
        from analysis.cryp13.quote_coverage import append_coverage
        staged = append_coverage(pilot_db,data,frozen,freshness_ns,lab=lab,binding=binding,
                                 inputs=initial,receipts=tuple(receipts),recheck=recheck,scan=scan)
        recheck()
        if disposable and scan_trace is not None:
            from analysis.cryp13.trial_commit import commit_trial
            commit_trial(pilot_db,lab,caller["sequence"],staged,recheck)
        elif caller and "floor55_sequence" in caller:
            from analysis.cryp13.quote_coverage import check_write_window
            window,cycle,payload = staged
            require(pilot_db.execute("SELECT payload FROM cryp13_quote_coverage WHERE cycle=?",
                                    (cycle,)).fetchall()==[(payload,)])
            require(json.loads(payload)["floor55"]["control_state_sha256"]==_control_state(lab))
            check_write_window(window)
            require(0 <= monotonic_ns()-entered <= freshness_ns)
            pilot_db.commit()
        else:
            require(staged is None)
            pilot_db.commit()
        status["state"] = "recorded"

    def check(prefix):
        from analysis.cryp13.quote_coverage import check_receipt
        recheck()
        return check_receipt(prefix,json.loads(frozen),freshness_ns,lab=lab)

    hold = None
    try:
        recheck()
        caller = binding.get("caller") if isinstance(binding,dict) else None
        disposable = isinstance(caller,dict) and caller.get("kind")=="disposable_trial"
        if validate is not None:
            require(pilot_db.execute("PRAGMA application_id").fetchone() == (0x43523133,))
            schema = pilot_db.execute("SELECT type,name FROM sqlite_master "
                                      "WHERE name NOT GLOB 'sqlite_*'").fetchall()
            coverage = [("table","cryp13_quote_coverage")]
            require(schema in ([],coverage) or (disposable and
                    sorted(schema)==[("table","cryp13_commit_receipts")]+coverage))
            if disposable:
                hold = _trial_hold(lab,pilot_db,binding,scan_trace,schema,entered)
            if not schema and caller and "floor55_sequence" in caller:
                # A failed first commit rolls back CREATE TABLE too. An empty
                # ledger alone cannot establish that the controls never ran.
                require(caller["floor55_sequence"]==1 and binding["floor55_start"]==_control_state(lab))
            if schema and not hold:
                _check_scope(pilot_db,binding,scan_trace is not None,lab)
    except Exception:
        pilot_db.rollback()
        print("CRYP13 paper cycle unavailable")
        return run(candidates, settings, **kwargs)
    if hold:
        pilot_db.rollback()
        print("CRYP13 disposable trial held: "+hold)
        return run(candidates,settings,**kwargs)
    try:
        direct = lab if caller and caller["kind"]=="paper_lab" else None
        result = observe(run,candidates,settings,sink=save,at_receipt=check,seal=seal,direct_lab=direct,
                         capture_parent=disposable and scan_trace is not None,**kwargs)
        if status["state"] != "recorded":
            print("CRYP13 paper cycle unavailable")
        return result
    finally:
        if pilot_db.in_transaction:
            pilot_db.rollback()


def configured_run(root, run, producer, lab, *, scan_trace=None, scanner=None, floor55_sequence=None):
    """Opt in only with a matching release and a pre-provisioned private ledger."""
    from pathlib import Path
    import sqlite3
    from contextlib import closing
    directory = Path(root).resolve() / "data" / "cryp13"
    manifest = directory / "activation.json"
    if not manifest.is_file():
        return run
    path = directory / "regime.sqlite3"
    if (path.resolve() != path or manifest.resolve() != manifest or
            not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("Missing or redirected pilot ledger")
    from analysis.cryp13.coverage_binding import coverage_manifest, caller_identity
    from analysis.cryp13.cycle_guard import _file_id
    expected = json.loads(manifest.read_text(encoding="utf-8"))
    files = (_file_id(path),_file_id(manifest))
    if expected.get("producer_sha256") != producer or expected.get("batch") != "regime-seven-coverage-v2":
        raise ValueError("Pilot activation mismatch")

    def bound(candidates, settings, **kwargs):
        if settings.get("LIVE_TRADING") is not False or kwargs.get("strategy16_observer") is None:
            return run(candidates, settings, **kwargs)

        def validate():
            import market_scanner_2
            caller = caller_identity(run,lab)
            # Explicit replay input only. A manifest cannot opt a caller into this book.
            if floor55_sequence is not None:
                require(type(floor55_sequence) is int and floor55_sequence>0)
                require(caller["kind"]=="paper_lab" and scanner is None and scan_trace is None)
                caller["floor55_sequence"] = floor55_sequence
            if caller["kind"]=="disposable_trial":
                require(scanner is None)
                if scan_trace is not None:
                    for key in ("before_discovery","after_selection","after_scan","selection","quote_policy_sha256"):
                        require(scan_trace.get(key) is None)
            elif scanner is not None or scan_trace is not None:
                require(scanner is market_scanner_2)
                require(scan_trace is not None)
                from analysis.cryp13.coverage_binding import check_selection, quote_policy
                from analysis.cryp13.scan_evidence import check_pools
                check_selection(scan_trace,scanner,settings,candidates)
                check_pools(scan_trace,candidates,enriched=True)
                require(scan_trace["quote_drift"] is False)
                require(scan_trace["quote_policy_sha256"] == quote_policy(settings)[1])
                for stage in ("before_discovery","after_selection","after_scan"):
                    require(scan_trace[stage] == expected["scanner_sha256"])
            current = coverage_manifest(producer,lab,settings)
            if floor55_sequence is not None:
                # Retain the original baseline across reloads. Recomputing it
                # after a control write would silently start another cohort.
                current["floor55_start"] = expected["floor55_start"]
            if (files != (_file_id(path),_file_id(manifest)) or
                    json.loads(manifest.read_text(encoding="utf-8")) != expected or
                    settings.get("LIVE_TRADING") is not False or
                    current != expected):
                raise ValueError("Coverage binding changed")
            return dict(expected,caller=caller)

        try:
            validate()
            db = sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=0)
        except Exception:
            print("CRYP13 ledger unavailable")
            return run(candidates, settings, **kwargs)
        with closing(db):
            try:
                db.execute("PRAGMA trusted_schema=OFF")
                valid = db.execute("PRAGMA application_id").fetchone() == (0x43523133,)
            except sqlite3.Error:
                valid = False
            if not valid:
                print("CRYP13 ledger identity mismatch")
                return run(candidates, settings, **kwargs)
            return run_cycle(run,candidates,settings,pilot_db=db,lab=lab,validate=validate,
                             freshness_ns=30_000_000_000,scan_trace=scan_trace,**kwargs)
    return bound
