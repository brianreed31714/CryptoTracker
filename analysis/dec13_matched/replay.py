"""Offline paper-only sensitivity audit. Run with Python 3.11+."""
import csv
import hashlib
import io
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

SHA = "10a6ebabfdabb967c30d99cfac1472f13e47555571538c97b7e38c2ed7c5c219"
PRIORITY = {"regime_filtered", "whale_luna", "early_breakout"}


def load_rows(data):
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Frozen CSV mismatch")
    rows = list(csv.DictReader(io.StringIO(data.decode("ascii"))))
    for r in rows:
        r["pnl_usd"] = Decimal(r["pnl_usd"])
    return rows


def report(rows):
    flows = defaultdict(Decimal)
    profit = loss = Decimal(0)
    for r in rows:
        value = r["pnl_usd"]
        flows[int(r["exit_order"])] += value
        profit += max(value, 0)
        loss += max(-value, 0)
    peak = balance = Decimal(15)
    dd = Decimal(0)
    for order in sorted(flows):
        balance += flows[order]
        peak = max(peak, balance)
        dd = max(dd, 1 - balance / peak)
    return (len(rows), profit - loss, round(profit / loss, 4) if loss else None,
            round(dd * 100, 3) if rows else None)


def stress(rows):
    days = sorted({r["entry_date"] for r in rows})
    mints = sorted({r["mint_id"] for r in rows})

    def net(day=None, mint=None):
        return sum(r["pnl_usd"] for r in rows
                   if r["entry_date"] != day and r["mint_id"] != mint)

    best = min(mints, key=lambda mint: net(mint=mint))
    pairs = [net(d, m) for d in days for m in mints]
    return (best, net(mint=best), min(map(net, days)), min(pairs), max(pairs),
            sum(n > 0 for n in pairs), len(pairs))


def main(data):
    rows = load_rows(data)
    print("book sample count pnl_usd PF max_realized_DD_pct")
    for book in sorted({r["book"] for r in rows} | {"novelty_probe"}):
        full = [r for r in rows if r["book"] == book]
        for label, sub in [("full", full), ("published", [r for r in full if r["published"] == "1"])]:
            print(book, label, *report(sub))
            if book in PRIORITY:
                print("stress", book, label, *stress(sub))
    missing = Counter((r["exit_date"], r["book"]) for r in rows if r["published"] == "0")
    for (day, book), count in sorted(missing.items()):
        print("missing", day, book, count)


if __name__ == "__main__":
    main(Path(__file__).with_name("sales.csv").read_bytes())
