"""Read-only extraction from an existing paper cycle. No quote callbacks."""
from decimal import Decimal
from dataclasses import replace
from math import isfinite
from hashlib import sha256
import json
from analysis.cryp13.snapshot_join import NAMES
from analysis.cryp13.fixture_evidence import require


def measures(candidate, fields):
    for key in fields:
        value = candidate[key]
        require(type(value) in (int, float) and isfinite(value))


def controls(lab, candidates, mint):
    require(len(candidates)>0)
    by_mint = {}
    for row in candidates:
        token = row["token_address"]
        require(type(token) is str and token and token not in by_mint)
        measures(row, ("liquidity","price_5m","quant_score_raw"))
        require(type(row["momentum_state"]) is str and row["momentum_state"].strip())
        by_mint[token] = row
    row = by_mint[mint]
    measures(row, ("price_usd","buys_5m","sells_5m","score_delta","volume_5m",
                   "volume_acceleration","buy_sell_ratio_5m","price_1h",
                   "whale_score_bonus","birdeye_smart_bonus","token_social_bonus"))
    ai = row["ai_confirmation_detail"]
    measures(ai, ("confidence",))
    require(ai["assessment"] in ("POSITIVE","NEGATIVE","NEUTRAL"))
    regime = lab._regime(candidates)
    votes = {}
    for name in NAMES:
        spec = lab.MODEL_SPECS[name]
        score = lab._model_score(row,spec,regime)
        eligible, reasons = lab._model_safety_pass(name,row,spec,regime,score)
        require(isfinite(score) and type(eligible) is bool and eligible == (not reasons))
        # Remove only the score comparison. The original vote remains unchanged.
        independent, _ = lab._model_safety_pass(
            name,row,replace(spec,threshold=score),regime,score)
        votes[name] = dict(score=score,eligible=eligible,reasons=list(reasons),
                           independent_gates=independent)
    return regime,votes


def _check_birdeye(mint, detail, rankings):
    """Compare the two pre-normalization lists with the producer's merge.

    The producer can synthesize zeros, infer a style or reuse cached values.
    A merged row by itself cannot distinguish those cases. This checks only
    field coverage, never origin, timing or the authenticity of the response.
    """
    order = ("smart_traders_no","net_flow")
    require(type(rankings) is dict and set(rankings)==set(order))
    matches = []
    for name in order:
        page = rankings[name]
        require(type(page) is list and len(page)<=20)
        seen = set()
        for raw in page:
            token = raw["token"]
            require(type(token) is str and token and token.strip()==token and token not in seen)
            seen.add(token)
            if token!=mint:
                continue
            measures(raw,order)
            require(type(raw["smart_traders_no"]) is int and raw["smart_traders_no"]>=0)
            require(type(raw["trader_style"]) is str and raw["trader_style"].strip())
            matches.append(raw)
    require(matches and detail["token"]==mint)
    measures(detail,order)
    require(type(detail["smart_traders_no"]) is int)
    require(detail["smart_traders_no"]==max(r["smart_traders_no"] for r in matches))
    require(detail["net_flow"]==matches[-1]["net_flow"])
    require(detail["trader_style"]==matches[-1]["trader_style"])


def _whale_features(row, rankings):
    """Read the enriched row before projection discards coverage information."""
    from analysis.cryp13.pilot import number
    values = {}
    try:
        quant = number(row["quant_score_raw"])
        if quant==number(row["momentum_score"]):
            values["quant"] = quant
    except (KeyError,ValueError,TypeError,ArithmeticError):
        pass
    try:
        mint = row["token_address"]
        activity = row["whale_activity"]
        # A symbol fallback can refer to a completely different token. Neither
        # a missing activity list nor an empty aggregate is an observed zero.
        require(type(activity) is list and activity)
        for a in activity:
            require(a["chain"]=="solana" and a["token_mint"]==mint and a["scoreable"] is True)
            measures(a,("points","age_minutes"))
            require(a["age_minutes"]>=0)
            require(type(a["confidence"]) is str)
            confidence = a["confidence"].strip().casefold()
            require(confidence in ("verified","verified-existing-watch"))
        _check_birdeye(mint,row["birdeye_smart_detail"],rankings)
        bonus = number(row["whale_score_bonus"])+number(row["birdeye_smart_bonus"])
        values["whale"] = number(bonus)
    except (KeyError,ValueError,TypeError,ArithmeticError):
        pass
    try:
        ai = row["ai_confirmation_detail"]
        require(ai["status"] in ("OK","CACHED"))
        require(ai["assessment"] in ("POSITIVE","NEUTRAL","NEGATIVE"))
        confidence = ai["confidence"]
        require(type(confidence) is int and 0<=confidence<=100)
        values["ai"] = confidence if ai["assessment"]=="POSITIVE" else 0
    except (KeyError,ValueError,TypeError):
        pass
    try:
        social = row["token_social_detail"]
        require(social["status"]=="OK")
        bonus = number(row["token_social_bonus"])
        require(number(social["bonus"])==bonus)
        values["social"] = bonus
    except (KeyError,ValueError,TypeError,ArithmeticError):
        pass
    return values


def whale_input_screen(lab, row, regime, *, birdeye_rankings=None):
    """Structural input coverage only. Cached values have no freshness credit."""
    from analysis.cryp13.pilot import identity, score_whale, whale_weights
    from analysis.cryp13.screen import pilot_rows
    owner = "whale_luna"
    spec = lab.MODEL_SPECS[owner]
    require(spec.threshold==58 and spec.roundtrip_floor==98.5 and spec.size_key=="NORMAL")
    require(type(row["token_address"]) is str and row["token_address"].strip())
    features = _whale_features(row,birdeye_rankings)
    decisions = {}
    for key,arm in pilot_rows().items():
        if not key.startswith("dec13.whale_luna."):
            continue
        change = arm["definition"]["change"]
        missing = [k for k,w in whale_weights(change).items() if w and k not in features]
        item = dict(terms_sha256=identity(arm),missing=missing,status="UNAVAILABLE",score=None)
        decisions[key] = item
        if missing:
            continue
        try:
            measures(row,("liquidity","buys_5m","sells_5m","price_5m","price_1h","price_usd"))
            require(type(row["momentum_state"]) is str and row["momentum_state"].strip())
            score = score_whale(change,features)
            passed,reasons = lab._model_safety_pass(owner,row,spec,regime,score)
            require(type(passed) is bool and passed==(not reasons))
            item.update(status="SIGNAL" if passed else "NO_SIGNAL",score=score)
        except (KeyError,ValueError,TypeError,ArithmeticError,AttributeError):
            item["missing"] = ["control_inputs"]
    require(len(decisions)==8)
    return dict(decisions=decisions,observed=sorted(features),freshness_verified=False,
                order_allowed=False,paper_execution_eligible=False)


def roundtrip(cache, mint, size, floor):
    """Keep observed raw legs. Never infer a standalone bid or a later liquidation."""
    require(type(size) is Decimal and size.is_finite() and size>0)
    raw = size*1000000
    require(raw == int(raw))
    key = f"{mint}|{size:.8f}"
    require(key in cache)
    check = cache[key]
    require(check["passed"] is True and check["reasons"] == [] and "error" not in check)
    samples = check["samples"]
    require(type(samples) is list and samples)
    legs = []
    for sample in samples:
        token, reverse = sample["token_raw"], sample["reverse_raw"]
        require(type(token) is int and type(reverse) is int and min(token,reverse)>0)
        pct = reverse/int(raw)*100
        require(isfinite(pct) and pct == sample["return_pct"] and pct >= floor)
        legs.append((pct,token,reverse))
    worst = min(legs, key=lambda leg:leg[0])
    require(worst[0] == check["worst_roundtrip_pct"])
    return dict(key=key, input_raw=int(raw), token_raw=worst[1], reverse_raw=worst[2],
                sample_digest=sha256(json.dumps(legs).encode()).hexdigest(),
                producer_authenticated=False, order_allowed=False)
