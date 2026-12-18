"""Optional post-control capture. No database discovery or runtime enable switch."""
import json
from analysis.cryp13.producer_capture import observe


def run_cycle(run, candidates, settings, *, pilot_db=None, freshness_ns=None, **kwargs):
    if pilot_db is None:
        return run(candidates, settings, **kwargs)
    status = {"state":"unavailable"}

    def save(data):
        from analysis.cryp13.quote_coverage import append_coverage
        record = json.loads(data)
        append_coverage(pilot_db, record, settings, freshness_ns)
        status["state"] = "recorded"

    def check(prefix):
        from analysis.cryp13.quote_coverage import check_receipt
        return check_receipt(prefix, settings, freshness_ns)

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
    expected = dict(mode="PAPER_ONLY",batch="regime-seven-coverage-v1",
                    producer_sha256=producer,lab_sha256=lab)
    if json.loads(manifest.read_text(encoding="utf-8")) != expected:
        raise ValueError("Pilot activation mismatch")

    def bound(candidates, settings, **kwargs):
        if settings.get("LIVE_TRADING") is not False or kwargs.get("strategy16_observer") is None:
            return run(candidates, settings, **kwargs)
        try:
            db = sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=0)
        except sqlite3.Error:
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
            return run_cycle(run,candidates,settings,pilot_db=db,
                             freshness_ns=30_000_000_000,**kwargs)
    return bound
