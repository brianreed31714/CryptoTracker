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
