"""Isolated paper books sharing one control cycle."""
from dataclasses import asdict, replace
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
import os
import re
import statistics
from pathlib import Path
import sys
from time import monotonic, time

import paper_research_lab_v11_10 as main

WHALE_REGIME_ID = "whale_luna_regime_gate_v1"
WHALE_REGIME_FLAG = "PAPER_WHALE_REGIME_GATE_ENABLED"
RISK_ON_BOOKS = {
    WHALE_REGIME_ID: ("whale_luna", WHALE_REGIME_FLAG),
    "balanced_ev_risk_on_v1": ("balanced_ev", "PAPER_BALANCED_RISK_ON_ENABLED"),
    "flow_breakout_risk_on_v1": ("flow_breakout", "PAPER_FLOW_RISK_ON_ENABLED"),
    "fast_exit_risk_on_v1": ("fast_exit", "PAPER_FAST_EXIT_RISK_ON_ENABLED"),
}

ID = "dec13.regime_filtered.score_floor.1"
FLOOR60_ID = "dec13.regime_filtered.score_floor.2"
FLOOR65_ID = "dec13.regime_filtered.score_floor.3"
FLOOR70_ID = "dec13.regime_filtered.score_floor.4"
FLOORS = {ID: 55, FLOOR60_ID: 60, FLOOR65_ID: 65, FLOOR70_ID: 70}
LIQ20_ID = "dec13.regime_filtered.liquidity_usd.1"
LIQ50_ID = "dec13.regime_filtered.liquidity_usd.2"
LIQ100_ID = "dec13.regime_filtered.liquidity_usd.3"
LIQUIDITY = {LIQ20_ID: 20_000, LIQ50_ID: 50_000, LIQ100_ID: 100_000}
BREADTH8_ID = "dec13.regime_filtered.breadth_pct.1"
BREADTH12_ID = "dec13.regime_filtered.breadth_pct.2"
BREADTH16_ID = "dec13.regime_filtered.breadth_pct.3"
BREADTH20_ID = "dec13.regime_filtered.breadth_pct.4"
BREADTH = {BREADTH8_ID: 8, BREADTH12_ID: 12, BREADTH16_ID: 16, BREADTH20_ID: 20}
SAMPLES2_ID = "dec13.regime_filtered.consecutive_samples.1"
SAMPLES3_ID = "dec13.regime_filtered.consecutive_samples.2"
SAMPLES = {SAMPLES2_ID: 2, SAMPLES3_ID: 3}
RISING_ID = "dec13.regime_filtered.strictly_rising.1"
# Floor 62 replicates the parent for attribution checks.
EARLY_VOLUME_ID = "dec13.early_breakout.volume_ratio_floor.1"
VOLUME_FLOOR = 1.5
EARLY_PULLBACK_ID = "dec13.early_breakout.pullback_reacceleration.1"
BAR_VARIANTS = (EARLY_VOLUME_ID, EARLY_PULLBACK_ID)
EARLY62_ID = "dec13.early_breakout.score_floor.1"
EARLY68_ID = "dec13.early_breakout.score_floor.2"
EARLY74_ID = "dec13.early_breakout.score_floor.3"
EARLY_FLOORS = {EARLY68_ID: 68, EARLY74_ID: 74, EARLY62_ID: 62}
EARLY_RISK_ON_ID = "dec13.early_breakout.risk_on_only.1"
EARLY_STOP4_ID = "dec13.early_breakout.stop_loss_pct.1"
EARLY_STOP5_ID = "dec13.early_breakout.stop_loss_pct.2"
EARLY_STOP6_ID = "dec13.early_breakout.stop_loss_pct.3"
EARLY_HOLD30_ID = "dec13.early_breakout.max_hold_minutes.1"
EARLY_HOLD45_ID = "dec13.early_breakout.max_hold_minutes.2"
EARLY_HOLD60_ID = "dec13.early_breakout.max_hold_minutes.3"
EARLY_CONFIRM_ID = "dec13.early_breakout.confirmations.1"
CONSENSUS2_ID = "dec13.consensus.2.gate0"
CONSENSUS3_ID = "dec13.consensus.3.gate0"
CONSENSUS2_RISK_ID = "dec13.consensus.2.gate1"
CONSENSUS3_RISK_ID = "dec13.consensus.3.gate1"
VOTERS = ("regime_filtered", "whale_luna", "early_breakout")
CONSENSUS = {
    CONSENSUS2_ID: (2, False),
    CONSENSUS3_ID: (3, False),
    CONSENSUS2_RISK_ID: (2, True),
    CONSENSUS3_RISK_ID: (3, True),
}
WHALE1_ID = "dec13.whale_luna.weights_pct.1"
WHALE2_ID = "dec13.whale_luna.weights_pct.2"
WHALE3_ID = "dec13.whale_luna.weights_pct.3"
WHALE4_ID = "dec13.whale_luna.weights_pct.4"
WHALE_OMIT_QUANT_ID = "dec13.whale_luna.omit_and_renormalize.1"
WHALE_OMIT_WHALE_ID = "dec13.whale_luna.omit_and_renormalize.2"
WHALE_OMIT_AI_ID = "dec13.whale_luna.omit_and_renormalize.3"
WHALE_OMIT_SOCIAL_ID = "dec13.whale_luna.omit_and_renormalize.4"
WHALE_OMISSIONS = {
    WHALE_OMIT_QUANT_ID: "quant",
    WHALE_OMIT_WHALE_ID: "whale",
    WHALE_OMIT_AI_ID: "ai",
    WHALE_OMIT_SOCIAL_ID: "social",
}


def _without_whale_component(omitted):
    # Keep the other components in the frozen parent's proportions.
    parent = {"quant": 60, "whale": 18, "ai": 14, "social": 8}
    remaining = 100 - parent[omitted]
    return tuple(0 if key == omitted else value * 100 / remaining
                 for key, value in parent.items())


WHALE_WEIGHTS = {
    WHALE1_ID: (50, 35, 10, 5),
    WHALE2_ID: (50, 15, 30, 5),
    WHALE3_ID: (70, 22, 0, 8),
    WHALE4_ID: (60, 25, 15, 0),
    **{key: _without_whale_component(value) for key, value in WHALE_OMISSIONS.items()},
}
SOURCE = sha256(Path(__file__).read_bytes()).hexdigest()


def _breadth_snapshot(candidates, regime, quality_flags):
    # Count the parent's full liquidity universe before entry filtering.
    eligible = surging = missing = 0
    for c in candidates:
        liquidity = main._num(c.get("liquidity"), math.nan)
        if not math.isfinite(liquidity):
            missing += 1
            continue
        if liquidity < 20_000:
            continue
        eligible += 1
        momentum = str(c.get("momentum_state") or "")
        surging += momentum.upper() == "SURGING"
        score = c.get("quant_score_raw", c.get("momentum_score"))
        if (not momentum.strip() or not math.isfinite(main._num(c.get("price_5m"), math.nan))
                or not math.isfinite(main._num(score, math.nan))):
            missing += 1
    complete = (eligible > 0 and not missing and not quality_flags
                and regime["breadth"] == surging / eligible)
    return dict(breadth_surging=surging, breadth_eligible=eligible,
                breadth_missing=missing, breadth_complete=complete)


def _sample(book, candidates, quality, sequence):
    # The producer numbers scan attempts, including those that never reach
    # the lab. Only the previous published sample in this process can count.
    regime = book._regime(candidates)
    audit = _breadth_snapshot(candidates, regime, (quality or {}).get("flags"))
    previous, run = getattr(book, "_published_sample", (None, 0))
    valid = type(sequence) is int and sequence > 0
    adjacent = valid and previous is not None and sequence == previous + 1
    qualifies = (valid and (previous is None or sequence > previous)
                 and audit["breadth_complete"] and regime["name"] == "RISK_ON")
    return dict(audit, scan_sequence=sequence if valid else None,
                previous_sequence=previous, consecutive_scan=adjacent,
                risk_on_run=(run + 1 if adjacent else 1) if qualifies else 0)


def _rising_sample(book, candidates, quality, sequence):
    audit = _breadth_snapshot(candidates, book._regime(candidates), (quality or {}).get("flags"))
    prior = getattr(book, "_published_breadth", {})
    previous = prior.get("scan_sequence")
    valid = type(sequence) is int and sequence > 0
    adjacent = valid and previous is not None and sequence == previous + 1
    usable = valid and (previous is None or sequence > previous) and audit["breadth_complete"]
    comparable = adjacent and usable and prior["usable_snapshot"]
    # Compare full-universe fractions exactly even if the denominator changed.
    rising = None
    if comparable:
        rising = (audit["breadth_surging"] * prior["breadth_eligible"]
                  > prior["breadth_surging"] * audit["breadth_eligible"])
    return dict(audit, scan_sequence=sequence if valid else None, previous_sequence=previous,
                consecutive_scan=adjacent, usable_snapshot=usable,
                previous_surging=prior["breadth_surging"] if comparable else None,
                previous_eligible=prior["breadth_eligible"] if comparable else None,
                breadth_rising=rising)


def _consensus_votes(candidates, quality):
    # Recompute the three control signals before allocation. A missing ballot
    # cannot be replaced by a vote from a different mint, scan or replica.
    regime = main._regime(candidates)
    complete = _breadth_snapshot(candidates, regime, (quality or {}).get("flags"))["breadth_complete"]
    ballots = {}
    for c in candidates:
        mint = c.get("token_address")
        if not isinstance(mint, str) or not mint.strip():
            continue
        if mint in ballots or not complete:
            ballots[mint] = None
            continue
        ballots[mint] = None
        fields = ("price_usd", "price_5m", "price_1h", "liquidity", "buys_5m", "sells_5m",
                  "volume_5m", "volume_acceleration", "buy_sell_ratio_5m", "score_delta")
        if any(not math.isfinite(main._num(c.get(k), math.nan)) for k in fields):
            continue
        votes = {}
        for name in VOTERS:
            spec = main.MODEL_SPECS[name]
            score = main._model_score(c, spec, regime)
            if not math.isfinite(score):
                break
            votes[name], _ = main._model_safety_pass(name, c, spec, regime, score)
        if len(votes) == len(VOTERS):
            ballots[mint] = votes
    return ballots


def _completed_volumes(payload, mint, requested, received):
    """Latest fully closed UTC interval and the exact twelve preceding it."""
    if requested > received or requested // 300 != received // 300:
        raise ValueError("cutoff changed")
    if payload["meta"]["base"]["address"] != mint:
        raise ValueError("base mismatch")
    cutoff = int(received // 300) * 300
    samples = {}
    for row in payload["data"]["attributes"]["ohlcv_list"]:
        start, op, high, low, close, usd = row
        if type(start) is not int or start % 300 or start > cutoff:
            raise ValueError("invalid interval")
        if start == cutoff or start < cutoff - 13 * 300:
            continue
        if start in samples:
            raise ValueError("duplicate")
        if any(type(v) not in (int, float) or not math.isfinite(v)
               for v in (op, high, low, close, usd)):
            raise ValueError("invalid number")
        if usd < 0 or not 0 < low <= min(op, close) <= max(op, close) <= high:
            raise ValueError("invalid bar")
        samples[start] = usd
    if len(samples) != 13:
        raise ValueError("incomplete")
    ordered = [samples[cutoff - i * 300] for i in range(1, 14)]
    baseline = statistics.median(ordered[1:])
    if baseline <= 0 or not math.isfinite(baseline) or not math.isfinite(ordered[0] / baseline):
        raise ValueError("invalid median or ratio")
    return {"window_end_utc": cutoff, "volumes_usd": ordered,
            "median_usd": baseline, "ratio": ordered[0] / baseline}


def _pool_bars(pool):
    # Public market data only. No credentials, redirects, retries or gap filling.
    import http.client
    connection = http.client.HTTPSConnection("api.geckoterminal.com", timeout=2)
    try:
        connection.request("GET", f"/api/v2/networks/solana/pools/{pool}/ohlcv/minute"
                           "?aggregate=5&limit=15&currency=usd&token=base",
                           headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("bar provider unavailable")
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("oversize bar response")
        return json.loads(raw)
    finally:
        connection.close()


def _completed_closes(payload, mint, requested, received):
    """Three consecutive closed USD bars, oldest first. No volume test."""
    if requested > received or requested // 300 != received // 300:
        raise ValueError("cutoff changed")
    if payload["meta"]["base"]["address"] != mint:
        raise ValueError("base mismatch")
    cutoff = int(received // 300) * 300
    samples = {}
    for row in payload["data"]["attributes"]["ohlcv_list"]:
        start, op, high, low, close, _ = row
        if type(start) is not int or start % 300 or start > cutoff:
            raise ValueError("invalid interval")
        if start == cutoff or start < cutoff - 900:
            continue
        if start in samples:
            raise ValueError("duplicate")
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in (op, high, low, close)):
            raise ValueError("invalid number")
        if not 0 < low <= min(op, close) <= max(op, close) <= high:
            raise ValueError("invalid bar")
        samples[start] = close
    if len(samples) != 3:
        raise ValueError("incomplete")
    closes = [samples[cutoff - i * 300] for i in (3, 2, 1)]
    return {"window_end_utc": cutoff, "closes_usd": closes}


def _bar_inputs(candidates, settings, quality, variants):
    # Both filters follow the same ranking and share at most two pool reads
    # per scan. Resolve them independently before requesting execution quotes.
    audit = {variant: {} for variant in variants}
    pending = set(variants)
    reads = 0
    if ((quality or {}).get("flags") or not settings.get("GECKOTERMINAL_ENABLED", 1)
            or not main._bool_env("PAPER_RESEARCH_ENABLED", True)):
        return audit
    spec = main.MODEL_SPECS["early_breakout"]
    regime = main._regime(candidates)
    ranked = sorted(candidates, key=lambda c: main._model_score(c, spec, regime), reverse=True)
    boundary = int(time() // 300) * 300
    for c in ranked:
        score = main._model_score(c, spec, regime)
        if not math.isfinite(score) or not main._model_safety_pass(
                "early_breakout", c, spec, regime, score)[0]:
            continue
        mint, pool = c.get("token_address"), c.get("pair_address")
        # Preserve rank. An unresolved higher candidate cannot be skipped.
        if not all(isinstance(v, str) and re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", v)
                   for v in (mint, pool)) or sum(x.get("token_address") == mint for x in candidates) != 1:
            break
        if reads >= 2:
            for variant in pending:
                audit[variant][mint] = {"bar_status": "lookup_limit"}
            break
        before = time()
        if before // 300 * 300 != boundary:
            break
        try:
            reads += 1
            payload = _pool_bars(pool)
            received = time()
        except Exception:
            for variant in pending:
                audit[variant][mint] = {"bar_status": "unavailable", "pool": pool}
            break
        for variant in tuple(pending):
            parse = _completed_volumes if variant == EARLY_VOLUME_ID else _completed_closes
            try:
                data = parse(payload, mint, before, received)
            except (ValueError, TypeError, KeyError, IndexError, OverflowError):
                # Insufficient history for one arm need not invalidate the other.
                audit[variant][mint] = {"bar_status": "unavailable", "pool": pool}
                pending.remove(variant)
                continue
            item = dict(data, pool=pool, bar_status="complete", received_utc=received)
            audit[variant][mint] = item
            if _bar_status(item, received) == "pass":
                pending.remove(variant)
        if not pending:
            break
    return audit


def _bar_status(data, now):
    if data.get("bar_status") != "complete":
        return data.get("bar_status", "not_observed")
    if not data["received_utc"] <= now < data["window_end_utc"] + 300:
        return "stale"
    if "closes_usd" in data:
        a, b, c = data["closes_usd"]
        return "pass" if a > b and c > a else "no_reacceleration"
    return "pass" if data["ratio"] >= VOLUME_FLOOR else "below_floor"


def _early_confirmations(book, candidates, quality, sequence):
    # Use pre-allocation entry signals. Quote retries must never count as scans.
    previous, prior = getattr(book, "_published_early", (None, set()))
    valid = type(sequence) is int and sequence > 0
    adjacent = valid and previous is not None and sequence == previous + 1
    usable = valid and (previous is None or sequence > previous) and not (quality or {}).get("flags")
    qualified, seen = set(), set()
    if usable:
        spec = main.MODEL_SPECS["early_breakout"]
        regime = main._regime(candidates)
        for candidate in candidates:
            mint = candidate.get("token_address")
            if not isinstance(mint, str) or not mint.strip():
                continue
            if mint in seen:
                qualified.discard(mint)
                continue
            seen.add(mint)
            score = main._model_score(candidate, spec, regime)
            safe, _ = main._model_safety_pass("early_breakout", candidate, spec, regime, score)
            if safe and math.isfinite(score):
                qualified.add(mint)
    confirmed = qualified & prior if adjacent else set()
    audit = dict(scan_sequence=sequence if valid else None, previous_sequence=previous,
                 consecutive_scan=adjacent, usable_scan=bool(usable),
                 qualifying_mints=len(qualified), confirmed_mints=len(confirmed))
    return audit, qualified, confirmed


def _whale_score(candidate, weights):
    # Whale Luna weights the penalized balanced signal, not raw quant.
    # The public balanced score clips negatives too early for this blend.
    f = main._features(candidate)
    clip = main._clip
    penalty = (
        min(18, max(0, -f["delta"]) * .30)
        + min(12, max(0, 1 - f["volume_accel"]) * 12)
        + min(12, max(0, 1 - f["buy_sell"]) * 18)
        + min(15, max(0, f["price_5m"] - 12) * .9)
        + min(15, max(0, f["price_1h"] - 45) * .25)
    )
    balanced = 100 * (
        .30 * clip(f["quant"] / 120)
        + .20 * clip(f["delta"] / 60)
        + .15 * clip((f["volume_accel"] - 1) / 3)
        + .15 * clip((f["buy_sell"] - 1) / 1.5)
        + .10 * clip(f["tx5"] / 80)
        + .05 * clip(math.log10(max(f["volume_5m"], 1)) / 5)
        + .05 * clip(1 - abs(f["price_5m"] - 6) / 20)
    ) - penalty
    quant, whale, ai, social = weights
    return clip(quant / 100 * balanced + whale * clip(f["whale"] / 25)
                + ai * clip(f["ai_confidence"] / 100)
                + social * clip(f["token_social"] / 10), 0, 100)


@lru_cache(maxsize=len(FLOORS) + len(LIQUIDITY) + len(BREADTH) + len(SAMPLES) + len(EARLY_FLOORS) + len(WHALE_WEIGHTS) + len(CONSENSUS) + 15)
def _book(directory):
    # The lab uses module-level paths and models. Give the same source a private
    # namespace so the original globals, study observer and alert stream never change.
    variant = directory.name
    parent = main.MODEL_SPECS["regime_filtered"]
    if variant == WHALE_REGIME_ID:
        model = replace(main.MODEL_SPECS["whale_luna"], requires_risk_on=True)
        suffix = "whaleRegimeGateV1"
    elif variant in RISK_ON_BOOKS:
        parent_name = RISK_ON_BOOKS[variant][0]
        model = replace(main.MODEL_SPECS[parent_name], requires_risk_on=True)
        suffix = parent_name + "RiskOnV1"
    elif variant in LIQUIDITY:
        model = parent
        suffix = f"liquidity{LIQUIDITY[variant]}"
    elif variant in BREADTH:
        model = parent
        suffix = f"breadth{BREADTH[variant]}"
    elif variant in SAMPLES:
        model = parent
        suffix = f"samples{SAMPLES[variant]}"
    elif variant == RISING_ID:
        model = parent
        suffix = "rising"
    elif variant in EARLY_FLOORS:
        model = replace(main.MODEL_SPECS["early_breakout"], threshold=EARLY_FLOORS[variant])
        suffix = f"early{EARLY_FLOORS[variant]}"
    elif variant == EARLY_RISK_ON_ID:
        model = replace(main.MODEL_SPECS["early_breakout"], requires_risk_on=True)
        suffix = "earlyRiskOn"
    elif variant == EARLY_STOP4_ID:
        # The frozen 4% loss magnitude matches the parent's signed stop.
        model = replace(main.MODEL_SPECS["early_breakout"], stop_pct=-4)
        suffix = "earlyStop4"
    elif variant == EARLY_STOP5_ID:
        model = replace(main.MODEL_SPECS["early_breakout"], stop_pct=-5)
        suffix = "earlyStop5"
    elif variant == EARLY_STOP6_ID:
        model = replace(main.MODEL_SPECS["early_breakout"], stop_pct=-6)
        suffix = "earlyStop6"
    elif variant in CONSENSUS:
        quorum, risk_on = CONSENSUS[variant]
        model = replace(main.MODEL_SPECS["strict_baseline"], threshold=quorum,
                        requires_risk_on=risk_on, score_kind="consensus")
        suffix = f"consensus{quorum}gate{int(risk_on)}"
    elif variant == EARLY_CONFIRM_ID:
        model = main.MODEL_SPECS["early_breakout"]
        suffix = "earlyConfirm2"
    elif variant == EARLY_VOLUME_ID:
        model = main.MODEL_SPECS["early_breakout"]
        suffix = "earlyVolume15"
    elif variant == EARLY_PULLBACK_ID:
        model = main.MODEL_SPECS["early_breakout"]
        suffix = "earlyReaccel"
    elif variant == EARLY_HOLD30_ID:
        model = replace(main.MODEL_SPECS["early_breakout"], max_hold_minutes=30)
        suffix = "earlyHold30"
    elif variant == EARLY_HOLD45_ID:
        model = replace(main.MODEL_SPECS["early_breakout"], max_hold_minutes=45)
        suffix = "earlyHold45"
    elif variant == EARLY_HOLD60_ID:
        model = replace(main.MODEL_SPECS["early_breakout"], max_hold_minutes=60)
        suffix = "earlyHold60"
    elif variant in WHALE_WEIGHTS:
        model = main.MODEL_SPECS["whale_luna"]
        suffix = ("whaleOmit" + WHALE_OMISSIONS[variant].title() if variant in WHALE_OMISSIONS
                  else "whaleWeights" + variant.rsplit(".", 1)[-1])
    else:
        model = replace(parent, threshold=FLOORS[variant])
        suffix = str(FLOORS[variant])
    spec = spec_from_file_location(f"{__name__}._book{suffix}", main.__file__)
    book = module_from_spec(spec)
    sys.modules[spec.name] = book
    spec.loader.exec_module(book)
    if book._STRATEGY16_LAB_SOURCE_SHA256 != main._STRATEGY16_LAB_SOURCE_SHA256:
        raise ValueError("Loaded lab changed")
    book.MODEL_SPECS = {variant: model}
    book.DATA_DIR = directory
    for name in ("STATE_FILE", "OBS_FILE", "DECISION_FILE", "TRADE_FILE",
                 "SHADOW_TRADE_FILE", "EQUITY_FILE"):
        setattr(book, name, directory / getattr(book, name).name)

    # No experimental arms or extra raw-mark shadow positions in this book.
    book._bool_env = lambda key, default=True: (
        key != "PAPER_SHADOW_EXPERIMENTS_ENABLED" and main._bool_env(key, default))
    book._add_shadow_positions = lambda *args, **kwargs: None
    load, save, close = book._load_state, book._save_state, book._close_position
    identity = dict(spec=asdict(book.MODEL_SPECS[variant]), lab_sha256=book._STRATEGY16_LAB_SOURCE_SHA256,
                    helper_sha256=SOURCE)
    if variant in WHALE_WEIGHTS:
        weights = WHALE_WEIGHTS[variant]
        identity["weights_pct"] = list(weights)
        if variant in WHALE_OMISSIONS:
            identity["omit_and_renormalize"] = WHALE_OMISSIONS[variant]
        book._model_score = lambda candidate, spec, regime: _whale_score(candidate, weights)
    if variant in CONSENSUS:
        identity.update(voters=list(VOTERS), min_votes=quorum, require_risk_on=risk_on)

        def vote_count(candidate, spec, regime):
            votes = book._ballots.get(candidate.get("token_address"))
            return sum(votes.values()) if votes else 0

        book._model_score = vote_count
    if variant == EARLY_CONFIRM_ID:
        identity["confirmations"] = 2
        parent_gate = book._model_safety_pass

        def confirmation_gate(name, candidate, spec, regime, score):
            safe, reasons = parent_gate(name, candidate, spec, regime, score)
            if safe and candidate.get("token_address") not in book._confirmed:
                return False, ["consecutive_confirmations"]
            return safe, reasons

        book._model_safety_pass = confirmation_gate
    if variant in BAR_VARIANTS:
        if variant == EARLY_VOLUME_ID:
            parameter = "volume_ratio_floor"
            identity[parameter] = VOLUME_FLOOR
        else:
            parameter = "pullback_reacceleration"
            identity[parameter] = True
        parent_gate = book._model_safety_pass

        def bar_gate(name, candidate, spec, regime, score):
            safe, reasons = parent_gate(name, candidate, spec, regime, score)
            if safe and book._bar_checks.get(candidate.get("token_address")) != "pass":
                return False, [parameter]
            return safe, reasons

        book._model_safety_pass = bar_gate
    if variant in LIQUIDITY:
        minimum = LIQUIDITY[variant]
        identity["liquidity_usd"] = minimum
        parent_gate = book._model_safety_pass

        # Keep the market breadth universe and all parent safety rules intact.
        # The 20k arm replicates the control's inclusive entry floor.
        def liquidity_gate(name, candidate, spec, regime, score):
            safe, reasons = parent_gate(name, candidate, spec, regime, score)
            value = book._num(candidate.get("liquidity"))
            if safe and (not math.isfinite(value) or value < minimum):
                return False, ["liquidity_usd"]
            return safe, reasons

        book._model_safety_pass = liquidity_gate

    if variant in BREADTH:
        threshold = BREADTH[variant]
        identity["breadth_pct"] = threshold
        parent_regime = book._regime

        def breadth_regime(candidates):
            regime = parent_regime(candidates)
            if regime["name"] == "RISK_ON" and regime["breadth"] < threshold / 100:
                return dict(regime, name="NEUTRAL")
            return regime

        book._regime = breadth_regime

    if variant in SAMPLES:
        required = SAMPLES[variant]
        identity["consecutive_samples"] = required
        parent_gate = book._model_safety_pass

        def sample_gate(name, candidate, spec, regime, score):
            safe, reasons = parent_gate(name, candidate, spec, regime, score)
            if safe and book._sample_audit["risk_on_run"] < required:
                return False, ["consecutive_samples"]
            return safe, reasons

        book._model_safety_pass = sample_gate

    if variant == RISING_ID:
        identity["strictly_rising"] = True
        parent_gate = book._model_safety_pass

        def rising_gate(name, candidate, spec, regime, score):
            safe, reasons = parent_gate(name, candidate, spec, regime, score)
            if safe and book._sample_audit["breadth_rising"] is not True:
                return False, ["strictly_rising"]
            return safe, reasons

        book._model_safety_pass = rising_gate

    def load_book(seed):
        if not book.STATE_FILE.exists():
            if any(directory.glob("*.csv")):
                raise ValueError("Missing state for existing paper ledger")
            return load(seed)
        state = json.loads(book.STATE_FILE.read_text(encoding="utf-8"))
        if set(state["models"]) != {variant} or any(state.get(k) != v for k, v in identity.items()):
            raise ValueError("Paper book or configuration mismatch")
        if variant in RISK_ON_BOOKS:
            paired = state.get("paired_comparison", {})
            if paired.get("version") != 1 or set(paired.get("models", {})) != {RISK_ON_BOOKS[variant][0], "regime_filtered", variant}:
                raise ValueError("Missing prospective comparison baseline")
        return state

    def settle(name, model, position, price, reason, now, *, exit_value_usdc, exit_quote_status):
        # The parent applies its estimated round-trip cost when proceeds are absent.
        # Keep the mark explicitly labeled and leave executable proceeds blank.
        if exit_value_usdc is None or not math.isfinite(float(exit_value_usdc)):
            if not math.isfinite(price) or price <= 0:
                raise ValueError("No valid exit mark")
            return close(name, model, position, price, reason, now, None, "MARK_FALLBACK")
        return close(name, model, position, price, reason, now, exit_value_usdc, exit_quote_status)

    book._load_state = load_book
    book._save_state = lambda state: save({**state, **identity})
    book._close_position = settle
    return book


def run_with_floor55(candidates, settings, *, scan_sequence=None, **kwargs):
    """Run controls once. Only the controls can invoke the supplied providers."""
    if settings.get("LIVE_TRADING") is not False or os.getenv("PAPER_REGIME_FLOOR55_ENABLED") != "1":
        return main.run_paper_research(candidates, settings, **kwargs)
    # Keep original callbacks so this book can quote its own paper nomination.
    first_detection_callbacks = dict(kwargs)
    cache = {}
    variants = [variant for variant, floor in FLOORS.items()
                if os.getenv(f"PAPER_REGIME_FLOOR{floor}_ENABLED") == "1"]
    variants.extend(variant for variant, minimum in LIQUIDITY.items()
                    if os.getenv(f"PAPER_REGIME_LIQUIDITY{minimum}_ENABLED") == "1")
    variants.extend(variant for variant, pct in BREADTH.items()
                    if os.getenv(f"PAPER_REGIME_BREADTH{pct}_ENABLED") == "1")
    variants.extend(variant for variant, count in SAMPLES.items()
                    if os.getenv(f"PAPER_REGIME_SAMPLES{count}_ENABLED") == "1")
    if os.getenv("PAPER_REGIME_RISING_ENABLED") == "1":
        variants.append(RISING_ID)
    variants.extend(variant for variant, floor in EARLY_FLOORS.items()
                    if os.getenv(f"PAPER_EARLY_FLOOR{floor}_ENABLED") == "1")
    if os.getenv("PAPER_EARLY_RISK_ON_ENABLED") == "1":
        variants.append(EARLY_RISK_ON_ID)
    if os.getenv("PAPER_EARLY_STOP4_ENABLED") == "1":
        variants.append(EARLY_STOP4_ID)
    if os.getenv("PAPER_EARLY_HOLD30_ENABLED") == "1":
        variants.append(EARLY_HOLD30_ID)
    if os.getenv("PAPER_WHALE_WEIGHTS1_ENABLED") == "1":
        variants.append(WHALE1_ID)
    if os.getenv("PAPER_WHALE_WEIGHTS2_ENABLED") == "1":
        variants.append(WHALE2_ID)
    if os.getenv("PAPER_WHALE_WEIGHTS3_ENABLED") == "1":
        variants.append(WHALE3_ID)
    if os.getenv("PAPER_WHALE_WEIGHTS4_ENABLED") == "1":
        variants.append(WHALE4_ID)
    if os.getenv("PAPER_WHALE_OMIT_QUANT_ENABLED") == "1":
        variants.append(WHALE_OMIT_QUANT_ID)
    if os.getenv("PAPER_WHALE_OMIT_WHALE_ENABLED") == "1":
        variants.append(WHALE_OMIT_WHALE_ID)
    if os.getenv("PAPER_WHALE_OMIT_AI_ENABLED") == "1":
        variants.append(WHALE_OMIT_AI_ID)
    if os.getenv("PAPER_WHALE_OMIT_SOCIAL_ENABLED") == "1":
        variants.append(WHALE_OMIT_SOCIAL_ID)
    if os.getenv("PAPER_EARLY_CONFIRM2_ENABLED") == "1":
        variants.append(EARLY_CONFIRM_ID)
    if os.getenv("PAPER_CONSENSUS_2_GATE0_ENABLED") == "1":
        variants.append(CONSENSUS2_ID)
    if os.getenv("PAPER_CONSENSUS_3_GATE0_ENABLED") == "1":
        variants.append(CONSENSUS3_ID)
    if os.getenv("PAPER_CONSENSUS_2_GATE1_ENABLED") == "1":
        variants.append(CONSENSUS2_RISK_ID)
    if os.getenv("PAPER_CONSENSUS_3_GATE1_ENABLED") == "1":
        variants.append(CONSENSUS3_RISK_ID)
    if os.getenv("PAPER_EARLY_STOP5_ENABLED") == "1":
        variants.append(EARLY_STOP5_ID)
    if os.getenv("PAPER_EARLY_STOP6_ENABLED") == "1":
        variants.append(EARLY_STOP6_ID)
    if os.getenv("PAPER_EARLY_HOLD45_ENABLED") == "1":
        variants.append(EARLY_HOLD45_ID)
    if os.getenv("PAPER_EARLY_HOLD60_ENABLED") == "1":
        variants.append(EARLY_HOLD60_ID)
    bar_variants = []
    if os.getenv("PAPER_EARLY_VOLUME15_ENABLED") == "1":
        bar_variants.append(EARLY_VOLUME_ID)
    if os.getenv("PAPER_EARLY_REACCEL_ENABLED") == "1":
        bar_variants.append(EARLY_PULLBACK_ID)
    bars = {}
    if bar_variants:
        variants.extend(bar_variants)
        try:
            bars = _bar_inputs(candidates, settings, kwargs.get("data_quality"), bar_variants)
        except Exception:
            # Missing bars withhold these entries without affecting exits or controls.
            bars = {}
    control_baseline = None
    enabled_gates = [name for name, (_, flag) in RISK_ON_BOOKS.items() if os.getenv(flag) == "1"]
    if enabled_gates:
        variants.extend(enabled_gates)
        # Snapshot before the controls run; never reset or rewrite their books.
        seed = main._num(os.getenv("PAPER_STARTING_EQUITY_USDC", "15"), 15)
        control_baseline = main._load_state(seed)["models"]
    keys = {
        "price_lookup": lambda token: ("price", token),
        "integrity_lookup": lambda c, size: ("entry", c.get("token_address"), size),
        "exit_value_lookup": lambda p: ("exit", p.get("token_address"), p.get("entry_token_raw")),
    }
    observers = [_observer(v, candidates, settings, kwargs.get("data_quality"), keys, cache, scan_sequence, bars.get(v), control_baseline)
                 for v in variants]

    def record(lookup, key):
        def observed(*args):
            value = lookup(*args)
            # Decide while the actual shared quote is current. An unrelated
            # first quote can precede the exact token/size needed by this book.
            try:
                requested = key(*args)
                cache[requested] = monotonic(), value
            except (TypeError, AttributeError):
                # An uncacheable result must still reach its original caller.
                return value
            for receive, _ in observers:
                receive(requested)
            return value
        return observed

    for name, key in keys.items():
        if kwargs.get(name) is not None:
            kwargs[name] = record(kwargs[name], key)
    result = main.run_paper_research(candidates, settings, **kwargs)
    if result.get("models"):
        for _, publish in observers:
            publish(result)
        if os.getenv("PAPER_FIRST_DETECTION_MOMENTUM_ENABLED") == "1":
            try:
                from research.first_detection_momentum import ID as first_id, run
                result[first_id] = run(candidates, settings, scan_sequence=scan_sequence, **{
                    key: first_detection_callbacks.get(key) for key in
                    ("price_lookup", "integrity_lookup", "exit_value_lookup", "data_quality")})
            except Exception as exc:
                result["first_detection_momentum_v1"] = {
                    "status": "FAILED", "error_type": type(exc).__name__}
                print("  PAPER first_detection_momentum_v1 FAILED:", type(exc).__name__)
    return result


def _observer(variant, candidates, settings, data_quality, keys, cache, scan_sequence, samples=None, control_baseline=None):
    missing = set()
    staged = None
    failure = None
    confirmations = None
    ballots = None
    quote_age = None

    def receive(requested):
        nonlocal failure
        try:
            if failure is None and (staged is None or requested in missing):
                evaluate()
        except Exception as exc:
            failure = exc

    def fresh(key):
        nonlocal quote_age
        item = cache.get(key)
        age = monotonic() - item[0] if item else None
        if variant in BAR_VARIANTS and key[0] == "entry":
            quote_age = age
        if item and age <= 30:
            return item[1]
        missing.add(key)
        return None

    def entry(c, size):
        quote = fresh(keys["integrity_lookup"](c, size))
        if (not quote or quote.get("passed") is not True
                or not math.isfinite(main._num(quote.get("worst_roundtrip_pct")))
                or not quote.get("samples")
                or not all(main._num(s.get("token_raw")) > 0 for s in quote["samples"])):
            return {"error": "no_current_passing_quote"}
        return quote

    def evaluate():
        nonlocal staged, confirmations, ballots, quote_age
        quote_age = None
        missing.clear()
        book = _book(main.DATA_DIR / variant)
        if variant in BAR_VARIANTS:
            checked = time()
            book._bar_checks = {mint: _bar_status(data, checked)
                                for mint, data in (samples or {}).items()}
        if variant in SAMPLES:
            book._sample_audit = _sample(book, candidates, data_quality, scan_sequence)
        elif variant == RISING_ID:
            book._sample_audit = _rising_sample(book, candidates, data_quality, scan_sequence)
        elif variant == EARLY_CONFIRM_ID:
            if confirmations is None:
                confirmations = _early_confirmations(book, candidates, data_quality, scan_sequence)
            audit, qualified, book._confirmed = confirmations
        elif variant in CONSENSUS:
            if ballots is None:
                ballots = _consensus_votes(candidates, data_quality)
            book._ballots = ballots
        # Only the private module buffers writes. Each retry starts from
        # committed state, replacing the entire provisional decision.
        rows, states = [], []
        append, save = book._append_csv, book._save_state
        try:
            book._append_csv = lambda path, row: rows.append((path, row))
            book._save_state = states.append
            book._run_paper_research(
                [dict(c) for c in candidates], settings,
                price_lookup=lambda token: fresh(("price", token)),
                integrity_lookup=entry,
                exit_value_lookup=lambda pos: fresh(keys["exit_value_lookup"](pos)),
                data_quality=data_quality,
            )
        finally:
            book._append_csv, book._save_state = append, save
        state, = states
        if set(state["models"]) != {variant}:
            raise ValueError("Expected one isolated paper model")
        if variant in BREADTH:
            equity, = (row for path, row in rows if path == book.EQUITY_FILE)
            equity.update(_breadth_snapshot(candidates, state["last_regime"], equity["data_quality_flags"]))
        if variant in SAMPLES or variant == RISING_ID:
            equity, = (row for path, row in rows if path == book.EQUITY_FILE)
            equity.update(book._sample_audit)
            state["sample"] = book._sample_audit
        if variant == EARLY_CONFIRM_ID:
            state["confirmation_scan"] = audit
            for path, row in rows:
                if path == book.EQUITY_FILE:
                    row.update(audit)
                elif path == book.OBS_FILE:
                    mint = row["token_address"]
                    row.update(scan_sequence=audit["scan_sequence"],
                               confirmations=int(mint in qualified) + int(mint in book._confirmed))
        if variant in BAR_VARIANTS:
            for path, row in rows:
                if path == book.OBS_FILE or path == book.DECISION_FILE:
                    mint = row.get("token_address")
                    data = (samples or {}).get(mint, {})
                    row.update(scan_sequence=scan_sequence, pool_address=data.get("pool", ""),
                               bar_status=book._bar_checks.get(mint, "not_observed"),
                               evaluated_epoch_utc=checked, received_epoch_utc=data.get("received_utc", ""),
                               window_end_utc=data.get("window_end_utc", ""))
                    if variant == EARLY_PULLBACK_ID:
                        row["closes_usd"] = json.dumps(data["closes_usd"]) if "closes_usd" in data else ""
                    else:
                        row.update(volumes_usd=json.dumps(data["volumes_usd"]) if "volumes_usd" in data else "",
                                   median_usd=data.get("median_usd", ""), volume_ratio=data.get("ratio", ""))
                    if path == book.DECISION_FILE:
                        row["shared_entry_age_seconds"] = quote_age if quote_age is not None else ""
        if variant in CONSENSUS:
            for path, row in rows:
                if path == book.OBS_FILE:
                    votes = ballots.get(row["token_address"])
                    row.update(scan_sequence=scan_sequence, votes_observed=votes is not None)
                    for voter in VOTERS:
                        row["vote_" + voter] = int(votes[voter]) if votes else ""
        staged = book, rows, state

    def publish(result):
        try:
            if failure is not None:
                raise failure
            if staged is None:
                evaluate()
            book, rows, state = staged
            if variant in RISK_ON_BOOKS:
                rows.extend(_whale_regime_comparison(book, state, rows, control_baseline,
                                                     result, candidates, scan_sequence, data_quality))
            for path, row in rows:
                book._append_csv(path, row)
            book._save_state(state)
            if variant in SAMPLES:
                sample = state["sample"]
                book._published_sample = sample["scan_sequence"], sample["risk_on_run"]
            elif variant == RISING_ID:
                book._published_breadth = state["sample"]
            elif variant == EARLY_CONFIRM_ID:
                audit, qualified, _ = confirmations
                book._published_early = audit["scan_sequence"], qualified
            result[variant] = {"status": "EVALUATED"}
        except Exception as exc:
            result[variant] = {"status": "FAILED", "error": type(exc).__name__}
            print(f"  PAPER {variant} FAILED: {type(exc).__name__}")

    return receive, publish


def _whale_regime_comparison(book, state, rows, baseline, result, candidates, sequence, quality):
    """Prospective same-scan observations; no extra providers or control writes."""
    variant, = book.MODEL_SPECS
    parent_name = RISK_ON_BOOKS[variant][0]
    common_seed = variant != WHALE_REGIME_ID
    names = (parent_name, "regime_filtered", variant)
    models = {**{n: result["models"][n] for n in names[:2]}, **state["models"]}
    audit = state.get("paired_comparison")
    if audit is None:
        audit = dict(version=1, enrolled_at=state["last_cycle_at"], models={})
        for name in names:
            old = baseline[name] if name in baseline else dict(
                starting_equity=models[name]["starting_equity"], realized_pnl=0, completed=0)
            balance = old["starting_equity"] + old["realized_pnl"]
            audit["models"][name] = dict(baseline_pnl=old["realized_pnl"],
                baseline_balance=balance, baseline_closes=old["completed"],
                carry_in=bool(old.get("position")), peak=balance, drawdown_pct=0,
                eligible=0, rejected=0, gate_rejected=0, costs_usd=0, fallback_closes=0)
            if common_seed:
                audit["models"][name].update(peak=models[name]["starting_equity"], entries=0,
                    observed_cycles=0, exposed_cycles=0, by_regime={})
    regime = state["last_regime"]
    current = {str(c.get("token_address")): c for c in candidates}
    trades = list(result.get("trade_events", [])) + [r for p, r in rows if p == book.TRADE_FILE]
    output = []
    for name in names:
        model, item = models[name], audit["models"][name]
        spec = book.MODEL_SPECS[name] if name == variant else main.MODEL_SPECS[name]
        eligible = gate_rejected = 0
        for candidate in candidates:
            score = main._model_score(candidate, spec, regime)
            safe, _ = main._model_safety_pass(name, candidate, spec, regime, score)
            eligible += safe
            if name == variant:
                parent = main.MODEL_SPECS[parent_name]
                parent_safe, _ = main._model_safety_pass(parent_name, candidate, parent, regime, score)
                gate_rejected += parent_safe and not safe
        item["eligible"] += eligible
        item["rejected"] += len(candidates) - eligible
        item["gate_rejected"] += gate_rejected
        if common_seed:
            buys = sum(t.get("model") == name and t.get("action") == "BUY" for t in trades)
            item["entries"] += buys
            item["observed_cycles"] += 1
            item["exposed_cycles"] += bool(model.get("position"))
            bucket = item["by_regime"].setdefault(regime["name"], dict(eligible=0, rejected=0, buys=0))
            bucket["eligible"] += eligible
            bucket["rejected"] += len(candidates) - eligible
            bucket["buys"] += buys
        for trade in trades:
            if trade.get("model") == name and trade.get("action") == "SELL":
                item["costs_usd"] += main._num(trade["size_usdc"]) * main._num(trade["estimated_cost_pct"]) / 100
                item["fallback_closes"] += trade.get("exit_quote_status") != "EXECUTABLE_JUPITER"
        balance = model["starting_equity"] + model["realized_pnl"]
        pnl = model["realized_pnl"] - item["baseline_pnl"]
        comparison_balance = model["starting_equity"] + pnl if common_seed else balance
        item["peak"] = max(item["peak"], comparison_balance)
        dd = 100 * (1 - comparison_balance / item["peak"]) if item["peak"] > 0 else 0
        item["drawdown_pct"] = max(item["drawdown_pct"], dd)
        position = model.get("position")
        exposure = 0 if not position else ""
        if position:
            price = main._num(current.get(position["token_address"], {}).get("price_usd"))
            entry = main._num(position.get("entry_price"))
            if math.isfinite(price) and price > 0 and entry > 0:
                exposure = position["size_usdc"] * price / entry
        denominator = model["starting_equity"] if common_seed else item["baseline_balance"]
        output.append((book.DATA_DIR / "paired_cycles.csv", dict(
            timestamp=state["last_cycle_at"], enrolled_at=audit["enrolled_at"], model=name,
            scan_sequence=sequence, regime=regime["name"], equity=balance,
            paired_pnl_usd=pnl, paired_return_pct=100 * pnl / denominator if denominator > 0 else "",
            paired_closes=model["completed"] - item["baseline_closes"],
            paired_drawdown_pct=item["drawdown_pct"], costs_usd=item["costs_usd"],
            fallback_closes=item["fallback_closes"], carry_in=item["carry_in"],
            eligible=item["eligible"], rejected=item["rejected"], gate_rejected=item["gate_rejected"],
            open=bool(position), marked_exposure_usd=exposure,
            data_quality_flags=(quality or {}).get("flags", ""))))
        if common_seed:
            output[-1][1].update(common_seed=denominator, actual_opening_balance=item["baseline_balance"],
                entries=item["entries"], observed_cycles=item["observed_cycles"], exposed_cycles=item["exposed_cycles"],
                eligibility_by_regime=json.dumps(item["by_regime"], sort_keys=True))
    state["paired_comparison"] = audit
    return output
