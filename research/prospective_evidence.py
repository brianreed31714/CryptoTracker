"""Prospective, quote-only evidence. No trading imports, backfills or user keys."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from research.first_detection_pair import POLICY, FIRST, SEED, SIZE, control_event, money
from research.paper_position_watch import (
    CAP, USDC_MINT, _read_only_get, _solana_key, digest, epoch, positive_raw_amount,
    quote, require, ro, utc,
)

HORIZONS = (300, 900, 3600)
DELAY = 90
FEE = 5000  # estimated incremental micro-USDC per modeled leg
POOL = "GECKO_NEW_POOL"
SOURCES = {"DEX", POOL, "WHALE"}


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def purchase(mint, amount, get=_read_only_get):
    require(_solana_key(mint) and mint != USDC_MINT and amount in (SIZE, 2*SIZE), "invalid purchase")
    q = get(dict(inputMint=USDC_MINT, outputMint=mint, amount=str(amount)), {"Accept":"application/json"}, 4)
    units = positive_raw_amount(q.get("outAmount"))
    floor = positive_raw_amount(q.get("otherAmountThreshold"))
    require(units and floor and floor<=units and q.get("inputMint")==USDC_MINT and
            q.get("outputMint")==mint and q.get("inAmount")==str(amount) and
            q.get("swapMode")=="ExactIn" and not q.get("taker") and q.get("router") and
            not any(q.get(k) for k in ("error","errorCode","errorMessage","transaction")), "unbound purchase")
    return dict(units=units, floor=floor, router=q["router"], source_hash=digest(q), fee_bps=q.get("feeBps"))


class Window:
    """One atomic slot reservation belongs to one caller. No repeat requests in a slot."""
    def __init__(self, budget, start, clock=time.time, pause=time.sleep, buy=purchase, sell=quote):
        require(type(budget) is int and 0<=budget<=CAP, "budget")
        self.left, self.start, self.clock, self.pause = budget, start, clock, pause
        self.routes, self.cache, self.attempts = {"buy":buy,"sell":sell}, {}, 0

    def ask(self, side, mint, quantity, due):
        key = side,mint,quantity
        now = self.clock()
        if not 0<=now-due<=DELAY:
            return {"status":"OUTSIDE_WINDOW"}
        if key in self.cache:
            cached = self.cache[key]
            if cached["requested"]>=due:
                return cached
            return {"status":"ALREADY_OBSERVED"}
        if not self.left or now-self.start>34:
            return {"status":"BUDGET"}
        self.pause(2.1)
        t = self.clock()
        if not 0<=t-due<=DELAY or t-self.start>37:
            return {"status":"EXPIRED"}
        self.left -= 1
        self.attempts += 1
        row = dict(requested=t, mint=mint, side=side, quantity=quantity)
        try:
            response = self.routes[side](mint,quantity)
            if side=="sell":
                response = dict(response, proceeds=money(response["value_usdc"]))
            else:
                require(type(response["units"]) is int and response["units"]>0, "bad units")
            end = self.clock()
            if 0<=end-t<=5 and 0<=end-due<=DELAY:
                row.update(status="PRICED", data=response)
            else:
                row.update(status="EXPIRED")
        except (ValueError, KeyError, OverflowError, RuntimeError, OSError, TypeError, ArithmeticError):
            row.update(status="NO_VALID_ROUTE")
        row["received"] = self.clock()
        self.cache[key]=row
        return row


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS enrollment(id INTEGER PRIMARY KEY CHECK(id=1), started REAL, version TEXT, policy TEXT);
    CREATE TABLE IF NOT EXISTS ticks(slot INTEGER PRIMARY KEY, started REAL, result TEXT);
    CREATE TABLE IF NOT EXISTS frames(stamp TEXT PRIMARY KEY, evidence TEXT, pair TEXT);
    CREATE TABLE IF NOT EXISTS firsts(mint TEXT PRIMARY KEY, stamp TEXT, first REAL, source TEXT, status TEXT, evidence TEXT);
    CREATE TABLE IF NOT EXISTS lots(id TEXT PRIMARY KEY, cohort TEXT, mint TEXT, amount INTEGER, units TEXT,
                                   since REAL, data TEXT);
    CREATE TABLE IF NOT EXISTS horizons(lot TEXT, seconds INTEGER, result TEXT, PRIMARY KEY(lot,seconds));
    CREATE INDEX IF NOT EXISTS waiting ON horizons(result) WHERE result IS NULL;
    """)


def price_lot(db, cohort, mint, size, decision, quote_row, metadata):
    require(quote_row.get("status")=="PRICED" and quote_row["mint"]==mint and
            quote_row["quantity"]==size and quote_row["side"]=="buy", "lot mismatch")
    raw=quote_row["data"]["units"]
    ident=digest([cohort,mint,decision])
    db.execute("INSERT INTO lots VALUES(?,?,?,?,?,?,?)",
               (ident,cohort,mint,size,str(raw),quote_row["received"],encode(dict(decision=decision,**metadata,entry=quote_row))))
    db.executemany("INSERT INTO horizons VALUES(?,?,NULL)",[(ident,h) for h in HORIZONS])
    return ident


def follow(db, window, current, fresh):
    now=window.clock()
    due=db.execute("""SELECT l.id,l.cohort,l.mint,l.amount,l.units,l.since,h.seconds
        FROM horizons h JOIN lots l ON l.id=h.lot WHERE h.result IS NULL AND l.since+h.seconds<=?
        ORDER BY (l.cohort='sighting'),l.since+h.seconds,l.id""",(now,)).fetchall()
    for ident,cohort,mint,size,raw,since,seconds in due:
        target=since+seconds
        q=window.ask("sell",mint,int(raw),target)
        if q["status"]=="BUDGET" and now-target<DELAY-60:
            continue
        # A disappearance from the roster never removes an unfavorable or unpriced outcome.
        visible=current.get(mint) if fresh else None
        result=dict(target=target, observed=window.clock(), visible=(visible is not None) if fresh else None,
                    current_source=visible.get("discovery_source") if visible else None,
                    quote=q, net=None, return_pct=None)
        if q["status"]=="PRICED":
            net=q["data"]["proceeds"]-size-2*FEE
            result.update(net=net,return_pct=100*net/size)
        db.execute("UPDATE horizons SET result=? WHERE lot=? AND seconds=? AND result IS NULL",
                   (encode(result),ident,seconds))


def veto_initial():
    return dict(control=SEED,filtered=SEED,lot=None,closed=0,excluded=0,missed_winners=0,
                missed_gains=0,avoided_losses=0,locked=None)


def veto(state, action, roster, decision):
    """Use the actual quoted control lifecycle. Vetoes sit in cash until the original exit."""
    s=json.loads(encode(state))
    if s["locked"]:
        return s
    if action.get("exit"):
        lot=s["lot"]
        t=action["exit"]
        if not lot or lot["key"]!=t["key"] or t["units"]!=lot["units"] or t["value"] is None:
            return dict(s,locked="UNMATCHED_OR_UNQUOTED_EXIT")
        value=money(t["value"])
        s["control"]+=value
        if lot["veto"]:
            s["missed_winners"]+=int(value>SIZE)
            s["missed_gains"]+=max(0,value-SIZE)
            s["avoided_losses"]+=max(0,SIZE-value)
        else:
            s["filtered"]+=value
        s.update(closed=s["closed"]+1,lot=None)
    if action.get("entry"):
        e=action["entry"]
        source=roster.get(e["mint"],{}).get("discovery_source")
        if s["lot"] or source not in SOURCES or e["size"]!=SIZE or min(s["control"],s["filtered"])<SIZE:
            return dict(s,locked="INVALID_OR_UNFUNDED_ENTRY")
        excluded=source==POOL
        s["control"]-=SIZE
        s["filtered"]-=0 if excluded else SIZE
        s["excluded"]+=int(excluded)
        s["lot"]=dict(e,source=source,veto=excluded,decision=decision)
    if (s["lot"] or {}).get("key")!=action["key"]:
        return dict(s,locked="CONTROL_INVENTORY_GAP")
    return s


def record_sightings(db, window, stamp, roster, audit, entry, allow):
    checks=[e for e in audit["eligibility"] if e["first_detection"]]
    for event in sorted(checks,key=lambda e:(not e["eligible"],
            roster.get(e["mint"],{}).get("state")!="STRONG",digest([stamp,e["mint"]]))):
        mint=event["mint"]
        info=roster.get(mint,{})
        require(not db.execute("SELECT 1 FROM firsts WHERE mint=?",(mint,)).fetchone(), "first sighting replay")
        when=epoch(stamp)
        tag="BOUGHT" if mint==entry else ("PASSED" if event["eligible"] else "REJECTED")
        source=info.get("discovery_source")
        detail=dict(decision=event,state=info.get("state"),symbol=info.get("symbol"),
                    quant=info.get("quant"),scanner_price=info.get("price_usd"))
        origin=epoch(event["source_stamp"]) if event.get("source_stamp") else None
        if not allow or not origin or not 0<=when-origin<=POLICY.get("max_input_age_seconds",300):
            q={"status":"STALE_OR_MISSING_OBSERVATION"}
        elif not info or not _solana_key(mint) or mint==USDC_MINT:
            q={"status":"NO_BOUND_CANDIDATE"}
        else:
            # Price on first publication, never at the earlier scanner timestamp.
            q=window.ask("buy",mint,SIZE,when)
        detail["price"]=q
        if q["status"]=="PRICED":
            detail["lot"]=price_lot(db,"sighting",mint,SIZE,stamp,q,dict(source=source,tag=tag))
        db.execute("INSERT INTO firsts VALUES(?,?,?,?,?,?)",(mint,stamp,when,source,tag,encode(detail)))


def roster_for(src,key):
    result={}
    for raw, in src.execute("SELECT payload FROM events WHERE cycle=? AND stream='candidate_observations.csv'",(key,)):
        row=json.loads(raw)
        require(row["token_address"] not in result, "ambiguous mint")
        result[row["token_address"]]=row
    return result


def observe(root, dest, window, slot):
    """Consume immutable decision rows once. Missed timing is never recovered with a later price."""
    from research import matched_luna as ml
    folder=root/"data/paper_research"
    policy=dict(version=1,lab=POLICY,
                max_delay=DELAY,horizons=HORIZONS,cost=FEE,source_filter=POOL,quant_floor=ml.QUANT_FLOOR,
                quant_size=ml.STAKE,omit_control=ml.ARM,mode="PAPER_ONLY",calibration_end="2026-12-26")
    version=digest([policy,Path(__file__).read_text(encoding="utf8"),Path(ml.__file__).read_text(encoding="utf8")])
    now=window.clock()
    require(type(slot) is int and 0<=now-slot*60<=105, "observation slot")
    with closing(sqlite3.connect(dest,timeout=1)) as db, closing(ro(folder/FIRST/"study.sqlite3")) as src:
        setup(db)
        ml.schema(db)
        db.execute("BEGIN IMMEDIATE")
        reg=db.execute("SELECT started,version FROM enrollment").fetchone()
        latest,key,raw=src.execute("SELECT stamp,id,audit FROM cycles ORDER BY stamp DESC LIMIT 1").fetchone()
        require(epoch(latest)<=now, "future source")
        current=roster_for(src,key)
        action,_=control_event(json.loads(raw),[])
        if not reg:
            require(all(not db.execute("SELECT 1 FROM "+name).fetchone() for name in
                        ("frames","lots","firsts","horizons","selections","inputs","ticks")), "lost registration")
            if action["key"] or now-epoch(latest)>DELAY:
                return {"status":"AWAIT_FRESH_FLAT"}
            db.execute("INSERT INTO enrollment VALUES(1,?,?,?)",(now,version,encode(policy)))
            db.execute("INSERT INTO frames VALUES(?,?,?)",(latest,encode(dict(enrollment=True)),encode(veto_initial())))
            db.commit()
            return {"status":"ENROLLED"}
        started,registered=reg
        require(registered==version,"study drift")
        prev=db.execute("SELECT max(slot) FROM ticks").fetchone()[0]
        if prev is not None and prev>=slot:
            return {"status":"RESERVED"}
        prior,pair=db.execute("SELECT stamp,pair FROM frames ORDER BY stamp DESC LIMIT 1").fetchone()
        require(prior<=latest and src.execute("SELECT 1 FROM cycles WHERE stamp=?",(prior,)).fetchone(),
                "source continuity")
        require(now>=started and (prev is None or now>=db.execute(
            "SELECT started FROM ticks WHERE slot=?",(prev,)).fetchone()[0]), "clock reversal")
        db.execute("INSERT INTO ticks VALUES(?,?,NULL)",(slot,now))
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        require(db.execute("SELECT max(slot) FROM ticks").fetchone()[0]==slot,"newer observation")
        pair=json.loads(pair)
        follow(db,window,current,now-epoch(latest)<=DELAY)
        result=ml.controls(db,folder,window,started)
        frames=0
        for stamp,key,raw in src.execute("SELECT stamp,id,audit FROM cycles WHERE stamp>? ORDER BY stamp",(prior,)):
            audit=json.loads(raw)
            roster=roster_for(src,key)
            trades=[json.loads(t[0]) for t in src.execute(
                "SELECT payload FROM events WHERE cycle=? AND stream='paper_trades.csv' ORDER BY id",(key,))]
            action,_=control_event(audit,trades)
            fresh=epoch(stamp)>started and stamp==latest and now-epoch(stamp)<=DELAY
            if not fresh and trades:
                pair["locked"]="MISSED_CONTROL_TRADE"
            pair=veto(pair,action,roster,stamp)
            record_sightings(db,window,stamp,roster,audit,action.get("entry",{}).get("mint"),fresh)
            evidence=dict(audit_hash=digest(audit),control=action,rows=len(roster),fresh=fresh,observed=now,
                          strong=sum(row["state"]=="STRONG" for row in roster.values()))
            db.execute("INSERT INTO frames VALUES(?,?,?)",(stamp,encode(evidence),encode(pair)))
            frames+=1
        answer=dict(status="OBSERVED",control=result,frames=frames,attempts=window.attempts,
                    locked=pair["locked"],first_stamp=latest,finished=window.clock())
        db.execute("UPDATE ticks SET result=? WHERE slot=?",(encode(answer),slot))
        db.commit()
        return answer


def metrics(db):
    """Summarize recorded observations only. Keep counts of unavailable and unpaired outcomes."""
    frames=db.execute("SELECT pair FROM frames ORDER BY stamp DESC LIMIT 1").fetchone()
    pair=json.loads(frames[0])
    complete=pair["closed"] and not pair["lot"] and not pair["locked"]
    veto_pct={k:(100*(pair[k]/SEED-1) if complete else None) for k in ("control","filtered")}
    reviews=Counter()
    feed=Counter()
    decisions=Counter()
    timing=[]
    roster_count=0
    missing_controls=0
    cache_gaps=0
    feed_delays=[]
    for raw, in db.execute("SELECT data FROM selections"):
        pick=json.loads(raw)
        decisions[pick["comparison"]["status"]]+=1
        missing_controls+=int(not pick["no_ai"])
        timing.append(pick["delay_s"])
        cache_gaps+=len(pick["missed_cycles"])
        for review in pick["rows"].values():
            roster_count+=1
            reviews[review["status"]+"/"+str(review["assessment"])]+=1
    drift=0
    for raw, in db.execute("SELECT data FROM inputs"):
        for row in json.loads(raw).values():
            for name,signal in row["signals"].items():
                feed[name+"/"+signal["status"]]+=1
                drift+=int(bool(signal.get("retirement_drift")))
                if name=="LOCAL_WHALE" and signal["status"]!="STALE" and signal["feed_to_decision_s"] is not None:
                    feed_delays.append(signal["feed_to_decision_s"])
    health=dict(rows=roster_count,decisions=dict(decisions),missing_controls=missing_controls,
                missed_cycles=cache_gaps,review_status=dict(reviews),feeds=dict(feed),retired_drift=drift,
                maximum_decision_to_observer_s=max(timing,default=None),
                maximum_local_feed_to_decision_s=max(feed_delays,default=None))
    sources=Counter()
    coverage=Counter()
    by_source={}
    for mint,source,status,raw in db.execute("SELECT mint,source,status,evidence FROM firsts"):
        detail=json.loads(raw)
        sources[str(source)]+=1
        coverage[detail["price"]["status"]]+=1
    paired={}
    for cohort,mint,raw,h,result in db.execute("""SELECT l.cohort,l.mint,l.data,h.seconds,h.result
              FROM lots l JOIN horizons h ON h.lot=l.id ORDER BY l.since"""):
        meta=json.loads(raw)
        r=json.loads(result) if result else {}
        pnl=r.get("net")
        if cohort=="sighting":
            key=f"{meta['source']}/{meta['tag']}/{h}"
            block=by_source.setdefault(key,dict(total=0,pending=0,unpriced=0,up=0,down=0,disappeared=0,net_usd=None))
            block["total"]+=1
            block["pending"]+=int(not result)
            block["unpriced"]+=int(bool(result) and pnl is None)
            block["disappeared"]+=int(r.get("visible") is False)
            if pnl is not None:
                block["net_usd"]=(block["net_usd"] or 0)+pnl/1e6
                block["up"]+=int(pnl>0)
                block["down"]+=int(pnl<0)
        else:
            rec=paired.setdefault((meta["decision"],h),dict(week=meta["week"],seconds=h,decision=meta["decision"]))
            rec[cohort]=dict(mint=mint,net=pnl,when=r.get("quote",{}).get("received"))
    weeks={}
    for q in paired.values():
        a,b=q["luna"],q["quant"]
        q["gap_usd"]=None
        if a["net"] is not None and b["net"] is not None and abs(a["when"]-b["when"])<=10:
            q["gap_usd"]=(a["net"]-b["net"])/1e6
            z=weeks.setdefault(q["week"]+"/"+str(q["seconds"]),dict(pairs=0,luna_usd=0,quant_usd=0,same_token=0))
            z["pairs"]+=1
            z["luna_usd"]+=a["net"]/1e6
            z["quant_usd"]+=b["net"]/1e6
            z["same_token"]+=int(a["mint"]==b["mint"])
    return dict(health=health,veto=pair,settled_return_pct=veto_pct,sources=dict(sources),entry_coverage=dict(coverage),
                observations=by_source,matched_by_week=weeks,matched=list(paired.values()))
