"""Read-only Luna and free-input measurements on original paper control rows."""
from collections import defaultdict
import csv
from datetime import datetime, timedelta
import io
import json
import math

from research.paper_position_watch import epoch, report, require
from research.prospective_evidence import SEED, SIZE, FEE, DELAY, encode, price_lot

ARM="dec13.whale_luna.omit_and_renormalize.3"
LUNA="whale_luna"
QUANT_FLOOR=100
STAKE=2*SIZE
FREE="LOCAL_WHALE"


def tail(path, limit=262144):
    """Bound reads on append-only ledgers. Ignore an incomplete trailing record."""
    if not path.is_file():
        return []
    with path.open("rb") as stream:
        header=stream.readline().decode("utf-8-sig")
        pos=stream.tell()
        end=stream.seek(0,2)
        if end-pos>limit:
            stream.seek(-limit,2)
            stream.readline()
        else:
            stream.seek(pos)
        data=stream.read()
    data=data[:data.rfind(b"\n")+1].decode("utf8")
    return [r for r in csv.DictReader(io.StringIO(header+data)) if None not in r and None not in r.values()]


def before(rows,field,when,seconds):
    return [x for x in rows if x.get(field) and 0<=when-epoch(x[field])<=seconds]


def eligible(c):
    try:
        return (c["state"]=="SURGING" and float(c["liquidity"])>=20000 and float(c["tx5"])>=8
                and .5<=float(c["price_5m"])<=25 and -20<=float(c["price_1h"])<=100
                and float(c["price_usd"])>0 and all(math.isfinite(float(c[k])) for k in
                ("quant","delta","liquidity","price_5m","price_1h","tx5","price_usd"))
                and not c.get("data_quality_flags"))
    except (KeyError,TypeError,ValueError):
        return False


def nominee(candidates):
    ranking=sorted((-float(c["quant"]),-float(c["delta"]),m) for m,c in candidates.items()
                   if eligible(c) and float(c["quant"])>=QUANT_FLOOR)
    return ranking[0][2] if ranking else None


def assessment(candidate, reviews, feeds, asof, previous):
    """Only actual event records count as review evidence. Cache matches remain inferred."""
    mint=candidate["token_address"]
    confidence=float(candidate.get("ai_confidence") or 0)
    require(math.isfinite(confidence) and 0<=confidence<=100,"confidence")
    recent=before([r for r in reviews if r["token_address"]==mint],"reviewed_at",asof,300)
    review=max(recent,key=lambda x:x["reviewed_at"]) if recent else None
    status="ABSENT"
    latency=None
    label=None
    bonus=None
    if review:
        stamp=epoch(review["reviewed_at"])
        label=review["assessment"]
        if label in ("ERROR","FAILED","TIMEOUT"):
            status="FAILED"
        elif label not in ("POSITIVE","NEUTRAL","NEGATIVE"):
            status="UNKNOWN_REVIEW"
        elif stamp>previous:
            status="LOGGED"
            times=[epoch(q["logged_at"]) for q in before(feeds,"logged_at",stamp,120) if q["token_address"]==mint]
            latency=stamp-max(times) if times else None
        elif label=="POSITIVE" and confidence>0 and confidence==float(review["confidence"]):
            status="CACHE_CONSISTENT"
        else:
            status="PRIOR_REVIEW_ONLY"
        if status=="LOGGED":
            bonus=float(review["ai_bonus"])
    elif confidence>0:
        status="UNATTRIBUTED_POSITIVE"
    return dict(status=status,assessment=label,review_at=review["reviewed_at"] if review else None,
                model=review.get("model") if review else None,confidence_applied=confidence,
                direct_luna_points=14*confidence/100,logged_bonus=bonus,feed_to_review_s=latency)


def schema(db):
    db.execute("CREATE TABLE IF NOT EXISTS selections(stamp TEXT PRIMARY KEY,data TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS inputs(stamp TEXT PRIMARY KEY,data TEXT)")


def choice(db,window,stamp,luna,quant,roster):
    if not quant or quant not in roster or luna not in roster or not eligible(roster[luna]) or not eligible(roster[quant]):
        return dict(status="UNMATCHED")
    if not 0<=window.clock()-epoch(stamp)<=DELAY:
        return dict(status="MISSED_DECISION_WINDOW")
    # Reserve each leg until its actual one-hour quote. A missing sale never frees capital.
    for cohort in ("luna","quant"):
        cash=SEED
        for (result,) in db.execute("""SELECT h.result FROM lots l JOIN horizons h ON l.id=h.lot
                                      WHERE l.cohort=? AND seconds=3600""",(cohort,)):
            net=json.loads(result)["net"] if result else None
            cash+=net if net is not None else -STAKE-2*FEE
        if cash<STAKE+2*FEE:
            return dict(status="INSUFFICIENT_RESERVE")
    if window.left<len({luna,quant}):
        return dict(status="BUDGET")
    # Alternate who is quoted first by immutable decision time.
    order=[luna,quant]
    if datetime.fromisoformat(stamp).microsecond%2:
        order.reverse()
    offers={m:window.ask("buy",m,STAKE,epoch(stamp)) for m in order}
    if any(q["status"]!="PRICED" for q in offers.values()):
        return dict(status="UNPRICED_PAIR",offers=offers)
    times=[q["received"] for q in offers.values()]
    if max(times)-min(times)>10:
        return dict(status="SKEW",offers=offers)
    # Both arms share an observation clock and fixed evaluation horizons.
    meta=dict(substitution=luna!=quant,week=str(datetime.fromisoformat(stamp).date()-
              timedelta(days=(datetime.fromisoformat(stamp).weekday()+1)%7)))
    ids=[price_lot(db,arm,m,STAKE,stamp,offers[m],meta) for arm,m in (("luna",luna),("quant",quant))]
    db.executemany("UPDATE lots SET since=? WHERE id=?",[(max(times),x) for x in ids])
    return dict(status="PAIRED",lots=ids,**meta)


def controls(db,folder,window,started):
    state=json.loads((folder/"state.json").read_bytes())
    stamp=state["last_cycle_at"]
    asof=epoch(stamp)
    last=db.execute("SELECT max(stamp) FROM selections").fetchone()[0]
    require(not last or stamp>=last, "Luna publication reversal")
    if asof<=started or db.execute("SELECT 1 FROM selections WHERE stamp=?",(stamp,)).fetchone():
        return "UNCHANGED"
    require(asof<=window.clock(),"control from future")
    arm=json.loads((folder/ARM/"state.json").read_bytes())
    require(arm["omit_and_renormalize"]=="ai" and arm["lab_sha256"]==report.LAB and
            arm["helper_sha256"]==report.HELPER and report.fingerprint(arm)==report.BOOKS[ARM][1],
            "no-AI control identity")
    arm_stamp=arm["last_cycle_at"]
    if not 0<=epoch(arm_stamp)-asof<=45 and window.clock()-asof<45:
        return "AWAITING_OMIT_CONTROL"
    decisions=tail(folder/"model_decisions.csv")
    primary=[v for v in decisions if v["model"]==LUNA and v["timestamp"]==stamp and v.get("action") in ("HOLD","ENTER","REJECT")]
    require(len(primary)<=1,"duplicate decision")
    control=primary[0] if primary else {}
    omitted=[v for v in tail(folder/ARM/"model_decisions.csv")
             if v["model"]==ARM and v["timestamp"]==arm_stamp and 0<=epoch(arm_stamp)-asof<=45 and epoch(arm_stamp)<=window.clock()]
    roster={}
    for q in tail(folder/"candidate_observations.csv"):
        if 0<=epoch(q["timestamp"])-asof<=45 and epoch(q["timestamp"])<=window.clock():
            require(q["token_address"] not in roster, "duplicate row")
            roster[q["token_address"]]=q
    if state["last_cycle_at"]!=json.loads((folder/"state.json").read_bytes())["last_cycle_at"]:
        return "CONTROL_ADVANCED"
    # No later decision or price is an input to the ranking.
    if any(v["timestamp"]>stamp for v in decisions if v["model"]==LUNA):
        return "CONTROL_ADVANCED"
    previous=max([epoch(v["timestamp"]) for v in decisions if v["model"]==LUNA and v["timestamp"]<stamp]
                 or [started])
    gaps=db.execute("SELECT max(stamp) FROM selections").fetchone()[0]
    lost=[v["timestamp"] for v in decisions if v["model"]==LUNA and (not gaps or v["timestamp"]>gaps)
          and v["timestamp"]<stamp and epoch(v["timestamp"])>started]
    quant=nominee(roster)
    reviews=tail(folder.parent/"ai_confirmation_log.csv")
    feeds=tail(folder.parent/"confirmation_feed_log.csv")
    evidence={m:dict(assessment(q,reviews,feeds,asof,previous),quant=q["quant"],delta=q["delta"],
                  eligible=eligible(q),luna_score=q["score_whale_luna"],entry_path=q["entry_path"])
              for m,q in roster.items()}
    observed=window.clock()
    entry=control.get("action")=="ENTER"
    result=dict(status="NO_ENTRY" if control else "MISSING_DECISION")
    if entry:
        trades=[q for q in tail(folder/"paper_trades.csv") if q["model"]==LUNA and q["action"]=="BUY"
                and q["entry_time"]==stamp and q["token_address"]==control["token_address"]]
        if len(trades)==1 and float(trades[0]["size_usdc"])==STAKE/1e6:
            result=choice(db,window,stamp,control["token_address"],quant,roster)
        else:
            result=dict(status="UNBOUND_ENTRY")
    summary=dict(observed=observed,delay_s=observed-asof,decision=control,missed_cycles=lost,
                 no_ai=omitted[0] if len(omitted)==1 else None,quant=quant,rows=evidence,comparison=result)
    db.execute("INSERT INTO selections VALUES(?,?)",(stamp,encode(summary)))
    db.execute("INSERT INTO inputs VALUES(?,?)",(stamp,encode(health(roster,feeds,asof,previous))))
    return result["status"]


def health(roster, feeds, asof, previous):
    """Consume existing feed records only. No field is inferred from a subscription flag."""
    index=defaultdict(list)
    for row in before(feeds,"logged_at",asof,900):
        index[row["token_address"],row["source"]].append(row)
    out={}
    for mint,c in roster.items():
        record=dict(source=c["discovery_source"],quant=c["quant"],state=c["state"],
                    used_whale_points=float(c["whale"]),signals={})
        for feed in ("LOCAL_WHALE","BIRDEYE","TOKEN_X","MACRO_SOCIAL"):
            logs=index[mint,feed]
            sample=max(logs,key=lambda x:x["logged_at"]) if logs else None
            reason="MISSING"
            lag=None
            if sample:
                stamp=epoch(sample["logged_at"])
                lag=asof-stamp
                reason=sample["status"] if stamp>previous and lag<=300 else "STALE"
            valid=reason in ("HIT","NO_HIT","OBSERVED_ZERO")
            signal=dict(status=reason,feed_to_decision_s=lag,provider_latency_s=None,
                        score=float(sample["bonus"]) if valid else None)
            if feed==FREE and valid:
                signal["consistent"]=signal["score"]==record["used_whale_points"]
            if feed in ("TOKEN_X","BIRDEYE") and sample and stamp>previous:
                signal["retirement_drift"]=reason not in ("DISABLED","STALE") or float(sample["bonus"])!=0
            record["signals"][feed]=signal
        out[mint]=record
    return out
