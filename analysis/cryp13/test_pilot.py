import unittest
from pilot import evaluate, score_whale


def sample():
    controls = {n:dict(cycle="c",mint="m",verified_asof=True,independent_gates=True,
                       eligible=True,score=90) for n in
                ("Regime Filtered","Whale Luna","Early Breakout","Strict Baseline")}
    return dict(cycle="c",mint="m",controls=controls,quant=120,whale=25,ai=100,social=10,
                risk_on=True,liquidity_usd=200000,scheduled_breadth=[21,22,23],
                complete_consecutive_universe=True,control_floor=20,
                same_mint_previous_scheduled_qualified=True,completed_volumes=[10]*12+[15],
                completed_closes=[10,9,11])


class SignalTests(unittest.TestCase):
    def test_all_synthetic(self):
        rows = evaluate(sample())
        self.assertEqual(len(rows),39)
        self.assertTrue(all(r["status"]=="SIGNAL" and not r["order_allowed"] for r in rows.values()))

    def test_missing(self):
        self.assertTrue(all(r["status"]=="UNAVAILABLE" for r in evaluate({}).values()))

    def test_votes(self):
        for field, value in (("cycle","old"),("mint","other"),("eligible",None)):
            obs = sample()
            obs["controls"]["Whale Luna"][field] = value
            rows = evaluate(obs)
            self.assertEqual(sum(r["status"]=="UNAVAILABLE" for k,r in rows.items() if ".consensus." in k),4)

    def test_gate(self):
        obs = sample()
        for control in obs["controls"].values():
            control["independent_gates"]=False
        self.assertTrue(all(r["status"]=="NO_SIGNAL" for r in evaluate(obs).values()))

    def test_omit(self):
        self.assertEqual(score_whale({"omit_and_renormalize":"quant"},dict(sample(),quant=None)),100)
        self.assertEqual(score_whale({"weights_pct":[50,35,10,5]},dict(sample(),quant=0)),50)

    def test_gaps(self):
        rows = evaluate(dict(sample(),completed_volumes=[0]*13,scheduled_breadth=[]))
        self.assertEqual(sum(r["status"]=="UNAVAILABLE" for r in rows.values()),8)
