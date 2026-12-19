"""Only local callback timing is reconstructed. No provider or live caller."""
from contextlib import closing
import json
import sqlite3
import unittest
from unittest.mock import patch

import test_cycle_inputs as base
import test_quote_coverage as fixtures
from analysis.cryp13.fixture_evidence import digest
from analysis.cryp13.quote_coverage import append_coverage, annotate_receipt_rosters


class ReceiptRoster(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.Coverage()
        fixture.setUp()
        self.record = fixture.record
        self.event = self.record["events"][0]
        self.event["at_receipt"] = dict(
            completed_offset_ns=6 * fixtures.S, checked_utc_ns=7 * fixtures.S,
            status="matched", arms=[fixtures.KEY])
        self.trace = dict(session=1, attempt=1, started=1, active=1,
                          selected=["fixture"], scan_returned=5, enriched=6,
                          outcomes=[dict(address="fixture", mint="fixture",
                                         status="candidate", requested=2, received=3,
                                         appended=4, base_matches=True, expected_filter=True)])
        self.bind_roster(["fixture"])

    def bind_roster(self, active):
        from analysis.cryp13.coverage_binding import discovery_roster, selection_record
        from analysis.cryp13.scan_evidence import DEX_FEEDS, external_policy
        trace = self.trace
        trace["active"] = len(active)
        trace["discovery"] = discovery_roster(active, ())
        trace["dex_feeds"] = [[key, len(active) if not i else 0]
                              for i, key in enumerate(DEX_FEEDS)]
        trace["external"] = dict(whale="empty", gecko="refreshed", cache="b"*64,
                                 policy=external_policy({}))
        trace["selection"] = selection_record(trace, active, trace["selected"], 1, "a"*64,
                                               [(1,1,1)]*len(active))

    def report(self, ttl=30 * fixtures.S, kind="paper_lab"):
        with closing(sqlite3.connect(":memory:")) as db, patch(
                "analysis.cryp13.quote_coverage.time_ns", return_value=11 * fixtures.S):
            db.execute("BEGIN IMMEDIATE")
            append_coverage(db, json.dumps(self.record), '{"NORMAL_TRADE_SIZE_USDC":1}', ttl,
                            lab=base.lab, binding=dict(caller=dict(kind=kind)),
                            inputs=digest(self.record["candidates"]),
                            receipts=(digest(self.event),), recheck=lambda: None,
                            scan=json.dumps(self.trace))
            payload, = db.execute("SELECT payload FROM cryp13_quote_coverage").fetchone()
            return json.loads(payload)

    def test_exact_deadline_and_later_stale_scan(self):
        age = 7 * fixtures.S - 1
        report = self.report(age)
        check = report["timings"][0]["at_receipt"]
        self.assertEqual(check["roster"], dict(
            status="within_bound", within_ttl=True, elapsed_ns=age,
            matched_arms=[fixtures.KEY], grants_eligibility=False))
        self.assertFalse(report["scan"]["roster_fresh"])
        self.assertEqual(report["decisions"][fixtures.KEY]["status"], "stale")
        self.assertFalse(report["order_allowed"])

    def test_cached_discovery_gets_no_roster_credit_at_receipt(self):
        from analysis.cryp13.coverage_binding import selection_record
        from analysis.cryp13.scan_evidence import inspect_scan
        report = self.report()
        trace = self.trace
        rows = self.record["candidates"]
        ttl = report["freshness_ns"]
        prior = inspect_scan(trace,rows,10,ttl,None,lab_start=7)
        # A valid half-second hit with a timely callback is still inherited.
        trace.update(attempt=2,started=fixtures.S//2+1,scan_returned=fixtures.S//2+5,
                     enriched=fixtures.S//2+6)
        for field in ("requested","received","appended"):
            trace["outcomes"][0][field] += fixtures.S//2
        trace["external"].update(gecko="cached",age=0.5)
        trace["selection"] = selection_record(trace,["fixture"],["fixture"],1,"a"*64,[(1,1,1)])
        scan = inspect_scan(trace,rows,11*fixtures.S,ttl,prior,lab_start=report["start_utc_ns"])
        self.assertTrue(scan["complete"])
        self.assertFalse(scan["roster_fresh"])
        report["scan"] = scan
        annotate_receipt_rosters(report)
        point = report["timings"][0]["at_receipt"]
        self.assertEqual(point["status"],"matched")
        self.assertEqual(point["arms"],[fixtures.KEY])
        self.assertTrue(point["roster"]["within_ttl"])
        self.assertEqual(point["roster"]["status"],"cached_discovery")
        self.assertEqual(point["roster"]["matched_arms"],[])
        self.assertFalse(point["roster"]["grants_eligibility"])

    def test_missing_or_unconfirmed_discovery_cannot_match_at_receipt(self):
        for window in (None, {}, dict(discovery_this_scan=1), dict(discovery_this_scan=False)):
            report = self.report()
            report["scan"]["request_window"] = window
            annotate_receipt_rosters(report)
            roster = report["timings"][0]["at_receipt"]["roster"]
            self.assertEqual(roster["status"],"unverified")
            self.assertEqual(roster["matched_arms"],[])

    def test_long_scan_can_expire_before_lab_callback_limit(self):
        check = self.report(7 * fixtures.S - 2)["timings"][0]["at_receipt"]
        self.assertEqual(check["status"], "matched")
        self.assertEqual(check["roster"]["status"], "stale")
        self.assertFalse(check["roster"]["within_ttl"])
        self.assertEqual(check["roster"]["matched_arms"], [])

    def test_cap_cannot_be_hidden_by_a_timely_match(self):
        self.bind_roster(["fixture", "outside"])
        check = self.report()["timings"][0]["at_receipt"]
        self.assertEqual(check["arms"], [fixtures.KEY])
        self.assertEqual(check["roster"]["status"], "incomplete")
        self.assertTrue(check["roster"]["within_ttl"])
        self.assertEqual(check["roster"]["matched_arms"], [])

    def test_timely_callback_without_selection_stays_incomplete(self):
        for key in ("selection", "discovery", "external", "dex_feeds"):
            del self.trace[key]
        del self.trace["outcomes"][0]["expected_filter"]
        report = self.report()
        check = report["timings"][0]["at_receipt"]
        self.assertEqual(check["status"], "matched")
        self.assertEqual(check["roster"]["status"], "incomplete")
        self.assertEqual(check["roster"]["matched_arms"], [])
        self.assertFalse(report["scan"]["prospective_confirmation_allowed"])

    def test_unverified_timing_and_unbound_diagnostic(self):
        del self.trace["enriched"]
        check = self.report()["timings"][0]["at_receipt"]
        self.assertEqual(check["roster"]["status"], "unverified")
        self.assertEqual(check["roster"]["matched_arms"], [])
        other = self.report(kind="unbound")
        self.assertNotIn("roster", other["timings"][0]["at_receipt"])

    def test_no_credit_for_unmatched_callback(self):
        self.event["at_receipt"]["status"] = "unavailable"
        check = self.report()["timings"][0]["at_receipt"]
        self.assertEqual(check["roster"]["status"], "within_bound")
        self.assertEqual(check["roster"]["matched_arms"], [])

    def test_reject_mixed_boundaries_and_scope(self):
        for field, value in (("started", True), ("capped", 1), ("selection_scope", "legacy_analysis_only"),
                             ("checked_ns", 5), ("timing", {"lab_to_check_ns": 1})):
            report = self.report()
            report["scan"][field] = value
            self.assertRaises(ValueError, annotate_receipt_rosters, report)
        report = self.report()
        report["evidence_scope"] = "disposable_fixture"
        self.assertRaises(ValueError, annotate_receipt_rosters, report)
