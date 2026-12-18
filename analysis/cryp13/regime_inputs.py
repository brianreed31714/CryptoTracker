"""Read-only prospective Regime screening. No runtime hook or order capability."""
from dataclasses import replace
from decimal import Decimal
from analysis.cryp13.cycle_inputs import controls, roundtrip
from analysis.cryp13.fixture_evidence import require
from analysis.cryp13.pilot import identity
from analysis.cryp13.screen import pilot_rows
import json

ARMS = {k:v for k,v in pilot_rows().items()
        if k.startswith(("dec13.regime_filtered.score_floor.",
                         "dec13.regime_filtered.liquidity_usd."))}


def screen_candidate(lab, candidates, mint, size, cache):
    from math import isfinite
    try:
        normalized = []
        for row in candidates:
            value = row["liquidity"]
            require(type(value) in (int,float,str))
            liquidity = float(value)
            require(isfinite(liquidity) and liquidity >= 0)
            normalized.append(dict(row,liquidity=liquidity))
        return _screen(lab,normalized,mint,size,cache)
    except (ValueError,KeyError,TypeError,ArithmeticError):
        return {key:dict(status="UNAVAILABLE",reasons=["invalid_cycle_input"],
                         definition=identity(row),quote=None,score=None,order_allowed=False)
                for key,row in ARMS.items()}


def _screen(lab, candidates, mint, size, cache):
    """Use the original model and its existing independent safety gates once per arm."""
    require(type(size) is Decimal and len(ARMS)==7)
    regime, votes = controls(lab,candidates,mint)
    candidate = next(row for row in candidates if row["token_address"]==mint)
    name = "regime_filtered"
    base = lab.MODEL_SPECS[name]
    score = votes[name]["score"]
    result = {}
    for key,row in ARMS.items():
        change = row["definition"]["change"]
        spec = replace(base,threshold=change.get("score_floor",base.threshold))
        safe, reasons = lab._model_safety_pass(name,candidate,spec,regime,score)
        reasons = list(reasons)
        if candidate["liquidity"] < change.get("liquidity_usd",0):
            reasons.append("pilot_liquidity_floor")
        status = "REJECT"
        quote = None
        if safe and not reasons:
            try:
                quote = roundtrip(cache,mint,size,spec.roundtrip_floor)
                status = "QUOTE_PRESENT"
            except (KeyError,TypeError,ValueError,ArithmeticError):
                status = "UNAVAILABLE"
                reasons.append("missing_or_invalid_roundtrip")
        result[key] = dict(status=status,reasons=reasons,definition=identity(row),
                           quote=quote,score=score,order_allowed=False)
    return result


def checked_regime(lab, record):
    # Regime does not depend on AI or whale enrichment. Compare every
    # Regime score directly, retaining the stricter three-vote consensus gate.
    from analysis.cryp13.cycle_inputs import measures
    universe = record["candidates"]
    require(len(universe) == len(record["scored"]) > 0)
    regime = lab._regime(universe)
    seen = set()
    for row, actual in zip(universe,record["scored"]):
        mint = row["token_address"]
        require(type(mint) is str and mint and mint not in seen and actual["mint"] == mint)
        seen.add(mint)
        require(type(row["momentum_state"]) is str and row["momentum_state"].strip())
        measures(row, ("price_usd","liquidity","price_5m","price_1h","quant_score_raw",
                       "score_delta","volume_acceleration","buy_sell_ratio_5m",
                       "buys_5m","sells_5m","volume_5m"))
        measures(actual["scores"], ("regime_filtered",))
        require(actual["scores"]["regime_filtered"] == lab._model_score(
            row,lab.MODEL_SPECS["regime_filtered"],regime))
    return regime
