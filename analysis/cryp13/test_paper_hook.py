import json
import os
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from contextlib import ExitStack, closing
import test_cycle_inputs as base
from analysis.cryp13.paper_hook import run_cycle
from analysis.cryp13.coverage_binding import coverage_manifest


class Hook(unittest.TestCase):
    def exercise(self, db):
        f = base.Inputs()
        f.setUp()
        del f.c["ai_confirmation_detail"], f.c["whale_score_bonus"]
        lab = base.lab
        calls = []
        def lookup(row,size):
            calls.append((row["token_address"],size))
            return next(iter(f.cache.values())) if size == 1 else {}
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stack.enter_context(patch.object(lab,"DATA_DIR",Path(tmp)))
            for attr in ("STATE_FILE","OBS_FILE","DECISION_FILE","TRADE_FILE",
                         "SHADOW_TRADE_FILE","EQUITY_FILE","SUMMARY_DIR"):
                stack.enter_context(patch.object(lab,attr,Path(tmp)/getattr(lab,attr).name))
            real = Mock(wraps=lab.run_paper_research)
            result = run_cycle(real,[f.c],{"NORMAL_TRADE_SIZE_USDC":1},
                               lab=lab,pilot_db=db,freshness_ns=30000000000,integrity_lookup=lookup)
            real.assert_called_once()
            self.assertEqual(set(result["models"]),set(lab.MODEL_SPECS))
            return calls,[(e["model"],e["action"]) for e in result["trade_events"]]

    def test_control_parity(self):
        control = self.exercise(None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"pilot.db"
            db = sqlite3.connect(path)
            try:
                self.assertEqual(self.exercise(db),control)
            finally:
                db.close()
            db = sqlite3.connect(path)
            try:
                rows = db.execute("SELECT payload FROM cryp13_quote_coverage").fetchall()
                self.assertEqual(len(rows),1)
                models = json.loads(rows[0][0])["decisions"]
                self.assertEqual(len(models),7)
                self.assertEqual(models["dec13.regime_filtered.score_floor.1"]["status"],"matched")
            finally:
                db.close()

    def test_closed_ledger(self):
        db = sqlite3.connect(":memory:")
        db.close()
        with patch("builtins.print") as warning:
            self.assertEqual(self.exercise(db),self.exercise(None))
            warning.assert_any_call("CRYP13 paper cycle unavailable")

    def test_opt_in(self):
        from analysis.cryp13.paper_hook import configured_run
        run = Mock(return_value={})
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"data"/"cryp13"
            folder.mkdir(parents=True)
            producer = "a"*64
            self.assertIs(configured_run(tmp,run,producer,base.lab),run)
            manifest = folder/"activation.json"
            manifest.write_text(json.dumps(coverage_manifest(producer,base.lab,{})))
            self.assertRaises(ValueError,configured_run,tmp,run,producer,base.lab)
            path = folder/"regime.sqlite3"
            db = sqlite3.connect(path)
            db.execute("PRAGMA application_id=0x43523133")
            db.close()
            self.assertRaises(ValueError,configured_run,tmp,run,"other",base.lab)
            bound = configured_run(tmp,run,producer,base.lab)
            with patch("builtins.print") as warning:
                for settings in ({},{"LIVE_TRADING":True},{"LIVE_TRADING":0}):
                    bound([],settings,strategy16_observer=object())
                bound([],{"LIVE_TRADING":False})
                warning.assert_not_called()
                bound([],{"LIVE_TRADING":False},strategy16_observer=object())
                # A substituted callable must never be attributed to the lab.
                warning.assert_called_once_with("CRYP13 ledger unavailable")
                self.assertEqual(run.call_count,5)
                path.unlink()
                bound([],{"LIVE_TRADING":False},strategy16_observer=object())
                self.assertFalse(path.exists())
                self.assertEqual(run.call_count,6)

    def test_direct_caller_cannot_append_to_disposable_history(self):
        from analysis.cryp13.paper_hook import configured_run
        producer = "a"*64
        lab = base.lab
        settings = {"LIVE_TRADING":False}
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            for attr in ("DATA_DIR","STATE_FILE","OBS_FILE","DECISION_FILE","TRADE_FILE",
                         "SHADOW_TRADE_FILE","EQUITY_FILE","SUMMARY_DIR"):
                stack.enter_context(patch.object(lab,attr,Path(tmp)/getattr(lab,attr).name))
            folder = Path(tmp)/"data"/"cryp13"
            folder.mkdir(parents=True)
            expected = coverage_manifest(producer,lab,settings)
            (folder/"activation.json").write_text(json.dumps(expected))
            ledger = folder/"regime.sqlite3"
            fixture = dict(binding=dict(expected,caller=dict(kind="disposable_trial",sequence=1)),
                           evidence_scope="disposable_fixture",fixture_trial={},cycle="original")
            with closing(sqlite3.connect(ledger)) as db, db:
                db.execute("PRAGMA application_id=0x43523133")
                db.execute("CREATE TABLE cryp13_quote_coverage (cycle TEXT PRIMARY KEY NOT NULL, payload TEXT NOT NULL)")
                db.execute("INSERT INTO cryp13_quote_coverage VALUES (?,?)",("original",json.dumps(fixture)))
            observer = Mock(return_value={})
            result = configured_run(tmp,lab.run_paper_research,producer,lab)(
                [],settings,strategy16_observer=observer)
            self.assertEqual(set(result["models"]),set(lab.MODEL_SPECS))
            observer.assert_called_once()
            with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True)) as db:
                self.assertEqual(db.execute("SELECT cycle FROM cryp13_quote_coverage").fetchall(),[("original",)])
                self.assertEqual(json.loads(db.execute("SELECT payload FROM cryp13_quote_coverage").fetchone()[0]),fixture)

    def test_matching_scanner_and_mid_cycle_drift(self):
        import market_scanner_2 as scanner
        from time import time_ns
        from analysis.cryp13.paper_hook import configured_run
        lab = base.lab
        producer = "a"*64
        settings = dict(LIVE_TRADING=False,NORMAL_TRADE_SIZE_USDC=1,MAX_ACTIVE_SCAN_TOKENS=100)
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            for attr in ("DATA_DIR","STATE_FILE","OBS_FILE","DECISION_FILE","TRADE_FILE",
                         "SHADOW_TRADE_FILE","EQUITY_FILE","SUMMARY_DIR"):
                stack.enter_context(patch.object(lab,attr,Path(tmp)/getattr(lab,attr).name))
            folder = Path(tmp)/"data"/"cryp13"
            folder.mkdir(parents=True)
            expected = coverage_manifest(producer,lab,settings)
            (folder/"activation.json").write_text(json.dumps(expected))
            ledger = folder/"regime.sqlite3"
            with closing(sqlite3.connect(ledger)) as db:
                db.execute("PRAGMA application_id=0x43523133")

            session = time_ns()
            from analysis.cryp13.coverage_binding import scanner_binding, selection_record, observe_quote_settings
            from analysis.cryp13.producer_capture import snapshot
            from analysis.cryp13.fixture_evidence import digest
            stages = ("before_discovery","after_selection","after_scan")
            drift = scanner_binding(scanner,dict(settings,MAX_ACTIVE_SCAN_TOKENS=99))
            for attempt in range(1,16):
                f = base.Inputs()
                f.setUp()
                mint = "1"*31+"2"
                pair = dict(chain="solana",base=mint,quote="1"*31+"3",pool="1"*31+"4",
                            usd=f.c["price_usd"],liquidity=f.c["liquidity"])
                f.c.update(token_address=mint,pair_address=pair["pool"])
                now = time_ns()
                trace = dict(session=session,attempt=attempt,started=now,active=1,
                             selected=[mint],scan_returned=now,enriched=now,
                             outcomes=[dict(address=mint,mint=mint,requested=now,
                                            received=now,status="candidate",base_matches=True,
                                            expected_filter=True,pair=pair)])
                trace.update(dict.fromkeys(stages,scanner_binding(scanner,settings)))
                from analysis.cryp13.scan_evidence import DEX_FEEDS
                from analysis.cryp13.scan_evidence import external_policy
                trace["external"] = dict(whale="empty",gecko="refreshed",cache="c"*64,
                                         policy=external_policy(settings))
                trace["dex_feeds"] = [[key,1] for key in DEX_FEEDS]
                trace["discovery"] = dict(distinct=1, sha256=digest([mint]))
                trace["selection"] = selection_record(trace,[mint],[mint],100,trace["before_discovery"],[(1,1,1)])
                trace["enriched_sha256"] = digest([snapshot(f.c)])
                view = observe_quote_settings(settings,trace)
                if attempt==13:
                    del trace["outcomes"][0]["pair"]
                if attempt==14:
                    pair["quote"] = mint
                if attempt==15:
                    f.c["pair_address"] = "1"*31+"5"
                if attempt==10:
                    trace["quote_policy_sha256"] = "0"*64
                if attempt==7:
                    trace["selection"]["cap"] = 99
                if attempt==8:
                    trace["selection"]["attempt_sha256"] = "0"*64
                if attempt==9:
                    f.c["liquidity"] += 1
                if attempt in (3,4,5):
                    trace[stages[attempt-3]] = drift
                if attempt==6:
                    del trace["before_discovery"]
                bound = configured_run(tmp,lab.run_paper_research,producer,lab,
                                       scan_trace=trace,scanner=scanner)
                def observe(**kwargs):
                    if attempt==11:
                        settings["EXEC_ROUNDTRIP_SAMPLES"] = 3
                        self.assertEqual(view.get("EXEC_ROUNDTRIP_SAMPLES",2),3)
                        del settings["EXEC_ROUNDTRIP_SAMPLES"]
                    if attempt==2:
                        settings["MAX_ACTIVE_SCAN_TOKENS"] = 99
                    return {}
                observer = Mock(side_effect=observe)
                result = bound([f.c],settings,strategy16_observer=observer,
                               integrity_lookup=lambda *_:next(iter(f.cache.values())))
                observer.assert_called_once()
                self.assertEqual(set(result["models"]),set(lab.MODEL_SPECS))
                if attempt==2:
                    self.assertEqual(settings["MAX_ACTIVE_SCAN_TOKENS"],99)
                    settings["MAX_ACTIVE_SCAN_TOKENS"] = 100
                with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True)) as db:
                    records = [json.loads(row[0]) for row in db.execute(
                        "SELECT payload FROM cryp13_quote_coverage ORDER BY rowid")]
                self.assertEqual([r["scan"]["attempt"] for r in records],
                                 [1] if attempt<12 else [1,12])
                for record in records:
                    self.assertEqual(record["evidence_scope"],"scanner_coverage")
                    self.assertEqual(record["binding"],dict(expected,caller=dict(kind="paper_lab")))
                    self.assertEqual(record["scan"]["consecutive_rosters"],1)
                    diagnostic = record["scan"]["selected_diagnostic"]
                    self.assertEqual(len(diagnostic["pools_sha256"]),64)
                    self.assertNotIn(pair["quote"],json.dumps(diagnostic))
                    self.assertFalse(record["paper_execution_eligible"])
                    self.assertFalse(record["order_allowed"])
                    self.assertNotIn("fixture_trial",record)

    def test_binding_drift_never_replays_or_suppresses_controls(self):
        from analysis.cryp13.paper_hook import configured_run
        from analysis.cryp13.regime_inputs import ARMS
        producer = "a"*64
        settings = dict(LIVE_TRADING=False,NORMAL_TRADE_SIZE_USDC=1)
        lab = base.lab
        with tempfile.TemporaryDirectory() as tmp, patch("builtins.print") as warning, ExitStack() as stack:
            for attr in ("DATA_DIR","STATE_FILE","OBS_FILE","DECISION_FILE","TRADE_FILE",
                         "SHADOW_TRADE_FILE","EQUITY_FILE","SUMMARY_DIR"):
                stack.enter_context(patch.object(lab,attr,Path(tmp)/getattr(lab,attr).name))
            folder = Path(tmp)/"data"/"cryp13"
            folder.mkdir(parents=True)
            manifest = folder/"activation.json"
            manifest.write_text(json.dumps(coverage_manifest(producer,lab,settings)))
            path = folder/"regime.sqlite3"
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA application_id=0x43523133")
            bound = configured_run(tmp,lab.run_paper_research,producer,lab)

            def controls_only(config=settings):
                warning.reset_mock()
                observer = Mock(return_value={})
                bound([],config,strategy16_observer=observer)
                observer.assert_called_once()
                warning.assert_any_call("CRYP13 ledger unavailable")

            controls_only(dict(settings,NORMAL_TRADE_SIZE_USDC=2))
            controls_only(dict(settings,EXEC_ROUNDTRIP_SAMPLES=1))
            controls_only(dict(settings,EXECUTION_INTEGRITY_ENABLED=0))
            import market_scanner_2 as scanner
            original = bound
            for supplied in (None,object()):
                bound = configured_run(tmp,lab.run_paper_research,producer,lab,
                                       scan_trace={},scanner=supplied)
                controls_only()
            bound = original
            for key in ("MAX_ACTIVE_SCAN_TOKENS","SCAN_INTERVAL_SECONDS","PERSISTENT_WATCH_HOURS",
                        "UNIVERSE_RETENTION_HOURS","GECKO_DISCOVERY_ENABLED","WHALE_DISCOVERY_ENABLED"):
                controls_only(dict(settings,**{key:1}))
            for key in ("MIN_LIQUIDITY","MAX_TOKENS_PER_RUN","REQUEST_DELAY","DEXSCREENER_BASE"):
                with patch.object(scanner,key,"different"):
                    controls_only()
            with patch.object(scanner,"choose_best_pair",lambda rows:rows[0]):
                controls_only()
            with patch.dict(os.environ,PAPER_EXIT_CONFIRMATIONS="changed"):
                controls_only()
            with patch.object(lab,"_model_score",lambda *_:0):
                controls_only()
            for helper in ("_clip","_name_novelty","_safety_pass"):
                with patch.object(lab,helper,lambda *_:0):
                    controls_only()
            with patch("analysis.cryp13.quote_coverage.summarize",lambda *_:{}):
                controls_only()
            with patch.dict(lab.MODEL_SPECS,regime_filtered=replace(
                    lab.MODEL_SPECS["regime_filtered"],threshold=0)):
                controls_only()
            with patch.dict(next(iter(ARMS.values()))["definition"],change={}):
                controls_only()
            with patch.object(lab,"_STRATEGY16_LAB_SOURCE_SHA256","0"*64):
                controls_only()
            saved = path.with_suffix(".original")
            path.rename(saved)
            path.write_bytes(saved.read_bytes())
            controls_only()

    def test_post_callback_config_change_discards_coverage_only(self):
        settings = dict(LIVE_TRADING=False,NORMAL_TRADE_SIZE_USDC=1)
        fixture = base.Inputs()
        fixture.setUp()
        def change(rows,config,**kwargs):
            config["NORMAL_TRADE_SIZE_USDC"] = 2
            return "control"
        run = Mock(side_effect=change)
        with closing(sqlite3.connect(":memory:")) as db, patch("builtins.print") as warning:
            db.execute("PRAGMA application_id=0x43523133")
            result = run_cycle(run,[fixture.c],settings,lab=base.lab,pilot_db=db,
                               freshness_ns=30000000000,validate=lambda:dict(settings))
            self.assertEqual(result,"control")
            run.assert_called_once()
            warning.assert_called_once_with("CRYP13 paper cycle unavailable")
            self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(),[])

    def test_transient_drift_during_entry_or_sell_disables_receipt(self):
        for side in ("integrity_lookup","exit_value_lookup"):
            fixture = base.Inputs()
            fixture.setUp()
            original = dict(fixture.c)
            def control(rows,config,**kwargs):
                rows[0]["liquidity"] = 1
                result = kwargs[side](rows[0],1) if side=="integrity_lookup" else kwargs[side](rows[0])
                rows[0].update(original)
                return result
            answer = next(iter(fixture.cache.values())) if side=="integrity_lookup" else 0.99
            callback = Mock(return_value=answer)
            with closing(sqlite3.connect(":memory:")) as db, patch("builtins.print") as warning:
                result = run_cycle(control,[fixture.c],{},lab=base.lab,pilot_db=db,
                                   freshness_ns=30000000000,**{side:callback})
                self.assertIs(result,answer)
                self.assertEqual(fixture.c,original)
                callback.assert_called_once()
                warning.assert_called_once_with("CRYP13 paper cycle unavailable")
                self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(),[])

    def test_changed_binding_after_insert_rolls_back_new_row(self):
        from analysis.cryp13.quote_coverage import append_coverage
        from analysis.cryp13.fixture_evidence import digest
        from time import time_ns
        now = time_ns()
        record = dict(cycle="trial",start_utc_ns=now,end_utc_ns=now,elapsed_ns=0,
                      candidates=[],scored=[],events=[],data_quality={},
                      order_allowed=False,producer_authenticated=False)
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE cryp13_quote_coverage(cycle TEXT PRIMARY KEY,payload TEXT)")
            db.execute("INSERT INTO cryp13_quote_coverage VALUES ('prior','intact')")
            db.commit()
            seen = []
            def verify():
                self.assertTrue(db.in_transaction)
                seen.append(db.execute("SELECT count(*) FROM cryp13_quote_coverage").fetchone()[0])
                if seen[-1]==2:
                    raise ValueError("Lost binding")
            def append(receipts):
                append_coverage(db,json.dumps(record).encode(),"{}",30000000000,lab=base.lab,
                                binding=None,inputs=digest([]),receipts=receipts,recheck=verify)
            db.execute("BEGIN IMMEDIATE")
            with self.assertRaisesRegex(ValueError,"Lost binding"):
                append(())
            self.assertEqual(seen,[1,2])
            self.assertRaises(ValueError,append,("unmatched",))
            self.assertTrue(db.in_transaction)
            self.assertEqual(db.execute("SELECT * FROM cryp13_quote_coverage").fetchall(),
                             [("prior","intact")])
            db.rollback()

    def test_writer_reserved_before_controls_and_released_after_failure(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            path = Path(tmp)/"trial.sqlite3"
            first,second = [stack.enter_context(closing(sqlite3.connect(path,timeout=0)))
                            for _ in range(2)]
            def interrupted(*args):
                self.assertTrue(first.in_transaction)
                with self.assertRaisesRegex(sqlite3.OperationalError,"locked"):
                    second.execute("BEGIN IMMEDIATE")
                raise RuntimeError("control interrupted")
            control = Mock(side_effect=interrupted)
            with self.assertRaisesRegex(RuntimeError,"control interrupted"):
                run_cycle(control,[],{},lab=base.lab,pilot_db=first,freshness_ns=30000000000)
            control.assert_called_once()
            self.assertFalse(first.in_transaction)
            second.execute("BEGIN IMMEDIATE")
            second.execute("CREATE TABLE unrelated(value INTEGER)")
            with patch("builtins.print") as warning:
                for db in (first,second):
                    fallback = Mock(return_value="control")
                    result = run_cycle(fallback,[],{},lab=base.lab,pilot_db=db,freshness_ns=30000000000)
                    self.assertEqual(result,"control")
                    fallback.assert_called_once()
                    self.assertTrue(second.in_transaction)
                self.assertEqual(warning.call_count,2)
            second.rollback()
            self.assertEqual(first.execute("SELECT name FROM sqlite_master").fetchall(),[])

    def test_foreign_schema_with_correct_application_id_is_not_a_pilot(self):
        with closing(sqlite3.connect(":memory:")) as db, patch("builtins.print") as warning:
            db.execute("PRAGMA application_id=0x43523133")
            db.execute("CREATE TABLE unrelated(value INTEGER)")
            control = Mock(return_value="control")
            self.assertEqual(run_cycle(control,[],{},lab=base.lab,pilot_db=db,
                                       freshness_ns=30000000000,validate=lambda:{}),"control")
            control.assert_called_once()
            warning.assert_called_once_with("CRYP13 paper cycle unavailable")
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(),[("unrelated",)])
