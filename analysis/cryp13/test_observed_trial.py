"""Disposable batched lab with the configured paper observer and synthetic quotes."""
from contextlib import closing, ExitStack
import csv
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from functools import partial
from time import monotonic_ns, time_ns
from types import SimpleNamespace
from test_quote_source import producer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from test_cycle_parity import isolated, run, seed_files, SETTINGS
import test_cycle_inputs
from test_strategy16_runtime import policy, response
from analysis.cryp13.cycle_guard import prepare_trial, run_trial
from analysis.cryp13.coverage_binding import coverage_manifest
from analysis.cryp13.paper_hook import configured_run
from analysis.cryp13.pilot import identity
from analysis.cryp13.regime_inputs import ARMS
from research.strategy16_runtime import PRODUCER, configured_observer, release_identity
from research.strategy16_paper import PaperStudy, digest


class ObservedTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = {}
        with TemporaryDirectory() as tmp, isolated(Path(tmp).resolve(),False) as lab:
            run(lab)
            for path in lab.DATA_DIR.glob("*.csv"):
                with path.open(newline="",encoding="utf-8") as stream:
                    cls.template[path.name] = next(csv.reader(stream))

    def setUp(self):
        self.setup_lab(SETTINGS)

    def setup_lab(self,settings,*,attribute_exit=False):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.lab = stack.enter_context(isolated(root,True,attribute_exit=attribute_exit))
        (root/PRODUCER).write_bytes(b"# disposable producer placeholder")
        self.policy = policy()
        release = release_identity(root)
        folder = root/"data"/"strategy16"
        folder.mkdir(parents=True)
        manifest = dict(mode="PAPER_ONLY",release=release,policy=asdict(self.policy))
        (folder/"activation.json").write_text(json.dumps(manifest),encoding="utf-8")
        self.path = folder/"study.sqlite3"
        self.quote = Mock(side_effect=lambda a,b,n:response(a,b,n,10000))
        self.observer = configured_observer(root,self.quote,"USDC",live_trading=False,
            loaded_lab_sha256=self.lab._STRATEGY16_LAB_SOURCE_SHA256,
            loaded_producer_sha256=release["producer_sha256"])
        self.enrollment = prepare_trial(self.lab,settings,
            lambda:seed_files(self.lab,self.template,0,True),policy=self.policy)

    def invoke(self,sequence,observer=None):
        fixture = test_cycle_inputs.Inputs()
        fixture.setUp()
        return run_trial(self.lab,sequence,[fixture.c],SETTINGS,enrollment=self.enrollment,
            policy=self.policy,strategy16_observer=observer or self.observer,
            integrity_lookup=lambda row,size:next(iter(fixture.cache.values())),
            exit_value_lookup=lambda pos:0.91,data_quality={"helius_status":"AVAILABLE","flags":""})

    def phase(self):
        with closing(sqlite3.connect(self.lab.DATA_DIR/"fixture_cycles.sqlite3")) as db:
            return db.execute("SELECT sequence,phase FROM cycle").fetchone()

    def test_configured_observer_and_reopened_study(self):
        for sequence in (1,2):
            result = self.invoke(sequence)
            report = PaperStudy(self.path,self.policy,read_only=True).report()
            self.assertEqual(report,result["strategy16"])
            self.assertEqual(report["cycles"],sequence)
            self.assertEqual(len(report["books"]),6)
            self.assertEqual(len(result["models"]),15)
            self.assertEqual(self.phase(),(sequence,"complete"))
        self.assertTrue(self.quote.called)

    def held(self,alter):
        def interrupted(**inputs):
            result = self.observer(**inputs)
            with closing(sqlite3.connect(self.path)) as db, db:
                alter(db)
            return result
        with self.assertRaisesRegex(ValueError,"Unverified pilot evidence"):
            self.invoke(1,interrupted)
        self.assertEqual(self.phase(),(1,"pending"))
        blocked = Mock()
        for sequence in (1,2):
            self.assertRaises(ValueError,self.invoke,sequence,blocked)
        blocked.assert_not_called()

    def test_missing_snapshot_despite_positive_report(self):
        self.held(lambda db:db.execute("DELETE FROM book_snapshots WHERE book='strategy16'"))

    def test_rewritten_votes_with_matching_payload_hash(self):
        def rewrite(db):
            record = json.loads(db.execute("SELECT payload FROM cycles").fetchone()[0])
            record["observations"][0]["rows"][0]["action"] = "ALTERED"
            db.execute("UPDATE cycles SET payload=?,sha=?",(json.dumps(record),digest(record)))
        self.held(rewrite)

    def test_missing_observation_index(self):
        self.held(lambda db:db.execute("DELETE FROM observations"))

    def test_failed_view_readback_blocks_completion(self):
        self.held(lambda db:self.path.with_name("latest.json").write_bytes(b"{}"))

    def test_changed_view_between_cycles_stops_before_observer(self):
        self.invoke(1)
        self.path.with_name("latest.json").write_bytes(b"{}")
        blocked = Mock()
        self.assertRaises(ValueError,self.invoke,2,blocked)
        blocked.assert_not_called()
        self.assertEqual(self.phase(),(1,"complete"))

    def scanned_rows(self, code, session, sequence, first, target, clock):
        # Run the producer loop and original pair selection, filtering and scoring.
        # Supply discovery, transport, cross-scan and enrichment fixtures only.
        import market_scanner_2 as ms
        from test_grouped_pairs import pool
        addresses = ["other","fixture"]
        def fetch(url,*,timeout,headers):
            key = url.rsplit("/",1)[-1]
            if key=="other" and first=="error":
                raise TimeoutError
            rows = [] if key=="other" and first=="no_pair" else [pool(key,key,20000)]
            if key=="fixture":
                rows[0].update(liquidity={"usd":target["liquidity"]},priceUsd=str(target["price_usd"]),
                    volume=dict(m5=50000,h1=150000,h24=900000),priceChange=dict(m5=4,h1=10),
                    txns=dict(m5=dict(buys=60,sells=20)))
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:rows)
        market = SimpleNamespace(load_universe=dict,discover_tokens=lambda:addresses,
            save_universe=lambda _:None,get_token_pairs=ms.get_token_pairs,
            choose_best_pair=ms.choose_best_pair,calculate_metrics=ms.calculate_metrics,
            passes_filters=ms.passes_filters,calculate_score=ms.calculate_score)
        env = dict(ms=market,datetime=clock,print=Mock(),load_previous_snapshots=dict,
                   external_discovery_tokens=lambda _: {},parse_iso_datetime=datetime.fromisoformat,
                   scanner_max_tokens=lambda:100,scanner_safe_number=ms.safe_number,
                   calculate_cross_scan=lambda *_:{"score_delta":65},classify_state=lambda _:"SURGING",
                   scanner_request_delay=lambda:ms.REQUEST_DELAY,append_auto_snapshot=Mock(),
                   time=SimpleNamespace(time_ns=time_ns,sleep=Mock()))
        exec(code,env)
        trace = dict(session=session,attempt=sequence,monotonic_started=monotonic_ns(),started=time_ns())
        with patch.object(ms.requests,"get",side_effect=fetch) as get:
            rows = env["scan_candidates"](dict(UNIVERSE_RETENTION_HOURS=24,PERSISTENT_WATCH_HOURS=2),trace)
        self.assertEqual([c.args[0].rsplit("/",1)[-1] for c in get.call_args_list],addresses)
        self.assertEqual([o["status"] for o in trace["outcomes"]],[first,"candidate"])
        self.assertEqual(len(rows),1)
        # Paired disposable trials model the legacy, uninstrumented input.
        # Never discard a captured scanner identity to build that fixture.
        for key in ("before_discovery", "after_selection", "after_scan"):
            self.assertIsNone(trace.pop(key))
        for key,value in target.items():
            if key in rows[0]:
                self.assertEqual(rows[0][key],value)
            else:
                rows[0][key] = value
        trace["enriched"] = time_ns()
        return trace,rows

    def paired_cycles(self,coverage,*,scan=False,short=False,cap=False,tamper=False,attribute_exit=False,
                      restart=False,interrupt=False,resume=False,omit_trace=False,flat=False,scan_cases=None,
                      fallback=None,forged=False):
        settings = dict(SETTINGS,LIVE_TRADING=False)
        self.setup_lab(settings,attribute_exit=attribute_exit)
        lab = self.lab
        root = lab.DATA_DIR.parent.parent
        release = release_identity(root)
        directory = root/"data"/"cryp13"
        ledger = directory/"regime.sqlite3"
        if coverage:
            directory.mkdir()
            manifest = coverage_manifest(release["producer_sha256"],lab,settings)
            (directory/"activation.json").write_text(json.dumps(manifest),encoding="utf-8")
            with closing(sqlite3.connect(ledger)) as db:
                db.execute("PRAGMA application_id=0x43523133")

        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):
                if restart and tz is None and lab._CYCLE_ROWS.get() is None:
                    return stamp + timedelta(seconds=3)
                return stamp if tz is None else stamp.replace(tzinfo=timezone.utc).astimezone(tz)

        fixture = test_cycle_inputs.Inputs()
        fixture.setUp()
        if flat:
            fixture.c.update(momentum_state="FLAT",liquidity=0,quant_score_raw=0,
                             buys_5m=0,volume_5m=0,score_delta=0)
        calls, outputs = [], []

        def transport(url,*,headers,timeout,params=None):
            if params is None:
                body = {"data":{"attributes":{"price_usd":"1"}}}
            else:
                body = {"outAmount":"100" if params["inputMint"]=="unit" else "990000"}
            if scan and calls[-1][1]=="sell":
                body["outAmount"] = str(900000+1000*sum(c[1]=="sell" for c in calls))
            return SimpleNamespace(ok=True,json=lambda:body)
        http = Mock(side_effect=transport)
        source = producer(http) if scan else None
        session = time_ns()
        if scan_cases:
            from test_scan_evidence import compile_scan
            code = compile_scan()

        def integrity(row,size):
            calls.append((sequence,"roundtrip",row["token_address"],size))
            if scan and size==1:
                check = source["execution_integrity_check"](row,None,size,settings)
                if short:
                    check["samples"] = check["samples"][:1]
                return check
            return next(iter(fixture.cache.values())) if size == 1 else {}

        def sell(pos):
            calls.append((sequence,"sell",pos["token_address"],pos["entry_token_raw"]))
            if scan:
                return source["jupiter_liquidation_value_usdc"](
                    None,pos["token_address"],pos["entry_token_raw"])
            return 0.91

        # Freeze only the synthetic control/observer clocks. Coverage measures
        # its own actual callback and evaluation intervals in both time bases.
        with ExitStack() as stack, patch.object(lab,"datetime",Clock), patch("research.strategy16_paper.datetime",Clock), \
                patch("research.strategy16_runtime.datetime",Clock):
            prices = (1.0,1.01,0.91,0.93,0.95) if resume else (1.0,1.01,0.91)
            for sequence,price in enumerate(prices,1):
                stamp = datetime(2026,1,1,12)+timedelta(minutes=sequence*2)
                if resume and sequence==4:
                    reader.rollback()
                    with closing(sqlite3.connect(ledger)) as db:
                        before_reload = db.execute("SELECT * FROM cryp13_quote_coverage ORDER BY rowid").fetchall()
                        self.assertEqual(len(before_reload),2)
                if (restart and sequence==3) or (resume and sequence==4):
                    # Reload the candidate, observer and SQLite connections with
                    # the same enrollment. The completed sequence cannot replay.
                    lab = stack.enter_context(isolated(root,True,attribute_exit=attribute_exit))
                    stack.enter_context(patch.object(lab,"datetime",Clock))
                    self.observer = configured_observer(root,self.quote,"USDC",live_trading=False,
                        loaded_lab_sha256=lab._STRATEGY16_LAB_SOURCE_SHA256,
                        loaded_producer_sha256=release["producer_sha256"])
                    session = time_ns()
                    calls_before = (len(calls),http.call_count,self.quote.call_count)
                    with self.assertRaisesRegex(ValueError,"Incomplete"):
                        run_trial(lab,sequence-1,[],settings,enrollment=self.enrollment,policy=self.policy)
                    self.assertEqual(calls_before,(len(calls),http.call_count,self.quote.call_count))
                if interrupt and sequence==3:
                    reader = stack.enter_context(closing(sqlite3.connect(ledger,timeout=0)))
                    reader.execute("BEGIN")
                    self.assertEqual(reader.execute("SELECT COUNT(*) FROM cryp13_quote_coverage").fetchone(),(2,))
                guarded = partial(run_trial,lab,sequence,enrollment=self.enrollment,policy=self.policy)
                trace = None
                if scan:
                    tick = monotonic_ns()
                    now = time_ns()
                    trace = dict(session=session,attempt=sequence,monotonic_started=tick,started=now,active=2 if cap else 1,
                                 selected=["fixture"],outcomes=[dict(address="fixture",mint="fixture",
                                 requested=now,received=now,status="candidate",base_matches=True)])
                rows = [dict(fixture.c,price_usd=price)]
                if fallback is not None and sequence==3:
                    rows[0]["token_address"] = "other"
                    trace["selected"] = ["other"]
                    trace["outcomes"][0].update(address="other",mint="other")
                if scan_cases:
                    trace,rows = self.scanned_rows(code,session,sequence,scan_cases[sequence-1],rows[0],Clock)
                if forged and sequence==2:
                    trace["before_discovery"] = "f"*64
                if omit_trace and sequence==2:
                    trace = None
                if tamper and sequence==2:
                    with closing(sqlite3.connect(ledger)) as db, db:
                        payload = json.loads(db.execute("SELECT payload FROM cryp13_quote_coverage").fetchone()[0])
                        payload["fixture_trial"]["models"] = {}
                        db.execute("UPDATE cryp13_quote_coverage SET payload=?",(json.dumps(payload),))
                invoke = configured_run(root,guarded,release["producer_sha256"],lab,scan_trace=trace)
                options = {} if fallback is None else {"price_lookup":fallback}
                outcome = invoke(rows,settings,strategy16_observer=self.observer,**options,
                                 integrity_lookup=integrity,exit_value_lookup=sell,
                                 data_quality={"helius_status":"AVAILABLE","flags":""})
                self.assertEqual(self.phase(),(sequence,"complete"))
                outputs.append((outcome,rows))
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True)) as db:
            study = list(db.iterdump())
        files = {p.name:p.read_bytes() for p in lab.DATA_DIR.iterdir() if p.suffix in (".csv",".json")}
        reports = []
        if coverage:
            with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True)) as db:
                if resume:
                    self.assertEqual(db.execute("SELECT * FROM cryp13_quote_coverage ORDER BY rowid").fetchall(),
                                     before_reload)
                for cycle,payload in db.execute("SELECT cycle,payload FROM cryp13_quote_coverage ORDER BY rowid"):
                    item = json.loads(payload)
                    self.assertEqual(item["cycle"],cycle)
                    caller = item["binding"].pop("caller")
                    self.assertEqual(caller["kind"],"disposable_trial")
                    self.assertEqual(item["evidence_scope"],"disposable_fixture" if scan else "disposable_callback_only")
                    self.assertEqual(caller["sequence"],len(reports)+1)
                    self.assertEqual(item["binding"],manifest)
                    self.assertEqual(len(item["receipt_digests"]),len(item["timings"]))
                    reports.append(item)
        else:
            self.assertFalse(directory.exists())
        return (calls,http.call_args_list,self.quote.call_args_list,outputs,study,files),reports

    def test_late_trial_write_preserves_first_row_and_controls(self):
        baseline,_ = self.paired_cycles(False,scan=True,attribute_exit=True)
        connect = sqlite3.connect
        for boundary in ("INSERT INTO cryp13_quote_coverage","RELEASE coverage_insert"):
            with self.subTest(boundary=boundary):
                commits = []
                delayed = []
                rollbacks = []

                class DelayedWriter(sqlite3.Connection):
                    coverage_write = False

                    def execute(self,sql,*args):
                        result = super().execute(sql,*args)
                        if sql.startswith("INSERT INTO cryp13_quote_coverage"):
                            self.coverage_write = True
                        if len(commits)==1 and not delayed and sql.startswith(boundary):
                            delayed.append(True)
                        if sql=="ROLLBACK TO coverage_insert":
                            rollbacks.append(sql)
                        return result

                    def commit(self):
                        if self.in_transaction and self.coverage_write:
                            commits.append(True)
                            self.coverage_write = False
                        return super().commit()

                def open_db(path,*args,**kwargs):
                    if "regime.sqlite3" in str(path):
                        kwargs["factory"] = DelayedWriter
                    return connect(path,*args,**kwargs)

                def clock():
                    return time_ns() + (31_000_000_000 if delayed else 0)

                with patch("analysis.cryp13.quote_coverage.time_ns",clock), \
                        patch.object(sqlite3,"connect",open_db):
                    effects,reports = self.paired_cycles(True,scan=True,attribute_exit=True)
                self.assertTrue(delayed)
                self.assertEqual(bool(rollbacks),boundary.startswith("INSERT"))
                self.assertEqual(effects,baseline)
                self.assertEqual(len(commits),1)
                self.assertEqual([r["scan"]["attempt"] for r in reports],[1])
                self.assertFalse(reports[0]["paper_execution_eligible"])
                self.assertFalse(reports[0]["order_allowed"])

    def test_bad_commit_return_never_feeds_reopened_trial(self):
        from analysis.cryp13 import trial_commit
        connect = sqlite3.connect
        options = dict(scan=True,attribute_exit=True,restart=True)
        baseline,_ = self.paired_cycles(False,**options)
        for fault in ("utc","elapsed","missing"):
            with self.subTest(fault=fault):
                committed = []
                injected = []

                class Fault(sqlite3.Connection):
                    coverage_write = False

                    def execute(self,sql,*args):
                        if sql.startswith("INSERT INTO cryp13_quote_coverage"):
                            self.coverage_write = True
                        if (fault=="missing" and len(committed)==2
                                and sql.startswith("INSERT INTO cryp13_commit_receipts")):
                            injected.append(fault)
                            raise sqlite3.OperationalError("interrupted receipt")
                        return super().execute(sql,*args)

                    def commit(self):
                        result = super().commit()
                        if self.coverage_write:
                            committed.append(True)
                            self.coverage_write = False
                        return result

                def open_db(path,*args,**kwargs):
                    if "regime.sqlite3" in str(path):
                        kwargs["factory"] = Fault
                    return connect(path,*args,**kwargs)

                def sample(clock,kind):
                    if len(committed)==2 and fault==kind and not injected:
                        injected.append(kind)
                        return clock()+31_000_000_000
                    return clock()

                with patch.object(sqlite3,"connect",open_db), \
                        patch.object(trial_commit,"time_ns",lambda:sample(time_ns,"utc")), \
                        patch.object(trial_commit,"monotonic_ns",lambda:sample(monotonic_ns,"elapsed")):
                    effects,reports = self.paired_cycles(True,**options)
                self.assertEqual(injected,[fault])
                self.assertEqual(effects,baseline)
                self.assertEqual(self.phase(),(3,"complete"))
                self.assertEqual([r["scan"]["attempt"] for r in reports],[1,2])
                self.assertFalse(any(r["order_allowed"] or r["paper_execution_eligible"] for r in reports))
                ledger = self.lab.DATA_DIR.parent/"cryp13/regime.sqlite3"
                with closing(connect(ledger.as_uri()+"?mode=ro",uri=True)) as db:
                    db.execute("BEGIN")
                    self.assertEqual(db.execute("SELECT sequence FROM cryp13_commit_receipts").fetchall(),[(1,)])
                    self.assertRaises(ValueError,trial_commit.verify_commits,db,self.lab,2)

    def test_commit_deadlines_are_independent_and_inclusive(self):
        from analysis.cryp13.trial_commit import _timing
        scan = dict(started=100,checked_ns=103,monotonic_started=900)
        _timing(scan,10,104,110,904,910)
        for sample in [(104,111,904,910),(104,110,904,911),(104,103,904,910),
                       (104,110,904,903),(102,110,904,910),(104,110,899,910),
                       (104,None,904,910),(True,110,904,910)]:
            self.assertRaises(ValueError,_timing,scan,10,*sample)

    def test_guarded_seven_books_reuse_actual_quote_helpers(self):
        control,_ = self.paired_cycles(False,scan=True)
        observed,reports = self.paired_cycles(True,scan=True)
        self.assertEqual(observed,control)
        self.assertTrue(observed[1])
        self.assertEqual([x["scan"]["consecutive_rosters"] for x in reports],[1,2,3])
        for sequence,report in enumerate(reports,1):
            result = report["fixture_trial"]
            self.assertFalse(report["paper_execution_eligible"])
            self.assertEqual(result["source"],"synthetic_callbacks")
            self.assertEqual(result["cycle"],report["cycle"])
            self.assertEqual(set(result["models"]),set(ARMS))
            self.assertEqual(list(result["states"].values()).count("flat"),1)
            state = "pending_exit" if sequence==3 else "open"
            self.assertEqual(list(result["states"].values()).count(state),6)
            for model in result["models"].values():
                self.assertEqual(model["completed"],0)
                if model["position"]:
                    self.assertEqual(model["position"]["entry_token_raw"],100)
                    self.assertEqual(model["position"]["roundtrip_pct"],99)
        self.assertTrue(any(t.get("sell_coverage")=="ambiguous" for t in reports[-1]["timings"]))

    def test_missing_pilot_mint_never_uses_control_fallback(self):
        # Extreme control gains exercise staged partials. The small fixture
        # used to discover the CSV header does not normally hit that branch.
        self.template = {k:list(v) for k,v in self.template.items()}
        fields = self.template["paper_trades.csv"]
        if "remaining_fraction" not in fields:
            fields.append("remaining_fraction")
        for price in (0.1,9.0):
            control_mark = Mock(return_value={"price_usd":price})
            observed_mark = Mock(return_value={"price_usd":price})
            baseline,_ = self.paired_cycles(False,scan=True,fallback=control_mark)
            observed,reports = self.paired_cycles(True,scan=True,fallback=observed_mark)
            self.assertEqual(observed,baseline)
            self.assertTrue(control_mark.called)
            self.assertEqual(observed_mark.call_args_list,control_mark.call_args_list)
            self.assertEqual(len(reports),3)
            prior,after = [r["fixture_trial"] for r in reports[1:]]
            self.assertEqual(list(prior["states"].values()).count("open"),6)
            self.assertEqual(after["states"],prior["states"])
            for name,model in prior["models"].items():
                position = model["position"]
                if position:
                    self.assertEqual(position["token_address"],"fixture")
                    self.assertEqual(after["models"][name]["position"],position)
            self.assertFalse(any(row.get("action")=="SELL" for _,row in after["events"]))

    def test_distinct_parent_sale_linked_without_changing_controls(self):
        control,_ = self.paired_cycles(False,scan=True)
        patched,_ = self.paired_cycles(False,scan=True,attribute_exit=True)
        observed,reports = self.paired_cycles(True,scan=True,attribute_exit=True)
        self.assertEqual(observed,patched)
        self.assertEqual(observed[:3],control[:3])
        self.assertEqual(observed[-1],control[-1])
        # The temporary lab source changed. Never join its observer journal
        # to the former cohort, even when all other reported values match.
        self.assertNotEqual(observed[4],control[4])
        for (left,rows),(right,baseline) in zip(observed[3],control[3],strict=True):
            self.assertEqual(rows,baseline)
            def source(result):
                return result["strategy16"]["source_identity_sha256"]
            self.assertNotEqual(source(left),source(right))
            self.assertEqual(left,dict(right,strategy16=dict(right["strategy16"],
                             source_identity_sha256=source(left))))
        self.assertEqual(len(reports),3)
        report = reports[-1]
        sales = [t for t in observed[3][-1][0]["trade_events"] if t["action"]=="SELL"]
        self.assertEqual(len(set(s["exit_value_usdc"] for s in sales)),8)
        parent, = [s for s in sales if s["model"]=="regime_filtered"]
        settled = [t for _,t in report["fixture_trial"]["events"] if t.get("action")=="SELL"]
        self.assertEqual(len(settled),6)
        for sale in settled:
            i = sale["parent_sell_index"]
            self.assertEqual(report["timings"][i]["sell_coverage"],"ambiguous")
            self.assertEqual(report["timings"][i]["regime_position"],sale["parent_position_sha256"])
            self.assertEqual(sale["parent_receipt_sha256"],report["receipt_digests"][i])
            for key in ("entry_time","entry_price","token_address","size_usdc","exit_value_usdc",
                        "realized_pnl_usd","reason","exit_quote_status"):
                self.assertEqual(sale[key],parent[key])
        self.assertFalse(report["paper_execution_eligible"])

    def test_missed_parent_entry_cannot_be_adopted_from_next_shared_quote(self):
        options = dict(scan=True,attribute_exit=True,restart=True,
                       scan_cases=("no_pair","filtered","filtered"))
        control,_ = self.paired_cycles(False,**options)
        observed,reports = self.paired_cycles(True,**options)
        self.assertEqual(control,observed)
        self.assertEqual(len(reports),3)
        key = "dec13.regime_filtered.score_floor.1"
        second = reports[1]
        self.assertEqual(second["decisions"][key]["status"],"matched")
        self.assertEqual(second["fixture_trial"]["entry_coverage"][key],"no_parent_buy")
        for report in reports:
            trial = report["fixture_trial"]
            self.assertEqual(trial["entry_receipts"],{})
            self.assertEqual(set(trial["states"].values()),{"flat"})
            self.assertFalse(any(t.get("action") in ("BUY","SELL") for _,t in trial["events"]))

    def test_reload_without_attributed_sale_preserves_pending_link(self):
        _,reports = self.paired_cycles(True,scan=True,restart=True)
        first,_,last = [r["fixture_trial"] for r in reports]
        key = "dec13.regime_filtered.score_floor.1"
        self.assertEqual(first["entry_coverage"][key],"parent_buy")
        self.assertEqual(last["states"][key],"pending_exit")
        self.assertEqual(last["models"][key]["completed"],0)
        self.assertEqual(first["models"][key]["position"]["parent_link"],
                         last["models"][key]["position"]["parent_link"])
        self.assertFalse(any(t.get("action")=="SELL" for _,t in last["events"]))

    def test_reloaded_owner_and_different_entry_clocks(self):
        observed,reports = self.paired_cycles(True,scan=True,attribute_exit=True,restart=True)
        self.assertEqual([r["scan"]["consecutive_rosters"] for r in reports],[1,2,1])
        first,_,last = reports
        settled = [t for _,t in last["fixture_trial"]["events"] if t.get("action")=="SELL"]
        self.assertEqual(len(settled),6)
        for sale in settled:
            link = first["fixture_trial"]["models"][sale["model"]]["position"]["parent_link"]
            self.assertEqual(link,sale["parent_link"])
            self.assertEqual(link["cycle"],first["cycle"])
            self.assertEqual(datetime.fromisoformat(sale["entry_time"])-
                             datetime.fromisoformat(link["entry_time"]),timedelta(seconds=3))
            timing = last["timings"][sale["parent_sell_index"]]
            self.assertEqual(timing["owner"],link["owner"])
            self.assertEqual(timing["regime_position"],link["position"])
            self.assertEqual(timing["request_sequence"],sale["parent_sell_index"]+1)
            self.assertEqual((timing["input_unit"],timing["output_unit"]),("token_raw","USDC"))
            self.assertEqual(len(timing["request_sha256"]),64)

    def test_reader_prevents_commit_of_entire_sale_row(self):
        with patch("builtins.print") as warning:
            observed,reports = self.paired_cycles(True,scan=True,attribute_exit=True,interrupt=True)
            warning.assert_any_call("CRYP13 paper cycle unavailable")
        self.assertEqual(len(reports),2)
        self.assertEqual(self.phase(),(3,"complete"))
        self.assertEqual(len(observed[3]),3)
        self.assertEqual(list(reports[-1]["fixture_trial"]["states"].values()).count("open"),6)
        self.assertFalse(any(t["kind"]=="sell" for r in reports for t in r["timings"]))

    def stop_snapshot(self):
        from analysis.cryp13.stop_review import trial_stop_snapshot
        root = self.lab.DATA_DIR.parent.parent
        manifest = json.loads((root/"data/cryp13/activation.json").read_bytes())
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True)) as db:
            latest = db.execute("SELECT payload FROM cycles ORDER BY stamp DESC LIMIT 1").fetchone()
        config = json.loads(latest[0])["configuration_sha256"]
        return trial_stop_snapshot(self.lab,dict(SETTINGS,LIVE_TRADING=False),self.policy,
                                   self.enrollment,manifest,config)

    def test_stop_review_keeps_all_heads_and_refuses_a_gap(self):
        self.paired_cycles(True,scan=True,flat=True)
        snapshot = self.stop_snapshot()
        self.assertEqual(snapshot["sequence"],3)
        self.assertFalse(snapshot["activation_allowed"] or snapshot["rollback_allowed"])
        self.assertEqual(self.stop_snapshot(),snapshot)
        ledger = self.lab.DATA_DIR.parent/"cryp13/regime.sqlite3"
        from analysis.cryp13.fixture_evidence import digest as checksum
        with closing(sqlite3.connect(ledger)) as db:
            receipt = db.execute("SELECT * FROM cryp13_commit_receipts WHERE sequence=1").fetchone()
            for change in ("DELETE FROM cryp13_commit_receipts WHERE sequence=1",
                           "UPDATE cryp13_commit_receipts SET tock=tock+1 WHERE sequence=1",
                           "UPDATE cryp13_commit_receipts SET proof='changed' WHERE sequence=1"):
                with db:
                    db.execute(change)
                self.assertRaises(ValueError,self.stop_snapshot)
                with db:
                    db.execute("INSERT OR REPLACE INTO cryp13_commit_receipts VALUES (?,?,?,?,?,?)",receipt)
                # Restoring a logical record still changes the SQLite file history.
                restored = self.stop_snapshot()
                self.assertNotEqual(restored["history"],snapshot["history"])
                self.assertEqual(restored,dict(snapshot,history=restored["history"]))
            original = db.execute("SELECT payload FROM cryp13_quote_coverage WHERE rowid=3").fetchone()[0]
            for fault in ("effects","pending"):
                item = json.loads(original)
                trial = item["fixture_trial"]
                if fault=="effects":
                    trial["control_effects"] = "0"*64
                else:
                    trial["models"][next(iter(ARMS))]["position"] = {"pending_reason":"STOP"}
                item["fixture_sha256"] = checksum(trial)
                with db:
                    db.execute("UPDATE cryp13_quote_coverage SET payload=? WHERE rowid=3",(json.dumps(item),))
                self.assertRaises(ValueError,self.stop_snapshot)
            with db:
                db.execute("UPDATE cryp13_quote_coverage SET payload=? WHERE rowid=3",(original,))
                db.execute("DELETE FROM cryp13_quote_coverage WHERE rowid=2")
        self.assertRaises(ValueError,self.stop_snapshot)

    def test_commit_review_rejects_copy_with_original_lab_and_shadow_tables(self):
        from analysis.cryp13.trial_commit import verify_commits
        self.paired_cycles(True,scan=True,flat=True)
        ledger = self.lab.DATA_DIR.parent/"cryp13/regime.sqlite3"
        with TemporaryDirectory() as tmp:
            other = Path(tmp).resolve()/ledger.name
            other.write_bytes(ledger.read_bytes())
            with closing(sqlite3.connect(other.as_uri()+"?mode=ro",uri=True)) as db:
                db.execute("BEGIN")
                self.assertRaises(ValueError,verify_commits,db,self.lab,3)
        with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True)) as db:
            db.execute("BEGIN")
            verify_commits(db,self.lab,3)
            db.execute("CREATE TEMP VIEW cryp13_quote_coverage AS "
                       "SELECT rowid,* FROM main.cryp13_quote_coverage")
            self.assertRaises(ValueError,verify_commits,db,self.lab,3)

    def test_stop_review_rejects_controls_and_shadows(self):
        from analysis.cryp13.stop_review import _flat_controls
        names = test_cycle_inputs.lab.MODEL_SPECS
        state = dict(models={k:dict(position=None) for k in names},
                     experiments={"sample":dict(shadow_positions=[],confirmation_state={"sample":2})})
        before = _flat_controls(state,names)
        state["experiments"]["sample"]["confirmation_state"] = {}
        self.assertNotEqual(_flat_controls(state,names),before)
        state["experiments"]["sample"]["shadow_positions"] = [dict(open=True)]
        self.assertRaises(ValueError,_flat_controls,state,names)
        state["experiments"] = {}
        state["models"]["regime_filtered"]["position"] = dict(pending_reason="STOP")
        self.assertRaises(ValueError,_flat_controls,state,names)

    def test_control_only_commit_does_not_replay_or_skip_missing_sale(self):
        with patch("builtins.print") as warning:
            observed,reports = self.paired_cycles(True,scan=True,attribute_exit=True,interrupt=True,resume=True)
            warning.assert_any_call("CRYP13 disposable trial held: control sequence 3, pilot rows 2")
            warning.assert_any_call("CRYP13 disposable trial held: control sequence 4, pilot rows 2")
        self.assertEqual(len(reports),2)
        self.assertEqual(self.phase(),(5,"complete"))
        self.assertEqual([x[0]["strategy16"]["cycles"] for x in observed[3]],[1,2,3,4,5])
        self.assertEqual(len([c for c in observed[0] if c[:2]==(3,"sell")]),8)
        self.assertEqual(list(reports[-1]["fixture_trial"]["states"].values()).count("open"),6)

    def test_untraced_cycle_cannot_replace_a_pilot_row(self):
        with patch("builtins.print") as warning:
            _,reports = self.paired_cycles(True,scan=True,attribute_exit=True,omit_trace=True)
            warning.assert_any_call("CRYP13 disposable trial held: missing scan trace")
            warning.assert_any_call("CRYP13 disposable trial held: control sequence 2, pilot rows 1")
        self.assertEqual(len(reports),1)
        self.assertEqual(self.phase(),(3,"complete"))

    def test_fixture_with_scanner_claim_is_held(self):
        control,_ = self.paired_cycles(False,scan=True)
        observed,reports = self.paired_cycles(True,scan=True,forged=True)
        self.assertEqual(control,observed)
        self.assertEqual(len(reports),1)
        self.assertEqual(self.phase(),(3,"complete"))

    def test_failed_pair_then_success_cannot_open_or_extend_coverage(self):
        cases = ("error","no_pair","filtered")
        control,_ = self.paired_cycles(False,scan=True,scan_cases=cases)
        observed,reports = self.paired_cycles(True,scan=True,scan_cases=cases)
        self.assertEqual(control,observed)
        self.assertEqual([r["scan"]["consecutive_rosters"] for r in reports],[0,0,1])
        for i,report in enumerate(reports[:2]):
            self.assertEqual(report["scan"]["counts"],{cases[i]:1,"candidate":1})
            self.assertFalse(report["scan"]["roster_fresh"])
            trial = report["fixture_trial"]
            self.assertEqual(set(trial["states"].values()),{"flat"})
            self.assertEqual(trial["entry_receipts"],{})
            self.assertFalse(any(e.get("action")=="BUY" for _,e in trial["events"]))
            self.assertFalse(report["paper_execution_eligible"])
        self.assertTrue(any(d["status"]=="matched" for d in reports[0]["decisions"].values()))

    def test_interrupted_roster_resets_without_discarding_positions(self):
        cases = ("filtered","error","filtered")
        _,reports = self.paired_cycles(True,scan=True,scan_cases=cases,attribute_exit=True)
        self.assertEqual([r["scan"]["consecutive_rosters"] for r in reports],[1,0,1])
        first,second,last = [r["fixture_trial"] for r in reports]
        self.assertEqual(second["entry_receipts"],{})
        for trial in (first,second):
            self.assertEqual(list(trial["states"].values()).count("open"),6)
        sells = [e for _,e in last["events"] if e.get("action")=="SELL"]
        self.assertEqual(len(sells),6)
        self.assertTrue(all(e["parent_link"]["cycle"]==first["cycle"] for e in sells))

    def test_incomplete_scan_keeps_independently_matched_exits(self):
        cases = ("filtered","filtered","no_pair")
        _,reports = self.paired_cycles(True,scan=True,scan_cases=cases,attribute_exit=True)
        self.assertEqual([r["scan"]["consecutive_rosters"] for r in reports],[1,2,0])
        last = reports[-1]
        self.assertFalse(last["scan"]["complete"])
        self.assertFalse(last["order_allowed"])
        trial = last["fixture_trial"]
        self.assertEqual(trial["entry_receipts"],{})
        trades = [e for _,e in trial["events"] if e.get("action") in ("BUY","SELL")]
        self.assertEqual([t["action"] for t in trades],["SELL"]*6)
        for trade in trades:
            i = trade["parent_sell_index"]
            self.assertEqual(trade["parent_receipt_sha256"],last["receipt_digests"][i])
            self.assertEqual(trade["parent_position_sha256"],last["timings"][i]["regime_position"])

    def test_short_samples_and_capped_scans_never_enter(self):
        for options in (dict(short=True),dict(cap=True)):
            _,reports = self.paired_cycles(True,scan=True,**options)
            self.assertEqual(len(reports),3)
            for report in reports:
                trial = report["fixture_trial"]
                self.assertEqual(set(trial["states"].values()),{"flat"})
                self.assertEqual(trial["entry_receipts"],{})

    def test_changed_trial_stops_book_chain_but_controls_finish(self):
        baseline,_ = self.paired_cycles(False,scan=True)
        observed,reports = self.paired_cycles(True,scan=True,tamper=True)
        self.assertEqual(observed,baseline)
        self.assertEqual(len(reports),1)

    def test_coverage_preserves_control_and_observer_effects(self):
        baseline,_ = self.paired_cycles(False)
        # The isolated trial must not silently rescore against the repository lab.
        with patch.object(test_cycle_inputs.lab,"_model_score",side_effect=AssertionError):
            observed,reports = self.paired_cycles(True)
        self.assertEqual(observed,baseline)
        self.assertEqual(len(observed[-1]),7)
        self.assertEqual(len(reports),3)
        self.assertEqual(len({r["cycle"] for r in reports}),3)
        self.assertEqual({call[1] for call in observed[0]},{"roundtrip","sell"})
        self.assertTrue(observed[2])
        for seq,report in enumerate(reports,1):
            self.assertEqual(set(report["decisions"]),set(ARMS))
            for key in ("paper_execution_eligible","order_allowed","producer_authenticated"):
                self.assertIs(report[key],False)
            self.assertEqual([(seq,t["kind"],t["mint"],t["amount"]) for t in report["timings"]],
                             [c for c in observed[0] if c[0] == seq])
            decisions = report["decisions"]
            self.assertEqual({k:d["terms_sha256"] for k,d in decisions.items()},
                             {k:identity(arm) for k,arm in ARMS.items()})
            skipped = "dec13.regime_filtered.liquidity_usd.3"
            self.assertEqual(decisions[skipped]["status"],"no_signal")
            for key in set(ARMS)-{skipped}:
                decision = decisions[key]
                self.assertEqual(decision["status"],"matched")
                timing = report["timings"][decision["timing_index"]]
                self.assertEqual((timing["kind"],timing["amount"]),("roundtrip",1))
                self.assertIn(key,timing["at_receipt"]["arms"])
        sells = [t for t in reports[-1]["timings"] if t["kind"]=="sell"]
        self.assertEqual(len(sells),8)
        for t in sells:
            self.assertEqual((t["same_size_requests"],t["sell_coverage"]),(8,"ambiguous"))
