"""Offline synthetic cases only."""
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import Mock, patch

from research import paper_position_watch as watch

MINT = "So11111111111111111111111111111111111111112"
BASE = 1800000000


def held(name="balanced_ev", units=99, fraction=1.0, cost=1.50):
    pos = dict(entry_time=watch.utc(BASE-180), token_address=MINT, entry_token_raw=units, size_usdc=cost,
               remaining_fraction=fraction, staged_realized_pnl=0)
    return watch.holding(name, dict(starting_equity=15, realized_pnl=0, position=pos),
                         -5, 180, watch.utc(BASE-30), BASE)


def sample():
    return dict(inputMint=MINT, outputMint=watch.USDC_MINT, inAmount="99",
                outAmount="900000", otherAmountThreshold="890000", router="metis",
                swapMode="ExactIn", inUsdValue=1.5, feeBps=2)


class Append(unittest.TestCase):
    def test_preserve_history_on_append_and_evolution(self):
        from paper_research_lab_v11_10 import _append_csv
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.csv"
            _append_csv(p,{"id":1,"text":"quoted, field"})
            before=p.read_bytes()
            with patch.object(csv.DictReader,"__next__",side_effect=AssertionError("scanned rows")):
                _append_csv(p,{"text":"second","id":2})
            self.assertTrue(p.read_bytes().startswith(before))
            _append_csv(p,{"id":3,"new":1})
            with p.open(newline="") as stream:
                self.assertEqual(list(csv.reader(stream)),[["id","text","new"],["1","quoted, field",""],
                                                          ["2","second",""],["3","","1"]])

    def test_invalid_prior_header_preserves_original(self):
        from paper_research_lab_v11_10 import _append_csv
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.csv"
            p.write_bytes(b"id,id\nold,old\n")
            before=p.read_bytes()
            with self.assertRaises(ValueError):
                _append_csv(p,{"id":1,"new":2})
            self.assertEqual(p.read_bytes(),before)


class Watch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root/"watch.sqlite3"
        self.now = BASE
        self.source = {"balanced_ev":held()}
        self.fetch = Mock(return_value=watch.quote(MINT,99,lambda *_:sample()))

    def rows(self,table):
        with closing(sqlite3.connect(self.db)) as db:
            return [json.loads(x[0]) for x in db.execute("SELECT payload FROM "+table+" ORDER BY slot")]

    def tick(self, advance=0, read=None):
        self.now += advance
        return watch.observe(self.root,self.db,clock=lambda:self.now,sleep=self.advance,
                             read=read or (lambda *_:(self.source,{},dict.fromkeys(self.source,"host"))),
                             fetch=self.fetch)

    def advance(self,x):
        self.now += x

    def test_read_actual_registered_specs(self):
        limits=watch.specs(Path(__file__).resolve().parent)
        self.assertEqual(len(limits),16)
        self.assertEqual(limits[watch.FIRST],(-6,3600))

    def test_provider_is_keyless_read_only_and_amount_bound(self):
        get=Mock(return_value=sample())
        row=watch.quote(MINT,99,get)
        get.assert_called_once_with({"inputMint":MINT,"outputMint":watch.USDC_MINT,"amount":"99"},
                                    {"Accept":"application/json"},4)
        self.assertAlmostEqual(row["divergence_pct"],-40)
        self.assertEqual(row["floor_usdc"],.89)
        for change in (dict(transaction="tx"),dict(taker="wallet"),dict(inputMint="wrong"),
                       dict(outputMint=MINT),dict(inAmount="98"),dict(otherAmountThreshold=None),
                       dict(otherAmountThreshold="1900000"),dict(swapMode="ExactOut"),dict(router=None),
                       dict(outAmount="nan"),dict(errorCode=42)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                watch.quote(MINT,99,lambda *_:dict(sample(),**change))

    def test_odd_partial_and_prevent_invalid_state(self):
        self.assertEqual(held("staged_runner",99,.5)["units"],49)
        self.assertEqual(held("staged_runner",99,.5)["cost"],.75)
        with self.assertRaises(ValueError):held("balanced_ev",99,.5)
        with self.assertRaises(ValueError):held(units=0)
        with self.assertRaises(ValueError):held(cost=16)

    def test_shared_quotes_duplicate_restart_and_collapse(self):
        self.source["flow_breakout"]=held("flow_breakout")
        result=self.tick()
        self.assertEqual(result["requests"],1)
        self.assertEqual(self.tick(1)["status"],"ALREADY_RESERVED")
        self.assertEqual(self.fetch.call_count,1)
        self.assertEqual(len(self.rows("samples")),2)
        for row in self.rows("samples"):
            self.assertTrue(row["quote_stop_crossed"])
            self.assertTrue(row["deadline_due"])
            self.assertEqual(row["trigger_time"],watch.utc(BASE))
        self.fetch.return_value=dict(value_usdc=1.55)
        self.tick(180)
        self.assertTrue(self.rows("samples")[-1]["gap_over_limit"])
        self.assertFalse(self.rows("samples")[-1]["quote_stop_crossed"])
        self.assertFalse(self.rows("exits"))

    def test_late_and_failed_quotes_cannot_be_counted(self):
        self.fetch.side_effect=OSError("offline")
        self.tick()
        self.fetch.side_effect=lambda *_:(self.advance(6),dict(value_usdc=3))[1]
        self.tick(60)
        rows=self.rows("samples")
        self.assertEqual([x["status"] for x in rows],["QUOTE_UNAVAILABLE","STALE_QUOTE"])
        self.assertFalse(any("value_usdc" in x for x in rows))

    def test_mid_observation_change_is_discarded(self):
        read=Mock(side_effect=[(self.source,{},{}),({"balanced_ev":held(units=98)},{},{})])
        self.tick(read=read)
        self.assertEqual(self.rows("samples")[0]["status"],"INVENTORY_CHANGED")
        self.assertNotIn("value_usdc", self.rows("samples")[0])

    def test_missing_quote_after_stale_source(self):
        result=self.tick(read=lambda *_:(self.source,{"balanced_ev":"STALE_SOURCE"},{}))
        self.assertEqual(result["status"],"PARTIAL")
        self.fetch.assert_not_called()

    def test_bound_and_rotate(self):
        self.source={str(i):held(str(i),i+1) for i in range(9)}
        self.assertEqual(self.tick()["requests"],watch.CAP)
        self.tick(61)
        self.assertEqual(set(x.args[1] for x in self.fetch.call_args_list),set(range(1,10)))

    def test_late_fallback_settlement_is_separate_and_unique(self):
        pos=self.source["balanced_ev"]
        self.tick()
        self.source.clear()
        self.assertTrue(self.tick(60)["unmatched_exits"])
        directory=self.root/"data/paper_research"
        directory.mkdir(parents=True)
        with (directory/"paper_trades.csv").open("w",newline="") as f:
            row=dict(model="balanced_ev",token_address=MINT,action="SELL",entry_time=pos["entered"],
                     timestamp=watch.utc(BASE+55),reason="STOP",realized_pnl_usd="-.11",
                     exit_quote_status="MARK_FALLBACK",exit_value_usdc="")
            writer=csv.DictWriter(f,fieldnames=list(row))
            writer.writeheader()
            writer.writerow(row)
        self.tick(60)
        self.tick(60)
        self.assertEqual(len(self.rows("exits")),1)
        self.assertEqual(self.rows("exits")[0]["status"],"UNVERIFIED_FALLBACK")
        self.assertIsNone(self.rows("exits")[0]["proceeds"])

    def test_ambiguous_wall_time_denied(self):
        with self.assertRaises(ValueError):watch.epoch("2026-11-01T01:30:00")

    def test_empty_book_reads_do_not_contact_provider(self):
        self.source.clear()
        self.assertEqual(self.tick()["requests"],0)
        self.fetch.assert_not_called()
