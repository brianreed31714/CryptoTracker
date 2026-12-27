import unittest
from contextlib import closing
import sqlite3
from datetime import datetime, timedelta
from unittest.mock import patch

import paper_research_lab_v11_10 as control
import probe as d

NOW = datetime(2020, 11, 10, 12, 1, 0, 1)


def row(token, hours=0):
    c = dict(name="Orchid Falcon", symbol="Fart", token_address=token,
             momentum_state="SURGING", quant_score_raw=120, score_delta=60,
             liquidity=80000, volume_acceleration=4, buy_sell_ratio_5m=3,
             buys_5m=20, price_usd=1, price_5m=5, price_1h=10)
    return dict(c, **{k:v for k,v in control._features(c).items() if k not in c},
                timestamp=(NOW-timedelta(hours=hours)).isoformat(),
                state="SURGING", regime="NEUTRAL",
                score_novelty_probe=control._model_score(c, d.SPEC, {"name":"NEUTRAL"}))


class Probe(unittest.TestCase):
    def setUp(self):
        self.history = [row(i, 1) for i in "abc"]
        self.hot = d.emerging(self.history, NOW)
        self.fill = dict(action="BUY", model="extended_probe", timestamp=NOW.isoformat(), token_address="x",
                         size_usdc=.75, entry_price=1, roundtrip_preflight_pct=99)
        self.book = dict(starting_equity=15, realized_pnl=0, peak_equity=15)

    def test_time_and_duplicates(self):
        self.assertFalse(d.emerging([row("a",1)]*20+[row("b",0),row("c",-1),row("d",25)], NOW))
        self.assertFalse(d.candidate(row("a"), self.hot)[1]["hits"])
        self.assertFalse(d.emerging(self.history, NOW+timedelta(hours=3)))

    def test_common_term_suppressed(self):
        history = self.history + [row(str(i), 3) for i in range(12)]
        self.assertFalse(d.candidate(row("x"), d.emerging(history, NOW))[1]["hits"])

    def test_isolation(self):
        r = row("x")
        self.assertFalse(d.candidate(r, {})[1]["eligible"])
        self.assertTrue(d.candidate(r, self.hot)[1]["eligible"])
        self.assertNotIn("_bonus", r)
        self.assertNotIn(d.NEW, control.MODEL_SPECS)
        self.assertIsNot(d.lab["_name_novelty"], control._name_novelty)

    def test_no_relaxed_gate(self):
        self.assertFalse(d.candidate(dict(row("x"), liquidity=500), self.hot)[1]["eligible"])
        with self.assertRaises(ValueError):
            d.candidate(dict(row("x"), score_novelty_probe=0), self.hot)

    def test_quote(self):
        for change in [dict(size_usdc=1),dict(roundtrip_preflight_pct=96),
                       dict(timestamp="later"),dict(token_address="y")]:
            result = d.step(self.book, NOW, [row("x")], self.hot, [dict(self.fill, **change)])
            self.assertEqual(result["events"][0]["reason"], "no_matching_quote")

    def test_round_trip(self):
        d.step(self.book, NOW, [row("x")], self.hot, [self.fill])
        held = d.step(self.book, NOW+timedelta(minutes=1), [], {}, [])
        self.assertEqual(held["events"][0]["action"], "HOLD_NO_PRICE")
        result = d.step(self.book, NOW+timedelta(minutes=2), [dict(row("x"),price_usd=.9)], {}, [])
        self.assertEqual(result["events"][0]["reason"], "STOP")
        self.assertAlmostEqual(self.book["realized_pnl"], -.0825)
        self.assertIsNone(self.book["position"])

    def test_restart(self):
        times = [(NOW+timedelta(minutes=i)).isoformat() for i in range(3)]
        eq = [dict(timestamp=t,model=d.BASE) for t in times]
        with closing(sqlite3.connect(":memory:")) as db, patch.object(d,"tail",side_effect=lambda path,_:
                {"model_equity.csv":eq,"candidate_observations.csv":[row("x")],
                 "paper_trades.csv":[self.fill]}.get(path.name, [])):
            for _ in range(2):
                d.collect(d.LAB.parent,db,"2020-11-10T12:00:00")
            self.assertEqual(db.execute("select count(*) from pairs").fetchone()[0],2)
            with self.assertRaises(ValueError):
                d.collect(d.LAB.parent, db, "2020-11-10T11:00:00")
