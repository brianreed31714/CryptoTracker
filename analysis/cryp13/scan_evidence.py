"""Account for the selected watchlist without inferring missing scan attempts."""
from collections import Counter
from analysis.cryp13.fixture_evidence import digest, require


DEX_FEEDS = ("token-profiles/latest/v1", "token-boosts/latest/v1", "token-boosts/top/v1")


def _key(value):
    """Canonical 32-byte base58 syntax, without claiming on-chain identity."""
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    require(type(value) is str and 32 <= len(value) <= 44)
    n = 0
    for char in value:
        n = 58*n + alphabet.index(char)
    require(len(value)-len(value.lstrip("1")) + (n.bit_length()+7)//8 == 32)
    return value


def _usd(value):
    import re
    from math import isfinite
    require(type(value) in (int,float,str))
    if type(value) is str:
        require(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?",value) is not None)
    amount = float(value)
    require(isfinite(amount) and amount > 0)
    return amount


def capture_pool(pairs, chosen):
    """Copy only the selected pool fields. Never select a replacement for the control."""
    require(type(pairs) is list and type(chosen) is dict)
    require(any(item is chosen for item in pairs))
    pool = chosen["pairAddress"]
    for item in pairs:
        if (type(item) is dict and item.get("chainId")=="solana"
                and item.get("pairAddress")==pool and item is not chosen):
            require(digest(item)==digest(chosen))
    return dict(chain=chosen["chainId"],base=chosen["baseToken"]["address"],
                quote=chosen["quoteToken"]["address"],pool=pool,
                usd=_usd(chosen["priceUsd"]),liquidity=_usd(chosen["liquidity"]["usd"]))


def check_indicative(row, selected_quote=None):
    """Legacy snapshots lack indicative metadata. Never accept partial claims."""
    if not any(k in row for k in ("mark_status","chain","base_mint","quote_mint",
                                 "source_price_usd","price_unit")):
        return
    require(row.get("mark_status")=="INDICATIVE" and row.get("chain")=="solana")
    require(row.get("price_unit")=="USD_PER_BASE_TOKEN")
    base,quote,pool = (_key(row.get(k)) for k in ("base_mint","quote_mint","pair_address"))
    require(base==row["token_address"] and len({base,quote,pool})==3)
    require(selected_quote is None or selected_quote==quote)
    require(_usd(row.get("source_price_usd"))==_usd(row["price_usd"]))


def check_pools(trace, rows, *, enriched):
    """Check both filtered and accepted identities. Expose only a digest in reports."""
    expected = {}
    seen = set()
    evidence = []
    for outcome in trace["outcomes"]:
        if outcome["status"] not in ("candidate","filtered"):
            continue
        item = outcome.get("pair")
        require(type(item) is dict and set(item)=={"chain","base","quote","pool","usd","liquidity"})
        require(item["chain"]=="solana" and item["base"]==outcome["address"])
        base,quote,pool = (_key(item[k]) for k in ("base","quote","pool"))
        require(len({base,quote,pool})==3 and pool not in seen)
        seen.add(pool)
        price,liquidity = _usd(item["usd"]),_usd(item["liquidity"])
        if outcome["status"]=="candidate":
            require(base==outcome["mint"] and base not in expected)
            expected[base] = (pool,quote,price,liquidity)
        evidence.append(item)
    require(len(expected)==len(rows))
    for row in rows:
        mint = row["token_address"]
        require(mint in expected)
        pool,quote,price,liquidity = expected.pop(mint)
        check_indicative(row,quote)
        require(_usd(row["price_usd"])==price and _usd(row["liquidity"])==liquidity)
        if enriched:
            require(row.get("pair_address")==pool)
    return digest(evidence)


def discovery_counts(outcomes):
    """Validate the three scanner feed calls in order. None means the call failed."""
    if outcomes is None:
        return None
    require(type(outcomes) is list and len(outcomes)==len(DEX_FEEDS))
    counts = {}
    for endpoint,entry in zip(DEX_FEEDS,outcomes):
        require(type(entry) is list and len(entry)==2 and entry[0]==endpoint)
        value = entry[1]
        require(value is None or (type(value) is int and value >= 0))
        counts[endpoint] = value
    return counts


def external_policy(settings):
    enabled = bool(settings.get("MULTISOURCE_DISCOVERY_ENABLED",1))
    whale = enabled and bool(settings.get("WHALE_DISCOVERY_ENABLED",1))
    gecko = enabled and bool(settings.get("GECKO_DISCOVERY_ENABLED",1))
    refresh = max(60,int(settings.get("GECKO_DISCOVERY_REFRESH_SECONDS",300))) if gecko else 0
    return dict(whale=whale,gecko=gecko,refresh=refresh)


def _continuity_digest(trace, proof):
    """Compare selection rules across attempts without pinning the changing roster."""
    import re
    quote = trace.get("quote_policy_sha256")
    if "quote_policy_sha256" in trace or "quote_drift" in trace:
        require(type(quote) is str and re.fullmatch("[0-9a-f]{64}", quote))
        require(trace.get("quote_drift") is False)
    source = trace.get("external")
    require(source is None or type(source) is dict)
    return digest(dict(scanner=proof["scanner_sha256"], cap=proof["cap"],
                       discovery=(source or {}).get("policy"), quote=quote))


def _clock_window(bounds):
    return (type(bounds) in (tuple,list) and len(bounds)==2 and
            all(type(n) is int for n in bounds) and 0 < bounds[0] <= bounds[1])


def _possible_fetch(window, age):
    # Age is measured in seconds during discovery. Round the possible
    # fetch interval outwards to integer nanoseconds without floating epochs.
    numerator,denominator = age.as_integer_ratio()
    floor,remainder = divmod(numerator*1_000_000_000, denominator)
    return window[0]-floor-int(bool(remainder)), window[1]-floor


def _refresh_window(previous, window, pin, age, refresh):
    """Intersect every hit's possible fetch times with the original refresh."""
    if type(previous) is not dict or previous.get("cache")!=pin:
        return None
    origin = previous.get("refresh_window_ns")
    last = previous.get("discovery_window_ns")
    prior_age = previous.get("cache_age")
    if not (_clock_window(origin) and _clock_window(last) and
            origin[1] <= last[1] <= window[0] and
            type(age) in (int,float) and type(prior_age) in (int,float) and
            0 <= prior_age <= age < refresh):
        return None
    if previous.get("gecko")=="refreshed":
        if prior_age!=0 or origin!=last:
            return None
    elif previous.get("gecko")=="cached":
        low,high = _possible_fetch(last,prior_age)
        if not (low <= origin[0] <= origin[1] <= high):
            return None
    else:
        return None
    low,high = _possible_fetch(window,age)
    first = max(origin[0], low)
    last_possible = min(origin[1], high)
    if first > last_possible or window[1]-first >= refresh*1_000_000_000:
        return None
    return [first,last_possible]


def external_status(evidence,previous,*,window_ns=None):
    """A cache hit needs a chain to an observed refresh within this session."""
    import re
    if not evidence:
        return dict(whale="unknown",gecko="unknown",cache=None,complete=False)
    policy = evidence["policy"]
    whale,gecko = evidence["whale"],evidence["gecko"]
    require(type(policy["whale"]) is bool and type(policy["gecko"]) is bool)
    require(type(policy["refresh"]) is int and
            (policy["refresh"]>=60 if policy["gecko"] else policy["refresh"]==0))
    require(whale in ("disabled","missing","error","malformed","read","empty"))
    require(gecko in ("disabled","cached","refreshed","fallback","malformed"))
    ok = whale in ("read","empty") if policy["whale"] else whale=="disabled"
    cache = None
    origin = None
    age = 0
    if policy["gecko"] and gecko in ("refreshed","cached"):
        pin = evidence.get("cache")
        require(type(pin) is str and re.fullmatch("[0-9a-f]{64}",pin))
        if (_clock_window(window_ns) and
                window_ns[1]-window_ns[0] < policy["refresh"]*1_000_000_000):
            if gecko=="refreshed":
                origin = list(window_ns)
            else:
                age = evidence.get("age")
                origin = _refresh_window(previous, window_ns, pin, age, policy["refresh"])
            if origin is not None:
                cache = pin
    ok = ok and (cache is not None if policy["gecko"] else gecko=="disabled")
    return dict(whale=whale,gecko=gecko,cache=cache,refresh_window_ns=origin,
                discovery_window_ns=list(window_ns) if cache is not None else None,
                cache_age=age if cache is not None else None,complete=ok)


ENRICHMENT_STAGES = ("social","whale","birdeye","token_social","watch","confirmation",
                     "first_sort","holders","ai")


def enrichment_times(stages,returned,enriched):
    """Wall-time intervals between calls, including local overhead and waits."""
    require(type(stages) is list and len(stages)==len(ENRICHMENT_STAGES))
    previous = returned
    durations = {}
    for name,item in zip(ENRICHMENT_STAGES,stages):
        require(type(item) is list and len(item)==2 and item[0]==name)
        end = item[1]
        require(type(end) is int and previous <= end <= enriched)
        durations[name] = end-previous
        previous = end
    durations["final_sort_and_entry"] = enriched-previous
    return durations


def inspect_scan(trace, rows, checked_ns, ttl, prior, lab_start=None, *, legacy_fixture=False):
    require(type(legacy_fixture) is bool)
    require("invalid" not in trace)
    session,attempt,start = (trace[k] for k in ("session","attempt","started"))
    require(all(type(v) is int and v>0 for v in (session,attempt,start,checked_ns,ttl)))
    require(session <= start <= checked_ns and ttl <= 30_000_000_000)
    # The lab cannot have acted on a scan that was still in progress.
    # Older traces can omit enrichment or return times. Bound every event
    # that is present without inventing any of the missing timestamps.
    cutoff = checked_ns if lab_start is None else lab_start
    require(type(cutoff) is int and start <= cutoff <= checked_ns)
    selected, outcomes = trace["selected"],trace["outcomes"]
    require(type(selected) is list and type(outcomes) is list)
    require(all(type(m) is str and m.strip() for m in selected))
    require(len(set(selected))==len(selected) and type(trace["active"]) is int)
    require(trace["active"] >= len(selected))
    require([o["address"] for o in outcomes]==selected)
    if prior and prior["session"]==session:
        require(prior["attempt"] < attempt and prior["started"] < start)
    counts = Counter()
    recent_requests = Counter()
    durations = Counter()
    timed = 'scan_returned' in trace
    # Older captures have no append boundary. Never infer one from a response.
    append_timed = any("appended" in o for o in outcomes)
    last_append = None
    trailing = Counter()
    passed = []
    previous = start
    oldest = None
    for outcome in outcomes:
        status = outcome["status"]
        require(status in ("candidate","filtered","error","no_pair"))
        if status in ("candidate", "filtered"):
            require(outcome.get("base_matches") is True)
            if trace.get("selection") is not None:
                require(outcome.get("expected_filter") is (status=="candidate"))
        counts[status] += 1
        req = outcome["requested"]
        if "failed" in outcome:
            require(status=="error" and "received" not in outcome)
            received = outcome["failed"]
        else:
            received = outcome.get("received",req if not timed and status=="error" else None)
        require(type(req) is int and type(received) is int)
        require(previous <= req <= received <= cutoff)
        # Request timing alone cannot establish the age of the provider's data.
        if status in ("candidate","filtered") and checked_ns-req <= ttl:
            recent_requests[status] += 1
        previous = received
        durations[status] += received-req
        if append_timed:
            require(timed and ("appended" in outcome) == (status=="candidate"))
            if status=="candidate":
                last_append = outcome["appended"]
                require(type(last_append) is int and received <= last_append <= cutoff)
                previous = last_append
                trailing.clear()
            elif last_append is not None:
                trailing[status] += received-req
        if status=="candidate":
            require(outcome["address"]==outcome["mint"])
            passed.append(outcome["mint"])
            if oldest is None:
                oldest = req
    require(sorted(passed)==sorted(r["token_address"] for r in rows))
    capped = trace["active"]-len(selected)
    # A comparison denominator only. Never use this to release the cap hold.
    selected_only = dict(scope="offline_selected_control_roster",active=trace["active"],
                         selected=len(selected),excluded=capped,ordered_sha256=digest(selected),
                         candidates=len(passed),filtered=counts["filtered"],
                         failed=counts["error"],no_pair=counts["no_pair"],
                         outcomes_complete=bool(selected) and not (counts["error"] or counts["no_pair"]),
                         grants_eligibility=False)
    adjacent = bool(prior and prior["session"]==session and prior["attempt"]+1==attempt)
    # Preserve counts and timing after a failed capture. Only a legacy
    # fixture without any selection instrumentation can omit the proof.
    selection_fields = ("before_discovery", "after_selection", "after_scan",
                        "dex_feeds", "external", "selection", "discovery",
                        "quote_policy_sha256", "quote_drift")
    legacy = legacy_fixture and not (any(key in trace for key in selection_fields) or
                                     any("expected_filter" in o for o in outcomes))
    discovery_ok = legacy
    discovery_this_scan = False
    scope = "legacy_analysis_only" if legacy else "missing_selection"
    continuity = None
    if trace.get("selection") is not None:
        from analysis.cryp13.coverage_binding import check_attempt
        proof = trace["selection"]
        check_attempt(trace,proof)
        continuity = _continuity_digest(trace,proof)
        scope = "selection_consistency_only"
    # Break cache inheritance before validating a hit under a different policy.
    adjacent = (adjacent and prior.get("selection_scope")==scope and
                prior.get("continuity_sha256")==continuity)
    if "discovery" in trace:
        require(trace.get("selection") is not None)
    if trace.get("selection") is not None:
        if trace.get("before_discovery") is not None:
            selected_only["pools_sha256"] = check_pools(trace,rows,enriched=False)
        feeds = discovery_counts(trace.get("dex_feeds"))
        discovery_ok = feeds is not None and None not in feeds.values()
        selected_only.update(dex_feeds=feeds, dex_calls_complete=discovery_ok)
        previous_source = prior.get("selected_diagnostic",{}).get("external") if adjacent else None
        # Discovery precedes all pair requests in the producer. Neither the
        # lab callback nor report time is a replacement for that boundary.
        boundary = outcomes[0]["requested"] if outcomes else trace.get("scan_returned")
        external = external_status(trace.get("external"), previous_source,
                                   window_ns=(start,boundary))
        selected_only["external"] = external
        discovery_ok = discovery_ok and external["complete"]
        discovery_this_scan = discovery_ok and external["gecko"] != "cached"
        selected_only["discovery"] = dict(trace["discovery"])
        selected_only["selection"] = {k:proof[k] for k in (
            "active_sha256","scanner_sha256","attempt_sha256","cap","profile")}
    complete = discovery_ok and bool(passed) and not (capped or counts["error"] or counts["no_pair"])
    age = None if oldest is None else checked_ns-oldest
    # An inherited discovery roster supports continuity diagnostics only.
    # Never count it as a new discovery, even for a sub-second cache hit.
    timely = complete and age <= ttl and checked_ns-start <= ttl
    usable = timely and (legacy or discovery_this_scan)
    # Older reports counted cache hits as fresh. Start both counts over at
    # that boundary without rewriting the persisted evidence.
    previous_window = prior.get("request_window") if adjacent else None
    consecutive = (prior["consecutive_rosters"] if previous_window else 0)+1 if usable else 0
    previous_complete = previous_window["consecutive_complete"] if previous_window else 0
    request_window = dict(ttl_ns=ttl,candidates=recent_requests["candidate"],
                          filtered=recent_requests["filtered"],discovery_this_scan=discovery_this_scan,
                          consecutive_complete=previous_complete+1 if timely else 0)
    timing = None
    if "stages" in trace:
        require(timed and "enriched" in trace)
    if timed:
        returned = trace["scan_returned"]
        require(type(returned) is int and previous <= returned <= cutoff)
        first = outcomes[0]["requested"] if outcomes else returned
        timing = dict(before_requests_ns=first-start, requests_ns=dict(durations),
                      other_scan_ns=returned-first-sum(durations.values()))
        if last_append is not None:
            # Subset of the scan totals above, not additional elapsed time.
            tail = returned-last_append
            timing["after_last_append"] = dict(elapsed_ns=tail,requests_ns=dict(trailing),
                                              other_ns=tail-sum(trailing.values()))
        if "enriched" in trace:
            enriched = trace["enriched"]
            require(type(enriched) is int and type(lab_start) is int)
            require(returned <= enriched <= lab_start <= checked_ns)
            if "stages" in trace:
                timing["stages_ns"] = enrichment_times(trace["stages"],returned,enriched)
            timing.update(enrichment_ns=enriched-returned, setup_ns=lab_start-enriched,
                          lab_to_check_ns=checked_ns-lab_start)
    else:
        require("enriched" not in trace)
    return dict(selection_scope=scope, continuity_sha256=continuity, prospective_confirmation_allowed=False,
                timing=timing,selected_diagnostic=selected_only,session=session,attempt=attempt,started=start,source="selected_watchlist",
                selected=len(selected),capped=capped,counts=dict(counts),complete=complete,
                oldest_candidate_age_ns=age,checked_ns=checked_ns,roster_fresh=usable,
                request_window=request_window,
                consecutive_rosters=consecutive,trace_sha256=digest(trace),
                expected_mints_sha256=digest(sorted(passed)))
