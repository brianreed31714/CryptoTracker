"""Offline Whale input receipt checks. No provider, persistence or order path."""
from datetime import datetime, timezone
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


def _check(evidence, expected, now_ns, ttl_ns, row, regime, rankings, social_exchange, rank_exchanges):
    require(type(now_ns) is int and type(ttl_ns) is int and 0 < ttl_ns <= LIMIT_NS)
    require(set(expected)-{"social_exchange","rank_pair"}=={"cycle","mint","config","sources","evidence"})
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
        if name=="ai" and row["ai_confirmation_detail"]["status"]!="OK":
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
                   social_exchange=None, rank_exchanges=None):
    """Check a pinned synthetic cycle. Pins cannot establish production custody.

    Invalid identity, timing order or digest invalidates the complete fixture.
    Absent, cached or expired optional feeds withhold only dependent variants.
    """
    try:
        usable = _check(evidence,expected,now_ns,ttl_ns,row,regime,rankings,
                        social_exchange,rank_exchanges)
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
