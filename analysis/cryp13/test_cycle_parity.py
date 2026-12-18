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
from analysis.cryp13.cycle_guard import prepare_trial, run_trial
from functools import partial
from unittest.mock import Mock, patch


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
        invoke = partial(run_trial,lab,step+1) if hasattr(lab,"_pending") else lab.run_paper_research
        result = invoke(rows,{"NORMAL_TRADE_SIZE_USDC":1},
            integrity_lookup=integrity,exit_value_lookup=sell,strategy16_observer=observer,
            data_quality={"helius_status":"AVAILABLE","flags":""})
        timings.append(dict(offsets,cycle=perf_counter()-start))
        results.append((result,rows))
    artifacts = {p.name:sha256(p.read_bytes()).hexdigest()
                 for p in lab.DATA_DIR.iterdir() if p.suffix in (".csv",".json")}
    return (calls,votes,results,artifacts), timings, source


def seed_files(lab,template,history,batched):
    from analysis.cryp13.csv_candidate import prepare_copy
    for name,fields in template.items():
        path = lab.DATA_DIR/name
        with path.open("w",newline="",encoding="utf-8") as stream:
            w = csv.writer(stream)
            w.writerow(fields)
            w.writerows([["fixture"]*len(fields)]*history)
        if batched and name != "signal_actions.csv":
            prepare_copy(path)
    if batched:
        prepare_trial(lab)


def compare(history):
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
                seed_files(lab,template,history,batched)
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

    def test_second_batch_fault_stops_before_retry_effects(self):
        from analysis.cryp13 import csv_candidate
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with isolated(root,False) as seed:
                run(seed)
                template = {}
                for file in seed.DATA_DIR.glob("*.csv"):
                    with file.open(newline="",encoding="utf-8") as stream:
                        template[file.name] = next(csv.reader(stream))
            folder = root/"trial"
            folder.mkdir()
            with isolated(folder,True) as lab:
                lab.DATA_DIR.mkdir(parents=True)
                seed_files(lab,template,0,True)
                commit = csv_candidate.append_batch
                sent = []
                def interrupt(file,rows):
                    if sent:
                        raise OSError("injected second batch failure")
                    commit(file,rows)
                    sent.append(file)
                with patch.object(csv_candidate,"append_batch",interrupt):
                    with self.assertRaisesRegex(OSError,"second batch"):
                        run(lab)
                self.assertEqual(sent,[lab.OBS_FILE])
                self.assertFalse(lab.STATE_FILE.exists())
                with lab.OBS_FILE.open(newline="",encoding="utf-8") as stream:
                    self.assertEqual(len(list(csv.DictReader(stream))),5)
                retained = lab.OBS_FILE.read_bytes()
            # Reload the same source, discarding all process-local state.
            with isolated(folder,True) as restarted:
                restarted.run_paper_research = Mock()
                for sequence in (1,2):
                    with self.assertRaisesRegex(ValueError,"Incomplete"):
                        run_trial(restarted,sequence,[],{})
                restarted.run_paper_research.assert_not_called()
                self.assertEqual(restarted.OBS_FILE.read_bytes(),retained)
                self.assertRaises(FileExistsError,prepare_trial,restarted)

    def test_reentry_and_duplicate_blocked(self):
        with TemporaryDirectory() as tmp, isolated(Path(tmp).resolve(),True) as lab:
            lab.DATA_DIR.mkdir(parents=True)
            prepare_trial(lab)
            def op(*args,**kwargs):
                with self.assertRaisesRegex(ValueError,"Incomplete"):
                    run_trial(lab,2,[],{})
                return {"models":lab.MODEL_SPECS}
            lab.run_paper_research = Mock(side_effect=op)
            run_trial(lab,1,[],{})
            for seq in (1,3):
                self.assertRaises(ValueError,run_trial,lab,seq,[],{})
            lab.run_paper_research.assert_called_once()

    def test_observer_failure_and_missing_journal(self):
        with TemporaryDirectory() as tmp, isolated(Path(tmp).resolve(),True) as lab:
            lab.DATA_DIR.mkdir(parents=True)
            lab.run_paper_research = Mock(return_value={
                "models":lab.MODEL_SPECS,"strategy16":{"status":"OBSERVER_FAILED"}})
            self.assertRaises(ValueError,run_trial,lab,1,[],{})
            lab.run_paper_research.assert_not_called()
            prepare_trial(lab)
            self.assertRaises(ValueError,run_trial,lab,1,[],{})
            self.assertRaises(ValueError,run_trial,lab,2,[],{})
            lab.run_paper_research.assert_called_once()
