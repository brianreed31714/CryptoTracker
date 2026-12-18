"""Optional post-control capture. No database discovery or runtime enable switch."""
import json
from analysis.cryp13.producer_capture import observe, snapshot
from analysis.cryp13.fixture_evidence import digest, require


def run_cycle(run, candidates, settings, *, lab, pilot_db=None, freshness_ns=None,
              validate=None, scan_trace=None, **kwargs):
    if pilot_db is None or type(candidates) not in (list,tuple):
        return run(candidates, settings, **kwargs)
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
        append_coverage(pilot_db,data,frozen,freshness_ns,lab=lab,binding=binding,
                        inputs=initial,receipts=tuple(receipts),recheck=recheck,scan=scan)
        recheck()
        pilot_db.commit()
        status["state"] = "recorded"

    def check(prefix):
        from analysis.cryp13.quote_coverage import check_receipt
        recheck()
        return check_receipt(prefix,json.loads(frozen),freshness_ns,lab=lab)

    try:
        recheck()
        if validate is not None:
            require(pilot_db.execute("PRAGMA application_id").fetchone() == (0x43523133,))
            schema = pilot_db.execute("SELECT type,name FROM sqlite_master "
                                      "WHERE name NOT GLOB 'sqlite_*'").fetchall()
            require(schema in ([],[("table","cryp13_quote_coverage")]))
    except Exception:
        pilot_db.rollback()
        print("CRYP13 paper cycle unavailable")
        return run(candidates, settings, **kwargs)
    try:
        disposable = isinstance(binding,dict) and binding.get("caller",{}).get("kind")=="disposable_trial"
        result = observe(run,candidates,settings,sink=save,at_receipt=check,seal=seal,
                         capture_parent=disposable and scan_trace is not None,**kwargs)
        if status["state"] != "recorded":
            print("CRYP13 paper cycle unavailable")
        return result
    finally:
        if pilot_db.in_transaction:
            pilot_db.rollback()


def configured_run(root, run, producer, lab, *, scan_trace=None):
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
            if (files != (_file_id(path),_file_id(manifest)) or
                    json.loads(manifest.read_text(encoding="utf-8")) != expected or
                    settings.get("LIVE_TRADING") is not False or
                    coverage_manifest(producer,lab,settings) != expected):
                raise ValueError("Coverage binding changed")
            return dict(expected,caller=caller_identity(run,lab))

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
