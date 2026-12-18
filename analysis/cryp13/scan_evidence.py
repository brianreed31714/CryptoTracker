"""Account for the selected watchlist without inferring missing scan attempts."""
from collections import Counter
from analysis.cryp13.fixture_evidence import digest, require


def inspect_scan(trace, rows, checked_ns, ttl, prior):
    session,attempt,start = (trace[k] for k in ("session","attempt","started"))
    require(all(type(v) is int and v>0 for v in (session,attempt,start,checked_ns,ttl)))
    require(session <= start <= checked_ns and ttl <= 30_000_000_000)
    selected, outcomes = trace["selected"],trace["outcomes"]
    require(type(selected) is list and type(outcomes) is list)
    require(all(type(m) is str and m.strip() for m in selected))
    require(len(set(selected))==len(selected) and type(trace["active"]) is int)
    require(trace["active"] >= len(selected))
    require([o["address"] for o in outcomes]==selected)
    if prior and prior["session"]==session:
        require(prior["attempt"] < attempt and prior["started"] < start)
    counts = Counter()
    passed = []
    previous = start
    oldest = None
    for outcome in outcomes:
        status = outcome["status"]
        require(status in ("candidate","filtered","error","no_pair"))
        counts[status] += 1
        req = outcome["requested"]
        received = outcome.get("received",req if status=="error" else None)
        require(type(req) is int and type(received) is int)
        require(previous <= req <= received <= checked_ns)
        previous = received
        if status=="candidate":
            require(outcome["address"]==outcome["mint"])
            passed.append(outcome["mint"])
            if oldest is None:
                oldest = req
    require(sorted(passed)==sorted(r["token_address"] for r in rows))
    capped = trace["active"]-len(selected)
    complete = bool(passed) and not (capped or counts["error"] or counts["no_pair"])
    age = None if oldest is None else checked_ns-oldest
    usable = complete and age <= ttl and checked_ns-start <= ttl
    adjacent = bool(prior and prior["session"]==session and prior["attempt"]+1==attempt)
    consecutive = (prior["consecutive_rosters"] if adjacent else 0)+1 if usable else 0
    return dict(session=session,attempt=attempt,started=start,source="selected_watchlist",
                selected=len(selected),capped=capped,counts=dict(counts),complete=complete,
                oldest_candidate_age_ns=age,checked_ns=checked_ns,roster_fresh=usable,
                consecutive_rosters=consecutive,trace_sha256=digest(trace),
                expected_mints_sha256=digest(sorted(passed)))
