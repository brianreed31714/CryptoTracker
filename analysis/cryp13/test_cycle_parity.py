"""Compare isolated lab copies on deterministic paper cycles with synthetic history."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import csv
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest
from uuid import uuid4

import test_cycle_inputs as base


# The trial changes the source bytes, so it cannot join the original study.
# Only run against prevalidated, disposable copies with a fixed CSV schema.
CANDIDATE = """
    _pending.setdefault(path, []).append(dict(row))


_pending = {}


def flush_fixture():
    from analysis.cryp13.csv_candidate import append_batch
    for path, rows in _pending.items():
        append_batch(path, rows)
    _pending.clear()


"""


@contextmanager
def isolated(folder, batched):
    original = Path(base.lab.__file__)
    path = folder / original.name
    raw = original.read_bytes()
    if batched:
        text = raw.decode("utf-8").replace("\r\n","\n")
        start = text.index("    path.parent.mkdir",text.index("def _append_csv("))
        end = text.index("def _load_state(",start)
        text = text[:start]+CANDIDATE+text[end:]
        if text.count("    _save_state(state)") != 1:
            raise ValueError("Check lab save boundary")
        raw = text.replace("    _save_state(state)","    flush_fixture()\n    _save_state(state)").encode()
    path.write_bytes(raw)
    spec = spec_from_file_location("_test_lab_"+uuid4().hex,path)
    lab = module_from_spec(spec)
    sys.modules[spec.name] = lab
    try:
        spec.loader.exec_module(lab)
        if lab.DATA_DIR.parent.parent != folder or lab._STRATEGY16_LAB_SOURCE_SHA256 != sha256(raw).hexdigest():
            raise ValueError("Unexpected lab copy")
        yield lab
    finally:
        sys.modules.pop(spec.name,None)


def run(lab):
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            return stamp if tz is None else stamp.replace(tzinfo=timezone.utc).astimezone(tz)

    lab.datetime = Clock
    source = lab._STRATEGY16_LAB_SOURCE_SHA256
    calls, votes, results, timings = [], [], [], []
    fixture = base.Inputs()
    fixture.setUp()

    def integrity(row, size):
        offsets.setdefault("first_integrity",perf_counter()-start)
        calls.append(("roundtrip",step,row["token_address"],size))
        return next(iter(fixture.cache.values())) if size == 1 else {}

    def sell(position):
        calls.append(("sell",step,position["token_address"],position["entry_token_raw"]))
        return 0.91

    def observer(**inputs):
        offsets["observer"] = perf_counter()-start
        if inputs.pop("source_sha256") != source:
            raise ValueError("Wrong observer source")
        votes.append(inputs)
        return {"status":"FIXTURE"}

    for step,price in enumerate((1.0,1.01,0.91)):
        stamp = datetime(2026,1,1,12)+timedelta(minutes=step*2)
        rows = [dict(fixture.c,price_usd=price,token_address="fixture"+str(i),
                     liquidity=70000 if i==0 else 10000) for i in range(5)]
        offsets = {}
        start = perf_counter()
        result = lab.run_paper_research(rows,{"NORMAL_TRADE_SIZE_USDC":1},
            integrity_lookup=integrity,exit_value_lookup=sell,strategy16_observer=observer,
            data_quality={"helius_status":"AVAILABLE","flags":""})
        timings.append(dict(offsets,cycle=perf_counter()-start))
        results.append((result,rows))
    artifacts = {p.name:sha256(p.read_bytes()).hexdigest()
                 for p in lab.DATA_DIR.iterdir() if p.suffix in (".csv",".json")}
    return (calls,votes,results,artifacts), timings, source


def compare(history):
    from analysis.cryp13.csv_candidate import prepare_copy
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        with isolated(root,False) as seed:
            run(seed)
            template = {}
            for file in seed.DATA_DIR.glob("*.csv"):
                with file.open(newline="",encoding="utf-8") as stream:
                    template[file.name] = next(csv.reader(stream))
        metrics = []
        for batched in (False,True):
            folder = root/str(batched)
            folder.mkdir()
            with isolated(folder,batched) as lab:
                lab.DATA_DIR.mkdir(parents=True)
                for name,fields in template.items():
                    path = lab.DATA_DIR/name
                    with path.open("w",newline="",encoding="utf-8") as stream:
                        w = csv.writer(stream)
                        w.writerow(fields)
                        w.writerows([["fixture"]*len(fields)]*history)
                    if batched and name != "signal_actions.csv":
                        prepare_copy(path)
                data,times,source = run(lab)
                metrics.append(times)
                if not batched:
                    expected, identity = data, source
                elif identity == source or data != expected:
                    raise AssertionError("Source separation or cycle parity failed")
        calls,votes,results,artifacts = data
        return dict(timings=metrics,calls=Counter(c[0] for c in calls),votes=len(votes),
                    models=[len(r["models"]) for r,_ in results],files=len(artifacts),
                    actions=Counter(e["action"] for r,_ in results for e in r["trade_events"]))


class CycleParity(unittest.TestCase):
    def test_control_and_batched_cycles(self):
        report = compare(8)
        for times in report["timings"]:
            self.assertEqual(len(times),3)
            self.assertLessEqual(times[0]["observer"],times[0]["first_integrity"])
            self.assertLessEqual(times[0]["first_integrity"],times[0]["cycle"])
        self.assertEqual(report["models"],[15]*3)
        self.assertEqual(report["votes"],3)
        self.assertEqual(report["files"],7)
        for side in ("roundtrip","sell"):
            self.assertGreater(report["calls"][side],0)
        for action in ("BUY","SELL"):
            self.assertGreater(report["actions"][action],0)
