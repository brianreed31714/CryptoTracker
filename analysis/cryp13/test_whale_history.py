"""Synthetic day prefixes and market receipts. No scanner or trader startup."""
from copy import deepcopy
from hashlib import sha256
from unittest import TestCase

import test_whale_evidence as fixtures
from analysis.cryp13.fixture_evidence import digest
from analysis.cryp13.whale_history import replay, replay_snapshot


def observed(**changes):
    values = dict(timestamp="1970-01-01T00:00:34",token_address="1"*31+"2",pair_address="1"*31+"3",
                  price_5m=4,price_1h=10,buys_5m=5,sells_5m=3,volume_5m=50000,volume_1h=150000,
                  buy_sell_ratio_5m=1.6667,volume_acceleration=4,price_usd=1,liquidity=70000,
                  momentum_score=125,quant_score_raw=125,momentum_state="STRONG",
                  score_delta=0,price_delta_pct=0,volume_delta_pct=0,liquidity_delta_pct=0,
                  elapsed_minutes=0)
    return dict(values,**changes)


class History(TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.WhaleReceipts.setUpClass()

    def setUp(self):
        self.case = fixtures.WhaleReceipts()
        self.case.setUp()

    def current(self,**values):
        row = observed(timestamp="1970-01-01T00:01:34",elapsed_minutes=1)
        row.update(values)
        return self.case.market_case(buys=5,observation=row)

    def test_first_row_zero_is_not_a_measured_delta(self):
        packets = self.current(elapsed_minutes=0)
        for prefix in (None,[observed(token_address="1"*31+"8",pair_address="1"*31+"9")]):
            result = self.case.winners(packets,prior=prefix)
            self.assertEqual(sum(v["status"]=="UNAVAILABLE" for v in result.values()),6)
            self.assertEqual({v["independent_rejections"] for v in result.values()},{0})

    def test_same_mint_prior_and_explicit_zero(self):
        packets = self.current()
        history = [observed(),observed(timestamp="1970-01-01T00:00:40",token_address="1"*31+"8",
                                       pair_address="1"*31+"9")]
        before = deepcopy(history)
        result = self.case.winners(packets,prior=history)
        self.assertEqual(history,before)
        for decision in result.values():
            self.assertEqual(decision["independent_rejections"],1)
            self.assertEqual(decision["candidate_index"],1)
        _,receipt = fixtures.snapshot_fixture(history)
        self.assertRaises(ValueError,self.case.winners,packets,digest([packets,receipt]),prior=history[:1])

    def test_terminal_deletion_and_reissued_receipt(self):
        first = observed()
        latest = observed(timestamp="1970-01-01T00:01:04",elapsed_minutes=0.5)
        full,receipt = fixtures.snapshot_fixture([first,latest])
        short,reissued = fixtures.snapshot_fixture([first])
        # Both files replay in isolation. Only the original roster pin binds
        # the expected endpoint, even if the current delta is also recomputed.
        self.assertNotEqual(replay_snapshot(full,receipt)[0],replay_snapshot(short,reissued)[0])
        packets = self.current()
        pin = digest([packets,receipt])
        for raw,claim in ((short,receipt),(short,reissued),(full,reissued),(full,None),(None,receipt)):
            self.assertRaises(ValueError,self.case.winners,packets,pin,snapshot=raw,receipt=claim)
        self.assertRaises(ValueError,self.case.winners,packets,pin,snapshot=full,receipt=receipt)
        valid = self.case.winners(self.current(elapsed_minutes=0.5),snapshot=full,receipt=receipt)
        self.assertEqual({d["candidate_index"] for d in valid.values()},{1})

    def test_exact_bytes_and_logical_count(self):
        raw,receipt = fixtures.snapshot_fixture([observed(name='a,"b"\r\ncafé')])
        _,latest = replay_snapshot(raw,receipt)
        self.assertEqual(len(latest),1)
        self.assertNotIn("name",next(iter(latest.values())))
        for data in (raw[:-1],raw[:-3],raw+b"\r\n",raw.replace(b"caf",b"CAF"),bytearray(raw)):
            self.assertRaises(ValueError,replay_snapshot,data,receipt)
        for change in (dict(day="1970-01-02"),dict(size=len(raw)-1),dict(rows=2),dict(rows=True),
                       dict(size=float(len(raw))),dict(extra=0),dict(sha256="0"*64)):
            self.assertRaises(ValueError,replay_snapshot,raw,dict(receipt,**change))

    def test_malformed_csv_even_with_matching_receipt(self):
        raw,receipt = fixtures.snapshot_fixture([observed(name="example")])
        for bad in (raw[:-2],raw+b"\r\n",raw.replace(b"\r\n",b"\n",1),
                    raw.replace(b",dex,",b",name,"),raw.replace(b"example",b"bad,extra"),
                    raw.replace(b"example",b'bad"quote'),raw.replace(b"example",b'"unfinished'),
                    raw.replace(b"example",b"\xff"),raw.replace(b"example",b"\x00"),
                    raw.replace(b",STRONG,",b",STRONG")):
            self.assertNotEqual(raw,bad)
            claim = dict(receipt,size=len(bad),sha256=sha256(bad).hexdigest())
            with self.assertRaisesRegex(ValueError,"^Unverified snapshot prefix$"):
                replay_snapshot(bad,claim)

    def test_missing_and_ambiguous_numbers(self):
        for value in ("","NaN","inf","0_0"," 0","0.00000000000000001","1e-999","-0","0.00"):
            raw,receipt = fixtures.snapshot_fixture([observed(score_delta=value)])
            self.assertRaises(ValueError,replay_snapshot,raw,receipt)
        self.assertRaises(ValueError,replay_snapshot,*fixtures.snapshot_fixture([]))

    def test_original_classification_depends_on_latest_mint_observation(self):
        prior = observed(price_5m=1,momentum_score=70,quant_score_raw=70,momentum_state="BUILDING")
        packets = self.current(score_delta=55,momentum_state="SURGING")
        result = self.case.winners(packets,prior=[prior])
        self.assertEqual(sum(v["status"]=="UNAVAILABLE" for v in result.values()),6)
        latest = observed(timestamp="1970-01-01T00:01:04",score_delta=55,
                          elapsed_minutes=0.5,momentum_state="SURGING")
        self.assertRaises(ValueError,self.case.winners,packets,prior=[prior,latest])
        updated = self.current(elapsed_minutes=0.5)
        self.assertEqual({v["candidate_index"] for v in
                          self.case.winners(updated,prior=[prior,latest]).values()},{1})

    def test_mixed_day_pool_clock_and_defaults_rejected(self):
        packets = self.current()
        for change in (dict(timestamp="1969-12-31T23:59:59"),dict(timestamp="1970-01-01T00:01:34"),
                       dict(timestamp="1970-01-01T00:01:35"),dict(timestamp="1970-01-01T00:00:34Z"),
                       dict(pair_address="1"*31+"9"),dict(volume_1h=0),dict(volume_5m=None),
                       dict(buys_5m=True),dict(score_delta=1),dict(momentum_score=124),
                       dict(buy_sell_ratio_5m=1.66),dict(momentum_state="SURGING")):
            with self.subTest(change=change):
                self.assertRaises(ValueError,self.case.winners,packets,prior=[observed(**change)])
        self.assertRaises(ValueError,replay,[observed(),observed()])
        self.assertRaises(ValueError,replay,[observed(),observed(
            timestamp="1970-01-01T00:01:34",elapsed_minutes=1,pair_address="1"*31+"7")])
        self.assertRaises(ValueError,replay,[observed(),observed(
            timestamp="1970-01-01T00:01:34",token_address="1"*31+"7")])

    def test_surge_delta_boundary_does_not_discard_a_possible_winner(self):
        prior = observed(volume_5m=24000,volume_1h=72000,momentum_score=110,quant_score_raw=110)
        packets = self.current(score_delta=15,volume_delta_pct=108.33,momentum_state="SURGING")
        result = self.case.winners(packets,prior=[prior])
        self.assertEqual(sum(v["status"]=="UNAVAILABLE" for v in result.values()),6)
        self.assertEqual({v["independent_rejections"] for v in result.values()},{0})
        prior = observed(price_5m=3,volume_5m=60000,volume_1h=180000,
                         momentum_score=115,quant_score_raw=115)
        packets = self.current(score_delta=10,volume_delta_pct=-16.67)
        self.assertEqual({v["candidate_index"] for v in
                          self.case.winners(packets,prior=[prior]).values()},{1})

    def test_wrong_current_observation_rejected_even_with_fresh_pins(self):
        for change in (dict(momentum_state="BUILDING"),dict(score_delta=14),dict(elapsed_minutes=2),
                       dict(volume_1h=160000),dict(volume_acceleration=3.9),dict(liquidity_delta_pct=2),
                       dict(quant_score_raw=124)):
            with self.subTest(change=change):
                self.assertRaises(ValueError,self.case.winners,self.current(**change),prior=[observed()])
        packets = self.current()
        packets[0]["row"]["timestamp"] = "1970-01-01T00:01:34.000001"
        self.assertRaises(ValueError,self.case.winners,packets,prior=[observed()])
