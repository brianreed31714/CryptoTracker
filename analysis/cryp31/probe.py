"""CRYP-31. Isolated forward comparison with prior news."""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import runpy
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import signals
LAB = signals.ROOT.parent / "cryp30-src/paper_research_lab_v11_10.py"
BASE = "novelty_probe"
NEW = "dynamic_novelty_news_v2"
# A private module namespace prevents the paper lab from writing its normal files.
lab = runpy.run_path(str(LAB))["_model_score"].__globals__
SPEC = lab["MODEL_SPECS"][BASE]
STATIC = set(",".join(lab["_DEFAULT_NOVELTY_" + category + "_TERMS"]
                      for category in ("TREND", "SHOCK", "MEME")).split(","))
IGNORE = STATIC | set("coin token solana sol meme official the and for with real just buy pumpfun unknown none".split())
original = lab["_name_novelty"]


def novelty(c):
    fields = original(c)
    fields["name_novelty_score"] = min(100, fields["name_novelty_score"] + c.get("_bonus", 0))
    return fields


lab["_name_novelty"] = novelty


def terms(row):
    raw = row["name"][:160] + " " + row["symbol"][:40]
    raw = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw)
    return set(re.findall(r"\b[a-z]{3,20}\b", raw.lower().replace("_", " "))) - IGNORE


def emerging(rows, now):
    """Count each address once at first appearance within the preceding day."""
    seen = {}
    for r in rows:
        stamp = datetime.fromisoformat(r["timestamp"])
        token = r["token_address"]
        if token and now - timedelta(days=1) <= stamp < now:
            if token not in seen or stamp < seen[token][0]:
                seen[token] = stamp, terms(r)
    recent, older = defaultdict(set), defaultdict(set)
    for token, (stamp, words) in seen.items():
        bucket = recent if stamp >= now - timedelta(hours=2) else older
        for word in words:
            bucket[word].add(token)
    # At least 3x the previous 22-hour rate, counting other addresses only.
    return {k: (v, len(older[k])) for k, v in recent.items() if len(v) >= 3}


def candidate(r, trends, news=None):
    token = r["token_address"]
    hits = {}
    for word in sorted(terms(r) & trends.keys()):
        addresses, old = trends[word]
        n = len(addresses - {token})
        if n >= 3 and 11*n >= 3*old:
            hits[word] = [n, old]
    c = dict(r, momentum_state=r["state"], quant_score_raw=r["quant"],
             score_delta=r["delta"], volume_acceleration=r["volume_accel"],
             buy_sell_ratio_5m=r["buy_sell"], buys_5m=r["tx5"], sells_5m=0)
    for key in ("quant", "delta", "volume_accel", "buy_sell", "tx5", "liquidity",
                "price_usd", "price_5m", "price_1h", "score_novelty_probe", "name_novelty_score"):
        if not math.isfinite(float(r[key])):
            raise ValueError("invalid numeric input")
    regime = {"name": r["regime"]}
    score = lab["_model_score"]
    if (abs(score(c, SPEC, regime) - float(r["score_novelty_probe"])) > 0.000001
            or original(c)["name_novelty_score"] != float(r["name_novelty_score"])):
        raise ValueError("control drift")
    signal = signals.score(r, news) if news is not None else {"bonus":0}
    c["_bonus"] = min(36, 18*len(hits) + signal["bonus"])
    value = score(c, SPEC, regime)
    safe, reasons = lab["_model_safety_pass"](BASE, c, SPEC, regime, value)
    return c, dict(token=token, hits=hits, news=signal, score=value, static=float(r["score_novelty_probe"]),
                   novelty=novelty(c)["name_novelty_score"], eligible=safe, reasons=reasons)


def step(book, now, rows, trends, fills, model=NEW):
    events, audit, by_token = [], [], {}
    news = signals.read(now.timestamp()) if model == NEW else None
    for row in rows:
        c, detail = candidate(row, trends, news)
        token = detail["token"]
        if not token or token in by_token:
            raise ValueError("ambiguous token")
        by_token[token] = c
        audit.append(detail)
    lab["_append_csv"] = lambda path, row: events.append(row)
    lab["_manage_position"](model, book, SPEC, by_token, None, None, now)
    if not book.get("position"):
        pick = max((a for a in audit if a["eligible"]), key=lambda a: a["score"], default=None)
        if not pick:
            events.append(dict(action="PASS", reason="no_eligible_candidate" if rows else "missing_snapshot"))
        else:
            token = pick["token"]
            c = by_token[token]
            # Require actual same-cycle paper BUY evidence at this size, never a later quote.
            quotes = [float(f["roundtrip_preflight_pct"]) for f in fills
                      if f["action"] == "BUY" and f["token_address"] == token
                      and f["timestamp"] == now.isoformat() and float(f["size_usdc"]) == .75
                      and float(f["entry_price"]) == float(c["price_usd"])]
            if not quotes or not all(SPEC.roundtrip_floor <= q <= 100 for q in quotes):
                events.append(dict(action="PASS", reason="no_matching_quote", token=token))
            else:
                pos = dict(symbol=c["symbol"], name=c["name"], token_address=token,
                           entry_time=now.isoformat(), entry_price=float(c["price_usd"]),
                           size_usdc=.75, score=pick["score"], roundtrip_pct=min(quotes),
                           name_novelty_score=pick["novelty"], regime=c["regime"],
                           peak_return_pct=0, decay_confirmations=0)
                book["position"] = pos
                events.append(dict(action="BUY", **pos))
    return dict(events=events, scores=audit, book=book, capped=len(rows) >= 25,
                news_window={k:news[k] for k in ("at","active","last","trends")} if news else None)


def tail(path, cutoff):
    # Bounded snapshots. Discard an unfinished final record and verify coverage.
    with path.open("rb") as f:
        header = f.readline()
        start = max(f.tell(), path.stat().st_size - 5_000_000)
        f.seek(start)
        if start > len(header):
            f.readline()
        data = f.read()
    rows = csv.DictReader(io.StringIO((header + data[:data.rfind(b"\n")+1]).decode("utf-8-sig")))
    first = True
    for r in rows:
        if first and start > len(header) and r["timestamp"] > cutoff:
            raise ValueError("source window too short")
        first = False
        if r["timestamp"] >= cutoff:
            if None in r or None in r.values():
                raise ValueError("partial row")
            yield r


def collect(root, db, start):
    db.execute("CREATE TABLE IF NOT EXISTS pairs(t TEXT PRIMARY KEY, evidence TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS config(start TEXT, version TEXT)")
    version = hashlib.sha256(LAB.read_bytes() + Path(__file__).read_bytes()
                             + (signals.ROOT/"signals.py").read_bytes()
                             + (signals.ROOT/"feeds.py").read_bytes()).hexdigest()
    cfg = db.execute("SELECT * FROM config").fetchone()
    if cfg is None:
        db.execute("INSERT INTO config VALUES (?,?)", (start, version))
    elif cfg != (start, version):
        raise ValueError("new study required")
    last = db.execute("SELECT t,evidence FROM pairs ORDER BY t DESC LIMIT 1").fetchone()
    book = json.loads(last[1])["book"] if last else dict(starting_equity=15, peak_equity=15, realized_pnl=0)
    matched = json.loads(last[1])["matched"]["book"] if last else dict(book)
    after = last[0] if last else start
    eq = [r for r in tail(root/"model_equity.csv", after) if r["model"] == BASE and r["timestamp"] > after]
    if len(eq) < 2:
        return
    cutoff = (datetime.fromisoformat(after) - timedelta(days=1)).isoformat()
    observations = list(tail(root/"candidate_observations.csv", cutoff))
    fills = list(tail(root/"paper_trades.csv", after))
    decisions = list(tail(root/"model_decisions.csv", after))
    for control, following in zip(eq, eq[1:]):
        t, end = control["timestamp"], following["timestamp"]
        now = datetime.fromisoformat(t)
        if end <= t or datetime.fromisoformat(end) > datetime.now():
            raise ValueError("nonmonotonic control clock")
        rows = [r for r in observations if t <= r["timestamp"] < end]
        trades = [f for f in fills if f["timestamp"] == t]
        result = step(book, now, rows, emerging(observations, now), trades)
        result["matched"] = step(matched, now, rows, {}, trades, "matched_static")
        result.update(control=control, control_trades=[f for f in trades if f["model"] == BASE],
                      control_decisions=[d for d in decisions if d["timestamp"] == t and d["model"] == BASE],
                      observed=datetime.now().isoformat(), interval_seconds=(datetime.fromisoformat(end)-now).total_seconds())
        db.execute("INSERT INTO pairs VALUES (?,?)", (t, json.dumps(result, allow_nan=False)))
        print(t, len(rows), [e["action"] for e in result["events"]], flush=True)
