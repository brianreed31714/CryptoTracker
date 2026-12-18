"""Validate pinned fixture evidence. This cannot establish a trusted producer."""
from hashlib import sha256
from math import isfinite
import json

VOTERS = {"Regime Filtered", "Whale Luna", "Early Breakout"}


def require(condition):
    if not condition:
        raise ValueError("Unverified pilot evidence")


def digest(value):
    return sha256(json.dumps(value, allow_nan=False, sort_keys=True,
                             separators=(",", ":")).encode()).hexdigest()


def validate(bundle, expected, now, ttl):
    """Require independent pins and an explicit time limit. Never permit execution."""
    require(type(now) is int and type(ttl) is int and 0 < ttl <= now)
    require(set(expected) == {"source", "config", "bundle"})
    require(all(type(v) is str and len(v)==64 and all(c in "0123456789abcdef" for c in v)
                for v in expected.values()))
    require(expected["bundle"] == digest(bundle))
    require(bundle["source"] == expected["source"] and bundle["config"] == expected["config"])
    require(bundle["paper_only"] is True and bundle["live_orders_possible"] is False)
    cycle, mint, stamp = bundle["cycle"], bundle["mint"], bundle["stamp"]
    require(all(type(s) is str and s and s == s.strip() for s in (cycle,mint)))
    require(type(stamp) is int and now-ttl <= stamp <= now)
    q, universe, votes = bundle["quote"], bundle["universe"], bundle["votes"]
    require(set(votes)==VOTERS)
    for item in [q,universe,*votes.values()]:
        require(item["cycle"] == cycle and item["mint"] == mint)
        require(type(item["observed"]) is int and now-ttl <= item["observed"] <= stamp)
    require(type(q["id"]) is str and q["id"].strip() and q["executable"] is True)
    require(all(type(q[k]) in (float,int) and isfinite(q[k]) and q[k]>0
                for k in ("bid","ask","fee","size")))
    require(q["bid"] <= q["ask"] and q["fee"] < 1)
    require(all(type(universe[k]) is int for k in ("eligible","positive","missing")))
    require(universe["missing"] == 0 and universe["eligible"] > 0
            and 0 <= universe["positive"] <= universe["eligible"])
    for key,vote in votes.items():
        require(vote["name"] == key and type(vote["eligible"]) is bool
                and vote["stage"] == "before_allocation" and vote["quote_id"]==q["id"])
    return dict(breadth_pct=100*universe["positive"]/universe["eligible"],
                votes=sum(v["eligible"] for v in votes.values()),order_allowed=False,
                producer_authenticated=False)
