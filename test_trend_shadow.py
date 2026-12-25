import io
import json
import tempfile
import unittest
from pathlib import Path

import trend_shadow as study


class ShadowTests(unittest.TestCase):
    def test_closed_only(self):
        t = study.Trend(1)
        n = study.PERIODS[-1]
        for i in range(n):
            self.assertIsNone(t.observe(i * 60, i + 1))
        data = t.observe(n * 60, 0.01)
        self.assertEqual(data["direction"], 1)
        self.assertEqual(data["persistence"], 1)
        self.assertGreater(data["spread_pct"], 0)
        self.assertEqual(data, t.observe(n * 60 + 59, 10000))
        self.assertIsNone(t.observe(10**9))

    def test_filter(self):
        bull, bear = {"direction": 1}, {"direction": -1}
        self.assertEqual(study.verdict([bull, None]), "UNKNOWN")
        self.assertEqual(study.verdict([bull, bear]), "SKIP")
        self.assertEqual(study.verdict([bull, bull]), "KEEP")

    def test_outcomes(self):
        stats = study.summarize([("KEEP", 2), ("SKIP", -5), ("SKIP", 1), ("UNKNOWN", -2)])
        self.assertEqual(stats["ALL"]["closed_drawdown_usd"], 6)
        self.assertEqual(stats["SKIP"]["wins"], 1)
        self.assertEqual(stats["SKIP"]["losses"], 1)
        self.assertEqual(stats["FILTERED"]["pnl_usd"], 0)

    def test_replay(self):
        events = [(i * 60, "A", 2000 - i, "m", "BUY", i, (i * 60 + 1, -1))
                  for i in range(study.MINUTES[1] * study.PERIODS[-1] + 1)]
        stats = study.replay(events, io.StringIO())
        self.assertEqual(stats["closed"]["m"]["SKIP"]["count"], 1)

    def test_csv(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            header = "timestamp,token_address,"
            (root / "candidate_observations.csv").write_text(
                header + "price_usd\n2026-01-01,A,1\n")
            (root / "model_decisions.csv").write_text(
                header + "model,action\n2026-01-01,A,m,REJECT\n")
            (root / "paper_trades.csv").write_text(
                header + "model,action,entry_time,realized_pnl_usd\n"
                "2026-01-02,A,m,PARTIAL_SELL,2026-01-01,1\n"
                "2026-01-03,A,m,SELL,2026-01-01,3\n")
            before = {p: p.read_bytes() for p in root.iterdir()}
            out = io.StringIO()
            report = study.replay(study.read_events(root), out)
            self.assertEqual(before, {p: p.read_bytes() for p in root.iterdir()})
            self.assertEqual(report["closed"]["m"]["UNKNOWN"]["pnl_usd"], 3)
            self.assertEqual(report["coverage"]["REJECT/UNKNOWN"], 1)
            self.assertEqual(next(r["time"] for r in map(json.loads, out.getvalue().splitlines())
                                  if r["action"] == "CLOSED_ENTRY"),
                             study.stamp("2026-01-01"))
