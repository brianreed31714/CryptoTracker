"""Offline Whale input receipt checks. No provider, persistence or order path."""
from datetime import datetime, timezone
import json
from re import fullmatch

from analysis.cryp13.cycle_inputs import whale_input_screen
from analysis.cryp13.fixture_evidence import digest, require


# Distinguish the two sequential ranking responses before the producer merge.
RANKS = ("smart_traders_no", "net_flow")
FEEDS = ("market", "campaigns", *RANKS, "social", "ai")
FIELDS = {
    "market": ("momentum_score", "quant_score_raw", "price_usd", "momentum_state",
               "liquidity", "buys_5m", "sells_5m", "price_5m", "price_1h",
               "timestamp","pair_address","volume_5m","volume_1h","volume_acceleration",
               "buy_sell_ratio_5m","elapsed_minutes","score_delta","price_delta_pct",
               "volume_delta_pct","liquidity_delta_pct"),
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


# Frozen schema requested by luna_candidate_review, independent of its defaults.
REVIEW_SCHEMA = "d13c4635ff86fc7ee702a7936ae4ade12bdc8e9228c86f6cfb7214222dc3b1be"


def _unique_object(pairs):
    value = dict(pairs)
    require(len(value)==len(pairs))
    return value


def _ai_response(item, row, exchange, expected):
    """Check the original review before normalization, in memory only.

    One completed structured response is supported. The candidate payload
    lacks the mint, so a separate fixture binding is still required.
    """
    try:
        require(type(exchange) is dict and set(exchange)=={
            "request","mint","method","url","payload","status","body"})
        require(expected.get("ai_exchange")==digest([expected["config"],item,exchange]))
        require(item["queried_ns"]<=item["observed_ns"])
        require(exchange["request"]==item["request"] and exchange["mint"]==item["mint"])
        require(exchange["method"]=="POST" and exchange["url"]=="https://api.openai.com/v1/responses")
        require(type(exchange["status"]) is int and exchange["status"]==200)
        request = exchange["payload"]
        system,user = request["input"]
        require(system["role"]=="system" and user["role"]=="user")
        require(type(system["content"]) is str and system["content"].strip())
        prefix = "Review this candidate as secondary confirmation only:\n"
        require(type(user["content"]) is str and user["content"].startswith(prefix))
        candidate = json.loads(user["content"][len(prefix):],object_pairs_hook=_unique_object)
        require(candidate["symbol"]==str(row.get("symbol") or ""))
        require(candidate["important_constraints"]["ai_cannot_override_quant"] is True)
        require(candidate["important_constraints"]["ai_is_secondary_confirmation_only"] is True)
        fmt = request["text"]["format"]
        require(fmt["type"]=="json_schema" and fmt["strict"] is True)
        require(fmt["name"]=="crypto_candidate_confirmation" and digest(fmt["schema"])==REVIEW_SCHEMA)
        detail = row["ai_confirmation_detail"]
        require(detail["status"]=="OK" and detail["model"]==request["model"])
        require(type(detail["model"]) is str and detail["model"].strip())
        body = exchange["body"]
        require(body["status"]=="completed" and body.get("error") is None)
        require(body.get("incomplete_details") is None and "output_text" not in body)
        message, = body["output"]
        require(message["type"]=="message" and message["role"]=="assistant")
        require(message["status"]=="completed")
        part, = message["content"]
        require(part["type"]=="output_text" and type(part["text"]) is str)
        raw = json.loads(part["text"],object_pairs_hook=_unique_object)
        props = fmt["schema"]["properties"]
        require(type(raw) is dict and set(raw)==set(props))
        for key,rule in props.items():
            value = raw[key]
            require(digest(value)==digest(detail[key]))
            if rule["type"]=="string":
                require(type(value) is str and ("enum" not in rule or value in rule["enum"]))
            elif rule["type"]=="integer":
                require(type(value) is int and rule["minimum"]<=value<=rule["maximum"])
            elif rule["type"]=="boolean":
                require(type(value) is bool)
            else:
                require(rule["type"]=="array" and type(value) is list and len(value)<=rule["maxItems"])
                require(all(type(x) is str for x in value))
        return True
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError,RecursionError):
        return False


def _rank_pair(items, rankings, exchanges, expected):
    """Verify both original default-profile pages, in producer request order.

    The producer may return its entire old map after either request fails.
    A merged match or an empty page alone cannot prove both reads succeeded.
    """
    try:
        require(type(exchanges) is list and len(exchanges)==2)
        receipts = [items[k] for k in RANKS]
        require(expected.get("rank_pair")==digest([expected["config"],receipts,exchanges]))
        for name,item,exchange in zip(RANKS,receipts,exchanges):
            require(type(exchange) is dict and set(exchange)=={
                "request","method","url","chain","params","status","body"})
            require(exchange["request"]==item["request"] and exchange["method"]=="GET")
            require(exchange["url"]=="https://public-api.birdeye.so/smart-money/v1/token/list")
            require(exchange["chain"]=="solana" and item["queried_ns"]<=item["observed_ns"])
            require(type(exchange["status"]) is int and exchange["status"]==200)
            params = dict(interval="1d",trader_style="trenchers",sort_by=name,
                          sort_type="desc",offset=0,limit=20)
            require(digest(exchange["params"])==digest(params))
            body = exchange["body"]
            require(type(body) is dict and body.get("success") is True)
            require(not body.get("errors") and not body.get("error"))
            page = body["data"]
            require(type(page) is list and len(page)<=20 and digest(page)==digest(rankings[name]))
            previous = None
            for entry in page:
                value = entry[name]
                require(type(value) in (int,float))
                if name=="smart_traders_no":
                    require(type(value) is int and value>=0)
                require(previous is None or previous>=value)
                previous = value
        return True
    except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):
        return False


def _social_response(item, row, exchange, expected):
    """Require a separately pinned cache miss, never infer it from status OK.

    Inspect a single sanitized request and decoded body in memory. The pin
    binds the producer's output and the transport record to this exact cycle.
    It cannot authenticate the recorder or establish complete post coverage.
    """
    if exchange is None:
        return False
    try:
        require(type(exchange) is dict and set(exchange)=={
            "request","method","url","params","status","body"})
        require(exchange["request"]==item["request"] and exchange["method"]=="GET")
        require(exchange["url"]=="https://api.x.com/2/tweets/search/recent")
        require(type(exchange["status"]) is int and exchange["status"]==200)
        require(item["queried_ns"]<=item["observed_ns"])
        detail = row["token_social_detail"]
        mint = row["token_address"]
        terms = [f'"{mint}"']
        symbol = str(row.get("symbol") or "").strip()
        if fullmatch(r"[A-Za-z0-9_]{2,15}",symbol):
            terms.append('"$'+symbol+'"')
        query = "(" + " OR ".join(terms) + ") -is:retweet"
        params = exchange["params"]
        require(type(params["max_results"]) is int and params=={
            "query":query,"max_results":10,"tweet.fields":"created_at,author_id,public_metrics"})
        require(detail["query"]==query and detail["status"]=="OK")
        body = exchange["body"]
        require(type(body) is dict and not body.get("errors"))
        count = body["meta"]["result_count"]
        require(type(count) is int and 0<=count<=10)
        posts = body.get("data",[])
        require(type(posts) is list and len(posts)==count)
        ids = set()
        for post in posts:
            key = post["id"]
            require(type(key) is str and key.strip() and key not in ids)
            ids.add(key)
            require(_utc_ns(post["created_at"])<=item["observed_ns"])
        require(type(detail["posts_30m"]) is int and 0<=detail["posts_30m"]<=count)
        require(type(detail["posts_10m"]) is int and 0<=detail["posts_10m"]<=detail["posts_30m"])
        if not count:
            require(detail["bonus"]==0)
        return expected.get("social_exchange")==digest([expected["config"],item,exchange])
    except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):
        return False


def _utc_ns(text):
    require(type(text) is str and fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)",text))
    delta = datetime.fromisoformat(text.replace("Z","+00:00")) - datetime(1970,1,1,tzinfo=timezone.utc)
    return (delta.days*86400 + delta.seconds)*1_000_000_000 + delta.microseconds*1000


def _current_campaigns(activity, times, observed, cutoff):
    """Compare the original UTC signal with the age at the producer's read.

    The producer substitutes last_buy_utc, assumes UTC on naive input and
    clamps future signals to zero age. None can establish a fresh signal.
    """
    if type(activity) is not list or type(times) is not dict or not activity:
        return False
    seen = set()
    for event in activity:
        if type(event) is not dict:
            return False
        key = event.get("campaign_id")
        if type(key) is not str or not key or key.strip()!=key or key in seen:
            return False
        seen.add(key)
        text = times.get(key)
        if text!=event.get("last_signal_utc"):
            return False
        try:
            stamp = _utc_ns(text)
        except ValueError:
            return False
        if not cutoff <= stamp <= observed:
            return False
        age = event.get("age_minutes")
        # datetime.now() in the campaign reader has microsecond precision.
        if not (type(age) in (int,float) and 0 <= age <= 0.5 and
                round(age*60_000_000) == observed//1000 - stamp//1000):
            return False
    return seen==set(times)


def _check(evidence, expected, now_ns, ttl_ns, row, regime, rankings,
           social_exchange, rank_exchanges, ai_exchange):
    require(type(now_ns) is int and type(ttl_ns) is int and 0 < ttl_ns <= LIMIT_NS)
    optional = {"social_exchange","rank_pair","ai_exchange"}
    require(set(expected)-optional=={"cycle","mint","config","sources","evidence"})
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
        fields = {"feed","cycle","mint","source","request","cached",
                  "queried_ns","observed_ns","received_ns","inputs"}
        if name=="campaigns":
            fields.add("signal_times")
        require(set(item)==fields)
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
        if name=="ai" and not _ai_response(item,row,ai_exchange,expected):
            continue
        if name=="social" and not _social_response(item,row,social_exchange,expected):
            continue
        if name=="campaigns" and (observed < query or not _current_campaigns(
                row.get("whale_activity"),item["signal_times"],observed,now_ns-ttl_ns)):
            continue
        usable.add(name)
    require("market" in usable)
    if set(RANKS)<=usable and not _rank_pair(receipts,rankings,rank_exchanges,expected):
        usable.difference_update(RANKS)
    return usable


def screen_fixture(lab, row, regime, rankings, evidence, expected, *, now_ns, ttl_ns,
                   social_exchange=None, rank_exchanges=None, ai_exchange=None):
    """Check a pinned synthetic cycle. Pins cannot establish production custody.

    Invalid identity, timing order or digest invalidates the complete fixture.
    Absent, cached or expired optional feeds withhold only dependent variants.
    """
    try:
        usable = _check(evidence,expected,now_ns,ttl_ns,row,regime,rankings,
                        social_exchange,rank_exchanges,ai_exchange)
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


def _market_rejection(lab, row, receipt, pairs, pin, config, pools, history):
    """Require original pair fields for a score-independent rejection.

    Scanner helpers can silently turn absent fields into zeros. A projected
    row alone is insufficient to rule a mint out when enrichment is missing.
    """
    from analysis.cryp13.cycle_inputs import measures
    from analysis.cryp13.scan_evidence import _usd, capture_pool, check_pools

    require(type(pairs) is list and digest([config,receipt,pairs])==pin)
    require(receipt["queried_ns"]<=receipt["observed_ns"])
    # Reproduce choose_best_pair's first maximum, without defaulting missing USD.
    eligible = [p for p in pairs if p["chainId"]=="solana"]
    chosen = max(eligible,key=lambda p:_usd(p["liquidity"]["usd"]))
    pair = capture_pool(pairs,chosen)
    require(pair["pool"] not in pools)
    pools.add(pair["pool"])
    outcome = dict(status="candidate",address=receipt["mint"],mint=row["token_address"],pair=pair)
    check_pools({"outcomes":[outcome]},[row],enriched=True)
    measures(row,("price_usd","liquidity","buys_5m","sells_5m","price_5m","price_1h"))
    for side in ("buys","sells"):
        count = chosen["txns"]["m5"][side]
        require(type(count) is int and count>=0 and count==row[side+"_5m"])
    change = chosen["priceChange"]
    measures(change,("m5","h1"))
    require(change["m5"]==row["price_5m"] and change["h1"]==row["price_1h"])
    passed,reasons = lab._safety_pass(row)
    require(type(passed) is bool and passed==(not reasons))
    if history is not None:
        from analysis.cryp13.whale_history import non_surge
        if non_surge(row,chosen,history):
            require("not_surging" in reasons)
            return True
    # A projected state label alone never establishes an independent rejection.
    return bool({"tx5_lt_8","price_5m_outside_research_band",
                 "price_1h_outside_research_band"}.intersection(reasons))


def rank_fixtures(lab, packets, roster_sha256, *, now_ns, ttl_ns,
                  snapshot=None, snapshot_receipt=None):
    """Compare nominations across an ordered synthetic scan before any quotes.

    A missing weighted observation could change the winner unless a verified
    independent gate already rules that row out. Keep it in the regime sample.
    The roster pin binds order but cannot prove discovery was exhaustive.
    """
    try:
        require(type(packets) is list and packets)
        history = None
        if snapshot_receipt is None:
            require(snapshot is None)
            require(digest(packets)==roster_sha256)
        else:
            from analysis.cryp13.whale_history import replay_snapshot
            require(digest([packets,snapshot_receipt])==roster_sha256)
            history = replay_snapshot(snapshot,snapshot_receipt)
        regime = lab._regime([p["row"] for p in packets])
        screens = []
        rejected = set()
        pools = set()
        mints = set()
        shared = None
        ranking_pin = None
        requests = {}
        for index,source in enumerate(packets):
            packet = source.copy()
            pins = packet["expected"] = source["expected"].copy()
            has_pairs = "market_pairs" in packet
            require(has_pairs==("market_pairs" in pins))
            if has_pairs:
                pairs = packet.pop("market_pairs")
                pin = pins.pop("market_pairs")
            require(set(packet)=={"row","rankings","evidence","expected","rank_exchanges",
                                  "social_exchange","ai_exchange"})
            bundle = packet["evidence"]
            mint = packet["row"]["token_address"]
            require(mint==mint.strip() and mint not in mints)
            mints.add(mint)
            cycle = digest([bundle["cycle"],bundle["started_ns"],bundle["decision_ns"],
                            pins["sources"],pins["config"]])
            if shared is None:
                shared = cycle
            require(cycle==shared)
            for feed,item in bundle["receipts"].items():
                # A shared ranking page can serve several mints. Per-mint
                # social and AI requests cannot be reused across candidates.
                binding = (feed,item["source"],item["queried_ns"],item["observed_ns"],
                           item["received_ns"],item["cached"])
                request = item["request"]
                if request in requests:
                    require(feed not in ("market","social","ai") and requests[request]==binding)
                requests[request] = binding
            result = screen_fixture(lab,regime=regime,now_ns=now_ns,ttl_ns=ttl_ns,**packet)
            if has_pairs and _market_rejection(lab,packet["row"],bundle["receipts"]["market"],
                                                pairs,pin,pins["config"],pools,history):
                require(all(d["status"]!="SIGNAL" for d in result["decisions"].values()))
                rejected.add(index)
            if not set(RANKS).intersection(result["withheld_feeds"]):
                pin = digest(packet["rank_exchanges"])
                if ranking_pin is None:
                    ranking_pin = pin
                require(pin==ranking_pin)
            screens.append(result["decisions"])
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError,RecursionError,OSError):
        raise ValueError("Unverified Whale roster") from None

    decisions = {}
    remaining = [i for i in range(len(screens)) if i not in rejected]
    for arm,first in screens[0].items():
        rows = [screen[arm] for screen in screens]
        missing = sum(rows[i]["status"]=="UNAVAILABLE" for i in remaining)
        winner = None
        if not missing:
            # Stable descending order matches the parent loop's first safe row.
            ranked = sorted(remaining,key=lambda i:rows[i]["score"],reverse=True)
            winner = next((i for i in ranked if rows[i]["status"]=="SIGNAL"),None)
        status = "UNAVAILABLE" if missing else "NO_SIGNAL" if winner is None else "NOMINATED"
        decisions[arm] = dict(terms_sha256=first["terms_sha256"],status=status,
                              unavailable=missing,independent_rejections=len(rejected),
                              candidate_index=winner)
    return dict(decisions=decisions,candidate_count=len(packets),producer_authenticated=False,
                freshness_verified=False,order_allowed=False,paper_execution_eligible=False)


def final_input_digest(rows, *, cycle, started_ns, decision_ns, config, sources):
    """Pin the original ordered, pre-lab rows independently of later lab scores.

    Compute on the final producer input before handing it to the lab. Keep
    raw fields in memory only. Rebuilding this pin from a later capture would
    lose the independent order check.
    """
    require(type(rows) is list and rows and all(type(row) is dict for row in rows))
    require(all("paper_model_scores" not in row for row in rows))
    return digest(["whale-final-input-v1", cycle, started_ns, decision_ns, config, sources, rows])


def rank_captured_fixtures(lab, packets, roster_sha256, record, *, final_input_sha256,
                           capture_sha256, now_ns, ttl_ns, snapshot=None, snapshot_receipt=None):
    """Join an offline roster to a separately pinned completed observe() record.

    The producer cycle and the adapter's capture UUID are distinct. The sink
    binds both via the final input and roster pins. Local consistency cannot
    establish custody, trusted time or eligibility to trade.
    """
    from analysis.cryp13.producer_capture import checked_universe, snapshot as project
    try:
        require(type(packets) is list and packets and type(record) is dict)
        require(type(record["cycle"]) is str and fullmatch("[0-9a-f]{32}", record["cycle"]))
        require("invalid" not in record and record["order_allowed"] is False
                and record["producer_authenticated"] is False)
        require(type(record["candidates"]) is list and type(record["scored"]) is list)
        bundle = packets[0]["evidence"]
        started, decision = bundle["started_ns"], bundle["decision_ns"]
        begin, end, elapsed = record["start_utc_ns"], record["end_utc_ns"], record["elapsed_ns"]
        require(all(type(t) is int for t in (started, decision, begin, end, elapsed, now_ns, ttl_ns)))
        require(0 < ttl_ns <= LIMIT_NS and 0 <= elapsed <= ttl_ns)
        require(0 < now_ns - ttl_ns <= started <= decision <= begin <= end <= now_ns)
        rows = [packet["row"] for packet in packets]
        require(final_input_digest(rows, cycle=bundle["cycle"], started_ns=started,
                                   decision_ns=decision, config=bundle["config"],
                                   sources=packets[0]["expected"]["sources"]) == final_input_sha256)
        require(digest(["whale-capture-v1", final_input_sha256, roster_sha256, record]) == capture_sha256)
        # A set comparison would lose tie order. Use canonical JSON so that
        # e.g. true cannot stand in for a numeric field in the projection.
        require(digest([project(row) for row in rows]) == digest(record["candidates"]))
        checked_universe(lab, record)
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError, RecursionError, OSError):
        raise ValueError("Unverified Whale lab capture") from None
    return rank_fixtures(lab, packets, roster_sha256, now_ns=now_ns, ttl_ns=ttl_ns,
                         snapshot=snapshot, snapshot_receipt=snapshot_receipt)


def rank_default_fixtures(lab, packets, roster_sha256, record, **evidence):
    """Check necessary conditions for the pinned default producer only.

    Do not drop unqueried rows. They can still affect the regime and can
    block any nomination that depends on a missing feed. This checks neither
    the exact priority at each query nor the settings of a running host.
    """
    from analysis.cryp13.whale_history import default_entry_path
    result = rank_captured_fixtures(lab, packets, roster_sha256, record, **evidence)
    counts = dict(ai=0, social=0)
    outside = 0
    try:
        for packet in packets:
            row = packet["row"]
            check = default_entry_path(lab, row)
            if "research_entry_path" in row:
                require(row["research_entry_path"] == check["path"])
            if check["lab_pass"] and not check["can_query"]:
                outside += 1
            for feed in counts:
                if feed in packet["evidence"]["receipts"]:
                    require(check["can_query"])
                    counts[feed] += 1
                    require(counts[feed] <= 2)
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError, OSError):
        raise ValueError("Inconsistent default Whale coverage") from None
    return dict(result, lab_pass_outside_query_paths=outside, receipt_counts=counts)
