"""One guarded pass per scheduled interval. News failure cannot cancel paper processing."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from datetime import datetime

ROOT=Path(__file__).resolve().parent
DATA=Path.home()/"OneDrive/Documents/GitHub/CryptoTracker/data/paper_research"
START="2026-12-26T23:26:00"


def run():
    pins=json.loads((ROOT/"pins.json").read_text())
    for file,digest in pins.items():
        if hashlib.sha256((ROOT/file).read_bytes()).hexdigest()!=digest:
            raise ValueError("source drift")
    import feeds, signals, probe
    state={"checked":datetime.now().isoformat()}
    try:
        with closing(sqlite3.connect(feeds.DB,timeout=3)) as db:
            feeds.collect(db)
        # New rows have a conservative next-second visibility boundary.
        time.sleep(1.05)
        signals.publish()
        state["feeds"]="checked"
    except Exception as exc:
        state["feeds"]=type(exc).__name__
    with closing(sqlite3.connect(ROOT/"forward.db")) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            probe.collect(DATA,db,START)
        state["cycles"],state["last"]=db.execute("select count(*),max(t) from pairs").fetchone()
    try:
        import panel
        panel.render()
        state["monitor"]="ok"
    except Exception as exc:
        state["monitor"]=type(exc).__name__
    tmp=ROOT/"health.tmp"
    tmp.write_text(json.dumps(state))
    tmp.replace(ROOT/"health.json")


if __name__=="__main__":
    run()
