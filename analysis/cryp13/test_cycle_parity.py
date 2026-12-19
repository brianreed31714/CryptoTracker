"""Compare isolated lab copies on deterministic paper cycles with synthetic history."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import csv
import json
import os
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
_written = {}


def flush_fixture():
    from analysis.cryp13.csv_candidate import append_batch
    _written.clear()
    _written.update(_pending)
    for path, rows in _pending.items():
        append_batch(path, rows)
    _pending.clear()


"""


@contextmanager
def isolated(folder, batched, *, attribute_exit=False):
    original = Path(base.lab.__file__)
    path = folder / original.name
    raw = original.read_bytes()
    if batched:
        text = raw.decode("utf-8").replace("\r\n","\n")
        start = text.index("    path.parent.mkdir",text.index("def _append_csv("))
        end = text.index("def _load_state(",start)
        text = text[:start]+CANDIDATE+text[end:]
        if attribute_exit:
            call = "exit_value = exit_value_lookup(position)"
            if text.count(call)!=1:
                raise ValueError("Check parent exit boundary")
            text = text.replace(call,"from analysis.cryp13.producer_capture import trial_exit\n"
                                "                exit_value = trial_exit(exit_value_lookup,name,position)")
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


SETTINGS = {"NORMAL_TRADE_SIZE_USDC":1}


def run(lab,enrollment=None):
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
        if enrollment is not None:
            payload = dict(sequence=step+1,source=source,cohort=enrollment[1],status="FIXTURE",
                           tokens=[row["token_address"] for row in inputs["candidates"]])
            with (lab.DATA_DIR/f"observer-{step+1}.receipt").open("x",encoding="utf-8") as stream:
                json.dump(payload,stream)
                stream.flush()
                os.fsync(stream.fileno())
        votes.append(inputs)
        return {"status":"FIXTURE"}

    for step,price in enumerate((1.0,1.01,0.91)):
        stamp = datetime(2026,1,1,12)+timedelta(minutes=step*2)
        rows = [dict(fixture.c,price_usd=price,token_address="fixture"+str(i),
                     liquidity=70000 if i==0 else 10000) for i in range(5)]
        offsets = {}
        start = perf_counter()
        invoke = partial(run_trial,lab,step+1,enrollment=enrollment) if hasattr(lab,"_pending") else lab.run_paper_research
        result = invoke(rows,dict(SETTINGS),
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
                enrollment = None
                if batched:
                    enrollment = prepare_trial(lab,SETTINGS,lambda:seed_files(lab,template,history,True))
                else:
                    lab.DATA_DIR.mkdir(parents=True)
                    seed_files(lab,template,history,False)
                data,times,source = run(lab,enrollment)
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
    def direct_cycles(self, enabled, slope=0, fault=None, *, sequences=None, blocked=None, existing=False):
        import sqlite3
        from contextlib import closing, ExitStack
        from analysis.cryp13.paper_hook import configured_run, floor55_manifest
        from analysis.cryp13.producer_capture import observe, position_id
        calls, outputs, votes, records = [], [], [], []
        fx = base.Inputs()
        fx.setUp()
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):
                return stamp if tz is None else stamp.replace(tzinfo=timezone.utc).astimezone(tz)

        def integrity(row,size):
            calls.append((seq,"buy",row["token_address"],size))
            return next(iter(fx.cache.values())) if size==1 else {}

        def sell(position):
            calls.append((seq,"sell",position_id(position)))
            rows = lab._CYCLE_ROWS.get()
            if fault and rows and rows[-1][1]["model"]=="regime_filtered":
                path,t = rows[-1]
                if fault=="missing":
                    rows.pop()
                elif fault=="duplicate":
                    rows.append((path,dict(t)))
                elif fault=="displaced":
                    rows[-2],rows[-1] = rows[-1],rows[-2]
                elif fault=="mutated":
                    t["entry_price"] *= 2
            if slope is None or (fault=="empty" and seq==3):
                return None
            return 0.91+slope*len(calls)*0.001

        def observer(**inputs):
            votes.append(inputs)
            if seq==3 and fault=="observer":
                raise RuntimeError("simulated observer interruption")
            return {"status":"FIXTURE"}

        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            prices = (1.0,1.01,0.91,0.80) if sequences else (1.0,1.01,0.91)
            for seq,price in enumerate(prices,1):
                stamp = datetime(2026,1,1,12)+timedelta(minutes=seq*2)
                with isolated(root,False) as lab, ExitStack() as stack:
                    self.assertEqual(lab._STRATEGY16_LAB_SOURCE_SHA256,base.lab._STRATEGY16_LAB_SOURCE_SHA256)
                    lab.datetime = Clock
                    invoke = lab.run_paper_research
                    if existing and seq==1:
                        lab._save_state(lab._load_state(15))
                    if enabled and sequences:
                        directory = root/"data/cryp13"
                        ledger = directory/"regime.sqlite3"
                        if seq==1:
                            directory.mkdir(parents=True)
                            manifest = floor55_manifest("a"*64,lab,dict(SETTINGS,LIVE_TRADING=False))
                            (directory/"activation.json").write_text(json.dumps(manifest))
                            with closing(sqlite3.connect(ledger)) as db:
                                db.execute("PRAGMA application_id=0x43523133")
                        if seq==3 and fault=="corrupt":
                            with closing(sqlite3.connect(ledger)) as db, db:
                                payload = db.execute("SELECT payload FROM cryp13_quote_coverage WHERE rowid=2").fetchone()
                                item = json.loads(payload[0])
                                item["floor55"]["models"] = {}
                                db.execute("UPDATE cryp13_quote_coverage SET payload=? WHERE rowid=2",(json.dumps(item),))
                        if seq==blocked:
                            reader = stack.enter_context(closing(sqlite3.connect(ledger,timeout=0)))
                            reader.execute("BEGIN")
                            reader.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
                            before = ledger.read_bytes()
                        invoke = configured_run(root,invoke,"a"*64,lab,floor55_sequence=sequences[seq-1])
                    elif enabled:
                        invoke = partial(observe,invoke,direct_lab=lab,sink=lambda b:records.append(json.loads(b)))
                    outputs.append(invoke([dict(fx.c,price_usd=price)],dict(SETTINGS,LIVE_TRADING=False),
                        integrity_lookup=integrity,exit_value_lookup=sell,strategy16_observer=observer,
                        data_quality={"helius_status":"AVAILABLE","flags":""}))
                    if enabled and seq==blocked:
                        self.assertEqual(ledger.read_bytes(),before)
            if enabled and sequences:
                with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True)) as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name='cryp13_quote_coverage'").fetchone():
                        records = [json.loads(r[0]) for r in db.execute(
                            "SELECT payload FROM cryp13_quote_coverage ORDER BY rowid")]
            files = {p.name:sha256(p.read_bytes()).hexdigest() for p in lab.DATA_DIR.iterdir() if p.is_file()}
        return (calls,outputs,votes,files),records

    def test_floor55_restart_after_blocked_commit_never_rebases_controls(self):
        for existing,blocked in ((False,1),(True,1),(True,3)):
            steps = (1,1,2,3) if blocked==1 else (1,2,3,3)
            baseline,_ = self.direct_cycles(False,sequences=steps,existing=existing)
            with patch("builtins.print") as warning:
                observed,records = self.direct_cycles(True,sequences=steps,existing=existing,blocked=blocked)
            self.assertEqual(observed,baseline)
            warning.assert_any_call("CRYP13 paper cycle unavailable")
            self.assertEqual([r["floor55"]["sequence"] for r in records],list(range(1,blocked)))

    def test_floor55_failed_observer_keeps_prior_book(self):
        options = dict(sequences=(1,2,3,4),fault="observer")
        baseline,_ = self.direct_cycles(False,**options)
        observed,records = self.direct_cycles(True,**options)
        self.assertEqual(observed,baseline)
        self.assertEqual(observed[1][2]["strategy16"]["status"],"OBSERVER_FAILED")
        self.assertEqual([r["floor55"]["sequence"] for r in records],[1,2])

    def test_floor55_direct_ledger_and_control_reentry(self):
        from analysis.cryp13.regime_engine import FLOOR55
        for fault in (None,"empty"):
            options = dict(fault=fault,sequences=(1,2,3,4))
            control,_ = self.direct_cycles(False,1,**options)
            observed,reports = self.direct_cycles(True,1,**options)
            self.assertEqual(observed,control)
            self.assertEqual(len(reports),4)
            for seq,r in enumerate(reports,1):
                book = r["floor55"]
                self.assertEqual(book["sequence"],seq)
                self.assertEqual(set(book["models"]),{FLOOR55})
                self.assertFalse(book["order_allowed"] or book["paper_execution_eligible"])
                self.assertNotIn("scan",r)
            first,_,third,last = reports
            self.assertEqual(first["floor55"]["states"][FLOOR55],"open")
            self.assertNotEqual(first["regime_entry"]["position"],third["regime_entry"]["position"])
            self.assertTrue(any(t.get("regime_position")==third["regime_entry"]["position"]
                                for t in last["timings"]))
            for index,r in enumerate((third,last),2):
                book = r["floor55"]
                model = book["models"][FLOOR55]
                trades = [t for _,t in book["events"] if t.get("action") in ("SELL","BUY")]
                if fault:
                    self.assertEqual(trades,[])
                    self.assertEqual(book["states"][FLOOR55],"pending_exit")
                    self.assertEqual(model["position"]["parent_link"]["cycle"],first["cycle"])
                    self.assertEqual(model["completed"],0)
                else:
                    sale, = [t for t in trades if t["action"]=="SELL"]
                    parent, = [t for t in observed[1][index]["trade_events"]
                               if t["model"]=="regime_filtered" and t["action"]=="SELL"]
                    for k in ("size_usdc","exit_value_usdc","realized_pnl_usd","net_return_pct"):
                        self.assertEqual(sale[k],parent[k])
                    self.assertEqual(model["completed"],index-1)
                    self.assertEqual(model["position"]["parent_link"]["cycle"],r["cycle"])

    def test_floor55_refuses_gap_replay_mixed_mode_or_altered_book(self):
        baseline,_ = self.direct_cycles(False,sequences=(1,2,3,4))
        for step,next_step in ((2,4),(4,4),(None,4),(3,4),(None,3),(2,3)):
            observed,records = self.direct_cycles(True,fault="corrupt" if step==3 else None,
                                                  sequences=(1,2,step,next_step))
            self.assertEqual(observed,baseline)
            self.assertEqual(len(records),2,step)

    def test_direct_regime_sale_uses_occupied_books_before_price(self):
        from analysis.cryp13.producer_capture import parent_request
        from analysis.cryp13.quote_coverage import summarize
        owner = "regime_filtered"
        for slope in (0,1,-1,None):
            control,_ = self.direct_cycles(False,slope)
            observed,records = self.direct_cycles(True,slope)
            self.assertEqual(control,observed)
            first,_,last = records
            pid = first["regime_entry"]["position"]
            self.assertEqual(sum(c[1:]==("sell",pid) for c in control[0]),8)
            event, = [e for e in last["events"] if e.get("owner")==owner]
            self.assertEqual(event["regime_position"],pid)
            self.assertEqual(event["request_sha256"],parent_request(event))
            self.assertNotEqual(event["request_sha256"],parent_request(dict(event,cycle_row=99)))
            self.assertEqual(event["cycle_row"],5)
            self.assertIs(last["events"][event["request_sequence"]-1],event)
            sale, = last["regime_sales"]
            if slope is None:
                self.assertIsNone(event["result"])
                self.assertEqual(sale["exit_quote_status"],"EXIT_QUOTE_EMPTY")
            else:
                self.assertEqual(sale["exit_value_usdc"],round(event["result"],8))
            report = summarize(last,SETTINGS,30_000_000_000,lab=base.lab)
            timing = report["timings"][event["request_sequence"]-1]
            self.assertEqual(timing["cycle_row"],5)
            self.assertEqual(timing["sell_coverage"],"ambiguous")
            self.assertFalse(report["paper_execution_eligible"] or report["order_allowed"])

    def test_direct_regime_bad_sale_row_withholds_capture(self):
        for fault in ("missing","duplicate","displaced","mutated"):
            control,_ = self.direct_cycles(False,fault=fault)
            observed,records = self.direct_cycles(True,fault=fault)
            self.assertEqual(observed,control)
            self.assertEqual(len(records),2,fault)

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
                enrollment = prepare_trial(lab,SETTINGS,lambda:seed_files(lab,template,0,True))
                commit = csv_candidate.append_batch
                sent = []
                def interrupt(file,rows):
                    if sent:
                        raise OSError("injected second batch failure")
                    commit(file,rows)
                    sent.append(file)
                with patch.object(csv_candidate,"append_batch",interrupt):
                    with self.assertRaisesRegex(OSError,"second batch"):
                        run(lab,enrollment)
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
                        run_trial(restarted,sequence,[],SETTINGS,enrollment=enrollment)
                restarted.run_paper_research.assert_not_called()
                self.assertEqual(restarted.OBS_FILE.read_bytes(),retained)
                self.assertRaises(FileExistsError,prepare_trial,restarted,SETTINGS,lambda:None)

    @contextmanager
    def trial(self):
        with TemporaryDirectory() as tmp, isolated(Path(tmp).resolve(),True) as lab:
            template = {p.name:["test"] for p in (lab.OBS_FILE,lab.TRADE_FILE,lab.DECISION_FILE,
                        lab.SHADOW_TRADE_FILE,lab.EQUITY_FILE,lab.DATA_DIR/"signal_actions.csv")}
            enrollment = prepare_trial(lab,SETTINGS,lambda:seed_files(lab,template,0,True))
            lab.run_paper_research = Mock()
            yield lab,partial(run_trial,lab,enrollment=enrollment)

    def test_reentry_and_incomplete_result_blocked(self):
        with self.trial() as (lab,invoke):
            def op(*args,**kwargs):
                with self.assertRaisesRegex(ValueError,"Incomplete"):
                    invoke(2,[],SETTINGS)
                return {"models":lab.MODEL_SPECS}
            lab.run_paper_research.side_effect = op
            with self.assertRaisesRegex(ValueError,"Incomplete lab result"):
                invoke(1,[],SETTINGS)
            for seq in (1,2,3):
                self.assertRaises(ValueError,invoke,seq,[],SETTINGS)
            lab.run_paper_research.assert_called_once()

    def test_lost_or_replaced_journal_cannot_bootstrap(self):
        with self.trial() as (lab,invoke):
            journal = lab.DATA_DIR/"fixture_cycles.sqlite3"
            saved = journal.with_suffix(".original")
            journal.rename(saved)
            self.assertRaises(ValueError,invoke,1,[],SETTINGS)
            self.assertRaises(FileExistsError,prepare_trial,lab,SETTINGS,lambda:None)
            journal.write_bytes(saved.read_bytes())
            self.assertRaises(ValueError,invoke,1,[],SETTINGS)
            lab.run_paper_research.assert_not_called()

    def test_setting_and_ledger_drift_stop_before_effects(self):
        with self.trial() as (lab,invoke):
            self.assertRaises(ValueError,invoke,1,[],dict(NORMAL_TRADE_SIZE_USDC=2))
            with patch.dict("os.environ",{"PAPER_EXIT_CONFIRMATIONS":"999"}):
                self.assertRaises(ValueError,invoke,1,[],SETTINGS)
            with lab.OBS_FILE.open("ab") as stream:
                stream.write(b"unexpected\n")
            self.assertRaises(ValueError,invoke,1,[],SETTINGS)
            lab.run_paper_research.assert_not_called()

    def test_observer_failure(self):
        with self.trial() as (lab,invoke):
            lab.run_paper_research.return_value = {
                "models":lab.MODEL_SPECS,"strategy16":{"status":"OBSERVER_FAILED"}}
            self.assertRaises(ValueError,invoke,1,[],SETTINGS)
            self.assertRaises(ValueError,invoke,2,[],SETTINGS)
            lab.run_paper_research.assert_called_once()

    def test_success_label_alone_cannot_complete(self):
        with self.trial() as (lab,invoke):
            lab.run_paper_research.return_value = {
                "models":lab.MODEL_SPECS,"strategy16":{"status":"FIXTURE"}}
            with self.assertRaisesRegex(ValueError,"Missing observer receipt"):
                invoke(1,[],SETTINGS)
            self.assertRaises(ValueError,invoke,2,[],SETTINGS)
            lab.run_paper_research.assert_called_once()

    def test_same_length_corruption_before_commit_is_rejected(self):
        from analysis.cryp13 import csv_candidate
        commit = csv_candidate.append_batch
        def changed(path,rows):
            commit(path,rows)
            if path.name == "model_equity.csv":
                with path.open("r+b") as file:
                    file.seek(-3,2)
                    file.write(b"!")
        with patch.object(csv_candidate,"append_batch",changed):
            with self.assertRaisesRegex(ValueError,"Appended bytes"):
                compare(0)
