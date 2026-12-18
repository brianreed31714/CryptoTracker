"""Offline Whale input receipt checks. No provider, persistence or order path."""
from math import ceil
from re import fullmatch

from analysis.cryp13.cycle_inputs import whale_input_screen
from analysis.cryp13.fixture_evidence import digest, require


# Distinguish the two sequential ranking responses before the producer merge.
RANKS = ("smart_traders_no", "net_flow")
FEEDS = ("market", "campaigns", *RANKS, "social", "ai")
FIELDS = {
    "market": ("momentum_score", "quant_score_raw", "price_usd", "momentum_state",
               "liquidity", "buys_5m", "sells_5m", "price_5m", "price_1h"),
    "campaigns": ("whale_activity", "whale_score_bonus"),
    "social": ("token_social_detail", "token_social_bonus"),
    "ai": ("ai_confirmation_detail",),
}
LIMIT_NS = 30_000_000_000


def input_digest(feed, row, regime, rankings):
    """Bind inputs in memory. Never return feed content in the assessment."""
    if feed in RANKS:
        values = (rankings[feed], row["birdeye_smart_detail"], row["birdeye_smart_bonus"])
    else:
        # A field that is absent must hash differently from an explicit zero.
        values = {k: row[k] for k in FIELDS[feed] if k in row}
    return digest([feed, row["token_address"], values, regime if feed=="market" else None])


def _check(evidence, expected, now_ns, ttl_ns, row, regime, rankings):
    require(type(now_ns) is int and type(ttl_ns) is int and 0 < ttl_ns <= LIMIT_NS)
    require(set(expected)=={"cycle","mint","config","sources","evidence"})
    require(set(expected["sources"])==set(FEEDS))
    for pin in (expected["config"],expected["evidence"],*expected["sources"].values()):
        require(type(pin) is str and fullmatch("[0-9a-f]{64}",pin))
    require(digest(evidence)==expected["evidence"])
    require(set(evidence)=={"cycle","mint","config","started_ns","decision_ns","receipts"})
    for key in ("cycle","mint","config"):
        value = expected[key]
        require(type(value) is str and value and value.strip()==value and evidence[key]==value)
    require(row["token_address"]==expected["mint"])
    start, end = evidence["started_ns"], evidence["decision_ns"]
    require(type(start) is int and type(end) is int and 0 < now_ns-ttl_ns <= start <= end <= now_ns)
    receipts = evidence["receipts"]
    require(type(receipts) is dict and set(receipts)<=set(FEEDS) and "market" in receipts)
    ids = set()
    last = start
    usable = set()
    for name in FEEDS:
        if name not in receipts:
            continue
        item = receipts[name]
        require(set(item)=={"feed","cycle","mint","source","request","cached",
                            "queried_ns","observed_ns","received_ns","inputs"})
        require(item["feed"]==name and item["source"]==expected["sources"][name])
        require(item["cycle"]==expected["cycle"] and item["mint"]==expected["mint"])
        request = item["request"]
        require(type(request) is str and request and request.strip()==request and request not in ids)
        ids.add(request)
        require(item["inputs"]==input_digest(name,row,regime,rankings))
        query, observed, received = (item[k+"_ns"] for k in ("queried","observed","received"))
        require(all(type(t) is int for t in (query,observed,received)))
        require(last <= query <= received <= end and 0 < observed <= received)
        last = received
        require(type(item["cached"]) is bool)
        if item["cached"] or observed < now_ns-ttl_ns:
            continue
        if name=="ai" and row["ai_confirmation_detail"]["status"]!="OK":
            continue
        if name=="campaigns":
            # A recent local read does not reset the age of an older signal.
            ages = [a["age_minutes"] for a in row["whale_activity"]]
            if not all(type(age) in (int,float) and 0 <= age <= 0.5 and
                       ceil(age*60_000_000_000) <= observed-(now_ns-ttl_ns) for age in ages):
                continue
        usable.add(name)
    require("market" in usable)
    return usable


def screen_fixture(lab, row, regime, rankings, evidence, expected, *, now_ns, ttl_ns):
    """Check a pinned synthetic cycle. Pins cannot establish production custody.

    Invalid identity, timing order or digest invalidates the complete fixture.
    Absent, cached or expired optional feeds withhold only dependent variants.
    """
    try:
        usable = _check(evidence,expected,now_ns,ttl_ns,row,regime,rankings)
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError):
        raise ValueError("Unverified Whale input fixture") from None
    candidate = row.copy()
    for feed,field in (("campaigns","whale_activity"),("ai","ai_confirmation_detail"),
                       ("social","token_social_detail")):
        if feed not in usable:
            candidate.pop(field,None)
    result = whale_input_screen(lab,candidate,regime,
                                birdeye_rankings=rankings if set(RANKS)<=usable else None)
    result.update(producer_authenticated=False, withheld_feeds=sorted(set(FEEDS)-usable))
    return result
