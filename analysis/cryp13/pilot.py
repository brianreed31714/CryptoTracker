"""Provisional v1 signal screen. No provider, order routing, or runtime access."""
from fractions import Fraction
from math import isfinite
from analysis.cryp13.screen import pilot_rows
import json

VERSION = "dec17.provisional.v1.10956"
WHALE_SCALE = (120, 25, 100, 10)
WHALE_BASE = (60, 18, 14, 8)


def pilot_terms(row):
    arm = row["definition"]
    change = arm.get("change", {})
    terms = dict(version=VERSION, frozen=row["definition_sha256"])
    if arm["control"] == "Early Breakout":
        stop = change.get("stop_loss_pct", 4)
        hold = change.get("max_hold_minutes", 30)
        terms.update(stop=min(stop, 4), hold=min(hold, 30),
                     capped_control_equivalent=stop > 4 or hold > 30)
    if arm["control"] == "Whale Luna":
        terms.update(features=["quant", "whale", "ai", "social"], scale=WHALE_SCALE,
                     omission_base=WHALE_BASE, threshold=58,
                     score_arithmetic="decimal_inputs_rational_sum_float_output")
    return terms


def identity(row):
    from hashlib import sha256
    return sha256(json.dumps(pilot_terms(row),sort_keys=True).encode()).hexdigest()


def number(x):
    if type(x) not in (int, float) or not isfinite(x):
        raise ValueError("Missing measurement")
    return x


def flag(x):
    if type(x) is not bool:
        raise ValueError("Unobserved flag")
    return x


def whale_weights(change):
    names = ("quant", "whale", "ai", "social")
    weights = list(change.get("weights_pct", WHALE_BASE))
    if "omit_and_renormalize" in change:
        weights[names.index(change["omit_and_renormalize"])] = 0
    return dict(zip(names,weights))


def score_whale(change, obs):
    weights = whale_weights(change)
    # Normalize recorded decimal values exactly. Rounding each contribution
    # separately can reverse the stable order of mathematically tied mints.
    total = sum(w * min(1, max(0, Fraction(str(number(obs[k])))/scale))
                for (k,w),scale in zip(weights.items(),WHALE_SCALE) if w)
    return float(100 * total / sum(weights.values()))


def signal(arm, obs):
    group = arm["id"].split(".")[1]
    key = (obs["cycle"], obs["mint"])
    if not all(type(v) is str and v.strip() for v in key):
        raise ValueError("Missing event identity")
    base = obs["controls"][arm["control"]]
    if (base["cycle"], base["mint"]) != key or not flag(base["verified_asof"]):
        raise ValueError("Mismatched control")
    if not flag(base["independent_gates"]):
        return False
    change = arm.get("change", {})
    if group == "consensus":
        votes = []
        for name in arm["votes"]:
            vote = obs["controls"][name]
            if (vote["cycle"], vote["mint"]) != key or not flag(vote["verified_asof"]):
                raise ValueError("Invalid vote")
            votes.append(flag(vote["eligible"]))
        gate = not arm["require_risk_on"] or flag(obs["risk_on"])
        return gate and sum(votes) >= arm["min_votes"]
    if group == "whale_luna":
        return score_whale(change, obs) >= 58
    threshold = change.get("score_floor", 55 if group == "regime_filtered" else 62)
    passed = number(base["score"]) >= threshold
    if group == "regime_filtered":
        # Preserve independent risk-on constraints, including narrow breadth tests.
        passed &= flag(obs["risk_on"])
        if "liquidity_usd" in change:
            passed &= number(obs["liquidity_usd"]) >= change["liquidity_usd"]
        if set(change) & {"breadth_pct", "consecutive_samples", "strictly_rising"}:
            n = change.get("consecutive_samples", 2 if "strictly_rising" in change else 1)
            series = obs["scheduled_breadth"][-n:]
            if len(series) != n or not flag(obs["complete_consecutive_universe"]):
                raise ValueError("Missing breadth")
            if not all(0 <= number(x) <= 100 for x in series):
                raise ValueError("Invalid breadth")
            if "strictly_rising" in change:
                passed &= series[-1] > series[-2]
            else:
                floor = change["breadth_pct"] if "breadth_pct" in change else number(obs["control_floor"])
                passed &= all(x >= floor for x in series)
    elif group == "early_breakout":
        if "confirmations" in change:
            passed &= flag(obs["same_mint_previous_scheduled_qualified"])
        if "risk_on_only" in change:
            passed &= flag(obs["risk_on"])
        if "volume_ratio_floor" in change:
            from statistics import median
            volumes = obs["completed_volumes"]
            if len(volumes) != 13 or any(number(x)<0 for x in volumes) or median(volumes[:-1])<=0:
                raise ValueError("Invalid volume window")
            passed &= volumes[-1]/median(volumes[:-1]) >= change["volume_ratio_floor"]
        if "pullback_reacceleration" in change:
            a,b,c = map(number, obs["completed_closes"])
            if min(a,b,c)<=0:
                raise ValueError("Invalid close")
            passed &= b < a < c
    else:
        raise ValueError("Unknown group")
    return passed


def evaluate(obs):
    result = {}
    for key, row in pilot_rows().items():
        arm = row["definition"]
        try:
            status = "SIGNAL" if signal(arm, obs) else "NO_SIGNAL"
        except (KeyError, ValueError, TypeError, OverflowError):
            status = "UNAVAILABLE"
        result[key] = dict(version=VERSION, mint=obs.get("mint"), cycle=obs.get("cycle"), status=status, order_allowed=False,
                           definition=identity(row), constraint=("capped_control_equivalent" if pilot_terms(row).get("capped_control_equivalent") else row["reason"]))
    return result
