"""Provider-free report boundary tests."""
import unittest
import json
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock
from report_artifacts import claim, frozen_manifest, verify_frozen_review
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from crypto_report_scope import MODELS, check_crypto_outputs, check_crypto_row
from research_appendix import research_snapshot, study_table


def fixture_owner(root, lookup, **bundle):
    """Disposable integration only. The injected reader models authenticated Jira."""
    day = bundle["day"]
    digest = sha256(frozen_manifest(**bundle)).hexdigest()

    def review():
        row = lookup("CRYP-5", day)
        if (type(row) is not dict or row.get("issue") != "CRYP-5"
                or row.get("reviewer") != "fixture-independent-account"
                or row.get("date") != day or row.get("decision") != "APPROVE_FROZEN_CONTENT"
                or row.get("manifest") != digest
                or any(type(row.get(k)) is not str or not row[k].strip() for k in ("comment", "revision"))):
            raise ValueError("No trusted disposition")
        return row["comment"], row["revision"], row["manifest"]

    def create_receipt(path, record):
        with path.open("x", encoding="utf-8") as stream:
            json.dump(record, stream)

    pin = review()
    approved = verify_frozen_review(**bundle, independently_reviewed_sha256=pin[2])
    if review() != pin:
        raise ValueError("Disposition changed before claim")
    claim(root, day, dict(date=day, review=pin, manifest=digest), create_receipt)
    files = [root / (day + suffix) for suffix in (".html", ".json", ".md")]
    for path, raw in zip(files, approved):
        with path.open("xb") as stream:
            stream.write(raw)
    if review() != pin or tuple(p.read_bytes() for p in files) != approved:
        raise RuntimeError("Hold claimed date")
    return approved


class ReportBoundary(unittest.TestCase):
    def setUp(self):
        with TemporaryDirectory() as tmp:
            snapshot = research_snapshot(Path(tmp), "2026-12-15",
                                         datetime(2026, 12, 16, tzinfo=timezone.utc))
        self.facts = dict(project="CryptoTracker", asset_class="crypto", paper_only=True,
                          models=[dict(model=name, daily_pct=None, pnl=None, balance=1, seed_pct=0) for name in MODELS],
                          date="2026-12-15",
                          strategy16={"id": "strategy16", "status": "Awaiting the first paper cycle"},
                          research_snapshot=snapshot)

    def frozen(self):
        body, md = self.rendered()
        html = (body + "<p>Reviewed analysis</p>").encode()
        facts = dict(self.facts, html_sha256=sha256(html).hexdigest(),
                     source_hashes=dict(equity="a"*64, trades="b"*64, decisions=None))
        return dict(day=facts["date"], html=html, data=json.dumps(facts).encode(),
                    markdown=md.replace("\n", "\r\n").encode(), source_commit="c"*40,
                    assembly_sha256="d"*64)

    def fixture_review(self, args):
        return dict(issue="CRYP-5", date=args["day"], reviewer="fixture-independent-account",
                    decision="APPROVE_FROZEN_CONTENT", comment="fixture", revision="1",
                    manifest=sha256(frozen_manifest(**args)).hexdigest())

    def test_before_claim_rejects_authorization_and_byte_drift(self):
        args = self.frozen()
        good = self.fixture_review(args)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for bad in (None, dict(good, issue="other"), dict(good, reviewer="Codex"),
                        dict(good, decision="REVOKED"), dict(good, manifest="0"*64),
                        dict(good, date="2026-12-14"), dict(good, revision="2")):
                with self.assertRaises(ValueError):
                    fixture_owner(root, Mock(side_effect=[good, bad]), **args)
            for name in ("html", "data", "markdown"):
                with self.assertRaises(ValueError):
                    fixture_owner(root, Mock(return_value=good), **{**args, name: args[name] + b" "})
            with self.assertRaises(TimeoutError):
                fixture_owner(root, Mock(side_effect=TimeoutError), **args)
            self.assertEqual(list(root.iterdir()), [])

    def test_exact_bytes_one_owner_no_rerender(self):
        args = self.frozen()
        good = self.fixture_review(args)
        barrier = Barrier(2, timeout=10)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def contender(_):
                reads = 0

                def lookup(key, day):
                    nonlocal reads
                    reads += 1
                    if reads == 2:
                        barrier.wait()
                    return good

                try:
                    return fixture_owner(root, lookup, **args)
                except (FileExistsError, RuntimeError) as exc:
                    if not isinstance(exc, FileExistsError):
                        self.assertIn("no takeover", str(exc))
                    return None

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(contender, range(2)))
            self.assertEqual(results.count(None), 1)
            self.assertIn((args["html"], args["data"], args["markdown"]), results)

    def test_post_claim_revocation_or_file_drift_preserves_hold(self):
        args = self.frozen()
        good = self.fixture_review(args)
        for mode in ("revoked", "html", "json", "md"):
            with self.subTest(mode=mode), TemporaryDirectory() as tmp:
                root = Path(tmp)

                def lookup(key, day):
                    if (root / (day + "-email-send.lock")).exists():
                        if mode == "revoked":
                            return dict(good, decision="REVOKED")
                        (root / (day + "." + mode)).write_bytes(b"changed")
                    return good

                with self.assertRaises((ValueError, RuntimeError)):
                    fixture_owner(root, lookup, **args)
                before = {p: p.read_bytes() for p in root.iterdir()}
                self.assertTrue((root / (args["day"] + "-email-send.lock")).exists())
                with self.assertRaisesRegex(RuntimeError, "no takeover"):
                    fixture_owner(root, Mock(return_value=good), **args)
                self.assertEqual(before, {p: p.read_bytes() for p in root.iterdir()})

    def test_review_is_specific_to_frozen_content_and_provenance(self):
        args = self.frozen()
        digest = sha256(frozen_manifest(**args)).hexdigest()
        args["independently_reviewed_sha256"] = digest
        self.assertEqual(verify_frozen_review(**args), (args["html"], args["data"], args["markdown"]))
        changed = args["html"].replace(b"Reviewed analysis", b"Unreviewed MSFT analysis")
        data = json.loads(args["data"])
        data["html_sha256"] = sha256(changed).hexdigest()
        for patch in (dict(html=changed, data=json.dumps(data).encode()),
                      dict(markdown=args["markdown"].replace(b"\r\n", b"\n")),
                      dict(data=args["data"] + b" "), dict(source_commit="f"*40),
                      dict(assembly_sha256="e"*64), dict(independently_reviewed_sha256=None)):
            with self.assertRaisesRegex(ValueError, "independent content review"):
                verify_frozen_review(**{**args, **patch})

    def test_invalid_frozen_bundle_cannot_enter_review(self):
        args = self.frozen()
        for patch in (dict(day="2026-12-16"), dict(markdown=b""), dict(html=args["html"] + b" "),
                      dict(data=b'{"date":"other",' + args["data"][1:]),
                      dict(data=args["data"].replace(b"a"*64, b"missing"))):
            with self.assertRaises(ValueError):
                frozen_manifest(**{**args, **patch})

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

    def test_shadow_identity_and_unavailable_metrics(self):
        outputs = self.rendered()
        for patch in ({"id": "other"}, {"daily_marked_pct": 2}, {"status": "bogus"}):
            facts = dict(self.facts, strategy16={**self.facts["strategy16"], **patch})
            with self.assertRaisesRegex(ValueError, "Strategy 16"):
                check_crypto_outputs(facts, "", "")
        for i in range(2):
            bad = list(outputs)
            bad[i] = bad[i].replace("trade metrics N/A.", "trade metrics +9%.")
            with self.assertRaisesRegex(ValueError, "Strategy 16"):
                check_crypto_outputs(self.facts, *bad)

    def test_shadow_daily_return_requires_fresh_pair_and_exact_render(self):
        study = dict(id="strategy16", status="Paper study collecting", activation_file_sha256="a"*64,
                     as_of_utc="2026-12-16T00:00:00+00:00", opening_as_of_utc="2026-12-15T00:00:00+00:00",
                     opening_sample_fresh=True, daily_closes=0, daily_marked_pct=1,
                     marked_equity_usd=101, realized_balance_usd=100, completed=0, wins=0, losses=0)
        self.facts["strategy16"] = study
        outputs = self.rendered("Paper study collecting. Last sample 2026-12-16T00:00:00+00:00. "
                                "Realized paper balance $100.0000. Simulated liquidation equity $101.0000. "
                                "Daily marked return +1.000%. Daily closes 0. Study closes 0, with 0 wins "
                                "and 0 losses. Activation file SHA-256 " + "a"*64 + ".")
        check_crypto_outputs(self.facts, *outputs)
        for i in range(2):
            bad = list(outputs)
            bad[i] = bad[i].replace("+1.000%", "+9.000%")
            with self.assertRaisesRegex(ValueError, "Strategy 16"):
                check_crypto_outputs(self.facts, *bad)
        study.update(opening_as_of_utc=None, opening_sample_fresh=False)
        with self.assertRaisesRegex(ValueError, "Strategy 16"):
            check_crypto_outputs(self.facts, "", "")

    def rendered(self, summary="Awaiting the first paper cycle. Balance, returns and trade metrics N/A."):
        shadow = "Strategy 16 — Fixed Consensus Shadow"
        body = "".join(f"<h3>{m}</h3>" for m in MODELS) + f"<h2>{shadow}</h2>"
        md = "".join(f"### {m}\n" for m in (*MODELS, shadow))
        body += f"<p>{summary}</p>"
        md += f"\n{summary}\n\n"
        html_table = ("<table><tr><th>Strategy</th><th>Balance$</th><th>From recorded seed</th></tr>"
                      + "".join(f"<tr><td>{m}</td><td>1.0000</td><td>+0.000%</td></tr>" for m in MODELS)
                      + "</table>")
        md_table = ("| Strategy | Balance USD | From seed |\n|---|---:|---:|\n"
                    + "".join(f"| {m} | 1.0000 | +0.000% |\n" for m in MODELS) + "\n")
        return html_table + body + study_table(self.facts, True), md_table + md + study_table(self.facts, False)

    def test_duplicate_or_missing_balance_with_intact_headings(self):
        for index, row in enumerate(("<tr><td>anti_chase</td><td>1.0000</td><td>+0.000%</td></tr>",
                                     "| anti_chase | 1.0000 | +0.000% |\n")):
            for count in (0, 2):
                outputs = list(self.rendered())
                outputs[index] = outputs[index].replace(row, row * count, 1)
                with self.subTest(index=index, count=count), self.assertRaisesRegex(ValueError, "baseline"):
                    check_crypto_outputs(self.facts, *outputs)

    def test_baseline_cell_must_match_facts(self):
        body, md = self.rendered()
        for index in range(2):
            for original, changed in (("1.0000", "999999"), ("+0.000%", "+9.999%"),
                                      ("1.0000", "—")):
                outputs = [body, md]
                outputs[index] = outputs[index].replace(original, changed, 1)
                with self.assertRaisesRegex(ValueError, "baseline"):
                    check_crypto_outputs(self.facts, *outputs)
        self.facts["models"][0]["balance"] = None
        with self.assertRaisesRegex(ValueError, "baseline"):
            check_crypto_outputs(self.facts, body, md)

    def test_history_is_separate_from_daily_balances(self):
        for row in self.facts["models"]:
            row.update(daily_pct=0, pnl=0)
        body, md = self.rendered()
        body = body.replace("<th>Balance$", "<th>Daily realized%</th><th>Daily$</th><th>Balance$")
        body = body.replace("<td>1.0000</td><td>+0.000%</td>", "<td>+0.000%</td><td>+0.0000</td><td>1.0000</td><td>+0.000%</td>")
        md = md.replace("| Balance USD", "| Daily % | Daily USD | Balance USD")
        md = md.replace("|---|---:|---:|", "|---|---:|---:|---:|---:|").replace("| 1.0000 | +0.000% |", "| +0.000% | +0.0000 | 1.0000 | +0.000% |")
        self.facts["periods"] = [dict(period="latest_week", models={
            "anti_chase": dict(return_pct=1, coverage=2, expected=7)})]
        check_crypto_outputs(self.facts, body + "<table><tr><th>Strategy</th><th>Realized change</th>"
                             "<th>Dated observations</th></tr><tr><td>anti_chase</td><td>+1.000%</td>"
                             "<td>2/7</td></tr></table>",
                             md + "\n| Strategy | Realized change | Coverage |\n|---|---:|---:|\n| anti_chase | +1.000% | 2/7 |\n")

    def test_weekly_scorecard_reconciles_every_cell(self):
        body, md = self.rendered()
        periods = self.facts["periods"] = []
        body += ("<table><tr><th>Strategy</th><th>Latest week</th><th>Prior week</th>"
                 "<th>Change pp</th><th>Four-week endpoint</th><th>Positive/available weeks</th></tr>")
        for m in MODELS:
            cells = ("+1.000%", "—", "—", "—", "1/3") if m == MODELS[0] else (
                "+1.000%", "-1.000%", "+2.000", "-0.010%", "1/4")
            body += "<tr><td>" + "</td><td>".join((m, *cells)) + "</td></tr>"
        body += "</table>"
        for label, value in zip(("latest_week", "prior_week", "week_3", "week_4"), (1, -1, 0, 0)):
            models = {m: dict(return_pct=value, coverage=8, expected=8) for m in MODELS}
            if label == "prior_week":
                models[MODELS[0]].update(return_pct=None, coverage=0)
            periods.append(dict(period=label, models=models))
            body += "<table><tr><th>Strategy</th><th>Realized change</th><th>Dated observations</th></tr>"
            md += "\n| Strategy | Realized change | Coverage |\n|---|---:|---:|\n"
            for m, v in models.items():
                if v["return_pct"] is not None:
                    body += f"<tr><td>{m}</td><td>{value:+.3f}%</td><td>8/8</td></tr>"
                    md += f"| {m} | {value:+.3f}% | 8/8 |\n"
            body += "</table>"
        check_crypto_outputs(self.facts, body, md)
        for cell in ("+1.000%", "-1.000%", "—", "+2.000", "-0.010%", "1/3", "1/4"):
            with self.subTest(cell=cell), self.assertRaisesRegex(ValueError, "weekly"):
                check_crypto_outputs(self.facts, body.replace(f">{cell}<", ">999<", 1), md)
        for bad in (float("nan"), float("inf"), True):
            periods[0]["models"][MODELS[0]]["return_pct"] = bad
            with self.assertRaisesRegex(ValueError, "comparison return"):
                check_crypto_outputs(self.facts, "", "")

    def test_stray_stock_rows_outside_valid_tables(self):
        body, md = self.rendered()
        for html, markdown in ((body + "<TR><TD>MSFT</TD></TR>", md),
                               (body, md + "\n MSFT | 123\n"),
                               (body, md + "\n| MSFT | 123 |\n"),
                               (body, md + "\n<table><tr><td>MSFT</td></tr></table>")):
            with self.assertRaisesRegex(ValueError, "Unexpected report"):
                check_crypto_outputs(self.facts, html, markdown)

    def test_fabricated_design_return_even_when_renderers_hide_it(self):
        outputs = self.rendered()
        self.facts["research_snapshot"]["designs"][0]["return_pct"] = 1.0
        for pair in (("", ""), outputs):
            with self.assertRaisesRegex(ValueError, "lifecycle"):
                check_crypto_outputs(self.facts, *pair)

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

    def test_unlisted_portfolio_and_comparison_row(self):
        for extra in (dict(portfolio=[{"symbol": "MSFT"}]),
                      dict(periods=[{"models": {"MSFT": {"return_pct": 4}}}])):
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                check_crypto_outputs(dict(self.facts, **extra), "", "")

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
