"""Reproduce coverage and compare identical roster dates, keeping sale outcomes fixed."""
import csv
import hashlib
import io
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from replay import load_rows, PRIORITY

ENTER_SHA = "5adec1cc0227a64c0513e994ce882bc42e243047264236ed6607d5c4670aebcd"


def analyze(rows, raw):
    if hashlib.sha256(raw).hexdigest() != "2c61b60692efb3100b48f5ddb05346de63770ed67ba028ef81905c4381eb7723":
        raise ValueError("Cutoff digest mismatch")
    keys = sorted((r["book"], int(r["entry_order"]), int(r["mint_id"])) for r in rows)
    encoded = "".join(f"{b},{t},{m}\n" for b, t, m in keys).encode()
    if len(set(keys)) != 4546 or hashlib.sha256(encoded).hexdigest() != ENTER_SHA:
        raise ValueError("Mismatch with frozen matched ENTER identity digest")
    ends = defaultdict(dict)
    for row in csv.DictReader(io.StringIO(raw.decode("ascii"))):
        day, book = row["date"], row["book"]
        if book in ends[day] or not row["last_ledger_stamp"].startswith(day + "T"):
            raise ValueError("Invalid cutoff")
        ends[day][book] = int(row["inclusive_order"])
    paired = {d for d, roster in ends.items() if PRIORITY <= roster.keys()}
    groups = defaultdict(list)
    for r in rows:
        day, book = r["exit_date"], r["book"]
        rank = int(r["exit_order"])
        if day not in ends:
            label = "absent_date"
        elif book not in ends[day]:
            label = "absent_book"
        elif rank > ends[day][book]:
            label = "late"
        else:
            label = "within"
        if (label == "within") != (r["published"] == "1"):
            raise ValueError("Published membership mismatch")
        groups[label, book].append(r["pnl_usd"])
    print("dates, roster rows, paired dates", len(ends), sum(map(len, ends.values())), len(paired))
    for label in sorted({k[0] for k in groups}):
        values = [x for (kind, _), xs in groups.items() if kind == label for x in xs]
        print(label, len(values), sum(values))
        for book in sorted({b for kind, b in groups if kind == label}):
            vals = groups[label, book]
            print(label, book, len(vals), sum(vals))
    for book in sorted(PRIORITY):
        sample = [r for r in rows if r["book"] == book and r["exit_date"] in paired]
        common = [r for r in sample if int(r["exit_order"]) <=
                  min(ends[r["exit_date"]][b] for b in PRIORITY)]
        print("paired", book, len(common), sum(r["pnl_usd"] for r in common),
              len(sample), sum(r["pnl_usd"] for r in sample))


if __name__ == "__main__":
    root = Path(__file__).parent
    analyze(load_rows((root / "sales.csv").read_bytes()), (root / "cutoffs.csv").read_bytes())
