"""Offline producer ordering and missing-input regressions for Whale Luna."""
import ast
from copy import deepcopy
from hashlib import sha256
from itertools import combinations, permutations, product
import json
from unittest import TestCase
from unittest.mock import patch

import test_whale_evidence as receipts
import test_whale_source as source
from analysis.cryp13 import producer_capture as capture
from analysis.cryp13.cycle_inputs import controls
from analysis.cryp13.fixture_evidence import digest
from analysis.cryp13.whale_evidence import (
    LIMIT_NS, final_input_digest, rank_captured_fixtures, rank_default_fixtures,
)
from analysis.cryp13.whale_history import PRODUCER, ROOT, default_entry_path

LAB = "100b0bc052e9ad3e3136a2ba6b40450c55298199ca5267ba078e50ce8838cf1e"


def statements(filename, pin, function, lines):
    # Compile only the specified ranking statements in the reviewed revision.
    raw = (ROOT / filename).read_bytes().replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != pin:
        raise AssertionError("Review ranking statements after source change")
    target, = [node for node in ast.parse(raw).body
               if isinstance(node, ast.FunctionDef) and node.name == function]
    nodes = [node for node in target.body if node.lineno in lines]
    if [node.lineno for node in nodes] != lines:
        raise AssertionError("Missing ranking statement")
    return compile(ast.Module(body=nodes, type_ignores=[]), filename, "exec")


class WhaleOrder(TestCase):
    @classmethod
    def setUpClass(cls):
        source.WhaleProducer.setUpClass()
        receipts.WhaleReceipts.setUpClass()
        # Skip the watch, holder lookup, logging, and paper runtime. Inject the
        # watch flag as a fixture. Both external enrichment calls are stubs.
        cls.order = statements("auto_trader_with_alerts_v11_10_research_fairness.py",
                               PRODUCER, "run_cycle", [8414, 8426, 8443, 8446])
        cls.by_model = statements("paper_research_lab_v11_10.py", LAB,
                                  "_run_paper_research", [1381])

    def setUp(self):
        self.producer = source.WhaleProducer()
        self.producer.setUp()
        self.case = receipts.WhaleReceipts()
        self.case.setUp()

    def rank(self, priority=(100, 99, 99), ready=None, quant=(96, 96, 96),
             social=(0, 0, 0), ai=(0, 0, 0)):
        fixture = self.producer
        rows = fixture.candidates()
        for i, row in enumerate(rows):
            row.update(entry_priority_score=priority[i], quant_score_raw=quant[i],
                       momentum_score=quant[i], reacceleration_ready=i == ready,
                       reacceleration_priority_bonus=0)
        fixture.selected = dict(social=[], ai=[])

        def response(kind, row, bonuses, field):
            result = fixture.review(kind, row)
            result[field] = bonuses["ABC".index(row["token_address"])]
            return result

        env = dict(fixture.env, candidates=rows, settings=fixture.settings,
                   token_social_signal=lambda row, settings: response("social", row, social, "bonus"),
                   luna_candidate_review=lambda row, settings: response("ai", row, ai, "ai_bonus"))
        # The helpers' globals must share the same offline stubs as the caller.
        exec(fixture.source, env)
        exec(self.order, env)
        return tuple("".join(seq) for seq in (
            fixture.selected["social"], fixture.selected["ai"],
            [r["token_address"] for r in env["candidates"]]))

    def test_cutoff_tie_and_later_order(self):
        # Calls are issued in traversal order, not descending eligible score.
        self.assertEqual(self.rank(), ("AB", "AB", "ABC"))
        self.assertEqual(self.rank(ready=2), ("AB", "CA", "CAB"))
        self.assertEqual(self.rank(quant=(96, 95, 96)), ("AB", "AC", "ACB"))
        self.assertEqual(self.rank(ready=2, social=(0, 2, 0)), ("AB", "BA", "CBA"))
        self.assertEqual(self.rank((100, 99, 98), ready=2), ("AB", "AB", "CAB"))
        self.assertEqual(self.rank(ai=(0, 2, 0)), ("AB", "AB", "BAC"))

    def test_membership_changes_only_at_tied_boundary(self):
        changes = 0
        for priority in product((98, 99, 100), repeat=3):
            for social in product((0, 2), repeat=3):
                for ready in (None, 0, 1, 2):
                    first, second, _ = self.rank(priority, ready, social=social)
                    self.assertEqual((len(set(first)), len(set(second))), (2, 2))
                    if set(first) == set(second):
                        continue
                    changes += 1
                    added, = set(second) - set(first)
                    removed, = set(first) - set(second)
                    i, j = "ABC".index(added), "ABC".index(removed)
                    self.assertEqual(i, ready)
                    self.assertEqual(priority[i], priority[j] + social[j])
        self.assertEqual(changes, 54)

    def test_lab_ties_follow_final_order_not_query_order(self):
        _, _, order = self.rank(ready=2)
        env = dict(MODEL_SPECS=["whale_luna"],
                   scored=[(mint, {"whale_luna": 90}) for mint in order])
        exec(self.by_model, env)
        self.assertEqual([mint for mint, _ in env["ranked_by_model"]["whale_luna"]], list("CAB"))
        packets = self.packets()
        final = [packets["ABC".index(mint)] for mint in order]
        # Fully observed synthetic reference only. The partial case is below.
        for decision in self.case.winners(final).values():
            self.assertEqual(order[decision["candidate_index"]], "C")
        self.assertRaises(ValueError, self.case.winners, packets, digest(final))

    def packets(self):
        return self.case.roster(scores=(96,)*3, confidence=(90,)*3, liquidity=(70000,)*3,
                                mints=("fixture-a", "fixture-b", "fixture-c"))

    def captured(self, packets=None):
        if packets is None:
            packets = self.packets()
            _, _, final = self.rank(ready=2)
            packets = [packets["ABC".index(mint)] for mint in final]
        for packet in packets:
            packet["evidence"]["decision_ns"] = self.case.now - 600_000_000
            packet["expected"]["evidence"] = digest(packet["evidence"])
        rows = deepcopy([p["row"] for p in packets])
        pin = self.input_pin(packets, rows)
        out = []

        def run(candidates, settings):
            for row in candidates:
                _, votes = controls(receipts.base.lab, candidates, row["token_address"])
                row["paper_model_scores"] = {k: v["score"] for k, v in votes.items()}

        with patch.object(capture, "time_ns", side_effect=[self.case.now-500_000_000, self.case.now]), \
             patch.object(capture, "monotonic_ns", side_effect=[1, 500_000_001]):
            capture.observe(run, rows, {}, sink=out.append)
        self.assertEqual(len(out), 1)
        return packets, json.loads(out[0]), pin

    def input_pin(self, packets, rows):
        context = packets[0]["evidence"]
        return final_input_digest(rows, cycle=context["cycle"], started_ns=context["started_ns"],
                                  decision_ns=context["decision_ns"], config=context["config"],
                                  sources=packets[0]["expected"]["sources"])

    def assess(self, packets, record, pin, *, sealed=None, now=None, ttl=LIMIT_NS):
        before = deepcopy((packets, record))
        roster = digest(packets)
        if sealed is None:
            sealed = digest(["whale-capture-v1", pin, roster, record])
        result = rank_captured_fixtures(receipts.base.lab, packets, roster, record,
                                        final_input_sha256=pin, capture_sha256=sealed,
                                        now_ns=self.case.now if now is None else now, ttl_ns=ttl)
        self.assertEqual((packets, record), before)
        for flag in ("order_allowed", "paper_execution_eligible", "producer_authenticated", "freshness_verified"):
            self.assertIs(result[flag], False)
        for field in ("private-text", "fixture-", record["cycle"]):
            self.assertNotIn(field, json.dumps(result))
        return result["decisions"]

    def test_independent_input_pin_rejects_joint_permutations(self):
        packets, record, pin = self.captured()
        self.assertEqual(record["candidates"][0]["token_address"], "fixture-c")
        for order in permutations(range(3)):
            reordered = [packets[i] for i in order]
            copied = deepcopy(record)
            for field in ("candidates", "scored"):
                copied[field] = [record[field][i] for i in order]
            # Internally consistent rows and scores, even under the wrong order.
            self.assertEqual(len(capture.checked_universe(receipts.base.lab, copied)), 3)
            if order == (0, 1, 2):
                decisions = self.assess(packets, record, pin)
                self.assertEqual(len(decisions), 8)
                self.assertTrue(all(d["candidate_index"] == 0 for d in decisions.values()))
            else:
                # Reissuing the roster and capture hashes cannot replace the pre-lab pin.
                self.assertRaises(ValueError, self.assess, reordered, copied, pin)
                self.assertRaises(ValueError, self.assess, packets, copied, pin)

    def test_capture_rejects_replay_projection_drift_and_score_changes(self):
        packets, record, pin = self.captured()
        sealed = digest(["whale-capture-v1", pin, digest(packets), record])
        self.assertRaises(ValueError, self.assess, packets, dict(record, cycle="b"*32), pin, sealed=sealed)
        for change in (dict(cycle="cycle-a"), dict(invalid=True), dict(order_allowed=True),
                       dict(producer_authenticated=True), dict(scored=record["scored"][:-1])):
            self.assertRaises(ValueError, self.assess, packets, dict(record, **change), pin)
        for field in ("scored", "candidates"):
            changed = deepcopy(record)
            changed[field].reverse()
            self.assertRaises(ValueError, self.assess, packets, changed, pin)
        changed = deepcopy(record)
        changed["scored"][1]["scores"]["whale_luna"] += 1
        self.assertRaises(ValueError, self.assess, packets, changed, pin)
        changed = deepcopy(record)
        changed["candidates"][0]["price_usd"] = True
        self.assertRaises(ValueError, self.assess, packets, changed, pin)
        for field in ("entry_priority_score", "paper_model_scores"):
            changed = deepcopy(packets)
            changed[0]["row"][field] = 1
            self.assertRaises(ValueError, self.assess, changed, record, pin)

    def test_capture_clock_and_freshness_limits(self):
        packets, record, pin = self.captured()
        start = record["start_utc_ns"]
        for change in (dict(start_utc_ns=packets[0]["evidence"]["decision_ns"]-1),
                       dict(end_utc_ns=start-1), dict(end_utc_ns=self.case.now+1),
                       dict(elapsed_ns=True), dict(elapsed_ns=-1), dict(elapsed_ns=LIMIT_NS+1)):
            self.assertRaises(ValueError, self.assess, packets, dict(record, **change), pin)
        self.assertRaises(ValueError, self.assess, packets, record, pin, now=self.case.now+1)
        self.assertRaises(ValueError, self.assess, packets, record, pin, ttl=LIMIT_NS+1)

    def test_capture_preserves_missing_receipts_and_rechecks_evidence(self):
        packets = self.packets()
        del packets[1]["evidence"]["receipts"]["social"]
        del packets[2]["evidence"]["receipts"]["ai"]
        packets, record, pin = self.captured(packets)
        decisions = self.assess(packets, record, pin)
        self.assertTrue(all(d["status"] == "UNAVAILABLE" for d in decisions.values()))
        packets[0]["evidence"]["receipts"]["market"]["cached"] = True
        packets[0]["expected"]["evidence"] = digest(packets[0]["evidence"])
        self.assertRaises(ValueError, self.assess, packets, record, pin)

    def test_default_paths_are_distinct_from_lab_safety(self):
        row = self.packets()[0]["row"]
        for change, path, safe, eligible in (
            (dict(volume_5m=749.99), "NONE", True, False),
            (dict(volume_5m=750), "EARLY_ACCEL", True, True),
            (dict(volume_5m=1999.99), "EARLY_ACCEL", True, True),
            (dict(volume_5m=2000), "NORMAL", True, True),
            (dict(buys_5m=11, sells_5m=3), "NONE", True, False),
            (dict(buys_5m=12, sells_5m=3), "NORMAL", True, True),
            (dict(price_5m=15.01), "NONE", True, False),
            (dict(momentum_state="STRONG"), "NORMAL", False, False),
        ):
            with self.subTest(change=change):
                check = default_entry_path(receipts.base.lab, dict(row, **change))
                self.assertEqual((check["path"], check["lab_pass"], check["can_query"]),
                                 (path, safe, eligible))
        low = default_entry_path(receipts.base.lab, dict(row, volume_5m=749.99))
        self.assertEqual(low["failed"], {k: ["5m volume too low"] for k in ("NORMAL", "EARLY_ACCEL")})
        for change in (dict(buys_5m=True), dict(sells_5m=1.5), dict(volume_5m=None),
                       dict(quant_score_raw=95), dict(score_delta=float("nan"))):
            self.assertRaises(ValueError, default_entry_path, receipts.base.lab, dict(row, **change))

    def default_result(self, packets):
        packets, record, pin = self.captured(packets)
        roster = digest(packets)
        sealed = digest(["whale-capture-v1", pin, roster, record])
        result = rank_default_fixtures(receipts.base.lab, packets, roster, record,
                                       final_input_sha256=pin, capture_sha256=sealed,
                                       now_ns=self.case.now, ttl_ns=LIMIT_NS)
        for flag in ("order_allowed", "paper_execution_eligible", "producer_authenticated", "freshness_verified"):
            self.assertIs(result[flag], False)
        return result

    def test_outside_path_cannot_claim_either_feed_or_be_excluded(self):
        packets = self.case.roster(first=dict(volume_5m=700, research_entry_path="NONE"))
        for feed in ("ai", "social"):
            changed = deepcopy(packets)
            del changed[0]["evidence"]["receipts"][feed]
            self.assertRaisesRegex(ValueError, "default Whale coverage", self.default_result, changed)
        for feed in ("ai", "social"):
            del packets[0]["evidence"]["receipts"][feed]
        result = self.default_result(packets)
        self.assertEqual(result["lab_pass_outside_query_paths"], 1)
        self.assertEqual(result["receipt_counts"], {"ai": 1, "social": 1})
        for decision in result["decisions"].values():
            self.assertEqual(decision["status"], "UNAVAILABLE")
            self.assertEqual(decision["independent_rejections"], 0)
            self.assertIsNone(decision["candidate_index"])

    def test_default_profile_rejects_extra_receipts_independently(self):
        for feed in ("ai", "social"):
            packets = self.packets()
            del packets[2]["evidence"]["receipts"][feed]
            self.assertRaisesRegex(ValueError, "default Whale coverage", self.default_result, packets)
        packets = self.packets()
        del packets[1]["evidence"]["receipts"]["ai"]
        del packets[2]["evidence"]["receipts"]["social"]
        result = self.default_result(packets)
        self.assertEqual(result["receipt_counts"], {"ai": 2, "social": 2})
        self.assertEqual(result["lab_pass_outside_query_paths"], 0)
        self.assertTrue(all(d["status"] == "UNAVAILABLE" for d in result["decisions"].values()))

    def test_default_profile_recomputes_path_before_accepting_label(self):
        packets = self.case.roster(first=dict(volume_5m=750, research_entry_path="EARLY_ACCEL"))
        result = self.default_result(packets)
        self.assertEqual(result["receipt_counts"], {"ai": 2, "social": 2})
        self.assertTrue(all(d["status"] == "NOMINATED" for d in result["decisions"].values()))
        packets[0]["row"]["research_entry_path"] = "NORMAL"
        self.assertRaisesRegex(ValueError, "default Whale coverage", self.default_result, packets)

    def test_third_candidate_needs_original_evidence_even_if_unqueried(self):
        # A missed both enrichments. Seven transactions independently fail
        # the lab gate. At eight, A is a possible winner and must stay in.
        for buys in (4, 5):
            with self.subTest(buys=buys):
                self.case.setUp()
                original = self.case.market_case(buys=buys)[0]
                fields = {k: original["row"][k] for k in (
                    "pair_address", "buys_5m", "sells_5m", "buy_sell_ratio_5m", "price_5m", "price_1h")}
                packets = self.case.roster(scores=(96,)*3, confidence=(90,)*3, liquidity=(70000,)*3,
                                           mints=tuple("1"*31 + c for c in "267"), first=fields)
                full = self.case.winners(packets)
                missed = packets[0]
                for feed in ("social", "ai"):
                    del missed["evidence"]["receipts"][feed]
                missed["expected"]["evidence"] = digest(missed["evidence"])
                for result in self.case.winners(packets).values():
                    self.assertEqual(result["status"], "UNAVAILABLE")
                missed["market_pairs"] = original["market_pairs"]
                market = missed["evidence"]["receipts"]["market"]
                missed["expected"]["market_pairs"] = digest(
                    [missed["expected"]["config"], market, missed["market_pairs"]])
                for name, decision in self.case.winners(packets).items():
                    if buys == 4:
                        self.assertEqual(decision["independent_rejections"], 1)
                        self.assertEqual(decision["candidate_index"], 1)
                        self.assertEqual(full[name]["candidate_index"], 1)
                    else:
                        self.assertEqual(full[name]["candidate_index"], 0)
                        self.assertEqual(decision["status"], "UNAVAILABLE")
                        self.assertIsNone(decision["candidate_index"])

    def test_no_intersection_fallback_for_partial_roster(self):
        packets = self.packets()
        for order in permutations(range(3)):
            full = [packets[i] for i in order]
            reference = self.case.winners(full)
            self.assertTrue(all(d["candidate_index"] == 0 for d in reference.values()))
            for social, ai in product(combinations(range(3), 2), repeat=2):
                partial = deepcopy(full)
                for i, packet in zip(order, partial):
                    for feed, selected in (("social", social), ("ai", ai)):
                        if i not in selected:
                            del packet["evidence"]["receipts"][feed]
                    packet["expected"]["evidence"] = digest(packet["evidence"])
                result = self.case.winners(partial)
                for name, decision in result.items():
                    single_feed = name.endswith((".3", ".4"))
                    self.assertEqual(decision["unavailable"], 1 if single_feed or social == ai else 2)
                    self.assertEqual(decision["status"], "UNAVAILABLE")
                    self.assertIsNone(decision["candidate_index"])
