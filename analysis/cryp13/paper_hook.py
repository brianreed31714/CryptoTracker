"""Optional post-control capture. No database discovery or runtime enable switch."""
import json
from analysis.cryp13.producer_capture import observe


def run_cycle(run, candidates, settings, *, lab, pilot_db=None, freshness_ns=None,
              validate=None, **kwargs):
    if pilot_db is None:
        return run(candidates, settings, **kwargs)
    status = {"state":"unavailable"}

    def save(data):
        from analysis.cryp13.quote_coverage import append_coverage
        record = json.loads(data)
        binding = validate() if validate is not None else None
        append_coverage(pilot_db, record, settings, freshness_ns,lab=lab,binding=binding)
        status["state"] = "recorded"

    def check(prefix):
        from analysis.cryp13.quote_coverage import check_receipt
        return check_receipt(prefix, settings, freshness_ns,lab=lab)

    result = observe(run,candidates,settings,sink=save,at_receipt=check,**kwargs)
    if status["state"] != "recorded":
        print("CRYP13 paper cycle unavailable")
    return result


def configured_run(root, run, producer, lab):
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
    from analysis.cryp13.coverage_binding import coverage_manifest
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
            return expected

        try:
            validate()
            db = sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=0)
        except Exception:
            print("CRYP13 ledger unavailable")
            return run(candidates, settings, **kwargs)
        with closing(db):
            try:
                valid = db.execute("PRAGMA application_id").fetchone() == (0x43523133,)
            except sqlite3.Error:
                valid = False
            if not valid:
                print("CRYP13 ledger identity mismatch")
                return run(candidates, settings, **kwargs)
            return run_cycle(run,candidates,settings,pilot_db=db,lab=lab,validate=validate,
                             freshness_ns=30_000_000_000,**kwargs)
    return bound
