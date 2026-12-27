"""Deterministic offline checks for the prospective quote-only observer."""
import json
import sqlite3
import unittest
from unittest.mock import Mock

from research import prospective_evidence as pe

A="So11111111111111111111111111111111111111112"
B="11111111111111111111111111111111"
NOW=1800000000
STAMP=pe.utc(NOW)
SIZE=pe.SIZE


def window(now=NOW,budget=6):
    return pe.Window(budget,now,lambda:now,lambda seconds:None,Mock(return_value={"units":123}),
                     Mock(return_value={"value_usdc":.4}))


class Pool(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        pe.setup(self.db)
        self.roster={A:dict(discovery_source=pe.POOL,state="STRONG",symbol="SAME"),
                     B:dict(discovery_source="WHALE",state="SURGING",symbol="SAME")}
        self.audit=dict(eligibility=[dict(first_detection=True,mint=m,eligible=m==B,source_stamp=STAMP)
                                     for m in [A,B]])

    def test_firsts_same_name_and_different_mints(self):
        w=window()
        pe.record_sightings(self.db,w,STAMP,self.roster,self.audit,B,True)
        self.assertEqual(w.attempts,2)
        self.assertEqual(dict(self.db.execute("SELECT mint,status FROM firsts")),{A:"REJECTED",B:"BOUGHT"})
        with self.assertRaises(ValueError):
            pe.record_sightings(self.db,w,STAMP,self.roster,self.audit,B,True)
        self.assertEqual(w.attempts,2)

    def test_disappearance_loss_source_change_and_no_repeat(self):
        pe.record_sightings(self.db,window(),STAMP,self.roster,self.audit,B,True)
        w=window(NOW+300)
        pe.follow(self.db,w,{B:dict(discovery_source="DEX")},True)
        pe.follow(self.db,w,{},True)
        self.assertEqual(w.attempts,2)
        rows={m:json.loads(v) for m,v in self.db.execute(
            "SELECT mint,result FROM lots l JOIN horizons h ON l.id=h.lot WHERE seconds=300")}
        self.assertFalse(rows[A]["visible"])
        self.assertLess(rows[A]["return_pct"],0)
        self.assertEqual(rows[B]["current_source"],"DEX")
        self.assertEqual(rows[B]["quote"]["quantity"],123)
        pe.follow(self.db,window(NOW+1000),{},False)
        h=json.loads(self.db.execute("SELECT result FROM horizons WHERE seconds=900 LIMIT 1").fetchone()[0])
        self.assertIsNone(h["return_pct"])
        self.assertIsNone(h["visible"])

    def test_free_budget_deterministic_and_missing_preserved(self):
        w=window(budget=1)
        pe.record_sightings(self.db,w,STAMP,self.roster,self.audit,B,True)
        self.assertEqual(w.attempts,1)
        self.assertEqual(self.db.execute("SELECT mint FROM lots").fetchone()[0],B)
        self.assertEqual(self.db.execute("SELECT count(*) FROM firsts").fetchone()[0],2)

    def test_foreign_quote_and_transactions_rejected(self):
        q=dict(inputMint=pe.USDC_MINT,outputMint=A,inAmount=str(SIZE),outAmount="88",
               otherAmountThreshold="80",swapMode="ExactIn",router="free")
        self.assertEqual(pe.purchase(A,SIZE,Mock(return_value=q))["units"],88)
        for update in [dict(outputMint=B),dict(inputMint=B),dict(transaction="bad"),dict(inAmount="1"),
                       dict(taker="account"),dict(errorCode="rejected"),dict(otherAmountThreshold="89")]:
            with self.assertRaises(ValueError):
                pe.purchase(A,SIZE,Mock(return_value=dict(q,**update)))

    def test_match_control_and_pool_cash_only(self):
        for mint in (A,B):
            start=pe.veto_initial()
            entry=dict(mint=mint,key="pos",size=SIZE,units=50)
            s=pe.veto(start,dict(key="pos",entry=entry),self.roster,STAMP)
            self.assertEqual(s["filtered"],pe.SEED if mint==A else pe.SEED-SIZE)
            closed=pe.veto(s,dict(key=None,exit=dict(key="pos",units=50,value=1)),{},STAMP)
            self.assertEqual(closed["missed_gains"],250000 if mint==A else 0)
            self.assertEqual(closed["control"],pe.SEED+250000)
            self.assertEqual(closed["filtered"],pe.SEED if mint==A else closed["control"])
            bad=pe.veto(s,dict(key=None,exit=dict(key="pos",units=50,value=None)),{},STAMP)
            self.assertTrue(bad["locked"])
            self.assertEqual(bad["closed"],0)

    def test_quota_deduplication_and_failed_route(self):
        w=window()
        w.routes["sell"].side_effect=OSError
        self.assertEqual(w.ask("sell",A,11,NOW)["status"],"NO_VALID_ROUTE")
        self.assertEqual(w.ask("sell",A,11,NOW)["status"],"NO_VALID_ROUTE")
        self.assertEqual(w.attempts,1)
        self.assertEqual(w.ask("sell",A,11,NOW+1)["status"],"OUTSIDE_WINDOW")

from research import matched_luna as ml


def candidate(mint=A,quant="100"):
    return dict(token_address=mint,quant=quant,delta="10",liquidity="23000",price_usd="0.0001",
                tx5="12",price_5m="1",price_1h="1",state="SURGING",ai_confidence="85",whale="0")


class Matched(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        pe.setup(self.db)
        ml.schema(self.db)

    def test_eligible_quant_only_frozen_gate(self):
        self.assertIsNone(ml.nominee({A:candidate(A,"99")}))
        self.assertEqual(ml.nominee({A:candidate(),B:dict(candidate(B,"110"),ai_confidence=0)}),B)
        self.assertEqual(ml.nominee({A:candidate(),B:dict(candidate(B,"110"),tx5="4")}),A)
        self.assertIsNone(ml.nominee({A:dict(candidate(),price_usd="nan")}))

    def test_missing_and_later_reviews_never_applied(self):
        a=dict(token_address=A,reviewed_at=pe.utc(NOW+1),confidence=85,assessment="POSITIVE",ai_bonus=4)
        x=ml.assessment(dict(candidate(),ai_confidence=0),[a],[],NOW,NOW-60)
        self.assertEqual(x["status"],"ABSENT")
        self.assertEqual(x["direct_luna_points"],0)
        a["reviewed_at"]=pe.utc(NOW-70)
        x=ml.assessment(candidate(),[a],[],NOW,NOW-60)
        self.assertEqual(x["status"],"CACHE_CONSISTENT")
        self.assertAlmostEqual(x["direct_luna_points"],11.9)
        self.assertIsNone(x["logged_bonus"])
        for status in ["POSITIVE","NEGATIVE","NEUTRAL","ERROR"]:
            a.update(reviewed_at=pe.utc(NOW-1),assessment=status)
            x=ml.assessment(candidate(),[a],[],NOW,NOW-60)
            self.assertEqual(x["status"],"FAILED" if status=="ERROR" else "LOGGED")

    def test_one_control_one_nominee_same_mint_shares_route(self):
        w=window()
        x=ml.choice(self.db,w,STAMP,A,A,{A:candidate()})
        self.assertEqual(w.attempts,1)
        self.assertFalse(x["substitution"])
        self.assertEqual(len(x["lots"]),2)
        z=window(NOW+3600)
        pe.follow(self.db,z,{},False)
        self.assertEqual(z.attempts,1)
        self.assertEqual(self.db.execute("SELECT count(distinct result) FROM horizons WHERE seconds=3600").fetchone()[0],1)

    def test_matched_clock_or_skip_both(self):
        w=window(budget=1)
        self.assertEqual(ml.choice(self.db,w,STAMP,A,B,{A:candidate(),B:candidate(B)})["status"],"BUDGET")
        self.assertEqual(w.attempts,0)
        w=window()
        w.routes["buy"].side_effect=[{"units":11},OSError]
        self.assertEqual(ml.choice(self.db,w,STAMP,A,B,{A:candidate(),B:candidate(B)})["status"],"UNPRICED_PAIR")
        self.assertFalse(self.db.execute("SELECT count(*) FROM lots").fetchone()[0])

    def test_disabled_stale_missing_error_no_hit_and_used(self):
        feeds=[dict(source=s,token_address=A,status=t,bonus="0",logged_at=pe.utc(NOW-lag))
               for s,t,lag in [("TOKEN_X","DISABLED",2),("BIRDEYE","ERROR",2),("LOCAL_WHALE","NO_HIT",5),
                                ("MACRO_SOCIAL","HIT",345)]]
        c=dict(candidate(),discovery_source="DEX")
        x=ml.health({A:c,B:c},feeds,NOW,NOW-60)
        self.assertEqual(x[A]["signals"]["TOKEN_X"]["status"],"DISABLED")
        self.assertIsNone(x[A]["signals"]["TOKEN_X"]["score"])
        self.assertTrue(x[A]["signals"]["BIRDEYE"]["retirement_drift"])
        self.assertEqual(x[A]["signals"]["MACRO_SOCIAL"]["status"],"STALE")
        self.assertEqual(x[B]["signals"]["LOCAL_WHALE"]["status"],"MISSING")
        self.assertTrue(x[A]["signals"]["LOCAL_WHALE"]["consistent"])
        self.assertEqual(x[A]["signals"]["LOCAL_WHALE"]["feed_to_decision_s"],5)

    def test_paired_week_and_prior_incomplete_results(self):
        self.db.execute("INSERT INTO frames VALUES(?,?,?)",(STAMP,"{}",pe.encode(pe.veto_initial())))
        ml.choice(self.db,window(),STAMP,A,B,{A:candidate(),B:candidate(B)})
        self.assertEqual(pe.metrics(self.db)["matched_by_week"],{})
        self.assertIsNone(pe.metrics(self.db)["settled_return_pct"]["filtered"])
        pe.follow(self.db,window(NOW+3600),{},False)
        row,=pe.metrics(self.db)["matched_by_week"].values()
        self.assertEqual(row["pairs"],1)
        self.assertEqual(row["same_token"],0)
        self.assertLess(row["quant_usd"],0)

    def test_enroll_new_cycle_duplicate_slot_drift(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            control=root/"data/paper_research"/pe.FIRST
            control.mkdir(parents=True)
            path=control/"study.sqlite3"
            audit=dict(mode="PAPER_ONLY",implementation_sha256=pe.POLICY["parent_impl"],
                       policy_sha256=pe.POLICY["parent_policy"],lab_sha256=pe.POLICY["lab"],
                       state={"models":{pe.FIRST:dict(position=None)}},eligibility=[])
            with sqlite3.connect(path) as src:
                src.executescript("CREATE TABLE cycles(id,stamp,audit);CREATE TABLE events(id INTEGER PRIMARY KEY,cycle,stream,payload);")
                src.execute("INSERT INTO cycles VALUES(?,?,?)",("first",pe.utc(NOW-10),pe.encode(audit)))
            src.close()
            dest=root/"evidence.sqlite3"
            slot=NOW//60
            self.assertEqual(pe.observe(root,dest,window(),slot)["status"],"ENROLLED")
            audit["eligibility"]=[dict(first_detection=True,mint=A,eligible=False,source_stamp=pe.utc(NOW+20))]
            with sqlite3.connect(path) as src:
                src.execute("INSERT INTO cycles VALUES(?,?,?)",("second",pe.utc(NOW+50),pe.encode(audit)))
                src.execute("INSERT INTO events(cycle,stream,payload) VALUES(?,?,?)",
                            ("second","candidate_observations.csv",pe.encode(dict(candidate(),discovery_source="DEX"))))
            src.close()
            before=path.read_bytes()
            with patch.object(ml,"controls",return_value="NO_ENTRY"):
                w=window(NOW+60)
                self.assertEqual(pe.observe(root,dest,w,slot+1)["frames"],1)
                self.assertEqual(w.attempts,1)
                self.assertEqual(pe.observe(root,dest,w,slot+1)["status"],"RESERVED")
                self.assertEqual(w.attempts,1)
                with sqlite3.connect(dest) as db:
                    db.execute("UPDATE enrollment SET version='changed'")
                db.close()
                with self.assertRaises(ValueError):
                    pe.observe(root,dest,window(NOW+120),slot+2)
            self.assertEqual(before,path.read_bytes())

    def test_quote_with_slow_response_excluded(self):
        ticks=iter([NOW,NOW,NOW+6,NOW+6])
        w=window()
        w.clock=lambda:next(ticks)
        self.assertEqual(w.ask("buy",A,SIZE,NOW)["status"],"EXPIRED")

    def test_absent_market_data_does_not_revive_candidate(self):
        self.assertFalse(ml.eligible(dict(candidate(),price_usd="")))
        self.assertFalse(ml.eligible(dict(candidate(),data_quality_flags="STALE")))
        self.assertFalse(ml.eligible(dict(candidate(),state="STRONG")))

    def test_untimely_entries_and_past_winners_excluded(self):
        w=window(NOW+91)
        self.assertEqual(ml.choice(self.db,w,STAMP,A,A,{A:candidate()})["status"],"MISSED_DECISION_WINDOW")
        self.assertEqual(w.attempts,0)
        self.assertFalse(self.db.execute("SELECT 1 FROM lots").fetchone())

    def test_reservation_does_not_reuse_unpriced_cash(self):
        for minute in range(9):
            now=NOW+minute*60
            result=ml.choice(self.db,window(now),pe.utc(now),A,A,{A:candidate()})
            self.assertEqual(result["status"],"PAIRED")
        self.assertEqual(ml.choice(self.db,window(NOW+600),pe.utc(NOW+600),A,A,{A:candidate()})["status"],
                         "INSUFFICIENT_RESERVE")
