"""Compare a private paper ledger to the fixed December 9 projection, read only."""
import csv
import hashlib
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from replay import load_rows

HERE = Path(__file__).resolve().parent
END = "2026-12-09"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, strict=True):
            if row["timestamp"][:10] <= END:
                yield row


def sale(row):
    return (row["model"], row["timestamp"], row["entry_time"], row["token_address"],
            Decimal(row["realized_pnl_usd"]))


def entry(row):
    return row["model"], row["timestamp"], row["token_address"]


def check(sales, buys, enters, published, frozen):
    closed = Counter((book, start, mint) for book, _, start, mint, _ in sales)
    if (closed - buys or buys != enters or len(closed) != 4546
            or buys.total() != 4550 or len(buys) != 4550):
        raise ValueError("entry or closing membership mismatch")
    if published - Counter(sales) or len(published) != 3798 or published.total() != 3798:
        raise ValueError("published membership mismatch")
    stamps = sorted({t for _, stop, start, _, _ in sales for t in (start, stop)})
    order = {t: i for i, t in enumerate(stamps)}
    tokens = sorted({s[3] for s in sales}, key=lambda v: hashlib.sha256(v.encode()).digest())
    ids = {token: i for i, token in enumerate(tokens)}
    actual = Counter((book, stop[:10], order[stop], start[:10], order[start], ids[mint],
                      pnl, int((book, stop, start, mint, pnl) in published))
                     for book, stop, start, mint, pnl in sales)
    expected = Counter((r["book"], r["exit_date"], int(r["exit_order"]), r["entry_date"],
                        int(r["entry_order"]), int(r["mint_id"]), r["pnl_usd"],
                        int(r["published"])) for r in frozen)
    if actual != expected:
        raise ValueError("frozen sale projection mismatch")


def verify(source):
    frozen = load_rows((HERE / "sales.csv").read_bytes())
    trades = list(rows(source / "paper_trades.csv"))
    sales = [sale(r) for r in trades if r["action"] == "SELL"]
    buys = Counter(entry(r) for r in trades if r["action"] == "BUY")
    enters = Counter(entry(r) for r in rows(source / "model_decisions.csv") if r["action"] == "ENTER")
    daily = HERE.parents[1] / "published/daily"
    public = Counter(sale(r) for path in daily.glob("*/raw/paper_trades.csv")
                     if path.parent.parent.name <= END for r in rows(path) if r["action"] == "SELL")
    check(sales, buys, enters, public, frozen)
    print("Matched 4550 entries, 4546 terminal sales and 3798 published sales")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Supply the private paper_research directory")
    try:
        verify(Path(sys.argv[1]))
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, csv.Error):
        sys.exit("Source verification failed. Check private inputs and the frozen projection.")
