"""Offline producer ordering and missing-input regressions for Whale Luna."""
import ast
from copy import deepcopy
from hashlib import sha256
from itertools import combinations, permutations, product
from unittest import TestCase

import test_whale_evidence as receipts
import test_whale_source as source
from analysis.cryp13.fixture_evidence import digest
from analysis.cryp13.whale_history import PRODUCER, ROOT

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
