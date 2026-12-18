"""Offline join for separately attested per-cycle inputs. No quote requests."""
from copy import deepcopy
from decimal import Decimal
from analysis.cryp13.fixture_evidence import VOTERS, require, validate

NAMES = {"regime_filtered": "Regime Filtered", "whale_luna": "Whale Luna",
         "early_breakout": "Early Breakout"}


def join_snapshot(header, universe, decisions, quotes, size, expected, now, ttl):
    require(type(size) is Decimal and size.is_finite() and size > 0)
    require(size == Decimal(format(size, ".8f")))
    mint, cycle = header["mint"], header["cycle"]
    require(type(mint) is str and "|" not in mint)
    key = f"{mint}|{size:.8f}"
    require(key in quotes)
    quote = deepcopy(quotes[key])
    require("error" not in quote and Decimal(str(quote["size"])) == size)
    votes = {}
    for record in decisions:
        if record["mint"] != mint or record["cycle"] != cycle:
            continue
        name = NAMES.get(record["model"])
        if name is None:
            continue
        require(name not in votes)
        require(record["stage"] == "before_allocation")
        votes[name] = dict(name=name, cycle=cycle, mint=mint, observed=record["observed"],
                           eligible=record["eligible"], stage=record["stage"],
                           quote_id=record["quote_id"])
    require(set(votes) == VOTERS)
    require(not set(header).intersection({"votes","quote","universe"}))
    bundle = dict(deepcopy(header), quote=quote, votes=votes, universe=deepcopy(universe))
    return validate(bundle, expected, now, ttl)
