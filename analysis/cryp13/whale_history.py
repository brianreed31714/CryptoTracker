"""Offline checks of the scanner's last same-mint observation within a day."""
import ast
import csv
import io
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
from math import isfinite
from pathlib import Path

from analysis.cryp13.cycle_inputs import measures
from analysis.cryp13.fixture_evidence import require
from analysis.cryp13.scan_evidence import _key

ROOT = Path(__file__).resolve().parents[2]
SCANNER = "053c147cc82596e3a462486831b4ceb2c2f0e088ff40d48e5f98df39e4dbf44c"
PRODUCER = "3311360f65197c6d81c129786d5a09be29515ed4da31ded1e49ef4de9111feff"
FIELDS = ("price_5m","price_1h","volume_5m","volume_1h","buys_5m","sells_5m",
          "price_usd","liquidity","momentum_score","volume_acceleration","buy_sell_ratio_5m")
DELTA = ("elapsed_minutes","score_delta","price_delta_pct","volume_delta_pct","liquidity_delta_pct")
# Exact SNAPSHOT_FIELDS order of the pinned producer, including unused columns.
HEADER = ("timestamp symbol name token_address pair_address dex price_usd market_cap liquidity "
          "volume_5m volume_1h volume_6h volume_24h price_5m price_1h price_6h price_24h "
          "buys_5m sells_5m buys_1h sells_1h buy_sell_ratio_5m buy_sell_ratio_1h "
          "volume_acceleration momentum_score").split() + [*DELTA,"momentum_state","pair_url"]


def _number(text):
    value = float(text)
    require(isfinite(value))
    require(text==str(value) or (value.is_integer() and text==str(int(value))))
    return value


def replay_snapshot(raw, receipt):
    """Check a complete pre-scan byte range against a separately supplied receipt.

    A valid prefix can be missing the last row of any mint. Never recover by
    accepting a shorter range, ignoring a malformed row or rebuilding a receipt.
    Receipt custody and observation freshness remain outside this offline check.
    """
    try:
        require(type(raw) is bytes and type(receipt) is dict)
        require(set(receipt)=={"day","size","rows","sha256"})
        require(type(receipt["size"]) is int and receipt["size"]==len(raw))
        require(type(receipt["rows"]) is int and receipt["rows"]>0)
        require(sha256(raw).hexdigest()==receipt["sha256"])
        require(raw.endswith(b"\r\n") and b"\x00" not in raw)
        records = csv.reader(io.StringIO(raw.decode("utf-8"),newline=""),strict=True)
        require(next(records,None)==HEADER)
        # Round-trip the producer dialect, including quoted multiline names.
        canonical = io.StringIO(newline="")
        writer = csv.writer(canonical)
        writer.writerow(HEADER)
        rows = []
        for fields in records:
            require(len(fields)==len(HEADER) and len(rows)<receipt["rows"])
            writer.writerow(fields)
            record = dict(zip(HEADER,fields))
            row = {key:record[key] for key in ("timestamp","token_address","pair_address","momentum_state")}
            row.update({key:_number(record[key]) for key in (*FIELDS,*DELTA)})
            rows.append(row)
        require(len(rows)==receipt["rows"] and canonical.getvalue().encode("utf-8")==raw)
        last,latest = replay(rows)
        require(last.date().isoformat()==receipt["day"])
        return last,latest
    except (ArithmeticError,KeyError,TypeError,ValueError,OSError,csv.Error):
        raise ValueError("Unverified snapshot prefix") from None


def _helpers(name,pin,names):
    # Never import the trader or run module initialization. Only the reviewed
    # arithmetic functions in these exact files are allowed.
    raw = (ROOT/name).read_bytes().replace(b"\r\n",b"\n")
    require(sha256(raw).hexdigest()==pin)
    nodes = [n for n in ast.parse(raw).body if isinstance(n,ast.FunctionDef) and n.name in names]
    require(len(nodes)==len(names) and {n.name for n in nodes}==set(names))
    namespace = dict(datetime=datetime)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),name,"exec"),namespace)
    return namespace


@lru_cache(maxsize=1)
def _arithmetic():
    scanner = _helpers("market_scanner_2.py",SCANNER,
                       ("safe_number","calculate_metrics","calculate_score"))
    producer = _helpers("auto_trader_with_alerts_v11_10_research_fairness.py",PRODUCER,
                        ("safe_number","pct_change","calculate_cross_scan","classify_state"))
    return (scanner["calculate_metrics"],scanner["calculate_score"],
            producer["calculate_cross_scan"],producer["classify_state"])


def _time(row):
    t = datetime.fromisoformat(row["timestamp"])
    require(t.tzinfo is None and t.isoformat()==row["timestamp"])
    return t


def _check(row,previous):
    metrics,score,cross,classify = _arithmetic()
    measures(row,FIELDS)
    require(row["price_usd"]>0 and row["liquidity"]>0)
    require(row["volume_5m"]>=0 and row["volume_1h"]>0)
    for k in ("buys_5m","sells_5m"):
        require(row[k]>=0 and row[k]==int(row[k]))
    inputs = metrics(dict(priceChange=dict(m5=row["price_5m"],h1=row["price_1h"]),
                          volume=dict(m5=row["volume_5m"],h1=row["volume_1h"]),
                          txns=dict(m5=dict(buys=row["buys_5m"],sells=row["sells_5m"]))))
    # The scanner scores unrounded inputs, then rounds the projected features.
    require(score(inputs)==row["momentum_score"])
    if "quant_score_raw" in row:
        measures(row,("quant_score_raw",))
        require(row["quant_score_raw"]==row["momentum_score"])
    for field in ("volume_acceleration","buy_sell_ratio_5m"):
        require(round(inputs[field],4)==row[field])
    delta = cross(row,previous)
    measures(row,delta)
    require(all(row[k]==v for k,v in delta.items()))
    require(classify(row)==row["momentum_state"])


def replay(rows):
    """Validate a typed, ordered snapshot prefix. Never infer a missing prior.

    Local timestamps establish only file order, not UTC or live freshness.
    The caller binds the prefix to a synthetic roster, not a running producer.
    """
    require(type(rows) is list)
    last = None
    latest = {}
    pool_mints = {}
    for row in rows:
        stamp = _time(row)
        require(last is None or last.date()==stamp.date() and last<stamp)
        mint,pool = _key(row["token_address"]),_key(row["pair_address"])
        require(mint!=pool and pool_mints.setdefault(pool,mint)==mint)
        previous = latest.get(mint)
        require(previous is None or previous["pair_address"]==pool)
        _check(row,previous)
        latest[mint] = row
        last = stamp
    return last,latest


def non_surge(row,chosen,history):
    """Check an optional independent rejection against a validated prior."""
    last,latest = history
    previous = latest.get(row["token_address"])
    if previous is None:
        return False
    stamp = _time(row)
    require(last.date()==stamp.date() and last<stamp)
    require(previous["pair_address"]==row["pair_address"])
    measures(chosen["volume"],("m5","h1"))
    require(chosen["volume"]["m5"]==row["volume_5m"])
    require(chosen["volume"]["h1"]==row["volume_1h"])
    _check(row,previous)
    return row["momentum_state"]!="SURGING"
