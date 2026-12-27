"""Offline target identity/race tests; real Windows fixture touches only its own child."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import project_process_control as ctl

CRYPTO = r"C:\CryptoTracker"
STOCK = r"C:\StockTracker"
TRADER = CRYPTO + r"\auto_trader_with_alerts_v11_10_research_fairness.py"
DASH = CRYPTO + r"\cryptotracker_dashboard_v11_8_2.py"
SMART = CRYPTO + r"\SmartMoneyMonitor\smart_money_monitor_v2_3_feed_health_audit.py"


def process(pid, command, started="2026-12-20T00:00:00Z"):
    return dict(ProcessId=pid, CommandLine=command, ParentProcessId=1, StartedUtc=started)


class ProcessControlTests(unittest.TestCase):
    def test_only_canonical_project_entrypoints_selected(self):
        rows = [process(10, "python "+STOCK+r"\momentum_trader_v1_10_runtime_audit.py"),
            process(11, 'python "'+TRADER+'"'),
            process(12, "python "+CRYPTO+r"\deployment_agent.py"),
            process(13, "python "+CRYPTO+r"\cryptotracker_supervisor.py"),
            process(14, "python -m streamlit run "+STOCK+r"\momentum_dashboard_v1_3_agentic.py"),
            process(15, 'python -m streamlit run "'+DASH+'"'),
            process(16, "python "+STOCK+r"\xom_geo_feed_v1_1_agentic.py"),
            process(17, 'python "'+SMART+'"')]
        with patch.object(ctl, "_processes", return_value=rows):
            self.assertEqual({p for p,_ in ctl.project_services("stock",root=STOCK)}, {10,14,16})
            self.assertEqual({p for p,_ in ctl.project_services("crypto",root=CRYPTO)}, {11,15,17})

    def test_actual_argument_not_diagnostic_body_module_or_later_argument(self):
        rows = [process(100,'python -B -c "print(\''+TRADER+'\')"'),
            process(101,'python "'+CRYPTO+r'\diagnostic.py" --trader "'+TRADER+'"'),
            process(102,'python -m py_compile "'+TRADER+'"'),
            process(103,'python -m unittest "'+TRADER+'"'),
            process(104,"python auto_trader_with_alerts_v11_10_research_fairness.py"),
            process(105,'python "'+CRYPTO+r'\backup\auto_trader_with_alerts_v11_10_research_fairness.py"'),
            process(106,'python "C:\\OtherCheckout\\auto_trader_with_alerts_v11_10_research_fairness.py"')]
        with patch.object(ctl,"_processes",return_value=rows):
            self.assertEqual(ctl.project_services("crypto",root=CRYPTO), [])
        self.assertFalse(ctl.exact_script_running([r["CommandLine"]for r in rows],
            "auto_trader_with_alerts_v11_10_research_fairness.py",root=CRYPTO))

    def test_quoted_spaces_python_flags_and_streamlit(self):
        root=r"C:\Trading Projects\CryptoTracker"
        name="cryptotracker_dashboard_v11_8_2.py"
        lines=['"C:\\Python 313\\python.exe" -B -u -m streamlit run "'+root+'\\'+name+'" --server.port 8501']
        self.assertTrue(ctl.exact_script_running(lines,name,root=root))
        self.assertEqual(ctl.script_argument('python -X utf8 -W ignore "'+root+'\\'+name+'"'),root+'\\'+name)

    def test_crypto_agent_not_masked_by_stock_agent_or_argument(self):
        self.assertFalse(ctl.exact_script_running(["python "+STOCK+r"\stocktracker_deployment_agent.py"],
            "deployment_agent.py",root=CRYPTO))
        self.assertFalse(ctl.exact_script_running(['python "'+CRYPTO+r'\audit.py" "deployment_agent.py"'],
            "deployment_agent.py",root=CRYPTO))
        self.assertTrue(ctl.exact_script_running(["python "+CRYPTO+r"\deployment_agent.py"],
            "deployment_agent.py",root=CRYPTO))

    def test_backup_suffix_and_malformed_quote_never_match(self):
        rows=[process(1,'python "'+TRADER+'.backup"'),process(2,'python "'+TRADER)]
        with patch.object(ctl,"_processes",return_value=rows):
            self.assertEqual(ctl.project_services("crypto",root=CRYPTO),[])
        with self.assertRaises(ValueError):
            ctl.exact_script_running([],r"..\Other\worker.py",root=CRYPTO)

    def test_snapshot_contains_identity_without_raw_command_or_credentials(self):
        row=process(11,'python "'+TRADER+'" --private opaque')
        with patch.object(ctl,"_processes",return_value=[row]):
            snapshot=ctl.service_snapshot("crypto",root=CRYPTO)
        self.assertEqual(snapshot[0]["pid"],11)
        self.assertEqual(snapshot[0]["started_utc"],row["StartedUtc"])
        self.assertEqual(snapshot[0]["command_sha256"],hashlib.sha256(row["CommandLine"].encode()).hexdigest())
        self.assertNotIn("opaque",json.dumps(snapshot))

    def test_expected_target_mismatch_stops_nothing(self):
        row=dict(pid=11,script=ctl._normal(TRADER),started_utc="2026-12-20T00:00:00Z",
                 parent_pid=1,command_sha256="a"*64)
        with patch.object(ctl,"service_snapshot",return_value=[dict(row,pid=12)]), patch.object(ctl.subprocess,"run") as run:
            with self.assertRaisesRegex(RuntimeError,"no process stopped"):
                ctl.stop_project_services("crypto",expected=[row])
            run.assert_not_called()

    def test_pid_reuse_or_command_drift_before_taskkill_stops_nothing(self):
        row=dict(pid=11,script=ctl._normal(TRADER),started_utc="2026-12-20T00:00:00Z",
                 parent_pid=1,command_sha256="a"*64)
        with patch.object(ctl,"service_snapshot",side_effect=[[row],[dict(row,started_utc="2026-12-21T00:00:00Z")]]), patch.object(ctl.subprocess,"run") as run:
            with self.assertRaisesRegex(RuntimeError,"identity changed before stop"):
                ctl.stop_project_services("crypto",expected=[row])
            run.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Windows-only harmless owned-child fixture")
    def test_real_owned_child_is_scoped_without_other_process_control(self):
        with tempfile.TemporaryDirectory() as folder:
            script=Path(folder)/"auto_trader_with_alerts_v99_identity_fixture.py"
            script.write_text("import time\ntime.sleep(30)\n",encoding="utf-8")
            child=subprocess.Popen([sys.executable,str(script)],stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            try:
                rows=ctl.service_snapshot("crypto",root=folder)
                found=[r for r in rows if r["pid"]==child.pid]
                self.assertEqual(len(found),1)
                self.assertTrue(found[0]["started_utc"])
                self.assertEqual(found[0]["script"],ctl._normal(script))
            finally:
                if child.poll() is None: child.terminate()
                child.wait(timeout=15)


class SupervisorRestartIdentity(unittest.TestCase):
    def setUp(self):
        import cryptotracker_supervisor as supervisor
        self.sup=supervisor
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        values=dict(ROOT=self.root,STATE_DIR=self.root,
            SERVICE_OBSERVATION=self.root/"services.json",EXPECTED_RESTART=self.root/"expected.json",
            RESTART_REQUEST=self.root/"request",RESTART_RESULT=self.root/"result",LOG_FILE=self.root/"log")
        setting=patch.multiple(supervisor,**values);setting.start();self.addCleanup(setting.stop)
        self.rows=[dict(pid=i,script="c:\\cryptotracker\\service"+str(i)+".py",
            started_utc="2026-12-20T00:00:00Z",parent_pid=1,command_sha256=str(i)*64)for i in (1,2,3)]
        snapshot=patch.object(supervisor,"service_snapshot",return_value=self.rows)
        snapshot.start();self.addCleanup(snapshot.stop)
        supervisor.RESTART_REQUEST.write_text("CRYP29-FIXTURE",encoding="utf-8")

    def approve(self,**changes):
        value=dict(ticket="CRYP29-FIXTURE",mode="PAPER_ONLY",project="crypto",root=str(self.root.resolve()),
            created_at_utc=datetime.now(timezone.utc).isoformat(),services=self.rows)
        value.update(changes)
        self.sup.EXPECTED_RESTART.write_text(json.dumps(value),encoding="utf-8")

    def test_missing_stale_changed_or_wrong_ticket_approval_never_stops(self):
        cases=[None,dict(ticket="OTHER"),dict(services=[dict(self.rows[0],pid=99)]),
               dict(created_at_utc=(datetime.now(timezone.utc)-timedelta(seconds=601)).isoformat()),
               dict(mode="LIVE"),dict(root="c:\\Other")]
        for changes in cases:
            with self.subTest(changes=changes),patch.object(self.sup,"stop_project_services") as stop:
                self.sup.EXPECTED_RESTART.unlink(missing_ok=True)
                if changes is not None:self.approve(**changes)
                with self.assertRaises(RuntimeError):
                    self.sup.handle_restart_request()
                stop.assert_not_called()

    def test_exact_approved_set_is_passed_to_final_stop_recheck(self):
        self.approve()
        with patch.object(self.sup,"stop_project_services",return_value=[1,2,3]) as stop, \
             patch.object(self.sup,"project_services",return_value=[]), \
             patch.object(self.sup,"cycle") as cycle, \
             patch.object(self.sup,"active_trader",return_value="expected.py"), \
             patch.object(self.sup,"running",return_value=True), \
             patch.object(self.sup,"smart_money_settings",return_value=("smart.py",False)):
            self.sup.handle_restart_request()
            stop.assert_called_once_with("crypto",expected=self.rows)
            cycle.assert_called_once_with(False)
        self.assertEqual(self.sup.RESTART_RESULT.read_text(),"CRYP29-FIXTURE|OK")
        self.assertFalse(self.sup.RESTART_REQUEST.exists())
        self.assertEqual(json.loads(self.sup.SERVICE_OBSERVATION.read_text())["services"],self.rows)


if __name__=="__main__":
    unittest.main()
