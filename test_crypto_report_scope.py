"""Provider-free report boundary tests."""
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from crypto_report_scope import MODELS, check_crypto_outputs, check_crypto_row
from research_appendix import research_snapshot, study_table


class ReportBoundary(unittest.TestCase):
    def setUp(self):
        with TemporaryDirectory() as tmp:
            snapshot = research_snapshot(Path(tmp), "2026-12-15",
                                         datetime(2026, 12, 16, tzinfo=timezone.utc))
        self.facts = dict(project="CryptoTracker", asset_class="crypto", paper_only=True,
                          models=[dict(model=name) for name in MODELS],
                          strategy16={"status": "Awaiting first paper cycle"},
                          research_snapshot=snapshot)

    def test_roster_and_inactive_metrics(self):
        sample = self.facts["research_snapshot"]
        entries = sample["spots"] + sample["designs"]
        ids = list(MODELS) + ["strategy16"] + [row["id"] for row in entries]
        self.assertEqual(len(ids), 58)
        self.assertEqual(len(set(ids)), 58)
        outputs = self.rendered()
        check_crypto_outputs(self.facts, *outputs)
        for output in outputs:
            for row in entries:
                self.assertEqual(output.count(row["id"]), 1)
            self.assertEqual(output.count("No enrollment"), 39)
        sample["spots"][0] = sample["spots"][1]
        with self.assertRaises(ValueError):
            check_crypto_outputs(self.facts, *outputs)

    def rendered(self):
        shadow = "Strategy 16 — Fixed Consensus Shadow"
        body = "".join(f"<h3>{m}</h3>" for m in MODELS) + f"<h2>{shadow}</h2>"
        md = "".join(f"### {m}\n" for m in (*MODELS, shadow))
        return body + study_table(self.facts, True), md + study_table(self.facts, False)

    def test_rendered_roster_is_required_in_each_format(self):
        body, md = self.rendered()
        spot = self.facts["research_snapshot"]["spots"][0]["id"]
        for i, original in enumerate((body, md)):
            for bad in ("", original.replace(MODELS[0], MODELS[1], 1),
                        original.replace("Strategy 16", "Missing", 1),
                        original.replace(spot, "other", 1),
                        original.replace("No enrollment", "Enrolled", 1),
                        original + (f"<tr><td>{spot}</td></tr>" if not i else f"\n| {spot} |")):
                outputs = [body, md]
                outputs[i] = bad
                with self.subTest(format=i), self.assertRaises(ValueError):
                    check_crypto_outputs(self.facts, *outputs)

    def test_cross_project_and_ambiguous_assets(self):
        for field, value in (("project", "StockTracker"), ("asset_class", "ETF"),
                             ("asset_class", "equity")):
            with self.subTest(field=field, value=value):
                row = {field: value, "symbol": "UNKNOWN", "token_address": "1"*31+"2"}
                with self.assertRaises(ValueError):
                    check_crypto_row(row, trade=True)
                with self.assertRaises(ValueError):
                    check_crypto_outputs(dict(self.facts, detail=[row]), "", "")

    def test_contamination_in_each_format(self):
        for label in ("ZPTA", "WMT", "XON", "XOM", "StockTracker", "X&#79;M"):
            for facts, html, md in ((dict(self.facts, text=label), "", ""),
                                    (self.facts, label, ""), (self.facts, "", label)):
                with self.subTest(label=label), self.assertRaises(ValueError):
                    check_crypto_outputs(facts, html, md)

    def test_missing_identity_or_live_mode_is_blocked(self):
        for key in ("project", "asset_class", "paper_only"):
            invalid = self.facts.copy()
            del invalid[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_crypto_outputs(invalid, "", "")
        with self.assertRaises(ValueError):
            check_crypto_outputs(dict(self.facts, paper_only=False), "", "")

    def test_unapproved_design_or_registry_drift_is_blocked(self):
        snapshot = self.facts["research_snapshot"]
        snapshot["designs"][0]["enrolled"] = True
        with self.assertRaisesRegex(ValueError, "lifecycle"):
            check_crypto_outputs(self.facts, "", "")
        snapshot["designs"][0]["enrolled"] = False
        snapshot["registry_blob"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "identity"):
            check_crypto_outputs(self.facts, "", "")
