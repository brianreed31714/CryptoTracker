"""Synthetic accounting/causality contracts for CRYP-25/27 evidence analysis."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from analysis import whale_evidence as evidence
import paper_research_lab_v11_10 as lab


def trade(pnl, token="A", entry="2026-12-19T10:00:00", close="2026-12-19T10:10:00", quote="EXECUTABLE_JUPITER"):
    return dict(model="whale_luna",action="SELL",timestamp=close,entry_time=entry,
        token_address=token,symbol=token,size_usdc="1.5",realized_pnl_usd=str(pnl),
        net_return_pct=str(100*pnl/1.5),exit_quote_status=quote,estimated_cost_pct="0.5")


class Accounting(unittest.TestCase):
    def test_concentration_fixed_seed_and_entire_top_mint(self):
        closed=evidence.close_rows([trade(5),trade(-2,entry="2026-12-19T11:00:00",close="2026-12-19T11:10:00"),trade(1,"B")])
        result=evidence.concentration(closed)
        self.assertEqual(result["removals"][0]["remaining_pnl"],-1)
        self.assertAlmostEqual(result["removals"][0]["remaining_seed_return_pct"],-100/15)
        self.assertEqual(result["top_mint_pnl"],3)
        self.assertEqual(result["excluding_top_mint_pnl"],1)
        self.assertFalse(result["removals"][1]["sufficient"])
        self.assertIsNone(result["removals"][1]["remaining_pnl"])
        self.assertGreater(result["removals"][0]["winner_share_net_pct"],100)

    def test_staged_final_total_counted_once_and_costs_not_subtracted_again(self):
        final=trade(.15)
        final["staged_partial_pnl_usd"]="0.03"
        partial=dict(final,action="PARTIAL_SELL",realized_pnl_usd="0.03")
        result=evidence.metrics(evidence.close_rows([partial,final]))
        self.assertEqual(result["closes"],1)
        self.assertAlmostEqual(result["net_pnl"],.15)
        self.assertAlmostEqual(result["modeled_cost_usd"],.0075)
        self.assertIsNone(result["profit_factor"])

    def test_unknown_quote_kept_in_main_and_separated_in_sensitivity(self):
        result=evidence.metrics(evidence.close_rows([trade(1.3,quote=""),trade(.1,"B"),trade(-.2,"C")]))
        self.assertAlmostEqual(result["net_pnl"],1.2)
        self.assertAlmostEqual(result["recorded_executable_quote_only_pnl"],-.1)
        self.assertEqual(result["quote_labels"]["UNRECORDED"],1)
        self.assertEqual(result["wins"]+result["losses"]+result["breakevens"],result["closes"])

    def test_invalid_and_negative_holding_records_rejected(self):
        with self.assertRaises(ValueError):
            evidence.close_rows([dict(trade(1),net_return_pct="nan")])
        with self.assertRaises(ValueError):
            evidence.close_rows([trade(1,entry="2026-12-20T10:00:00")])
        with self.assertRaises(ValueError):
            evidence.close_rows([dict(trade(1),net_return_pct="2")])

    def test_anchored_cohorts_do_not_chain_or_combine_mints(self):
        closed=evidence.close_rows([trade(.1,entry=f"2026-12-19T10:{n:02d}:00",close="2026-12-19T10:20:00") for n in (0,4,8)]+[trade(.1,"B")])
        mapped=evidence.cohort_ids(closed)
        self.assertEqual(len(set(mapped.values())),3)
        self.assertEqual(mapped[("A","2026-12-19T10:00:00")],mapped[("A","2026-12-19T10:04:00")])
        self.assertNotEqual(mapped[("A","2026-12-19T10:04:00")],mapped[("A","2026-12-19T10:08:00")])

    def test_exposure_union_avoids_double_counting(self):
        a,b,c=[datetime(2026,12,19,h) for h in (10,11,12)]
        self.assertEqual(evidence.union_duration([(a,c),(b,c)],a,c),7200)

    def test_cutoff_missing_week_baseline_and_no_future_drawdown(self):
        manifest=dict(cutoff="2026-12-20T16:00:00",source_clock="TEST",expected_controls={})
        data=dict(main_trades=[],main_equity=[])
        for name in evidence.PARENTS:
            manifest["expected_controls"][name]=dict(seed=15,balance=15,seed_pct=0)
            for timestamp,value in (("2026-12-19T15:59:00",15),("2026-12-20T15:59:00",15),("2026-12-20T16:01:00",1)):
                data["main_equity"].append(dict(model=name,timestamp=timestamp,equity=str(value),completed="0",open_symbol="",data_quality_flags=""))
        result=evidence.concentration_report(manifest,data)
        self.assertTrue(all(r["return_pct"] is None for r in result["weekly"]))
        self.assertTrue(all(m["realized_sampled_drawdown_pct"]==0 for m in result["strategies"].values()))
        self.assertIsNone(evidence.asof([dict(timestamp="2026-12-20T15:30:00",equity="15")],datetime(2026,12,20,16)))


class ComponentAudit(unittest.TestCase):
    def joined_fixture(self, ambiguous=False):
        row=dict(quant=110,delta=90,liquidity=50000,volume_5m=25000,volume_accel=5,
            buy_sell=5,tx5=120,price_5m=6,price_1h=12,whale=25,ai_confidence=50,token_social=10,
            timestamp="2026-12-19T10:00:00.001000",token_address="A",symbol="A",regime="RISK_ON",state="SURGING",price_usd=1)
        score=evidence.components(row)["score"]
        row["score_whale_luna"]=score
        observations=[row]
        if ambiguous:
            second=dict(row,quant=111,ai_confidence=50-15/14,timestamp="2026-12-19T10:00:00.002000")
            self.assertAlmostEqual(score,evidence.components(second)["score"])
            observations.append(second)
        final=trade(.15)
        buy=dict(final,action="BUY",timestamp=final["entry_time"],realized_pnl_usd="",net_return_pct="")
        data=dict(main_trades=[buy,final],main_observations=observations,
            main_decisions=[dict(model="whale_luna",action="ENTER",timestamp=final["entry_time"],token_address="A",score=str(score),reason="qualified",regime="RISK_ON")],
            main_equity=[dict(model="whale_luna",timestamp=t,equity=str(v),completed=str(n),open_symbol="",data_quality_flags="")
                for t,v,n in (("2026-12-19T09:59:00",15,0),("2026-12-20T15:59:00",15.15,1))])
        return evidence.attribution_report(dict(attribution_common_start="2026-12-19T09:59:00",cutoff="2026-12-20T16:00:00",arms={}),data)

    def test_later_logged_features_are_not_time_available_replay(self):
        report,_,decisions,trades=self.joined_fixture()
        self.assertEqual(decisions[0]["join_status"],"LOGGED_AFTER_DECISION_CLOCK_NOT_REPLAY_VALID")
        self.assertTrue(all(t["entry_decision_present"] for t in trades))
        self.assertTrue(all(t["join_status"]=="LOGGED_AFTER_ENTRY_CLOCK_NOT_REPLAY_VALID" for t in trades))

    def test_equal_scores_with_different_components_are_not_inferred(self):
        _,_,decisions,trades=self.joined_fixture(ambiguous=True)
        self.assertEqual(decisions[0]["join_status"],"AMBIGUOUS_SAME_SCORE_FEATURES")
        self.assertNotIn("ai_contribution",decisions[0])
        self.assertTrue(all(t["join_status"]=="AMBIGUOUS_SAME_SCORE_FEATURES" for t in trades))

    def test_original_definition_including_unclipped_negative_quant_composite(self):
        for quant in (0,40,110,180):
            for delta in (-90,0,90):
                for ai in (0,50,100):
                    row=dict(quant=quant,delta=delta,liquidity=50000,volume_5m=25000,
                        volume_accel=.2 if delta<0 else 5,buy_sell=5,tx5=120,
                        price_5m=6,price_1h=12,whale=25,ai_confidence=ai,token_social=10)
                    candidate=dict(quant_score_raw=quant,score_delta=delta,liquidity=50000,volume_5m=25000,
                        volume_acceleration=row["volume_accel"],buy_sell_ratio_5m=5,buys_5m=100,sells_5m=20,
                        price_5m=6,price_1h=12,whale_score_bonus=25,token_social_bonus=10,
                        ai_confirmation_detail=dict(assessment="POSITIVE",confidence=ai))
                    result=evidence.components(row)
                    self.assertAlmostEqual(result["score"],lab._model_score(candidate,lab.MODEL_SPECS["whale_luna"],dict(name="RISK_ON")),places=10)

    def test_missing_zero_nonpositive_and_positive_are_distinct(self):
        states=[evidence.availability(x,"ai_confidence") for x in (None,0,-1,1)]
        self.assertEqual(len(set(states)),4)
        self.assertIn("CONFLATES",states[1])
        self.assertIsNone(evidence.components({}))
        self.assertIsNone(evidence.eligible({},58))


class ReadOnlyCapture(unittest.TestCase):
    def test_historical_neighborhood_is_mint_specific_and_bounded(self):
        targets={"A":[datetime(2026,12,19,10),datetime(2026,12,19,11)]}
        self.assertTrue(evidence.near_target(dict(token_address="A",timestamp="2026-12-19T09:59:30"),targets))
        self.assertFalse(evidence.near_target(dict(token_address="A",timestamp="2026-12-19T10:00:31"),targets))
        self.assertFalse(evidence.near_target(dict(token_address="B",timestamp="2026-12-19T10:00:00"),targets))

    def test_fixed_prefix_capture_filters_and_never_modifies_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            source=root/"source.csv"
            raw=b"timestamp,model,equity\n2026-12-19T15:59:00,a,15\n2026-12-20T15:59:00,a,16\npartial"
            source.write_bytes(raw)
            result=evidence.capture_csv(source,root/"filtered.csv",lambda r:r["equity"]=="15")
            self.assertEqual(source.read_bytes(),raw)
            self.assertEqual(result["rows_kept"],1)
            prefix=raw[:raw.rfind(b"\n")+1]
            self.assertEqual(result["source_prefix_sha256"],hashlib.sha256(prefix).hexdigest())
            with self.assertRaises(FileExistsError):
                evidence.capture_csv(source,root/"filtered.csv",lambda r:True)

    def test_production_output_path_rejected_before_any_write(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            with self.assertRaises(ValueError):
                evidence.capture(root,root/"missing",root,root/"bad-output")
            self.assertFalse((root/"bad-output").exists())

    def test_frozen_input_corruption_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"inputs").mkdir()
            p=root/"inputs/a.csv";p.write_bytes(b"x\n1\n")
            evidence.write(root/"manifest.json",dict(inputs={"a":dict(filtered_file="a.csv",filtered_sha256=hashlib.sha256(p.read_bytes()).hexdigest())},arms={}))
            p.write_bytes(b"x\n2\n")
            with self.assertRaises(ValueError):
                evidence.load_inputs(root)


if __name__=="__main__":
    unittest.main()
