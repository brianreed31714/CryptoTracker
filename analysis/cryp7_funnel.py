"""Reproduce daily decision denominators from pinned paper evidence."""
import csv
import io
import json
import subprocess
from collections import Counter, defaultdict
from datetime import datetime
from math import isfinite

from analysis.cryp7_followups import BASE
from research.paper_main_books import MAIN_BOOKS


def read(day, name):
    path = f"published/daily/{day}/raw/{name}.csv"
    raw = subprocess.check_output(["git", "show", BASE + ":" + path])
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True))


def bucket(row):
    if row["action"] in ("ENTER", "HOLD"):
        return row["action"]
    if row["action"] != "REJECT":
        raise ValueError("unknown decision")
    first = row["reason"].split(";")[0].split(" ")[0]
    if first not in {"no_eligible_candidate", "roundtrip_below_model_floor",
                     "DEX/Gecko", "Jupiter/market", "round-trip"}:
        raise ValueError("unmapped rejection")
    return first


def reconcile(decisions, equity, trades):
    def key(row):
        return row["timestamp"], row["model"]

    def entries(rows, action):
        result = Counter()
        for r in rows:
            if r["action"] == action:
                if not r["token_address"].strip():
                    raise ValueError("missing mint")
                result[key(r), r["token_address"]] += 1
        return result

    expected = Counter((t, model) for t in {r["timestamp"] for r in equity}
                       for model in MAIN_BOOKS)
    if not expected or Counter(map(key, equity)) != expected or Counter(map(key, decisions)) != expected:
        raise ValueError("missing, extra or repeated model cycle")
    if entries(decisions, "ENTER") != entries(trades, "BUY"):
        raise ValueError("decision and paper entry mismatch")
    counts = defaultdict(Counter)
    for r in decisions:
        counts[r["model"]][bucket(r)] += 1
    return counts


def daily(day):
    decisions, equity, trades, candidates, sources = (
        read(day, name) for name in ("model_decisions", "model_equity", "paper_trades",
                                     "candidate_observations", "discovery_source_log"))
    counts = reconcile(decisions, equity, trades)
    hours = {f"{day}T{h:02d}": Counter() for h in range(24)}
    for name, labels in (("cycles", {r["timestamp"] for r in equity}),
                         ("candidates", [r["timestamp"] for r in candidates]),
                         ("discovery", [r["logged_at"] for r in sources])):
        for stamp in labels:
            datetime.fromisoformat(stamp)
            hours[stamp[:13]][name] += 1
    novelty = Counter()
    for row in candidates:
        score, name = float(row["score_novelty_probe"]), float(row["name_novelty_score"])
        if not isfinite(score) or not isfinite(name):
            raise ValueError("invalid score")
        novelty["score_ge_58"] += int(score >= 58)
        novelty["name_ge_45"] += int(name >= 45)
        novelty["both"] += int(name >= 45 and score >= 58)
    buys = [r for r in trades if r["action"] == "BUY"]
    return dict(models=counts, hours=hours, novelty=novelty,
                entries=len(buys), mint_times=len({(r["token_address"], r["timestamp"]) for r in buys}))


if __name__ == "__main__":
    print(json.dumps({str(day): daily(f"2026-12-{day}") for day in range(10, 15)}, sort_keys=True))
