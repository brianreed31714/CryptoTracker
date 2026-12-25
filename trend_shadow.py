"""Read-only EMA shadow study. Run separately from the paper engine."""
import argparse
import csv
import json
import math
import sqlite3
from collections import defaultdict, deque
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def stamp(value):
    dt = datetime.fromisoformat(value)
    # Naive lab timestamps share one local wall clock. Do not use host TZ.
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


def number(value):
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("Non-finite input")
    return x


class Trend:
    def __init__(self, minutes):
        self.seconds = minutes * 60
        self.bucket = self.price = self.spread = None
        self.ema = []
        self.count = 0
        self.last_sample = None
        self.signs = deque(maxlen=10)
        self.metrics = None

    def observe(self, when, price=None):
        bucket = int(when // self.seconds)
        if self.last_sample is not None and bucket - self.last_sample > MAX_GAP:
            self.__init__(self.seconds // 60)
        if self.bucket is not None and bucket > self.bucket:
            self.close()
            self.bucket = None
        if price is not None and price > 0:
            self.bucket, self.price = bucket, price
            self.last_sample = bucket
        return self.metrics

    def close(self):
        old = self.ema or [self.price] * 3
        self.ema = [v + 2 * (self.price - v) / (n + 1)
                    for v, n in zip(old, PERIODS)]
        fast, slow, long = self.ema
        spread = 100 * (fast / slow - 1)
        self.signs.append(int(fast > slow))
        self.count += 1
        if self.count >= PERIODS[-1]:
            self.metrics = dict(fast=fast, slow=slow, long=long,
                                direction=int(fast > slow) - int(fast < slow),
                                spread_pct=spread, expansion_pp=spread - self.spread,
                                persistence=sum(self.signs) / len(self.signs))
        self.spread = spread


def verdict(trends):
    if any(t is None for t in trends):
        return "UNKNOWN"
    return "KEEP" if all(t["direction"] > 0 for t in trends) else "SKIP"


def summarize(trades):
    result = {}
    for group in ("ALL", "KEEP", "SKIP", "UNKNOWN", "FILTERED"):
        values = [p for label, p in trades if group in ("ALL", label)
                  or (group == "FILTERED" and label != "SKIP")]
        equity = peak = drawdown = 0
        for p in values:
            equity += p
            peak = max(peak, equity)
            drawdown = max(drawdown, peak - equity)
        wins = sum(p > 0 for p in values)
        result[group] = dict(count=len(values), wins=wins, losses=sum(p < 0 for p in values),
                             win_rate=wins / len(values) if values else None,
                             pnl_usd=equity, closed_drawdown_usd=drawdown)
    return result


def replay(events, output):
    books = {}
    outcomes = defaultdict(list)
    counts = defaultdict(int)
    for when, asset, price, model, action, key, pnl in events:
        if asset not in books:
            books[asset] = [Trend(m) for m in MINUTES]
        trends = [t.observe(when, price) for t in books[asset]]
        if not action:
            continue
        label = verdict(trends)
        counts[action + "/" + label] += 1
        if pnl is not None:
            closed, amount = pnl
            outcomes[model].append((closed, label, amount))
        print(json.dumps(dict(time=when, asset=asset, model=model, action=action,
                              reference=key, primary=trends[0], confirmation=trends[1],
                              entry_filter=label, outcome=pnl), allow_nan=False), file=output)
    return dict(minutes=MINUTES, periods=PERIODS, coverage=dict(counts),
                closed={model: summarize([(label, p) for _, label, p in sorted(rows)])
                        for model, rows in outcomes.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path, help="New private directory")
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    with (args.output / "events.jsonl").open("x", encoding="utf8") as output:
        report = replay(read_events(args.source), output)
    with (args.output / "summary.json").open("x", encoding="utf8") as out:
        json.dump(report, out, indent=2, allow_nan=False)
    print(json.dumps(report, indent=2))


PERIODS = (5, 13, 34)
MINUTES = (1, 5)
MAX_GAP = 3


def rows(root, name):
    with (root / name).open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def read_events(root):
    # Disk-backed sort prevents a late CSV append from introducing lookahead.
    with closing(sqlite3.connect("")) as db:
        db.execute("CREATE TABLE events(t, asset, price, model, action, ref, closed, pnl)")
        for name in ("candidate_observations.csv", "model_decisions.csv", "paper_trades.csv"):
            for i, row in enumerate(rows(root, name), 2):
                asset = row["token_address"]
                if not asset:
                    continue
                action = row.get("action", "")
                t = stamp(row["timestamp"])
                price = closed = amount = None
                if name == "candidate_observations.csv":
                    price = number(row["price_usd"] or 0)
                    action = ""
                elif name == "paper_trades.csv" and action == "SELL":
                    # Staged runner's final SELL includes earlier partial P&L.
                    closed, amount = t, number(row["realized_pnl_usd"])
                    action = "CLOSED_ENTRY"
                    if not row["entry_time"]:
                        action, asset = "UNMATCHED", "unknown:" + asset
                    else:
                        t = stamp(row["entry_time"])
                        if t > closed:
                            raise ValueError("Exit precedes entry")
                db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?,?)",
                           (t, asset, price, row.get("model"), action, f"{name}:{i}", closed, amount))
        for t, asset, price, model, action, ref, closed, amount in db.execute(
                "SELECT * FROM events ORDER BY t, rowid"):
            yield t, asset, price, model, action, ref, None if closed is None else (closed, amount)


if __name__ == "__main__":
    main()
