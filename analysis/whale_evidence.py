"""CRYP-25/27 reproducible paper evidence. Stdlib, read-only sources, private outputs.

No trader imports, HTTP, broker calls, replay fills or production writes.
"""
import argparse
import bisect
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics

PARENTS = ("whale_luna", "regime_filtered", "balanced_ev")
WEIGHTS = {
    "dec13.whale_luna.weights_pct.1": (50, 35, 10, 5),
    "dec13.whale_luna.weights_pct.2": (50, 15, 30, 5),
    "dec13.whale_luna.weights_pct.3": (70, 22, 0, 8),
    "dec13.whale_luna.weights_pct.4": (60, 25, 15, 0),
    "dec13.whale_luna.omit_and_renormalize.1": (0, 45, 35, 20),
    "dec13.whale_luna.omit_and_renormalize.2": (6000/82, 0, 1400/82, 800/82),
    "dec13.whale_luna.omit_and_renormalize.3": (6000/86, 1800/86, 0, 800/86),
    "dec13.whale_luna.omit_and_renormalize.4": (6000/92, 1800/92, 1400/92, 0),
}
FEATURES = ("quant", "delta", "liquidity", "volume_5m", "volume_accel", "buy_sell",
            "tx5", "price_5m", "price_1h", "whale", "ai_confidence", "token_social")
SEED = 15.0
FRESH = timedelta(minutes=10)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError):
        return None


def stamp(value):
    return datetime.fromisoformat(value)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def write(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, allow_nan=False), encoding="utf-8")


def rows(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream, strict=True)


def export(path, records, fields=None):
    records = list(records)
    fields = fields or list(dict.fromkeys(k for row in records for k in row))
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def capture_csv(source, destination, predicate):
    """Read a fixed byte prefix; concurrent append cannot introduce future rows."""
    source, destination = Path(source), Path(destination)
    initial = source.stat()
    digest = hashlib.sha256()
    info = dict(source_path=str(source.resolve()), source_size_at_open=initial.st_size,
                source_mtime_at_open_ns=initial.st_mtime_ns, source_prefix_bytes=0, rows_seen=0, rows_kept=0)
    with source.open("rb") as raw, destination.open("x", encoding="utf-8", newline="") as output:
        remaining = initial.st_size
        def lines():
            nonlocal remaining
            first = True
            while remaining:
                line = raw.readline(remaining)
                remaining -= len(line)
                if not line:
                    break
                if not line.endswith(b"\n"):
                    break  # Never parse an in-progress final record.
                digest.update(line)
                info["source_prefix_bytes"] += len(line)
                yield line.decode("utf-8-sig" if first else "utf-8")
                first = False
        reader = csv.DictReader(lines(), strict=True)
        writer = csv.DictWriter(output, fieldnames=reader.fieldnames)
        writer.writeheader()
        for row in reader:
            require(None not in row and None not in row.values(), "partial/malformed source record")
            info["rows_seen"] += 1
            if predicate(row):
                writer.writerow(row)
                info["rows_kept"] += 1
    current = source.stat()
    require((initial.st_dev, initial.st_ino) == (current.st_dev, current.st_ino) and
            current.st_size >= initial.st_size, "source replaced/shrunk during capture")
    info.update(source_prefix_sha256=digest.hexdigest(), filtered_file=destination.name,
                filtered_sha256=sha(destination.read_bytes()), source_mtime_after_ns=current.st_mtime_ns)
    return info


def capture(root, eod, archives, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    require(output != root and not output.is_relative_to(root), "outputs cannot be inside production")
    require(not output.exists(), "use a new output directory; frozen evidence is never overwritten")
    output.mkdir(parents=True)
    inputs = output / "inputs"
    inputs.mkdir()
    accepted = read(eod)
    cutoff = stamp(accepted["date"] + "T16:00:00")
    manifest = dict(schema="cryp25-27-evidence-v1", captured_at_utc=datetime.now(timezone.utc).isoformat(),
        cutoff=cutoff.isoformat(), source_clock="UNAUTHENTICATED_NAIVE_LAB_CLOCK", inputs={},
        accepted_report_path=str(Path(eod).resolve()), accepted_report_sha256=sha(Path(eod).read_bytes()),
        expected_controls={m["model"]: {k: m.get(k) for k in ("balance", "seed", "seed_pct", "ending_timestamp")}
                           for m in accepted["models"] if m["model"] in PARENTS}, arms={})
    manifest["source_identity"] = {"helper_sha256":sha((root/"research/regime_floor55.py").read_bytes()),
                                   "lab_sha256":sha((root/"paper_research_lab_v11_10.py").read_bytes())}
    def keep_main(row):
        return row["model"] in PARENTS and stamp(row["timestamp"]) <= cutoff
    for key, suffix in (("trades", "-paper_trades.csv"), ("equity", ".csv")):
        expected = accepted["source_hashes"][key]
        path = Path(archives) / (expected + suffix)
        require(sha(path.read_bytes()) == expected, "accepted source archive digest mismatch")
        manifest["inputs"]["main_" + key] = capture_csv(path, inputs / ("main_" + key + ".csv"), keep_main)
    first_samples = []
    for index, (name, weights) in enumerate(WEIGHTS.items(), 1):
        folder = root / "data/paper_research" / name
        raw = (folder / "state.json").read_bytes()
        state = json.loads(raw)
        require(all(state.get(k)==v for k,v in manifest["source_identity"].items()), "enrolled source identity drift")
        require(set(state["models"]) == {name} and state["spec"] == dict(
            threshold=58, roundtrip_floor=98.5, stop_pct=-5, grace_minutes=5,
            runner_activate_pct=8, trail_pct=6, max_hold_minutes=60,
            size_key="NORMAL", requires_risk_on=False, score_kind="whale_ai"), "wrong enrolled arm specification")
        require(all(abs(a-b) < 1e-9 for a, b in zip(state["weights_pct"], weights)) and
                len(state["weights_pct"]) == 4, "wrong enrolled arm weights")
        (inputs / f"arm{index}_state.json").write_bytes(raw)
        manifest["arms"][name] = dict(index=index, weights=list(weights), state_file=f"arm{index}_state.json",
            state_sha256=sha(raw), helper_sha256=state["helper_sha256"], lab_sha256=state["lab_sha256"],
            created_at=state.get("created_at"), current_last_cycle=state["last_cycle_at"])
        for key, filename in (("equity", "model_equity.csv"), ("trades", "paper_trades.csv"),
                              ("observations", "candidate_observations.csv"), ("decisions", "model_decisions.csv")):
            source = folder / filename
            destination = inputs / f"arm{index}_{key}.csv"
            logical = f"arm{index}_{key}"
            if source.exists():
                manifest["inputs"][logical] = capture_csv(source, destination,
                    lambda row: stamp(row["timestamp"]) <= cutoff)
            else:
                require(key == "trades", "missing enrolled arm evaluation evidence")
                manifest["inputs"][logical] = dict(missing=True, filtered_file=destination.name,
                    reason="no trade file; cutoff equity/position reconciliation must establish observed zero")
            if key == "equity":
                values = list(rows(destination))
                require(values and all(r["model"] == name for r in values), "missing/wrong arm equity")
                first_samples.append(stamp(values[0]["timestamp"]))
    manifest["attribution_common_start"] = max(first_samples).isoformat()
    start = max(first_samples) - timedelta(minutes=10)
    for key, filename in (("observations", "candidate_observations.csv"), ("decisions", "model_decisions.csv")):
        manifest["inputs"]["main_" + key] = capture_csv(root / "data/paper_research" / filename,
            inputs / ("main_" + key + ".csv"),
            lambda row: start <= stamp(row["timestamp"]) <= cutoff and
                        ("model" not in row or row["model"] in PARENTS))
    write(output / "manifest.json", manifest)
    return manifest


def load_inputs(directory):
    directory = Path(directory)
    manifest = read(directory / "manifest.json")
    data = {}
    for name, spec in manifest["inputs"].items():
        if spec.get("missing"):
            data[name] = []
        else:
            p = directory / "inputs" / spec["filtered_file"]
            require(sha(p.read_bytes()) == spec["filtered_sha256"], "frozen input digest mismatch")
            data[name] = list(rows(p))
    for arm in manifest["arms"].values():
        require(sha((directory / "inputs" / arm["state_file"]).read_bytes()) == arm["state_sha256"], "state snapshot drift")
    return manifest, data


def near_target(row, targets, tolerance=30):
    points=targets.get(row.get("token_address"), [])
    if not points:
        return False
    point=stamp(row["timestamp"])
    index=bisect.bisect_left(points,point)
    return any(abs((point-p).total_seconds())<=tolerance for p in points[max(0,index-1):index+1])


def capture_history(root, directory):
    root,directory=Path(root).resolve(),Path(directory).resolve()
    require(not directory.is_relative_to(root), "private outputs cannot be in production")
    original=read(directory/"manifest.json")
    output=directory/"historical"
    require(not output.exists(), "historical supplement is immutable; use a new capture")
    output.mkdir()
    inputs=output/"inputs"
    inputs.mkdir()
    cutoff=stamp(original["cutoff"])
    manifest=dict(schema="cryp25-historical-supplement-v1",cutoff=original["cutoff"],
        captured_at_utc=datetime.now(timezone.utc).isoformat(),inputs={},arms={},
        parent_manifest_sha256=sha((directory/"manifest.json").read_bytes()),
        method="All retained original Whale Luna ENTER/REJECT decisions; same-mint candidate logging within fixed 30s neighborhoods. Later/ambiguous joins remain unsuitable for replay.")
    manifest["inputs"]["main_decisions"]=capture_csv(root/"data/paper_research/model_decisions.csv",inputs/"decisions.csv",
        lambda r:r["model"]=="whale_luna" and r["action"] in ("ENTER","REJECT") and stamp(r["timestamp"])<=cutoff)
    targets=defaultdict(list)
    for r in rows(inputs/"decisions.csv"):
        targets[r["token_address"]].append(stamp(r["timestamp"]))
    targets={k:sorted(v) for k,v in targets.items()}
    manifest["inputs"]["main_observations"]=capture_csv(root/"data/paper_research/candidate_observations.csv",inputs/"observations.csv",
        lambda r:stamp(r["timestamp"])<=cutoff and near_target(r,targets))
    write(output/"manifest.json",manifest)
    return manifest


def close_rows(trades):
    result = []
    for row in trades:
        if row["action"] != "SELL":
            continue  # A final staged SELL already includes its partial profits once.
        pnl, size, ret = [number(row.get(k)) for k in ("realized_pnl_usd", "size_usdc", "net_return_pct")]
        require(pnl is not None and size is not None and size > 0 and ret is not None, "invalid close accounting")
        require(abs(pnl - size * ret / 100) < 2e-6, "net-return/position-size reconciliation failed")
        entry = stamp(row["entry_time"]) if row.get("entry_time") else None
        end = stamp(row["timestamp"])
        require(entry is None or entry <= end, "negative holding time")
        result.append(dict(row, pnl=pnl, size=size, ret=ret,
            holding_seconds=(end-entry).total_seconds() if entry else None,
            cohort=(row["token_address"], row.get("entry_time", ""))))
    return result


def drawdown(values):
    peak = maximum = 0.0
    for value in values:
        require(math.isfinite(value), "nonfinite equity")
        peak = max(peak, value)
        maximum = max(maximum, 100 * (1-value/peak) if peak > 0 else 0)
    return maximum


def mean(values):
    return statistics.mean(values) if values else None


def median(values):
    return statistics.median(values) if values else None


def metrics(closes):
    pnls = [r["pnl"] for r in closes]
    wins, losses = [[x for x in pnls if x > 0], [x for x in pnls if x < 0]]
    gains, loss = sum(wins), -sum(losses)
    pnl = sum(pnls)
    costs = [r["size"]*number(r.get("estimated_cost_pct"))/100 for r in closes if number(r.get("estimated_cost_pct")) is not None]
    return dict(closes=len(closes), wins=len(wins), losses=len(losses), breakevens=pnls.count(0),
        win_rate_pct=100*len(wins)/len(closes) if closes else None,
        net_pnl=pnl, seed_reference_return_pct=100*pnl/SEED,
        mean_win_usd=mean(wins), median_win_usd=median(wins), mean_loss_usd=mean(losses), median_loss_usd=median(losses),
        mean_win_pct=mean([r["ret"] for r in closes if r["pnl"] > 0]), median_win_pct=median([r["ret"] for r in closes if r["pnl"] > 0]),
        mean_loss_pct=mean([r["ret"] for r in closes if r["pnl"] < 0]), median_loss_pct=median([r["ret"] for r in closes if r["pnl"] < 0]),
        payoff_ratio=mean(wins)/abs(mean(losses)) if wins and losses else None,
        profit_factor=gains/loss if loss else None, profit_factor_note=None if loss else "undefined: no observed losses",
        expectancy_usd=mean(pnls), mean_trade_return_pct=mean([r["ret"] for r in closes]), median_trade_return_pct=median([r["ret"] for r in closes]),
        largest_win=max(wins) if wins else None, largest_loss=min(losses) if losses else None,
        gross_gains=gains, gross_losses=loss, mean_hold_minutes=mean([r["holding_seconds"]/60 for r in closes if r["holding_seconds"] is not None]),
        modeled_cost_usd=sum(costs) if len(costs)==len(closes) else None,
        known_modeled_cost_usd=sum(costs),cost_record_count=len(costs),missing_cost_records=len(closes)-len(costs),
        median_hold_minutes=median([r["holding_seconds"]/60 for r in closes if r["holding_seconds"] is not None]),
        missing_holding_times=sum(r["holding_seconds"] is None for r in closes),
        exact_cohorts=len({r["cohort"] for r in closes}), token_mints=len({r["token_address"] for r in closes}),
        quote_labels=dict(Counter(r.get("exit_quote_status") or "UNRECORDED" for r in closes)),
        pnl_by_quote_label={label:sum(r["pnl"] for r in closes if (r.get("exit_quote_status") or "UNRECORDED")==label)
            for label in sorted({r.get("exit_quote_status") or "UNRECORDED" for r in closes})},
        recorded_executable_quote_only_pnl=sum(r["pnl"] for r in closes if r.get("exit_quote_status")=="EXECUTABLE_JUPITER"),
        regimes=dict(Counter(r.get("entry_regime") or "UNRECORDED" for r in closes)))


def concentration(closes, cohort_mapping=None):
    total = sum(r["pnl"] for r in closes)
    gross = sum(max(0, r["pnl"]) for r in closes)
    winners = sorted([r["pnl"] for r in closes if r["pnl"] > 0], reverse=True)
    groups, tokens = defaultdict(float), defaultdict(float)
    for r in closes:
        groups[cohort_mapping.get(r["cohort"],r["cohort"]) if cohort_mapping is not None else r["cohort"]] += r["pnl"]
        tokens[r["token_address"]] += r["pnl"]
    profitable = sorted([v for v in groups.values() if v > 0], reverse=True)
    result = []
    for n in (1, 3, 5):
        enough = len(profitable) >= n
        removed = sum(profitable[:n]) if enough else None
        share = sum(winners[:n]) if len(winners) >= n else None
        result.append(dict(remove_groups=n, available_profitable_groups=len(profitable), sufficient=enough,
            removed_pnl=removed, remaining_pnl=total-removed if enough else None,
            remaining_seed_return_pct=100*(total-removed)/SEED if enough else None,
            winner_share_gross_pct=100*share/gross if share is not None and gross else None,
            winner_share_net_pct=100*share/total if share is not None and total > 0 else None))
    top = max(tokens, key=tokens.get) if tokens and max(tokens.values()) > 0 else None
    return dict(removals=result, top_profitable_mint=top, top_mint_pnl=tokens.get(top),
        excluding_top_mint_pnl=total-tokens[top] if top is not None else None,
        excluding_top_mint_seed_return_pct=100*(total-tokens[top])/SEED if top is not None else None,
        top_contributors=[dict(token=r["token_address"], symbol=r.get("symbol"), entry_time=r.get("entry_time"),
             close_time=r["timestamp"], pnl=r["pnl"], net_trade_return_pct=r["ret"], quote=r.get("exit_quote_status") or "UNRECORDED")
             for r in sorted(closes, key=lambda x:x["pnl"], reverse=True)[:10]])


def asof(equity, when):
    eligible = [r for r in equity if stamp(r["timestamp"]) <= when]
    if not eligible:
        return None
    row = eligible[-1]
    return row if when - stamp(row["timestamp"]) <= FRESH and not row.get("data_quality_flags") else None


def concentration_report(manifest, data):
    cutoff = stamp(manifest["cutoff"])
    report = dict(cutoff=manifest["cutoff"], source_clock=manifest["source_clock"], strategies={}, weekly=[],
                  marked_drawdown=None, marked_note="No comparable authenticated quote-backed historical marked-equity series is established by these realized-ledger inputs.")
    all_closes=close_rows([r for r in data["main_trades"] if stamp(r["timestamp"])<=cutoff])
    correlated=cohort_ids(all_closes)
    report["cross_strategy_cohorts"]=dict(trades=len(all_closes), exact_mint_entry_cohorts=len({r["cohort"] for r in all_closes}),
        anchored_five_minute_same_mint_cohorts=len(set(correlated.values())),
        statistical_independence="NOT_ESTABLISHED", method="exact mint/entry identities, plus fixed 300-second anchored same-mint sensitivity")
    series = {}
    for name in PARENTS:
        trade_rows = [r for r in data["main_trades"] if r["model"] == name and stamp(r["timestamp"])<=cutoff]
        closes = close_rows(trade_rows)
        equity = sorted([r for r in data["main_equity"] if r["model"] == name and stamp(r["timestamp"])<=cutoff], key=lambda r:r["timestamp"])
        require(equity, "missing original equity history")
        series[name] = equity
        values = [number(r["equity"]) for r in equity]
        require(all(v is not None for v in values), "invalid equity evidence")
        m = metrics(closes)
        expected = manifest["expected_controls"][name]
        ending = asof(equity, cutoff)
        require(ending is not None and expected["seed"] == SEED, "missing fresh EOD/seed evidence")
        reconciliation = float(ending["equity"]) - SEED - m["net_pnl"]
        require(abs(float(ending["equity"]) - expected["balance"]) < 2e-6, "accepted EOD balance mismatch")
        known = set()
        anomalies = []
        for r in trade_rows:
            key = (r["token_address"], r.get("entry_time", ""))
            if r["action"] == "BUY":
                if key in known:
                    anomalies.append("duplicate entry identity")
                known.add(key)
            elif r["action"] == "SELL":
                if key not in known:
                    anomalies.append("close without recorded opening BUY")
                known.discard(key)
        dates = {stamp(r["timestamp"]).date() for r in equity}
        day = stamp(equity[0]["timestamp"]).date()
        missing = []
        while day <= cutoff.date():
            if day not in dates:
                missing.append(day.isoformat())
            day += timedelta(days=1)
        ordered = [stamp(r["timestamp"]) for r in equity]
        longest_gap = max(((b-a).total_seconds() for a,b in zip(ordered,ordered[1:])), default=0)
        span_days = (cutoff-stamp(equity[0]["timestamp"])).total_seconds()/86400
        exposure_seconds = union_duration([(stamp(r["entry_time"]),stamp(r["timestamp"])) for r in closes if r.get("entry_time")], stamp(equity[0]["timestamp"]),cutoff)
        all_exposure = union_duration([(stamp(r["entry_time"]),stamp(r["timestamp"])) for r in closes if r.get("entry_time")]+
            [(stamp(entry),cutoff) for _,entry in known if entry],stamp(equity[0]["timestamp"]),cutoff)
        m.update(first_observation=equity[0]["timestamp"], last_observation=ending["timestamp"],
            first_observed_equity=values[0], ending_realized_balance=float(ending["equity"]),
            recorded_seed=SEED, accepted_seed_return_pct=expected["seed_pct"], ledger_reconciliation_difference=reconciliation,
            realized_sampled_drawdown_pct=drawdown(values), missing_observation_days=missing,
            maximum_observation_gap_hours=longest_gap/3600, observed_days=len(dates),
            closes_per_calendar_span_day=len(closes)/span_days if span_days else None,
            closed_trade_exposure_hours=exposure_seconds/3600,
            closed_trade_exposure_pct_of_span=100*exposure_seconds/(span_days*86400) if span_days else None,
            known_position_exposure_hours=all_exposure/3600,
            known_position_exposure_pct_of_span=100*all_exposure/(span_days*86400) if span_days else None,
            open_count_matches_equity=bool(known)==bool(ending.get("open_symbol")),
            open_entry_keys=[list(k) for k in sorted(known)], ledger_anomalies=dict(Counter(anomalies)),
            cost_sensitivity=[dict(extra_roundtrip_pct=p, pnl_after_extra_cost=m["net_pnl"]-sum(r["size"] for r in closes)*p/100,
                seed_return_pct_after_extra_cost=100*(m["net_pnl"]-sum(r["size"] for r in closes)*p/100)/SEED) for p in (.1,.5,1)],
            concentration=concentration(closes),
            five_minute_cohort_count=len({correlated.get(r["cohort"]) for r in closes}),
            concentration_five_minute_sensitivity=concentration(closes,correlated),
            by_entry_regime={regime:metrics([r for r in closes if (r.get("entry_regime") or "UNRECORDED")==regime]) for regime in m["regimes"]})
        report["strategies"][name] = m
    common = max(stamp(eq[0]["timestamp"]) for eq in series.values())
    report["common_interval"] = dict(start=common.isoformat(), end=cutoff.isoformat(), models={})
    luna = close_rows([r for r in data["main_trades"] if r["model"]=="whale_luna" and stamp(r["timestamp"])<=cutoff])
    examples = {"calendar_day":[r for r in luna if r["timestamp"][:10]=="2026-12-19"],
        "eod_window":[r for r in luna if "2026-12-18T16:00:00"<r["timestamp"]<="2026-12-19T16:00:00"]}
    report["dec19_whale_reconciliation_example"] = {k:dict(closes=len(v),pnl=sum(r["pnl"] for r in v),
        trades=[dict(symbol=r.get("symbol"),timestamp=r["timestamp"],pnl=r["pnl"],net_trade_return_pct=r["ret"]) for r in v]) for k,v in examples.items()}
    for name, equity in series.items():
        opening, ending = asof(equity,common), asof(equity,cutoff)
        report["common_interval"]["models"][name] = dict(opening=number(opening["equity"]) if opening else None,
            ending=number(ending["equity"]) if ending else None,
            return_pct=100*(float(ending["equity"])/float(opening["equity"])-1) if opening and ending and float(opening["equity"])>0 else None)
    first = min(stamp(eq[0]["timestamp"]) for eq in series.values())
    boundary = first.replace(hour=16, minute=0, second=0, microsecond=0)
    boundary += timedelta(days=(6-boundary.weekday())%7)
    if boundary < first:
        boundary += timedelta(days=7)
    while boundary <= cutoff:
        start = boundary-timedelta(days=7)
        for name, equity in series.items():
            opening, ending = asof(equity,start),asof(equity,boundary)
            closed = close_rows([r for r in data["main_trades"] if r["model"]==name and start < stamp(r["timestamp"]) <= boundary])
            delta = float(ending["equity"])-float(opening["equity"]) if opening and ending else None
            report["weekly"].append(dict(model=name,start=start.isoformat(),end=boundary.isoformat(),
                opening=number(opening["equity"]) if opening else None,ending=number(ending["equity"]) if ending else None,
                return_pct=100*delta/float(opening["equity"]) if delta is not None and float(opening["equity"])>0 else None,
                observed_closes=len(closed),observed_pnl=sum(r["pnl"] for r in closed),balance_delta=delta,
                reconciliation_difference=delta-sum(r["pnl"] for r in closed) if delta is not None else None))
        boundary += timedelta(days=7)
    return report


def union_duration(intervals, start, end):
    merged = []
    for left,right in sorted((max(a,start),min(b,end)) for a,b in intervals if b>start and a<end):
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1],right))
        else:
            merged.append((left,right))
    return sum((b-a).total_seconds() for a,b in merged)


def components(row, weights=(60,18,14,8)):
    values = {k:number(row.get(k)) for k in FEATURES}
    if any(v is None for v in values.values()):
        return None
    f = values
    clip = lambda x:max(0,min(1,x))
    penalty = (min(18,max(0,-f["delta"])*.30) + min(12,max(0,1-f["volume_accel"])*12)
        + min(12,max(0,1-f["buy_sell"])*18) + min(15,max(0,f["price_5m"]-12)*.9)
        + min(15,max(0,f["price_1h"]-45)*.25))
    balanced = 100*(.30*clip(f["quant"]/120)+.20*clip(f["delta"]/60)
        +.15*clip((f["volume_accel"]-1)/3)+.15*clip((f["buy_sell"]-1)/1.5)
        +.10*clip(f["tx5"]/80)+.05*clip(math.log10(max(f["volume_5m"],1))/5)
        +.05*clip(1-abs(f["price_5m"]-6)/20))-penalty
    normalized = (balanced/100,clip(f["whale"]/25),clip(f["ai_confidence"]/100),clip(f["token_social"]/10))
    contributions = [a*b for a,b in zip(normalized,weights)]
    score = max(0,min(100,sum(contributions)))
    return dict(zip(("quant_normalized","whale_normalized","ai_normalized","social_normalized"),normalized),
        **dict(zip(("quant_contribution","whale_contribution","ai_contribution","social_contribution"),contributions)),
        score=score,clip_adjustment=score-sum(contributions))


def availability(value, component):
    x = number(value)
    if x is None:
        return "ABSENT_OR_NONFINITE"
    if x > 0:
        return "POSITIVE_LOGGED_INPUT_SOURCE_AGE_UNKNOWN"
    if x < 0:
        return "NONPOSITIVE_LOGGED_INPUT_SOURCE_PRESENCE_UNKNOWN"
    return "ZERO_CONFLATES_MISSING_NONPOSITIVE_OR_ZERO" if component=="ai_confidence" else "ZERO_SOURCE_PRESENCE_UNKNOWN"


def eligible(row, score):
    needed = [number(row.get(k)) for k in ("price_usd","liquidity","tx5","price_5m","price_1h")]
    if score is None or any(x is None for x in needed):
        return None
    price,liq,tx,p5,p1 = needed
    return (row.get("state","").upper()=="SURGING" and price>0 and liq>=20000 and
            tx>=8 and .5<=p5<=25 and -20<=p1<=100 and score>=58)


def cohort_ids(all_closes, seconds=300):
    """Anchored same-mint temporal cohorts; never claim statistical independence."""
    keys, latest = {}, {}
    for row in sorted(all_closes, key=lambda r:(r["token_address"],r.get("entry_time", ""))):
        mint,entry = row["token_address"],row.get("entry_time")
        if not entry:
            continue
        point = stamp(entry)
        previous = latest.get(mint)
        if previous is None or (point-previous[0]).total_seconds()>seconds:
            latest[mint] = (point,mint+"|"+entry)
        keys[(mint,entry)] = latest[mint][1]
    return keys


def observation_matches(index, clocks, mint, when, score):
    if when is None or score is None:
        return []
    values=index.get(mint,[])
    times=clocks.get(mint,[])
    left=bisect.bisect_left(times,when-timedelta(seconds=30))
    right=bisect.bisect_right(times,when+timedelta(seconds=30))
    return [item for item in values[left:right] if item[3] and abs(item[2]["score"]-score)<1e-5]


def attribution_report(manifest, data):
    start,end = stamp(manifest["attribution_common_start"]),stamp(manifest["cutoff"])
    datasets = {"whale_luna":dict(trades=[r for r in data["main_trades"] if r["model"]=="whale_luna"],
        equity=[r for r in data["main_equity"] if r["model"]=="whale_luna"],
        observations=data["main_observations"],decisions=[r for r in data["main_decisions"] if r["model"]=="whale_luna"],weights=(60,18,14,8))}
    for name,arm in manifest["arms"].items():
        i=arm["index"]
        datasets[name] = {k:data[f"arm{i}_{k}"] for k in ("trades","equity","observations","decisions")}
        datasets[name]["weights"]=arm["weights"]
    result = dict(start=start.isoformat(),end=end.isoformat(),arms={},
        caveats=["The quant component is the penalized balanced composite, not raw quant_score_raw.",
        "Feature source timestamps/presence flags are absent. Logged zeros cannot establish absent/zero/nonpositive upstream signals.",
        "Decision clocks precede candidate logging in the engine. Later-logged same-cycle matches are diagnostic and not valid time-available replay.",
        "Top-N candidate logging omits some candidates. Eligibility counts cover logged observations, not all candidates or executable orders.",
        "Cached control quote conventions, occupied controls, carry-in positions and fallback exits constrain attribution.",
        "Exact entry identities and anchored five-minute same-mint cohorts are descriptive correlation groups, not independent trials."])
    component_records,joined_records,trade_records = [],[],[]
    all_closes=[]
    for name,d in datasets.items():
        require(all(r.get("model")==name for key in ("equity","trades","decisions") for r in d[key]), "mixed arm attribution")
        d["closes"]=close_rows(d["trades"])
        all_closes.extend(d["closes"])
    groups=cohort_ids(all_closes)
    parent_groups={groups.get(r["cohort"]) for r in datasets["whale_luna"]["closes"]
        if start<=stamp(r["entry_time"]) and stamp(r["timestamp"])<=end}
    for name,d in datasets.items():
        equity=sorted(d["equity"],key=lambda r:r["timestamp"])
        opening,ending=asof(equity,start),asof(equity,end)
        require(opening is not None and ending is not None, "missing fresh common-window arm balance")
        require(not ending.get("data_quality_flags"),"flagged arm equity")
        full=d["closes"]
        total_pnl=sum(r["pnl"] for r in full)
        diff=float(ending["equity"])-SEED-total_pnl
        require(abs(diff)<3e-6,"arm/parent full-ledger reconciliation failed")
        require(int(ending["completed"])==len(full),"close count mismatch")
        require(d["trades"] or not ending.get("open_symbol"), "missing opening trade evidence for an open book")
        closed=[r for r in full if start<stamp(r["timestamp"])<=end]
        m=metrics(closed)
        balance_delta=float(ending["equity"])-float(opening["equity"])
        coverage={k:Counter() for k in ("quant","whale","ai_confidence","token_social")}
        audit=Counter()
        contribution_values=defaultdict(list)
        eligible_contributions=defaultdict(list)
        by_mint=defaultdict(list)
        for row in d["observations"]:
            if not start<=stamp(row["timestamp"])<=end:
                continue
            calculated=components(row,d["weights"])
            logged=number(row.get("score_"+name))
            good=calculated is not None and logged is not None and abs(calculated["score"]-logged)<1e-5
            audit["logged_observations"]+=1
            audit["score_reconciled" if good else "score_or_feature_gap"]+=1
            for feature in coverage:
                coverage[feature][availability(row.get(feature),feature)]+=1
            rec=dict(strategy=name,timestamp=row["timestamp"],token_address=row["token_address"],symbol=row.get("symbol"),
                regime=row.get("regime"),logged_score=logged,score_reconciled=good,
                source_freshness="NO_PER_COMPONENT_SOURCE_TIMESTAMPS",data_quality_flags=row.get("data_quality_flags"),
                **{k:row.get(k) for k in FEATURES},**{k+"_availability":availability(row.get(k),k) for k in coverage})
            if calculated:
                rec.update(calculated)
            rec["mechanical_prequote_eligible"]=eligible(row,calculated["score"] if good else None)
            audit["mechanically_eligible_observations"]+=rec["mechanical_prequote_eligible"] is True
            component_records.append(rec)
            if good:
                for component in ("quant","whale","ai","social"):
                    contribution_values[component].append(calculated[component+"_contribution"])
                    if rec["mechanical_prequote_eligible"]:
                        eligible_contributions[component].append(calculated[component+"_contribution"])
            by_mint[row["token_address"]].append((stamp(row["timestamp"]),row,calculated,good))
        for mint in by_mint:
            by_mint[mint].sort(key=lambda item:item[0])
        clocks={mint:[item[0] for item in values] for mint,values in by_mint.items()}
        join_counts=Counter()
        for decision in d["decisions"]:
            if not start<=stamp(decision["timestamp"])<=end or decision["action"] not in ("ENTER","REJECT"):
                continue
            score=number(decision.get("score"))
            candidates=observation_matches(by_mint,clocks,decision.get("token_address"),stamp(decision["timestamp"]),score)
            ambiguous=len({tuple(number(item[1].get(k)) for k in FEATURES) for item in candidates})>1
            match=min(candidates,key=lambda x:abs((x[0]-stamp(decision["timestamp"])).total_seconds())) if candidates and not ambiguous else None
            status="AMBIGUOUS_SAME_SCORE_FEATURES" if ambiguous else "NO_RECONCILED_30S_FEATURE_MATCH"
            if match:
                status="TIME_AVAILABLE_LOGGED_MATCH" if match[0]<=stamp(decision["timestamp"]) else "LOGGED_AFTER_DECISION_CLOCK_NOT_REPLAY_VALID"
            join_counts[status]+=1
            joined=dict(strategy=name,decision_timestamp=decision["timestamp"],token_address=decision.get("token_address"),
                action=decision["action"],reason=decision.get("reason"),regime=decision.get("regime"),decision_score=score,
                join_status=status,matching_observations=len(candidates),observation_timestamp=match[1]["timestamp"] if match else None,
                **(match[2] if match else {}))
            joined_records.append(joined)
        entry_decisions={(r.get("token_address"),r["timestamp"]):r for r in d["decisions"] if r["action"]=="ENTER"}
        for trade in d["trades"]:
            if not start<=stamp(trade["timestamp"])<=end:
                continue
            entry=entry_decisions.get((trade.get("token_address"),trade.get("entry_time")))
            target=stamp(trade["entry_time"]) if trade.get("entry_time") else None
            score=number(entry.get("score")) if entry else None
            matches=observation_matches(by_mint,clocks,trade.get("token_address"),target,score)
            ambiguous=len({tuple(number(item[1].get(k)) for k in FEATURES) for item in matches})>1
            match=min(matches,key=lambda x:abs((x[0]-target).total_seconds())) if matches and not ambiguous else None
            status=("TIME_AVAILABLE_LOGGED_MATCH" if match[0]<=target else "LOGGED_AFTER_ENTRY_CLOCK_NOT_REPLAY_VALID") if match else "AMBIGUOUS_SAME_SCORE_FEATURES" if ambiguous else "NO_RECONCILED_ENTRY_FEATURE_MATCH"
            trade_records.append(dict(strategy=name,action=trade["action"],timestamp=trade["timestamp"],entry_time=trade.get("entry_time"),
                token_address=trade.get("token_address"),symbol=trade.get("symbol"),reason=trade.get("reason"),
                entry_decision_present=entry is not None,join_status=status,observation_timestamp=match[1]["timestamp"] if match else None,
                quote_label=trade.get("exit_quote_status") or "UNRECORDED",roundtrip_preflight_pct=trade.get("roundtrip_preflight_pct"),
                realized_pnl_usd=trade.get("realized_pnl_usd"),net_return_pct=trade.get("net_return_pct"),
                **(match[2] if match else {})))
        sampled=[float(opening["equity"])]+[float(r["equity"]) for r in equity if start<stamp(r["timestamp"])<=end]
        known_open={}
        for r in d["trades"]:
            key=(r.get("token_address"),r.get("entry_time"))
            if r["action"]=="BUY":
                known_open[key]=r
            elif r["action"]=="SELL":
                known_open.pop(key,None)
        exposure=union_duration([(stamp(r["entry_time"]),stamp(r["timestamp"])) for r in closed if r.get("entry_time")]+
            [(stamp(r["entry_time"]),end) for r in known_open.values() if r.get("entry_time")],start,end)
        parent_matches={groups.get(r["cohort"]) for r in closed if stamp(r["entry_time"])>=start}&parent_groups
        m.update(opening_realized_balance=float(opening["equity"]),ending_realized_balance=float(ending["equity"]),
            window_balance_delta=balance_delta,paired_seed_reference_pct=100*balance_delta/SEED,
            closed_pnl_difference_vs_balance_delta=balance_delta-m["net_pnl"],full_ledger_reconciliation_difference=diff,
            weights=list(d["weights"]),fresh_cutoff_observation=ending["timestamp"],
            drawdown_realized_window_pct=drawdown(sampled),carry_in_closes=sum(stamp(r["entry_time"])<start for r in closed),
            known_position_exposure_hours=exposure/3600,
            known_position_exposure_pct=100*exposure/(end-start).total_seconds() if end>start else None,
            observed_entries=sum(r["action"]=="BUY" and start<=stamp(r["timestamp"])<=end for r in d["trades"]),
            entry_notional_usd=sum(number(r["size_usdc"]) for r in d["trades"] if r["action"]=="BUY" and start<=stamp(r["timestamp"])<=end),
            marked_exposure=None if ending.get("open_symbol") else 0.0,open_symbol=ending.get("open_symbol"),
            evaluation_audit=dict(audit),component_availability={k:dict(v) for k,v in coverage.items()},
            component_summary={k:dict(mean_weighted_score_points=mean(v),
                eligible_mean_weighted_score_points=mean(eligible_contributions[k])) for k,v in contribution_values.items()},
            decision_feature_joins=dict(join_counts),matched_parent_5m_cohorts=len(parent_matches-{None}),
            checkpoint_progress=dict(since_enrollment_closes=len(full),to_30=max(0,30-len(full)),to_100=max(0,100-len(full))),
            attribution_verdict="INCONCLUSIVE: observational weights, sparse/correlated events and source/quote gaps do not identify a causal factor effect")
        result["arms"][name]=m
    parent_delta=result["arms"]["whale_luna"]["window_balance_delta"]
    for name,m in result["arms"].items():
        m["observed_delta_vs_parent"]=m["window_balance_delta"]-parent_delta
    original=result["arms"]["whale_luna"]
    observed=original["evaluation_audit"].get("logged_observations",0)
    positives={k:v.get("POSITIVE_LOGGED_INPUT_SOURCE_AGE_UNKNOWN",0) for k,v in original["component_availability"].items()}
    points={k:v["mean_weighted_score_points"] for k,v in original["component_summary"].items()}
    largest=max(points,key=lambda k:abs(points[k])) if points else "unresolved"
    result["leading_hypothesis"]=(f"Across {observed} original-parent logged observations, positive inputs were {positives}. "
        f"The largest absolute mean weighted score contribution was {largest}: {points}. This describes score mechanics, "
        "not upstream signal absence or causal profitability. The apparent return edge may be concentrated in shared token "
        "opportunities; current weight-arm outcomes do not isolate incremental signal value.")
    result["falsification"]="Prospective 30/100-close checkpoints with materially more distinct token cohorts, source-presence/age evidence and matched executable-quote opportunities could show durable gains after removing top winners and a stable benefit from an input across matched omission arms. No in-sample tuning is proposed."
    result["minimum_collection_path"]="Reuse the existing input observer/ledgers to record a stable scan ID, candidate feature presence, upstream observation timestamps, raw AI assessment/confidence and exact decision/fill links. Source-only proposal; no collector or trader change is made by this analysis."
    return result,component_records,joined_records,trade_records


def fmt(value, places=4):
    return "—" if value is None else f"{value:.{places}f}" if isinstance(value,(float,int)) else str(value)


def table(headers, records):
    return "\n".join(["|".join(headers),"|".join(["---"]*len(headers))]+["|".join(fmt(v) for v in row) for row in records])


def render_concentration(report):
    lines=["# CRYP-27: paper profit concentration and durability",f"Source cutoff: {report['cutoff']}. Naive lab clocks are unauthenticated.",
        "These are independent $15 paper-model seeds and realized balances, not summed portfolio ROI or evidence of live-trading readiness.",
        "Cross-strategy cohort coverage: "+str(report['cross_strategy_cohorts']),
        table(["Strategy","Closes","Wins/losses/flat","Net P&L","Seed change %","Win %","Profit factor","Payoff","Mean/median trade %","Realized DD %"],
            [[name,m['closes'],f"{m['wins']}/{m['losses']}/{m['breakevens']}",m['net_pnl'],m['seed_reference_return_pct'],m['win_rate_pct'],m['profit_factor'],m['payoff_ratio'],
              f"{fmt(m['mean_trade_return_pct'])}/{fmt(m['median_trade_return_pct'])}",m['realized_sampled_drawdown_pct']] for name,m in report['strategies'].items()])]
    for name,m in report["strategies"].items():
        c=m["concentration"]
        lines += [f"## {name}",
            f"Recorded seed {m['recorded_seed']}; first observed balance {m['first_observed_equity']} at {m['first_observation']}; final realized balance {fmt(m['ending_realized_balance'],8)} at {m['last_observation']}. Ledger-minus-balance reconciliation residual: {fmt(m['ledger_reconciliation_difference'],10)}. Observed closes are {m['exact_cohorts']} exact entry cohorts across {m['token_mints']} token mints; none is assumed statistically independent.",
            table(["Remove profitable groups","Enough groups?","Remaining P&L","Remaining seed %","Top winner share of gross gains %","Top winner share of net profit %"],
                [[r['remove_groups'],r['sufficient'],r['remaining_pnl'],r['remaining_seed_return_pct'],r['winner_share_gross_pct'],r['winner_share_net_pct']] for r in c['removals']]),
            f"After removing every trade on the most profitable mint: {fmt(c['excluding_top_mint_pnl'],8)} net P&L / {fmt(c['excluding_top_mint_seed_return_pct'])}% of the original seed. See private JSON for mint/entry contributors.",
            f"Mean/median winning P&L: {fmt(m['mean_win_usd'])}/{fmt(m['median_win_usd'])}; losing P&L: {fmt(m['mean_loss_usd'])}/{fmt(m['median_loss_usd'])}. Net expectancy per close: {fmt(m['expectancy_usd'],8)}. Largest win/loss: {fmt(m['largest_win'],8)}/{fmt(m['largest_loss'],8)}. Holding time mean/median: {fmt(m['mean_hold_minutes'])}/{fmt(m['median_hold_minutes'])} minutes; missing holds: {m['missing_holding_times']}.",
            f"Observed closed-trade exposure: {fmt(m['closed_trade_exposure_hours'])} hours / {fmt(m['closed_trade_exposure_pct_of_span'])}% of calendar span; {fmt(m['closes_per_calendar_span_day'])} observed closes per calendar day. Open entry identities: {len(m['open_entry_keys'])}; ledger anomalies: {m['ledger_anomalies']}. Calendar frequency is not uptime-adjusted.",
            f"Including known open-position holding intervals: {fmt(m['known_position_exposure_hours'])} hours / {fmt(m['known_position_exposure_pct_of_span'])}% of the span. Ledger open-count agreement with cutoff equity: {m['open_count_matches_equity']}. Unpriced open exposures are not assigned zero value.",
            f"Quote labels: {m['quote_labels']}. EXECUTABLE_JUPITER denotes a simulated executable quote, never an actual fill. Existing modeled costs already enter net returns.",
            f"P&L by quote label: {m['pnl_by_quote_label']}. Keeping only recorded executable-quote closes leaves {fmt(m['recorded_executable_quote_only_pnl'],8)} P&L; this is a coverage sensitivity, not an estimate of true executable profit. The main result retains every original close.",
            f"Recorded modeled round-trip costs {fmt(m['modeled_cost_usd'],8)} across {m['cost_record_count']} closes; {m['missing_cost_records']} cost records missing. Signed cost estimates can reflect favorable quote/mark differences. Costs are not subtracted twice.",
            table(["Extra round-trip cost %","Net P&L after extra cost","Seed change after extra cost %"],[[r['extra_roundtrip_pct'],r['pnl_after_extra_cost'],r['seed_return_pct_after_extra_cost']] for r in m['cost_sensitivity']]),
            f"Missing observation dates: {m['missing_observation_days']}; longest observed gap {fmt(m['maximum_observation_gap_hours'])} hours. Missing dates are not flat performance. {report['marked_note']}"]
        top=c["removals"][0]["remaining_pnl"]
        lines.append("Removing its largest profitable cohort leaves " + ("positive" if top is not None and top>0 else "nonpositive" if top is not None else "unresolved") + " modeled net P&L. Broader durability remains inconclusive without prospective independent cohorts and verified execution/marks. Stress removals use exact mint/entry groups; winner shares use individual positive closes. Fixed five-minute cohort sensitivity and full contributors are included in JSON.")
    lines += ["## December19 reconciliation example",json.dumps(report['dec19_whale_reconciliation_example'],indent=2),
        "Token symbols in this example are labels, not trade counts. Source calendar-day and previous16:00-to-current16:00 EOD windows are distinct; the computed dates and counts above control the reconciliation.",
        "## Weekly completed Sunday 16:00 windows",table(["Strategy","Start","End","Return %","Observed closes","Observed P&L","Reconciliation difference"],
        [[r['model'],r['start'],r['end'],r['return_pct'],r['observed_closes'],r['observed_pnl'],r['reconciliation_difference']] for r in report['weekly']]),
        "Returns require fresh observed endpoints. Observed close counts do not establish no activity during gaps. Exact common-interval balances/returns and entry-regime splits are retained in JSON. The unchanged Balanced EV reference is included; no optimization or promotion is performed."]
    return "\n\n".join(lines)+"\n"


def render_attribution(report):
    lines=["# CRYP-25: Whale Luna logged-input attribution",f"Common prospective window: {report['start']} through {report['end']} (unauthenticated local lab clock).",
        "Quant means the penalized balanced composite. Weighted logged score contribution is auditable; causal profit attribution is not established by this observational comparison.",
        table(["Strategy","Weights Q/W/AI/S","Window net delta","Seed-reference %","Window closes","Wins/losses","Mean/median trade %","Observed delta vs parent","5m parent cohorts","30/100 checkpoint closes"],
            [[name,"/".join(fmt(v) for v in m['weights']),m['window_balance_delta'],m['paired_seed_reference_pct'],m['closes'],f"{m['wins']}/{m['losses']}",
              f"{fmt(m['mean_trade_return_pct'])}/{fmt(m['median_trade_return_pct'])}",m['observed_delta_vs_parent'],m['matched_parent_5m_cohorts'],
              m['checkpoint_progress']['since_enrollment_closes']] for name,m in report['arms'].items()])]
    for name,m in report['arms'].items():
        lines += [f"## {name}",
            f"Fresh cutoff {m['fresh_cutoff_observation']}; actual opening/ending realized balances {fmt(m['opening_realized_balance'],8)}/{fmt(m['ending_realized_balance'],8)}. Common $15 seed-reference change is not a reset of retained parent balances. Carry-in closes {m['carry_in_closes']}; full-ledger residual {fmt(m['full_ledger_reconciliation_difference'],10)}. Final staged SELL totals are counted once.",
            f"Evaluation/eligibility audit: {m['evaluation_audit']}. Decision-feature joins: {m['decision_feature_joins']}. See components.csv and decision-components.csv for normalized scores, weighted contributions, regime, decision and missingness labels.",
            f"Component coverage: {m['component_availability']}. No upstream age or presence is inferred from zero; nonpositive/missing AI assessments cannot be separated by the logged positive-confidence field.",
            "Weighted score-point summaries (not profit attribution): "+str(m['component_summary']),
            f"Quote labels {m['quote_labels']}; payoff {fmt(m['payoff_ratio'])}; win rate {fmt(m['win_rate_pct'])}%; window realized DD {fmt(m['drawdown_realized_window_pct'])}%; open symbol {m['open_symbol'] or 'none'}; gross marked exposure {fmt(m['marked_exposure'])}. Position size/holding time and detailed original-seed metrics are in JSON.",
            f"Observed entries {m['observed_entries']}; entry notional {fmt(m['entry_notional_usd'])}; known position exposure {fmt(m['known_position_exposure_hours'])} hours / {fmt(m['known_position_exposure_pct'])}% of the common window. Existing modeled close costs {fmt(m['modeled_cost_usd'],8)} are included once in net P&L.",
            f"Observed outcome difference vs parent {fmt(m['observed_delta_vs_parent'],8)}. {m['attribution_verdict']}. Checkpoint progress: {m['checkpoint_progress']}."]
    lines += ["## Interpretation and next evidence",report['leading_hypothesis'],"Falsification: "+report['falsification'],
        "Minimum collection proposal: "+report['minimum_collection_path'],"\n".join("- "+c for c in report['caveats'])]
    return "\n\n".join(lines)+"\n"


def analyze(directory):
    directory=Path(directory)
    manifest,data=load_inputs(directory)
    concentration_data=concentration_report(manifest,data)
    attribution_data,components_data,decisions,trades=attribution_report(manifest,data)
    history=directory/"historical"
    history_markdown=""
    if (history/"manifest.json").exists():
        hm,hd=load_inputs(history)
        require(hm["parent_manifest_sha256"]==sha((directory/"manifest.json").read_bytes()),"historical parent identity mismatch")
        first=min(r["timestamp"] for r in data["main_equity"] if r["model"]=="whale_luna")
        older,oc,od,ot=attribution_report(dict(manifest,arms={},attribution_common_start=first),dict(data,**hd))
        older["capture_method"]=hm["method"]
        attribution_data["historical_original_whale"]=older
        write(directory/"historical-whale.json",older)
        export(directory/"historical-components.csv",oc)
        export(directory/"historical-decision-components.csv",od)
        export(directory/"historical-trade-components.csv",ot)
        m=older["arms"]["whale_luna"]
        history_markdown=("\n## Original Whale Luna historical decision/trade attribution\n\n"+
            f"{older['start']} through {older['end']}. {hm['method']} These are decision-neighborhood observations, not every scanned candidate. "
            f"The full retained ledger has {m['closes']} closes; net P&L {fmt(m['net_pnl'],8)}; full-ledger residual {fmt(m['full_ledger_reconciliation_difference'],10)}. "
            f"Score/eligibility audit: {m['evaluation_audit']}. Decision feature joins: {m['decision_feature_joins']}. "
            f"Availability: {m['component_availability']}. Weighted score-point summaries: {m['component_summary']}. "
            "Historical decision/trade/component CSVs retain every linkage and gap. Logged score reconciliation does not authenticate historical loaded code, upstream freshness or actual execution.\n")
    write(directory/"CRYP-27.json",concentration_data)
    write(directory/"CRYP-25.json",attribution_data)
    (directory/"CRYP-27.md").write_text(render_concentration(concentration_data),encoding="utf-8")
    (directory/"CRYP-25.md").write_text(render_attribution(attribution_data)+history_markdown,encoding="utf-8")
    export(directory/"components.csv",components_data)
    export(directory/"decision-components.csv",decisions)
    export(directory/"trade-components.csv",trades)
    export(directory/"weekly.csv",concentration_data["weekly"])
    return dict(concentration=concentration_data,attribution=attribution_data)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    c=sub.add_parser("capture")
    for key in ("root","eod","archives","output"):
        c.add_argument("--"+key,type=Path,required=True)
    a=sub.add_parser("analyze")
    a.add_argument("--directory",type=Path,required=True)
    h=sub.add_parser("capture-history")
    h.add_argument("--root",type=Path,required=True)
    h.add_argument("--directory",type=Path,required=True)
    args=p.parse_args()
    if args.command=="capture":
        m=capture(args.root,args.eod,args.archives,args.output)
        print(json.dumps(dict(status="FROZEN_PRIVATE_EVIDENCE_CAPTURED",cutoff=m["cutoff"],inputs=len(m["inputs"]))))
    elif args.command=="capture-history":
        m=capture_history(args.root,args.directory)
        print(json.dumps(dict(status="FROZEN_HISTORICAL_SUPPLEMENT_CAPTURED",inputs=len(m["inputs"]))))
    else:
        result=analyze(args.directory)
        print(json.dumps(dict(status="PRIVATE_REPORTS_WRITTEN",strategies=len(result["concentration"]["strategies"]),weight_arms=len(result["attribution"]["arms"])-1)))


if __name__=="__main__":
    main()
