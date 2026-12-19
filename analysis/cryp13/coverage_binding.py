"""Consistency checks for diagnostic coverage. No authority or execution grant."""
from dataclasses import asdict
from functools import lru_cache, partial
from hashlib import sha256
from importlib import import_module
from inspect import CO_NEWLOCALS
import os
from pathlib import Path
import re
from types import CodeType, FunctionType, MappingProxyType

from analysis.cryp13.fixture_evidence import digest, require
from analysis.cryp13.pilot import identity
from analysis.cryp13.regime_inputs import ARMS
from analysis.cryp13.screen import pilot_rows


def _functions(path,raw):
    code = compile(raw,str(path),"exec",dont_inherit=True)
    return {c.co_name:c for c in code.co_consts if isinstance(c,CodeType)
            and c.co_flags & CO_NEWLOCALS and not c.co_name.startswith("<")}


_compiled = lru_cache(maxsize=32)(_functions)


def _loaded(module,path):
    require(Path(module.__file__).resolve() == path.resolve())
    raw = path.read_bytes()
    require(_compiled.__wrapped__ is _functions)
    functions = _compiled(path,raw)
    require(functions)
    for name,code in functions.items():
        fn = getattr(module,name)
        require(type(fn) is FunctionType and fn.__globals__ is vars(module) and fn.__code__ == code)
    return sha256(raw).hexdigest()


def caller_identity(run,lab):
    """Only the direct paper function or the explicit disposable trial is supported."""
    from analysis.cryp13.cycle_guard import run_trial
    if run is lab.run_paper_research:
        return dict(kind="paper_lab")
    require(type(run) is partial and run.func is run_trial and len(run.args)==2
            and run.args[0] is lab and type(run.args[1]) is int and run.args[1]>0
            and set(run.keywords)=={"enrollment","policy"})
    return dict(kind="disposable_trial",sequence=run.args[1],
                trial_sha256=digest([run.keywords["enrollment"],asdict(run.keywords["policy"])]))


def _mark_source(scanner, root):
    """Bind the optional mark dependency without importing it into legacy controls."""
    import sys
    aliases = ("_positive_usd","_solana_key")
    if not hasattr(scanner,"get_requested_pair"):
        require(not any(hasattr(scanner,k) for k in aliases))
        return None
    helper = sys.modules.get("research.paper_mark_identity")
    require(helper is not None and getattr(sys.modules.get("research"),"paper_mark_identity",None) is helper)
    path = root/"research"/"paper_mark_identity.py"
    require(path.resolve()==path and path.is_file())
    source = _loaded(helper,path)
    for name in aliases:
        require(getattr(scanner,name,None) is getattr(helper,name,None)
                and type(getattr(helper,name,None)) is FunctionType)
    require(getattr(helper,"_BASE58",None)=="123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")
    return source


def freeze_selection(scanner,settings):
    """Freeze only the scalar inputs used to discover and select the watchlist."""
    require(scanner is import_module("market_scanner_2"))
    root = Path(__file__).resolve().parents[2]
    scanner_source = _loaded(scanner,root/"market_scanner_2.py")
    marks = _mark_source(scanner,root)
    scanner_config = {k:getattr(scanner,k) for k in (
        "DEXSCREENER_BASE","MIN_LIQUIDITY","MIN_MARKET_CAP","MAX_MARKET_CAP",
        "MIN_24H_VOLUME","MAX_TOKENS_PER_RUN","REQUEST_DELAY")}
    discovery = {k:settings[k] for k in (
        "SCAN_INTERVAL_SECONDS","PERSISTENT_WATCH_HOURS","UNIVERSE_RETENTION_HOURS",
        "MAX_ACTIVE_SCAN_TOKENS","MULTISOURCE_DISCOVERY_ENABLED","WHALE_DISCOVERY_ENABLED",
        "WHALE_DISCOVERY_MAX_AGE_MINUTES","WHALE_DISCOVERY_MIN_SPEND_USD",
        "WHALE_DISCOVERY_MAX_TOKENS","GECKO_DISCOVERY_ENABLED",
        "GECKO_DISCOVERY_REFRESH_SECONDS","GECKO_DISCOVERY_MAX_TOKENS") if k in settings}
    require(all(type(v) in (int,float,bool,str) for v in (*scanner_config.values(),*discovery.values())))
    limit = scanner_config["MAX_TOKENS_PER_RUN"]
    require(type(limit) is int and limit>0)
    cap = min(limit,max(25,int(discovery.get("MAX_ACTIVE_SCAN_TOKENS",100))))
    sources = dict(source=scanner_source,scanner=scanner_config,discovery=discovery)
    if marks is not None:
        sources["mark_helper_sha256"] = marks
    identity = digest(sources)
    # Reuse the loaded filter code with private scalar globals. The control still
    # calls the original function exactly once and owns its decision.
    compare = FunctionType(scanner.passes_filters.__code__,
                           dict(scanner_config, safe_number=scanner.safe_number))

    def expected_filter(pair,metrics):
        for key,value in scanner_config.items():
            actual = getattr(scanner,key)
            require(type(actual) is type(value) and actual == value)
        return compare(pair,metrics)

    return MappingProxyType(discovery),cap,identity,expected_filter


def scanner_binding(scanner,settings):
    return freeze_selection(scanner,settings)[2]


def selection_profile(ranks,cut):
    """Summarize the original descending sort keys without storing addresses or times."""
    from math import isfinite
    require(type(cut) is int and 0 <= cut <= len(ranks))
    require(all(type(fresh) is int and fresh in (0,1) and
                type(source) is int and 0 <= source <= 3 and
                type(stamp) in (int,float) and isfinite(stamp)
                for fresh,source,stamp in ranks))
    require(all(a >= b for a,b in zip(ranks,ranks[1:])))
    boundary = ranks[cut-1] if 0 < cut < len(ranks) else None

    def summarize(group):
        counts = {}
        for fresh,source,_ in group:
            bucket = ("discovered" if fresh else "retained")+"_"+("other","dex","gecko","whale")[source]
            counts[bucket] = counts.get(bucket,0)+1
        return dict(counts=counts,at_boundary=group.count(boundary))

    return dict(selected=summarize(ranks[:cut]),excluded=summarize(ranks[cut:]),
                ranks_sha256=digest(ranks))


def check_profile(proof,active,cut):
    """Recount from the in-memory sort keys. This checks consistency, not custody."""
    from collections import Counter
    from math import isfinite
    require(type(active) is int and type(cut) is int and 0 <= cut <= active)
    profile,ranks = proof.get("profile"),proof.get("ranks")
    require(type(profile) is dict and set(profile)=={"selected","excluded","ranks_sha256"})
    require(type(ranks) is list and len(ranks)==active)
    totals = [Counter(),Counter()]
    ties = [0,0]
    for index,key in enumerate(ranks):
        require(type(key) is list and len(key)==3)
        fresh,source,stamp = key
        require(type(fresh) is int and fresh in (0,1))
        require(type(source) is int and 0 <= source <= 3)
        require(type(stamp) is int or (type(stamp) is float and isfinite(stamp)))
        require(index==0 or ranks[index-1]>=key)
        side = int(index>=cut)
        origin = ("retained","discovered")[fresh]
        label = {3:"whale",2:"gecko",1:"dex",0:"other"}[source]
        totals[side][origin+"_"+label] += 1
        if 0 < cut < active and key==ranks[cut-1]:
            ties[side] += 1
    require(profile["ranks_sha256"] == digest(ranks))
    for side,(name,size) in enumerate((("selected",cut),("excluded",active-cut))):
        group = profile[name]
        require(type(group) is dict and set(group)=={"counts","at_boundary"})
        counts,boundary = group["counts"],group["at_boundary"]
        require(type(counts) is dict and all(type(n) is int and n>0 for n in counts.values()))
        require(sum(counts.values())==size and counts==dict(totals[side]))
        require(type(boundary) is int and boundary==ties[side])


def discovery_roster(dex, external):
    """Fingerprint the union before the scanner merges feeds with retained addresses."""
    mints = set(dex).union(external)
    require(all(type(m) is str and m and m == m.strip() for m in mints))
    return {"distinct": len(mints), "sha256": digest(sorted(mints))}


def check_discovery(trace, proof):
    """Recheck membership when every fresh address fits under the original cap."""
    captured = trace.get("discovery")
    require(type(captured) is dict and set(captured) == {"distinct", "sha256"})
    count = captured["distinct"]
    require(type(count) is int and count == sum(key[0] for key in proof["ranks"]))
    require(type(captured["sha256"]) is str and re.fullmatch("[0-9a-f]{64}", captured["sha256"]))
    require(proof.get("fresh_sha256") == captured["sha256"])
    # check_profile verifies descending rank order, with fresh addresses first.
    # For a split fresh group only the producer saw all mints. Keep the cap hold.
    if count <= len(trace["selected"]):
        require(discovery_roster(trace["selected"][:count], ()) == captured)


def _attempt_digest(trace,active,selected,cap,identity,ledger,profile):
    # The same addresses can come from a refresh, a cache hit or a partial
    # discovery. Bind the outcomes at selection, before the pair requests.
    # This detects changes against a retained proof, not source authenticity.
    sources = {k:trace[k] for k in ("dex_feeds","external") if k in trace}
    return digest([trace["session"],trace["attempt"],trace["started"],active,selected,
                   cap,identity,ledger,profile,trace["discovery"],sources])


def selection_record(trace,active,selected,cap,identity,ranks):
    """Check the original prefix at selection time, keeping excluded mints out of storage."""
    require(type(cap) is int and cap>0 and selected==active[:cap])
    require(all(type(m) is str and m.strip() for m in active) and len(active)==len(set(active)))
    require(len(ranks)==len(active))
    profile = selection_profile(ranks,len(selected))
    fresh = discovery_roster((mint for mint, rank in zip(active, ranks) if rank[0]), ())
    require(trace.get("discovery") == fresh)
    # The consumer needs the original rank sequence. Only the aggregate and
    # digests leave the transient trace, never individual timestamps.
    ledger = digest(active)
    return dict(active_sha256=ledger,cap=cap,scanner_sha256=identity,profile=profile,
                ranks=[list(key) for key in ranks],fresh_sha256=fresh["sha256"],
                attempt_sha256=_attempt_digest(trace,len(active),selected,cap,identity,ledger,profile))


def check_attempt(trace,proof):
    """Bind the reported roster to this attempt, even without a loaded scanner."""
    require(type(proof) is dict)
    cap,identity = proof.get("cap"),proof.get("scanner_sha256")
    require(type(cap) is int and cap>0)
    require(type(identity) is str and re.fullmatch("[0-9a-f]{64}",identity))
    active,selected = trace["active"],trace["selected"]
    require(type(active) is int and active>=0 and len(selected)==min(active,cap))
    check_profile(proof,active,len(selected))
    check_discovery(trace,proof)
    ledger = proof.get("active_sha256")
    require(type(ledger) is str and re.fullmatch("[0-9a-f]{64}",ledger))
    if active==len(selected):
        require(digest(selected)==ledger)
    require(proof.get("attempt_sha256")==_attempt_digest(
        trace,active,selected,cap,identity,ledger,proof["profile"]))


def check_selection(trace,scanner,settings,candidates):
    from analysis.cryp13.producer_capture import snapshot
    _,cap,identity,_ = freeze_selection(scanner,settings)
    if trace.get("external"):
        from analysis.cryp13.scan_evidence import external_policy
        require(digest(trace["external"]["policy"]) == digest(external_policy(settings)))
    proof = trace["selection"]
    check_attempt(trace,proof)
    require(proof["cap"]==cap and proof["scanner_sha256"]==identity)
    require(trace["enriched_sha256"]==digest([snapshot(c) for c in candidates]))


# The producer recomputes the entry path before choosing an integrity floor.
ENTRY_PATH_KEYS = (
    "EARLY_ACCEL_MAX_1H_PCT","EARLY_ACCEL_MAX_5M_PCT",
    "EARLY_ACCEL_MIN_1H_PCT","EARLY_ACCEL_MIN_5M_PCT",
    "EARLY_ACCEL_MIN_5M_TRANSACTIONS","EARLY_ACCEL_MIN_5M_VOLUME",
    "EARLY_ACCEL_MIN_BUY_SELL_RATIO","EARLY_ACCEL_MIN_LIQUIDITY",
    "EARLY_ACCEL_MIN_SCORE","EARLY_ACCEL_MIN_SCORE_DELTA",
    "EARLY_ACCEL_MIN_VOLUME_ACCEL","MAX_BUY_1H_PCT",
    "MAX_BUY_5M_PCT","MIN_5M_TRANSACTIONS",
    "MIN_BUY_1H_PCT","MIN_BUY_5M_PCT",
    "MIN_BUY_5M_VOLUME","MIN_BUY_LIQUIDITY",
    "MIN_BUY_SCORE","MIN_BUY_SCORE_DELTA",
    "MIN_BUY_SELL_RATIO","MIN_BUY_VOLUME_ACCEL",
)


INTEGRITY_KEYS = (
    "EXECUTION_INTEGRITY_ENABLED","GECKOTERMINAL_ENABLED",
    "EARLY_MIN_ROUNDTRIP_RETURN_PCT","NORMAL_MIN_ROUNDTRIP_RETURN_PCT",
    "MIN_ROUNDTRIP_RETURN_PCT","EXEC_MAX_DEX_GECKO_DIVERGENCE_PCT",
    "EXEC_REQUIRE_GECKO_PRICE","EXEC_ROUNDTRIP_SAMPLES",
    "EXEC_ROUNDTRIP_SAMPLE_DELAY_SECONDS","EXEC_MAX_ROUNDTRIP_RETURN_PCT",
    "EXEC_MAX_ROUNDTRIP_SAMPLE_SPREAD_PCT","EXEC_MAX_JUPITER_CONSENSUS_DIVERGENCE_PCT",
    "EXEC_REQUIRE_JUPITER_PRICE_CONSENSUS",
)


def quote_policy(settings):
    values = {k:settings[k] for k in ENTRY_PATH_KEYS+INTEGRITY_KEYS if k in settings}
    require(all(type(v) in (int,float,bool,str) for v in values.values()))
    return MappingProxyType(values),digest(values)


def observe_quote_settings(settings,trace):
    """Compare every control read against the frozen policy. Never override a control value."""
    frozen,trace["quote_policy_sha256"] = quote_policy(settings)
    trace["quote_drift"] = False
    missing = object()

    class Reads:
        def __getitem__(self,key):
            try:
                value = settings[key]
            except KeyError:
                if key in frozen or key not in ENTRY_PATH_KEYS+INTEGRITY_KEYS:
                    trace["quote_drift"] = True
                raise
            expected = frozen.get(key,missing)
            if type(value) is not type(expected) or value!=expected:
                trace["quote_drift"] = True
            return value

        def get(self,key,default=None):
            try:
                return self[key]
            except KeyError:
                return default

    return Reads()


def coverage_manifest(producer,lab,settings):
    """Compare the scoring functions actually used with the supplied lab bytes."""
    require(type(producer) is str and re.fullmatch("[0-9a-f]{64}",producer))
    path = Path(lab.__file__)
    raw = path.read_bytes()
    source = _loaded(lab,path)
    require(source == lab._STRATEGY16_LAB_SOURCE_SHA256 == sha256(raw).hexdigest())
    frozen = {key:row for key,row in pilot_rows().items() if key.startswith(
        ("dec13.regime_filtered.score_floor.","dec13.regime_filtered.liquidity_usd."))}
    require(len(frozen) == 7 and digest(frozen) == digest(ARMS))
    terms = {key:identity(row) for key,row in frozen.items()}
    # Keep unrelated process settings and credentials out of the evidence.
    names = set(re.findall(r'["\'](PAPER_[A-Z0-9_]+)["\']',raw.decode("utf-8-sig")))
    scanner = import_module("market_scanner_2")
    uses_marks = "research.paper_mark_identity" in lab._current_price.__code__.co_names
    require(uses_marks == hasattr(scanner,"get_requested_pair"))
    scan = scanner_binding(scanner,settings)
    inputs = dict(scanner_sha256=scan,
                  quote_policy_sha256=quote_policy(settings)[1],
                  environment={k:os.getenv(k) for k in names},
                  models={k:asdict(v) for k,v in lab.MODEL_SPECS.items()},
                  sizes={k:settings.get(k) for k in ("NORMAL_TRADE_SIZE_USDC","EARLY_ACCEL_TRADE_SIZE_USDC")})
    modules = ("coverage_binding","cycle_guard","paper_hook","producer_capture","quote_coverage","scan_evidence",
               "trial_commit","regime_engine","regime_inputs","cycle_inputs","snapshot_join","fixture_evidence","pilot","screen")
    files = {k:_loaded(import_module("analysis.cryp13."+k),Path(__file__).with_name(k+".py"))
             for k in modules}
    return dict(mode="PAPER_ONLY",batch="regime-seven-coverage-v2",producer_sha256=producer,
                lab_sha256=source,scanner_sha256=scan,config_sha256=digest(inputs),modules_sha256=digest(files),
                terms_sha256=digest(terms))
